from __future__ import annotations

import polars as pl

from stock_analysis.strategies.strategy_definitions import StrategyDefinition

_REQUIRED_COLUMNS = {
    "as_of_date",
    "cik",
    "score_percentile",
    "fcf_yield",
    "fcf_yield_p80_3y",
    "fcf_ttm",
    "red_flags",
    "filing_date",
    "forensic_veto",
    "exit_veto",
    "thesis_active",
    "ever_active",
    "opportunity_active",
}
_OPTIONAL_COLUMNS = ["ticker", "period_end", "raw_close"]


def _fixed(value: pl.Expr, decimals: int) -> pl.Expr:
    return value.round(decimals).cast(pl.Decimal(scale=decimals)).cast(pl.String)


def build_strategy_decisions(
    definition: StrategyDefinition, strategy_state: pl.DataFrame
) -> pl.DataFrame:
    """Extract decision points (state changes only) from add_strategy_state output.

    Each row is compared with the same company's previous observed row. `exit_veto` needs the
    company to have been active before, and fires even if the thesis had already broken,
    because a Hold policy may still own the position. Its reason lists only the flags in
    the definition's `exit_veto_flag_columns`.
    """
    missing = _REQUIRED_COLUMNS - set(strategy_state.columns)
    if missing:
        raise ValueError(f"strategy_state is missing required columns: {sorted(missing)}")

    def previous(column: str) -> pl.Expr:
        return pl.col(column).shift(1).over("cik").fill_null(False)

    veto = pl.col("exit_veto").fill_null(False)
    state = strategy_state.sort("cik", "as_of_date").with_columns(
        pl.col("thesis_active")
        .and_(~pl.col("forensic_veto").fill_null(False))
        .and_(~previous("thesis_active"))
        .alias("_enter"),
        (~pl.col("thesis_active") & previous("thesis_active") & ~veto).alias("_break"),
        (veto & ~previous("exit_veto") & previous("ever_active")).alias("_veto"),
        (pl.col("opportunity_active") & ~previous("opportunity_active")).alias("_opportunity"),
    )

    score = _fixed(pl.col("score_percentile"), 2)
    enter_threshold = f"{definition.enter_percentile:.2f}"
    exit_threshold = f"{definition.exit_percentile:.2f}"
    if definition.exit_trigger == "session":
        break_reason = pl.format(
            "score percentile {} < {} for {} consecutive sessions",
            score,
            pl.lit(exit_threshold),
            pl.lit(definition.exit_confirmation),
        )
    else:
        unit = "filing" if definition.exit_confirmation == 1 else "filings"
        break_reason = pl.format(
            "score percentile {} < {} on filing {} ({} consecutive {})",
            score,
            pl.lit(exit_threshold),
            pl.col("filing_date").cast(pl.String),
            pl.lit(definition.exit_confirmation),
            pl.lit(unit),
        )

    if definition.exit_veto_flag_columns is None:
        veto_flags = pl.col("red_flags").fill_null("none listed")
    else:
        veto_flags = (
            pl.col("red_flags")
            .fill_null("")
            .str.split(", ")
            .list.eval(pl.element().filter(pl.element().is_in(definition.exit_veto_flag_columns)))
            .list.join(", ")
        )

    reasons = {
        "enter": ("_enter", pl.format("score percentile {} >= {}, no red flags", score, pl.lit(enter_threshold))),
        "opportunity": (
            "_opportunity",
            pl.format(
                "FCF yield {}% >= own 3-year 80th percentile {}%, positive TTM FCF",
                _fixed(pl.col("fcf_yield") * 100, 1),
                _fixed(pl.col("fcf_yield_p80_3y") * 100, 1),
            ),
        ),
        "exit_thesis_break": ("_break", break_reason),
        "exit_veto": (
            "_veto",
            pl.format("red flags: {}", veto_flags),
        ),
    }
    columns = [
        "strategy_id",
        "version",
        "as_of_date",
        "cik",
        *[column for column in _OPTIONAL_COLUMNS[:1] if column in state.columns],
        "decision",
        "reason",
        "score_percentile",
        "fcf_yield",
        "fcf_yield_p80_3y",
        "fcf_ttm",
        "red_flags",
        "filing_date",
        *[column for column in _OPTIONAL_COLUMNS[1:] if column in state.columns],
    ]
    return (
        pl.concat(
            [
                state.filter(pl.col(flag)).with_columns(
                    pl.lit(definition.strategy_id).alias("strategy_id"),
                    pl.lit(definition.version).alias("version"),
                    pl.lit(decision).alias("decision"),
                    reason.alias("reason"),
                )
                for decision, (flag, reason) in reasons.items()
            ]
        )
        .select(columns)
        .sort("as_of_date", "cik", "decision")
    )
