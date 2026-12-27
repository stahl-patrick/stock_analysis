"""Score all 10 frozen strategies with security_master + market_regimes and simulate across
4 distinct market-regime timeframes.

Outputs under data/modelled/backtest/runs/<experiment_id>/:
  - summary.parquet            (all timeframes x strategies x policies + controls)
  - swing_trades.parquet       (S12 tactical ATR/R-multiple trades)
  - swing_summary.parquet      (S12 tactical summary by timeframe)
  - manifest.json              (timeframes, strategies, policies, run metadata)

Usage:
    .venv/bin/python scripts/run_regime_simulations.py
    .venv/bin/python scripts/run_regime_simulations.py --experiment-id regime-timeframes-2026-12
"""
from __future__ import annotations

import argparse
import gc
import logging
import time
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import polars as pl

from _common import PROJECT_ROOT, configure_logging, write_json_atomic, write_parquet_atomic
from stock_analysis.market_data.build_security_master import select_security_master_prices
from stock_analysis.market_data.select_daily_price_series import select_daily_price_series
from stock_analysis.simulation.build_simulation_prices import build_simulation_prices
from stock_analysis.simulation.portfolio_policy import (
    CONTROL_POLICIES,
    MVP_POLICIES,
    TOP3_POLICIES,
    PortfolioPolicy,
)
from stock_analysis.simulation.simulate_portfolio import simulate_portfolio
from stock_analysis.simulation.summarize_simulation import summarize_simulation
from stock_analysis.strategies.add_strategy_state import add_strategy_state
from stock_analysis.strategies.build_strategy_decisions import build_strategy_decisions
from stock_analysis.strategies.evaluate_swing_trades import evaluate_swing_trades
from stock_analysis.strategies.score_strategy_sessions import score_strategy_sessions
from stock_analysis.strategies.strategy_definitions import STRATEGY_DEFINITIONS

logger = logging.getLogger(__name__)

DEFAULT_EXPERIMENT_ID = "regime-timeframes-2026-12"

# Four distinct market-regime timeframes grounded in IVV R1 (close > MA200) history.
REGIME_TIMEFRAMES: dict[str, tuple[date, date]] = {
    "bull_2017_2019": (date(2017, 4, 1), date(2019, 12, 31)),
    "boom_2020_2021": (date(2020, 1, 1), date(2021, 12, 31)),
    "bear_chop_2022_2023": (date(2022, 1, 1), date(2023, 10, 31)),
    "ai_bull_2023_2026": (date(2023, 11, 1), date(2026, 12, 10)),
}

SELECTED_POLICY_NAMES = ("new_hold", "new_thesis_break", "top3_hold", "top3_thesis_break")


def _load_features(modelled: Path) -> pl.DataFrame:
    basics = pl.read_parquet(modelled / "basics" / "bulk_company_basics.parquet").select(
        "cik", "period_end", "common_shares_outstanding"
    )
    quality = pl.read_parquet(modelled / "quality_features" / "bulk_features.parquet")
    red_flags = pl.read_parquet(modelled / "red_flags" / "bulk_features.parquet").drop(
        [col for col in ("filing_date",) if col in pl.scan_parquet(modelled / "red_flags" / "bulk_features.parquet").collect_schema().names()]
    )
    companies = pl.read_parquet(modelled / "companies" / "companies.parquet").select(
        pl.col("cik").cast(pl.String).str.zfill(10), "sector"
    )
    return (
        quality.join(basics, on=["cik", "period_end"], how="left", validate="1:1")
        .join(red_flags, on=["cik", "period_end"], how="left", validate="1:1")
        .join(companies, on="cik", how="left", validate="m:1")
    )


def _selected_policies() -> tuple[PortfolioPolicy, ...]:
    by_name = {policy.name: policy for policy in (*MVP_POLICIES, *TOP3_POLICIES)}
    return tuple(by_name[name] for name in SELECTED_POLICY_NAMES)


def _control_policies() -> tuple[PortfolioPolicy, ...]:
    return CONTROL_POLICIES + (
        replace(CONTROL_POLICIES[0], name="ivv_monthly_fee_1", order_fee=1.0),
    )


_SIM_STATE_COLUMNS = [
    "as_of_date",
    "cik",
    "ticker",
    "raw_close",
    "score_percentile",
    "buyable",
    "opportunity_active",
    "fcf_yield",
    "fcf_yield_p80_3y",
]
_SWING_EXTRA_COLUMNS = ["qualifies_enter", "benchmark_above_ma200"]
_DECISION_COLUMNS = ["as_of_date", "cik", "ticker", "decision", "reason"]


