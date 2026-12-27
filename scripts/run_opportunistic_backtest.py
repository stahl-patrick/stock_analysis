"""Backtest swing@v2 and dip_quality@v1 (plus combined opportunistic sleeve) across the
4 market-regime timeframes using security_master + market_regimes.

Usage:
    .venv/bin/python scripts/run_opportunistic_backtest.py
"""
from __future__ import annotations

import gc
import logging
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import polars as pl

from _common import PROJECT_ROOT, configure_logging, write_json_atomic, write_parquet_atomic
from stock_analysis.market_data.build_security_master import select_security_master_prices
from stock_analysis.market_data.select_daily_price_series import select_daily_price_series
from stock_analysis.simulation.build_simulation_prices import build_simulation_prices
from stock_analysis.simulation.simulate_opportunistic import (
    simulate_combined_opportunistic_sleeve,
    simulate_dip_ladder,
    simulate_swing_sleeve,
)
from stock_analysis.strategies.add_strategy_state import add_strategy_state
from stock_analysis.strategies.evaluate_swing_trades import evaluate_swing_trades
from stock_analysis.strategies.score_strategy_sessions import score_strategy_sessions
from stock_analysis.strategies.strategy_definitions import QUALITY_V2, QVM_V2, SWING_V2

logger = logging.getLogger(__name__)

REGIME_TIMEFRAMES: dict[str, tuple[date, date]] = {
    "bull_2017_2019": (date(2017, 4, 1), date(2019, 12, 31)),
    "boom_2020_2021": (date(2020, 1, 1), date(2021, 12, 31)),
    "bear_chop_2022_2023": (date(2022, 1, 1), date(2023, 10, 31)),
    "ai_bull_2023_2026": (date(2023, 11, 1), date(2026, 12, 10)),
}


def _load_features(modelled: Path) -> pl.DataFrame:
    basics = pl.read_parquet(modelled / "basics" / "bulk_company_basics.parquet").select(
        "cik", "period_end", "common_shares_outstanding"
    )
    quality = pl.read_parquet(modelled / "quality_features" / "bulk_features.parquet")
    rf_path = modelled / "red_flags" / "bulk_features.parquet"
    rf_cols = pl.scan_parquet(rf_path).collect_schema().names()
    red_flags = pl.read_parquet(rf_path).drop([c for c in ("filing_date",) if c in rf_cols])
    companies = pl.read_parquet(modelled / "companies" / "companies.parquet").select(
        pl.col("cik").cast(pl.String).str.zfill(10), "sector"
    )
    return (
        quality.join(basics, on=["cik", "period_end"], how="left", validate="1:1")
        .join(red_flags, on=["cik", "period_end"], how="left", validate="1:1")
        .join(companies, on="cik", how="left", validate="m:1")
    )


