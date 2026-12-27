from __future__ import annotations

import math
import statistics
from collections import defaultdict
from typing import Any, Iterable

import polars as pl

from stock_analysis.market_data.build_macro_regime import MACRO_REGIME_INDICATOR
from stock_analysis.market_data.build_market_regimes import (
    BENCHMARK_MA200_INDICATOR,
    attach_rebalance_regimes,
)
from stock_analysis.market_data.build_market_structure_regime import (
    MARKET_STRUCTURE_INDICATOR,
)

_BIAS_COLUMNS = {
    "point_in_time_safe": False,
    "total_return": False,
    "survivorship_controlled": False,
    "restatement_controlled": False,
}
_REGIME_SLICE_ORDER = ("regime:above_ma200", "regime:below_ma200", "regime:ma200_unknown")
_MARKET_STRUCTURE_SLICE_ORDER = (
    "regime:market_structure:low_vol_bull",
    "regime:market_structure:high_vol_bull",
    "regime:market_structure:low_vol_bear",
    "regime:market_structure:high_vol_bear",
    "regime:market_structure:unknown",
)
_MACRO_SLICE_ORDER = (
    "regime:macro:goldilocks",
    "regime:macro:reflation",
    "regime:macro:tightening",
    "regime:macro:crisis",
    "regime:macro:unknown",
)


def _mean(values: Iterable[float | None]) -> float | None:
    clean = [float(value) for value in values if value is not None]
    return statistics.fmean(clean) if clean else None


def _sample_std(values: Iterable[float | None]) -> float | None:
    clean = [float(value) for value in values if value is not None]
    return statistics.stdev(clean) if len(clean) >= 2 else None


def _t_stat(values: Iterable[float | None]) -> float | None:
    clean = [float(value) for value in values if value is not None]
    dispersion = _sample_std(clean)
    if not clean or dispersion in (None, 0):
        return None
    return statistics.fmean(clean) / (dispersion / math.sqrt(len(clean)))


def _ranks(values: list[float]) -> list[float]:
    indexed = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    index = 0
    while index < len(indexed):
        end = index + 1
        while end < len(indexed) and indexed[end][1] == indexed[index][1]:
            end += 1
        average_rank = (index + 1 + end) / 2
        for original_index, _ in indexed[index:end]:
            ranks[original_index] = average_rank
        index = end
    return ranks


def _correlation(left: list[float], right: list[float]) -> float | None:
    if len(left) < 2:
        return None
    left_mean = statistics.fmean(left)
    right_mean = statistics.fmean(right)
    numerator = sum(
        (left_value - left_mean) * (right_value - right_mean)
        for left_value, right_value in zip(left, right, strict=True)
    )
    denominator = math.sqrt(
        sum((value - left_mean) ** 2 for value in left)
        * sum((value - right_mean) ** 2 for value in right)
    )
    return numerator / denominator if denominator else None


def _subperiod(year: int) -> str:
    if year <= 2014:
        return "2010-2014"
    if year <= 2019:
        return "2015-2019"
    if year <= 2021:
        return "2020-2021"
    return "2022-present"


def _max_drawdown(returns: list[float]) -> float | None:
    if not returns:
        return None
    wealth = 1.0
    peak = 1.0
    drawdown = 0.0
    for value in returns:
        wealth *= 1 + value
        peak = max(peak, wealth)
        drawdown = min(drawdown, wealth / peak - 1)
    return drawdown


def _variant_rows(rows: list[dict[str, Any]], variant: str) -> list[dict[str, Any]]:
    if variant == "vetoed":
        return [row for row in rows if not row.get("forensic_veto", False)]
    if variant == "qvm_plus_ma200":
        return [
            row
            for row in rows
            if row["strategy"] == "qvm" and row.get("above_moving_average_200d") is True
        ]
    return rows


def _regime_slice(regime: str | None) -> str:
    if regime is None:
        return "regime:ma200_unknown"
    return f"regime:{regime}"