def run_regime_simulations(
    *,
    experiment_id: str = DEFAULT_EXPERIMENT_ID,
    source: str = "alpaca_sip",
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    modelled = project_root / "data" / "modelled"
    market_dir = modelled / "market_data"
    output_root = modelled / "backtest" / "runs" / experiment_id
    output_root.mkdir(parents=True, exist_ok=True)

    full_start = min(start for start, _ in REGIME_TIMEFRAMES.values())
    full_end = max(end for _, end in REGIME_TIMEFRAMES.values())

    logger.info("Loading fundamentals, security_master, market_regimes, and SIP prices...")
    security_master = pl.read_parquet(market_dir / "security_master.parquet")
    market_regimes = pl.read_parquet(market_dir / "market_regimes.parquet")

    raw_daily = select_daily_price_series(
        pl.scan_parquet(market_dir / "daily_prices.parquet")
        .filter((pl.col("source") == source) & (pl.col("adjustment") == "raw"))
        .select(
            "ticker",
            "trade_date",
            "open",
            "close",
            "source",
            "adjustment",
            "median_dollar_volume_63d",
            "instrument_type",
            "cik",
            "is_primary_series",
        )
        .collect(),
        source,
        "raw",
    )
    adjusted_daily = select_daily_price_series(
        pl.scan_parquet(market_dir / "daily_prices.parquet")
        .filter((pl.col("source") == source) & (pl.col("adjustment") == "all"))
        .select(
            "ticker",
            "trade_date",
            "open",
            "high",
            "low",
            "close",
            "source",
            "adjustment",
            "moving_average_200d",
            "above_moving_average_200d",
            "momentum_12_1_price_return",
        )
        .collect(),
        source,
        "all",
    )

    raw_company = select_security_master_prices(
        raw_daily, security_master, source=source, adjustment="raw"
    )
    adjusted_company = select_security_master_prices(
        adjusted_daily, security_master, source=source, adjustment="all"
    )
    del adjusted_daily
    gc.collect()

    adjusted_tickers = set(adjusted_company["ticker"].unique().to_list())
    raw_only_delisted = raw_company.filter(~pl.col("ticker").is_in(adjusted_tickers)).with_columns(
        pl.lit("all").alias("adjustment"),
        pl.lit(True).alias("is_adjusted"),
    )
    if not raw_only_delisted.is_empty():
        adjusted_company = pl.concat([adjusted_company, raw_only_delisted], how="diagonal_relaxed").sort(
            "cik", "trade_date"
        )
    del raw_only_delisted
    logger.info(
        "Security-master priced companies: %d raw CIKs, %d adjusted CIKs",
        raw_company["cik"].n_unique(),
        adjusted_company["cik"].n_unique(),
    )

    features = _load_features(modelled)
    buyable_ciks_set: set[str] = set()
    swing_ciks: list[str] = []

    with TemporaryDirectory(dir=output_root) as stage_str:
        stage = Path(stage_str)
        # Phase 1: Score one strategy at a time and stage slim state/decision parquets to disk.
        for key, definition in STRATEGY_DEFINITIONS.items():
            s0 = time.perf_counter()
            scored = score_strategy_sessions(
                definition,
                features,
                adjusted_company,
                raw_company,
                start_date=full_start,
                end_date=full_end,
                market_regimes=market_regimes,
            )
            state = add_strategy_state(definition, scored)
            dec = build_strategy_decisions(definition, state)
            buyable = state.filter(pl.col("buyable"))["cik"].unique().to_list()
            buyable_ciks_set.update(buyable)
            if key == "swing@v1":
                swing_ciks = sorted(
                    state.filter(pl.col("qualifies_enter"))["cik"].unique().to_list()
                )
            keep_cols = [
                col
                for col in (*_SIM_STATE_COLUMNS, *(_SWING_EXTRA_COLUMNS if key == "swing@v1" else ()))
                if col in state.columns
            ]
            safe_key = key.replace("@", "_")
            state.select(keep_cols).write_parquet(stage / f"{safe_key}_state.parquet")
            dec.select([c for c in _DECISION_COLUMNS if c in dec.columns]).write_parquet(
                stage / f"{safe_key}_decisions.parquet"
            )
            logger.info(
                "Scored %s: %d state rows, %d buyable CIKs, %d decisions (%.1fs)",
                key,
                state.height,
                len(buyable),
                dec.height,
                time.perf_counter() - s0,
            )
            del scored, state, dec
            gc.collect()

        # Phase 2: Evaluate S12 tactical swing trades before dropping adjusted_company.
        swing_state = pl.read_parquet(stage / "swing_v1_state.parquet")
        swing_ohlc = (
            adjusted_company.filter(pl.col("cik").is_in(swing_ciks))
            .select("cik", "trade_date", "open", "high", "low", "close")
        )
        swing_trades, swing_summary = evaluate_swing_trades(
            swing_state,
            swing_ohlc,
            timeframes=REGIME_TIMEFRAMES,
        )
        del swing_state, swing_ohlc, features, raw_company, adjusted_company
        gc.collect()

        # Phase 3: Simulate all 10 strategies x 4 timeframes from staged slim parquets.
        buyable_ciks = sorted(buyable_ciks_set)
        logger.info("Total distinct buyable CIKs across all %d strategies: %d", len(STRATEGY_DEFINITIONS), len(buyable_ciks))
        total_return = pl.read_parquet(market_dir / "total_return.parquet")
        listing_history = pl.read_parquet(market_dir / "listing_history.parquet")

        policies = _selected_policies()
        controls = _control_policies()
        summary_frames: list[pl.DataFrame] = []
        delisting_counts: dict[str, int] = {}

        for tf_name, (tf_start, tf_end) in REGIME_TIMEFRAMES.items():
            tf0 = time.perf_counter()
            prices, delistings = build_simulation_prices(
                raw_daily,
                total_return,
                listing_history,
                ciks=buyable_ciks,
                start_date=tf_start,
                end_date=tf_end,
                security_master=security_master,
            )
            delisting_counts[tf_name] = delistings.height

            for control in controls:
                result = simulate_portfolio(
                    control, prices, delistings, start_date=tf_start, end_date=tf_end
                )
                summary_frames.append(
                    summarize_simulation(
                        result.portfolio_values, result.cash_ledger, result.orders
                    ).with_columns(
                        pl.lit(tf_name).alias("timeframe"),
                        pl.lit("control").alias("strategy_key"),
                    )
                )

            for key in STRATEGY_DEFINITIONS:
                safe_key = key.replace("@", "_")
                st = (
                    pl.scan_parquet(stage / f"{safe_key}_state.parquet")
                    .filter(pl.col("as_of_date").is_between(tf_start, tf_end))
                    .collect()
                )
                dc = (
                    pl.scan_parquet(stage / f"{safe_key}_decisions.parquet")
                    .filter(pl.col("as_of_date").is_between(tf_start, tf_end))
                    .collect()
                )
                for policy in policies:
                    result = simulate_portfolio(
                        policy,
                        prices,
                        delistings,
                        strategy_state=st,
                        decisions=dc,
                        start_date=tf_start,
                        end_date=tf_end,
                    )
                    summary_frames.append(
                        summarize_simulation(
                            result.portfolio_values, result.cash_ledger, result.orders
                        ).with_columns(
                            pl.lit(tf_name).alias("timeframe"),
                            pl.lit(key).alias("strategy_key"),
                        )
                    )
                del st, dc
            del prices, delistings
            gc.collect()
            logger.info(
                "Simulated timeframe %s (%s..%s, %d delistings in window) in %.1fs",
                tf_name,
                tf_start,
                tf_end,
                delisting_counts[tf_name],
                time.perf_counter() - tf0,
            )

    summary = pl.concat(summary_frames, how="vertical").select(
        "timeframe",
        "strategy_key",
        *[col for col in summary_frames[0].columns if col not in ("timeframe", "strategy_key")],
    )

    write_parquet_atomic(summary, output_root / "summary.parquet")
    write_parquet_atomic(swing_trades, output_root / "swing_trades.parquet")
    write_parquet_atomic(swing_summary, output_root / "swing_summary.parquet")
    manifest = {
        "experiment_id": experiment_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "security_master_used": True,
        "market_regimes_used": True,
        "timeframes": {name: [s.isoformat(), e.isoformat()] for name, (s, e) in REGIME_TIMEFRAMES.items()},
        "delistings_in_window": delisting_counts,
        "strategies": list(STRATEGY_DEFINITIONS.keys()),
        "policies": [p.name for p in policies],
        "controls": [c.name for c in controls],
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
    }
    write_json_atomic(manifest, output_root / "manifest.json")
    logger.info("Saved regime simulation results to %s (%.1fs)", output_root, time.perf_counter() - t0)
    return manifest


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run 10-strategy x 4-regime-timeframe simulations.")
    parser.add_argument("--experiment-id", default=DEFAULT_EXPERIMENT_ID)
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args.verbose)
    run_regime_simulations(experiment_id=args.experiment_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