def run_opportunistic_backtest(
    *,
    experiment_id: str = "opportunistic-2026-12",
    source: str = "alpaca_sip",
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    modelled = project_root / "data" / "modelled"
    market_dir = modelled / "market_data"
    output_root = modelled / "backtest" / "runs" / experiment_id
    output_root.mkdir(parents=True, exist_ok=True)

    full_start = min(s for s, _ in REGIME_TIMEFRAMES.values())
    full_end = max(e for _, e in REGIME_TIMEFRAMES.values())

    security_master = pl.read_parquet(market_dir / "security_master.parquet")
    market_regimes = pl.read_parquet(market_dir / "market_regimes.parquet")
    total_return = pl.read_parquet(market_dir / "total_return.parquet")
    listing_history = pl.read_parquet(market_dir / "listing_history.parquet")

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
            "volume",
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

    ivv_prices = (
        adjusted_daily.filter(pl.col("ticker") == "IVV")
        .select("trade_date", "open", "close")
        .sort("trade_date")
    )
    benchmark_dates = ivv_prices["trade_date"].to_list()

    raw_company = select_security_master_prices(
        raw_daily, security_master, source=source, adjustment="raw"
    )
    adjusted_company = select_security_master_prices(
        adjusted_daily, security_master, source=source, adjustment="all"
    )
    del adjusted_daily
    gc.collect()

    features = _load_features(modelled)
    states: dict[str, pl.DataFrame] = {}
    for definition in (SWING_V2, QUALITY_V2, QVM_V2):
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
        keep = [
            c
            for c in (
                "as_of_date",
                "cik",
                "ticker",
                "sector",
                "raw_close",
                "score_percentile",
                "buyable",
                "qualifies_enter",
                "opportunity_active",
                "exit_veto",
                "benchmark_above_ma200",
            )
            if c in state.columns
        ]
        states[definition.key] = state.select(keep)
        logger.info(
            "Scored %s: %d rows, %d enter signals, %d buyable CIKs",
            definition.key,
            state.height,
            int(state["qualifies_enter"].sum()),
            state.filter(pl.col("buyable"))["cik"].n_unique(),
        )
        del scored, state
        gc.collect()

    del features, raw_company
    gc.collect()

    # 1. Native trade-level evaluation of swing@v2 (2.0x ATR stop, +2R target, 20d time stop).
    swing2_ciks = states["swing@v2"].filter(pl.col("qualifies_enter"))["cik"].unique().to_list()
    swing2_ohlc = adjusted_company.filter(pl.col("cik").is_in(swing2_ciks)).select(
        "cik", "trade_date", "open", "high", "low", "close"
    )
    swing2_trades, swing2_trade_summary = evaluate_swing_trades(
        states["swing@v2"],
        swing2_ohlc,
        timeframes=REGIME_TIMEFRAMES,
        stop_atr_multiple=2.0,
        target_r_multiple=2.0,
        time_stop_sessions=20,
        slippage_bps=10.0,
    )

    # 2. Opportunistic cash-sleeve simulations across all 4 timeframes.
    all_ciks = sorted(
        set().union(*(set(st.filter(pl.col("buyable"))["cik"].to_list()) for st in states.values()))
    )
    all_adj_ohlc = adjusted_company.filter(pl.col("cik").is_in(all_ciks)).select(
        "cik", "trade_date", "open", "high", "low", "close"
    )
    del adjusted_company
    gc.collect()

    summary_rows: list[pl.DataFrame] = []
    for tf_name, (tf_start, tf_end) in REGIME_TIMEFRAMES.items():
        _, delistings = build_simulation_prices(
            raw_daily,
            total_return,
            listing_history,
            ciks=all_ciks,
            start_date=tf_start,
            end_date=tf_end,
            security_master=security_master,
        )
        sw_res = simulate_swing_sleeve(
            states["swing@v2"],
            all_adj_ohlc,
            benchmark_dates,
            start_date=tf_start,
            end_date=tf_end,
            policy_name="swing_v2_sleeve",
        )
        summary_rows.append(
            sw_res["summary"].with_columns(
                pl.lit(tf_name).alias("timeframe"), pl.lit("swing@v2").alias("strategy_key")
            )
        )

        dip_ivv = simulate_dip_ladder(
            ivv_prices,
            start_date=tf_start,
            end_date=tf_end,
            target_mode="ivv",
            policy_name="dip_ivv",
        )
        summary_rows.append(
            dip_ivv["summary"].with_columns(
                pl.lit(tf_name).alias("timeframe"), pl.lit("dip_ivv@v1").alias("strategy_key")
            )
        )

        for key, pname in (("quality@v2", "dip_quality_v2"), ("qvm@v2", "dip_qvm_v2")):
            dip_res = simulate_dip_ladder(
                ivv_prices,
                start_date=tf_start,
                end_date=tf_end,
                target_mode="strategy",
                strategy_state=states[key],
                strategy_prices=all_adj_ohlc,
                delistings=delistings,
                policy_name=pname,
            )
            summary_rows.append(
                dip_res["summary"].with_columns(
                    pl.lit(tf_name).alias("timeframe"), pl.lit(f"dip_{key}").alias("strategy_key")
                )
            )

        combo = simulate_combined_opportunistic_sleeve(
            states["swing@v2"],
            all_adj_ohlc,
            ivv_prices,
            start_date=tf_start,
            end_date=tf_end,
            dip_strategy_state=states["qvm@v2"],
            dip_target_mode="strategy",
            delistings=delistings,
            market_regimes=market_regimes,
            policy_name="swing2_plus_dip_qvm",
        )
        summary_rows.append(
            combo["summary"].with_columns(
                pl.lit(tf_name).alias("timeframe"),
                pl.lit("swing2+dip_qvm@v1").alias("strategy_key"),
            )
        )
        logger.info("Completed opportunistic simulations for %s", tf_name)

    sleeve_summary = pl.concat(summary_rows, how="diagonal_relaxed")
    write_parquet_atomic(sleeve_summary, output_root / "sleeve_summary.parquet")
    write_parquet_atomic(swing2_trades, output_root / "swing2_trades.parquet")
    write_parquet_atomic(swing2_trade_summary, output_root / "swing2_trade_summary.parquet")
    manifest = {
        "experiment_id": experiment_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "timeframes": {k: [s.isoformat(), e.isoformat()] for k, (s, e) in REGIME_TIMEFRAMES.items()},
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
    }
    write_json_atomic(manifest, output_root / "manifest.json")
    return manifest


def main() -> int:
    configure_logging(False)
    run_opportunistic_backtest()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