def _layered_regime_slice(prefix: str, regime: str | None) -> str:
    if regime is None:
        return f"regime:{prefix}:unknown"
    return f"regime:{prefix}:{regime}"


def _append_ordered_slices(
    slices: list[tuple[str, list[dict[str, Any]]]],
    by_key: dict[str, list[dict[str, Any]]],
    preferred_order: tuple[str, ...],
) -> None:
    ordered_keys = [key for key in preferred_order if key in by_key]
    ordered_keys.extend(sorted(key for key in by_key if key not in preferred_order))
    for key in ordered_keys:
        slices.append((key, by_key[key]))


def _evaluation_slices(
    rows: list[dict[str, Any]],
    *,
    include_regimes: bool,
    include_market_structure: bool = False,
    include_macro: bool = False,
) -> list[tuple[str, list[dict[str, Any]]]]:
    slices: list[tuple[str, list[dict[str, Any]]]] = [("all", rows)]
    for period in sorted({row["subperiod"] for row in rows}):
        slices.append((period, [row for row in rows if row["subperiod"] == period]))
    if include_regimes:
        by_regime: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_regime[_regime_slice(row.get(BENCHMARK_MA200_INDICATOR))].append(row)
        _append_ordered_slices(slices, by_regime, _REGIME_SLICE_ORDER)
    if include_market_structure:
        by_structure: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_structure[
                _layered_regime_slice("market_structure", row.get(MARKET_STRUCTURE_INDICATOR))
            ].append(row)
        _append_ordered_slices(slices, by_structure, _MARKET_STRUCTURE_SLICE_ORDER)
    if include_macro:
        by_macro: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_macro[
                _layered_regime_slice("macro", row.get(MACRO_REGIME_INDICATOR))
            ].append(row)
        _append_ordered_slices(slices, by_macro, _MACRO_SLICE_ORDER)
    return slices


