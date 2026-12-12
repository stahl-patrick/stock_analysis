from __future__ import annotations

import polars as pl

from stock_analysis.strategies.strategy_definitions import StrategyDefinition

_REQUIRED_COLUMNS = {
    "cik",
    "as_of_date",
    "score_percentile",
    "forensic_veto",
    "filing_date",
    "fcf_ttm",
    "fcf_yield",
    "fcf_yield_p80_3y",
}


def add_strategy_state(
    definition: StrategyDefinition, session_scores: pl.DataFrame
) -> pl.DataFrame:
    """Add entry, exit-confirmation and thesis/opportunity state to scored sessions.

    Rows are each company's observed sessions; a missing session carries state forward. The
    thesis is hysteretic: it turns on at the entry threshold and off on a confirmed exit or an
    `exit_veto`, and both of those dominate a simultaneous entry signal. `forensic_veto` (any red
    flag) still blocks entry, opportunities and `buyable`; `exit_veto` is narrower when the
    definition sets `exit_veto_flag_columns`. The 200-day trend gate (when required) and an
    `entry_gate` column (when present) block entry and buying but never force an exit.
    """
    required = set(_REQUIRED_COLUMNS)
    if definition.exit_veto_flag_columns is not None:
        required.add("red_flags")
    if definition.require_above_moving_average_200d:
        required.add("above_moving_average_200d")
    missing = required - set(session_scores.columns)
    if missing:
        raise ValueError(f"session_scores is missing required columns: {sorted(missing)}")
    if session_scores.select(pl.struct("cik", "as_of_date").is_duplicated().any()).item():
        raise ValueError("session_scores must contain one row per (as_of_date, cik)")

    score = pl.col("score_percentile")
    veto = pl.col("forensic_veto").fill_null(False)
    if definition.exit_veto_flag_columns is None:
        exit_veto = veto
    else:
        red_flags = pl.col("red_flags").fill_null("").str.split(", ")
        exit_veto = pl.any_horizontal(
            red_flags.list.contains(flag) for flag in definition.exit_veto_flag_columns
        ).fill_null(False)
    uptrend = (
        pl.col("above_moving_average_200d").fill_null(False)
        if definition.require_above_moving_average_200d
        else pl.lit(True)
    )
    # Growth entry gates (revenue growth, positive OCF); absent for Quality/QVM.
    entry_gate = (
        pl.col("entry_gate").fill_null(False)
        if "entry_gate" in session_scores.columns
        else pl.lit(True)
    )

    if definition.exit_trigger == "session":
        is_evaluated = score.is_not_null()
    else:
        new_filing = (
            (pl.col("filing_date") != pl.col("filing_date").shift(1).over("cik"))
            .fill_null(True)
        )
        is_evaluated = new_filing & score.is_not_null()

    # Non-evaluation rows add nothing to a run and never end one.
    run_broken = (is_evaluated & ~pl.col("below_exit")).cum_sum().over("cik")
    below_evaluated = (is_evaluated & pl.col("below_exit")).cast(pl.UInt32)

    trend_exit = (
        pl.col("below_ma50").fill_null(False)
        if definition.exit_on_below_ma50 and "below_ma50" in session_scores.columns
        else pl.lit(False)
    )

    return (
        session_scores.sort("cik", "as_of_date")
        .with_columns(
            ((score >= definition.enter_percentile) & ~veto & uptrend & entry_gate)
            .fill_null(False)
            .alias("qualifies_enter"),
            (score < definition.exit_percentile).alias("below_exit"),
            exit_veto.alias("exit_veto"),
        )
        .with_columns(
            is_evaluated.alias("_is_evaluated"),
            run_broken.alias("_run_id"),
        )
        .with_columns(
            below_evaluated.cum_sum().over("cik", "_run_id").alias("_below_run"),
        )
        .with_columns(
            pl.when(pl.col("_is_evaluated"))
            .then((pl.col("_below_run") >= definition.exit_confirmation) | trend_exit)
            .alias("exit_confirmed")
        )
        .with_columns(
            pl.when(pl.col("exit_veto"))
            .then(0)
            .when(pl.col("exit_confirmed").fill_null(False))
            .then(0)
            .when(pl.col("qualifies_enter"))
            .then(1)
            .alias("_signal")
        )
        .with_columns(
            (pl.col("_signal").forward_fill().over("cik") == 1)
            .fill_null(False)
            .alias("thesis_active")
        )
        .with_columns(
            (pl.col("thesis_active").cast(pl.UInt32).cum_sum().over("cik") > 0).alias(
                "ever_active"
            ),
            (pl.col("thesis_active") & ~veto & uptrend & entry_gate).fill_null(False).alias("buyable"),
            (
                pl.col("thesis_active")
                & ~veto
                & (pl.col("fcf_ttm") > 0)
                & pl.col("fcf_yield_p80_3y").is_not_null()
                & (pl.col("fcf_yield") >= pl.col("fcf_yield_p80_3y"))
                & uptrend
                & entry_gate
            )
            .fill_null(False)
            .alias("opportunity_active"),
        )
        .drop("_is_evaluated", "_run_id", "_below_run", "_signal")
        .sort("as_of_date", "cik")
    )