def evaluate_strategies(
    forward_returns: pl.DataFrame,
    *,
    top_n: int = 100,
    market_regimes: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Return quarterly portfolio diagnostics and aggregated evaluation metrics."""
    required = {
        "strategy",
        "strategy_date",
        "horizon_months",
        "cik",
        "watchlist_score",
        "forward_return",
        "benchmark_return",
    }
    missing = required - set(forward_returns.columns)
    if missing:
        raise ValueError(f"forward_returns is missing required columns: {sorted(missing)}")

    rows = [
        {**row, "sample": row.get("sample", "all")}
        for row in forward_returns.to_dicts()
        if row.get("strategy_eligible", True) and row.get("watchlist_score") is not None
        and row.get("sample") != "incomplete_12m"
    ]
    grouped: dict[tuple[str, str, Any, int], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[
            (
                row["sample"],
                row["strategy"],
                row["strategy_date"],
                row["horizon_months"],
            )
        ].append(row)

    portfolio_rows: list[dict[str, Any]] = []
    previous_names: dict[tuple[str, str, str, int], set[str]] = {}
    for (sample, strategy, strategy_date, horizon), group in sorted(grouped.items()):
        variants = ["vetoed", "unvetoed"]
        if strategy == "qvm":
            variants.append("qvm_plus_ma200")
        for variant in variants:
            selected_group = _variant_rows(group, variant)
            ranked = sorted(
                selected_group,
                key=lambda row: (-row["watchlist_score"], str(row["cik"])),
            )
            valid = [row for row in selected_group if row["forward_return"] is not None]
            ic = _correlation(
                _ranks([float(row["watchlist_score"]) for row in valid]),
                _ranks([float(row["forward_return"]) for row in valid]),
            )
            ascending = sorted(
                valid,
                key=lambda row: (row["watchlist_score"], str(row["cik"])),
            )
            quintiles: dict[int, list[float]] = defaultdict(list)
            for index, row in enumerate(ascending):
                quintile = min(5, index * 5 // max(len(ascending), 1) + 1)
                quintiles[quintile].append(float(row["forward_return"]))
            top = ranked[:top_n]
            top_returns = [
                float(row["forward_return"])
                for row in top
                if row["forward_return"] is not None
            ]
            names = {str(row["cik"]) for row in top}
            turnover_key = (sample, strategy, variant, horizon)
            prior = previous_names.get(turnover_key)
            turnover = (
                None
                if prior is None or not names
                else 1 - len(prior & names) / len(names)
            )
            previous_names[turnover_key] = names
            q1_return = _mean(quintiles[1])
            q5_return = _mean(quintiles[5])
            row = {
                "sample": sample,
                "strategy": strategy,
                "variant": variant,
                "strategy_date": strategy_date,
                "horizon_months": horizon,
                "subperiod": _subperiod(strategy_date.year),
                "rank_ic": ic,
                "q1_return": q1_return,
                "q2_return": _mean(quintiles[2]),
                "q3_return": _mean(quintiles[3]),
                "q4_return": _mean(quintiles[4]),
                "q5_return": q5_return,
                "q5_q1_spread": (
                    q5_return - q1_return
                    if q5_return is not None and q1_return is not None
                    else None
                ),
                "top_100_return": _mean(top_returns),
                "eligible_universe_return": _mean(
                    row.get("eligible_universe_return") for row in selected_group
                ),
                "benchmark_return": _mean(
                    row.get("benchmark_return") for row in selected_group
                ),
                "eligible_name_count": len(selected_group),
                "top_name_count": len(top),
                "return_coverage": len(valid) / len(selected_group) if selected_group else 0.0,
                "missing_return_rate": (
                    1 - len(valid) / len(selected_group) if selected_group else 1.0
                ),
                "turnover": turnover,
                **_BIAS_COLUMNS,
            }
            portfolio_rows.append(row)

    portfolio = pl.DataFrame(portfolio_rows)
    if portfolio.is_empty():
        return portfolio, pl.DataFrame()

    include_regimes = market_regimes is not None
    include_market_structure = False
    include_macro = False
    if market_regimes is not None:
        portfolio = attach_rebalance_regimes(
            portfolio,
            market_regimes,
            date_column="strategy_date",
            indicator=BENCHMARK_MA200_INDICATOR,
        )
        present_indicators = (
            set(market_regimes["indicator"].drop_nulls().unique().to_list())
            if "indicator" in market_regimes.columns
            else set()
        )
        include_market_structure = MARKET_STRUCTURE_INDICATOR in present_indicators
        include_macro = MACRO_REGIME_INDICATOR in present_indicators
        if include_market_structure:
            portfolio = attach_rebalance_regimes(
                portfolio,
                market_regimes,
                date_column="strategy_date",
                indicator=MARKET_STRUCTURE_INDICATOR,
            )
        if include_macro:
            portfolio = attach_rebalance_regimes(
                portfolio,
                market_regimes,
                date_column="strategy_date",
                indicator=MACRO_REGIME_INDICATOR,
            )

    evaluation_rows: list[dict[str, Any]] = []
    for (sample, strategy, variant, horizon), group_frame in portfolio.group_by(
        ["sample", "strategy", "variant", "horizon_months"], maintain_order=True
    ):
        group_rows = group_frame.to_dicts()
        for period, period_rows in _evaluation_slices(
            group_rows,
            include_regimes=include_regimes,
            include_market_structure=include_market_structure,
            include_macro=include_macro,
        ):
            ic_values = [row["rank_ic"] for row in period_rows]
            spread_values = [row["q5_q1_spread"] for row in period_rows]
            top_returns = [row["top_100_return"] for row in period_rows]
            excess_universe = [
                row["top_100_return"] - row["eligible_universe_return"]
                for row in period_rows
                if row["top_100_return"] is not None
                and row["eligible_universe_return"] is not None
            ]
            excess_benchmark = [
                row["top_100_return"] - row["benchmark_return"]
                for row in period_rows
                if row["top_100_return"] is not None
                and row["benchmark_return"] is not None
            ]
            mean_quintiles = [
                _mean(row[f"q{quintile}_return"] for row in period_rows)
                for quintile in range(1, 6)
            ]
            non_overlapping = [
                float(value)
                for value in top_returns
                if value is not None and horizon == 3
            ]
            compound = math.prod(1 + value for value in non_overlapping)
            years = len(non_overlapping) / 4
            quarterly_volatility = _sample_std(non_overlapping)
            volatility = quarterly_volatility * 2 if quarterly_volatility is not None else None
            annual_return = _mean(non_overlapping)
            evaluation_rows.append(
                {
                    "sample": sample,
                    "strategy": strategy,
                    "variant": variant,
                    "horizon_months": horizon,
                    "horizons_overlap": horizon > 3,
                    "subperiod": period,
                    "quarter_count": len(period_rows),
                    "mean_rank_ic": _mean(ic_values),
                    "rank_ic_dispersion": _sample_std(ic_values),
                    "rank_ic_hit_rate": _mean(
                        1.0 if value > 0 else 0.0
                        for value in ic_values
                        if value is not None
                    ),
                    "rank_ic_t_stat": _t_stat(ic_values),
                    "q1_return": mean_quintiles[0],
                    "q2_return": mean_quintiles[1],
                    "q3_return": mean_quintiles[2],
                    "q4_return": mean_quintiles[3],
                    "q5_return": mean_quintiles[4],
                    "q5_q1_spread": _mean(spread_values),
                    "q5_q1_t_stat": _t_stat(spread_values),
                    "quintile_monotonic": all(
                        left is not None and right is not None and left <= right
                        for left, right in zip(
                            mean_quintiles, mean_quintiles[1:]
                        )
                    ),
                    "top_100_return": _mean(top_returns),
                    "top_100_excess_universe": _mean(excess_universe),
                    "top_100_beat_universe_rate": _mean(
                        1.0 if value > 0 else 0.0 for value in excess_universe
                    ),
                    "top_100_excess_benchmark": _mean(excess_benchmark),
                    "top_100_beat_benchmark_rate": _mean(
                        1.0 if value > 0 else 0.0 for value in excess_benchmark
                    ),
                    "mean_eligible_name_count": _mean(
                        row["eligible_name_count"] for row in period_rows
                    ),
                    "mean_return_coverage": _mean(
                        row["return_coverage"] for row in period_rows
                    ),
                    "mean_missing_return_rate": _mean(
                        row["missing_return_rate"] for row in period_rows
                    ),
                    "mean_turnover": _mean(row["turnover"] for row in period_rows),
                    "cagr_3m_non_overlapping": (
                        compound ** (1 / years) - 1 if years > 0 else None
                    ),
                    "volatility_3m_annualized": volatility,
                    "sharpe_3m_annualized": (
                        annual_return * 4 / volatility
                        if annual_return is not None and volatility not in (None, 0)
                        else None
                    ),
                    "max_drawdown_3m": _max_drawdown(non_overlapping),
                    **_BIAS_COLUMNS,
                }
            )
    evaluation = pl.DataFrame(evaluation_rows)

    active_regime_cols: list[tuple[str, str]] = []
    if include_regimes:
        active_regime_cols.append((BENCHMARK_MA200_INDICATOR, "_regime_key"))
    if include_market_structure:
        active_regime_cols.append((MARKET_STRUCTURE_INDICATOR, "_market_structure_key"))
    if include_macro:
        active_regime_cols.append((MACRO_REGIME_INDICATOR, "_macro_key"))

    regime_index_col = [key_col for _, key_col in active_regime_cols]
    paired_base = portfolio
    if active_regime_cols:
        paired_base = portfolio.with_columns(
            [
                pl.col(col).fill_null("__null__").alias(key_col)
                for col, key_col in active_regime_cols
            ]
        )

    def _restore_regime_columns(frame: pl.DataFrame) -> pl.DataFrame:
        if not active_regime_cols:
            return frame
        return frame.with_columns(
            [
                pl.when(pl.col(key_col) == "__null__")
                .then(pl.lit(None, dtype=pl.String))
                .otherwise(pl.col(key_col))
                .alias(col)
                for col, key_col in active_regime_cols
            ]
        )

    if {"quality", "qvm"}.issubset(set(portfolio["strategy"].unique())):
        paired_qvm = _restore_regime_columns(
            paired_base.filter(pl.col("variant") == "vetoed")
            .pivot(
                on="strategy",
                index=["sample", "strategy_date", "horizon_months", "subperiod", *regime_index_col],
                values="top_100_return",
                aggregate_function="first",
            )
            .with_columns(
                (pl.col("qvm") - pl.col("quality")).alias("paired_qvm_minus_quality")
            )
        )
        qvm_stat_rows: list[dict[str, Any]] = []
        for (sample, horizon), grp in paired_qvm.group_by(
            ["sample", "horizon_months"], maintain_order=True
        ):
            for period, slice_rows in _evaluation_slices(
                grp.to_dicts(),
                include_regimes=include_regimes,
                include_market_structure=include_market_structure,
                include_macro=include_macro,
            ):
                values = [row["paired_qvm_minus_quality"] for row in slice_rows]
                qvm_stat_rows.append(
                    {
                        "sample": sample,
                        "horizon_months": horizon,
                        "subperiod": period,
                        "paired_qvm_minus_quality_return": _mean(values),
                        "paired_qvm_minus_quality_t_stat": _t_stat(values),
                    }
                )
        qvm_stats_df = pl.DataFrame(
            qvm_stat_rows,
            schema={
                "sample": pl.String,
                "horizon_months": pl.Int64,
                "subperiod": pl.String,
                "paired_qvm_minus_quality_return": pl.Float64,
                "paired_qvm_minus_quality_t_stat": pl.Float64,
            },
        )
        evaluation = evaluation.join(
            qvm_stats_df,
            on=["sample", "horizon_months", "subperiod"],
            how="left",
        )

    if {"vetoed", "unvetoed"}.issubset(set(portfolio["variant"].unique())):
        paired_veto = _restore_regime_columns(
            paired_base.filter(pl.col("variant").is_in(["vetoed", "unvetoed"]))
            .pivot(
                on="variant",
                index=[
                    "sample",
                    "strategy",
                    "strategy_date",
                    "horizon_months",
                    "subperiod",
                    *regime_index_col,
                ],
                values="top_100_return",
                aggregate_function="first",
            )
            .with_columns(
                (pl.col("vetoed") - pl.col("unvetoed")).alias(
                    "paired_vetoed_minus_unvetoed"
                )
            )
        )
        veto_stat_rows: list[dict[str, Any]] = []
        for (sample, strategy, horizon), grp in paired_veto.group_by(
            ["sample", "strategy", "horizon_months"], maintain_order=True
        ):
            for period, slice_rows in _evaluation_slices(
                grp.to_dicts(),
                include_regimes=include_regimes,
                include_market_structure=include_market_structure,
                include_macro=include_macro,
            ):
                values = [row["paired_vetoed_minus_unvetoed"] for row in slice_rows]
                veto_stat_rows.append(
                    {
                        "sample": sample,
                        "strategy": strategy,
                        "horizon_months": horizon,
                        "subperiod": period,
                        "paired_vetoed_minus_unvetoed_return": _mean(values),
                        "paired_vetoed_minus_unvetoed_t_stat": _t_stat(values),
                    }
                )
        veto_stats_df = pl.DataFrame(
            veto_stat_rows,
            schema={
                "sample": pl.String,
                "strategy": pl.String,
                "horizon_months": pl.Int64,
                "subperiod": pl.String,
                "paired_vetoed_minus_unvetoed_return": pl.Float64,
                "paired_vetoed_minus_unvetoed_t_stat": pl.Float64,
            },
        )
        evaluation = evaluation.join(
            veto_stats_df,
            on=["sample", "strategy", "horizon_months", "subperiod"],
            how="left",
        )

    return portfolio, evaluation
