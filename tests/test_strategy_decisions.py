from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import polars as pl

import pytest

from stock_analysis.strategies import (
    GROWTH_V1,
    QUALITY_V1,
    QUALITY_V2,
    QVM_V1,
    QVM_V2,
    add_strategy_state,
    build_strategy_decisions,
)

START = date(2024, 5, 1)
SESSION_V1 = replace(QVM_V1, exit_confirmation=1)


def _scores(
    percentiles: list[float | None],
    *,
    cik: str = "1",
    vetoes: list[bool | None] | None = None,
    filings: list[date] | None = None,
    yields: list[float | None] | None = None,
    p80: float | None = None,
    fcf_ttm: float = 100.0,
) -> pl.DataFrame:
    count = len(percentiles)
    return pl.DataFrame(
        {
            "strategy_id": ["s"] * count,
            "version": ["v1"] * count,
            "as_of_date": [START + timedelta(days=i) for i in range(count)],
            "cik": [cik] * count,
            "ticker": [f"T{cik}"] * count,
            "score_percentile": percentiles,
            "forensic_veto": vetoes or [False] * count,
            "red_flags": [
                "beneish_m_score_flag, sloan_accruals_flag" if v else "" for v in (vetoes or [False] * count)
            ],
            "filing_date": filings or [date(2024, 4, 15)] * count,
            "period_end": [date(2024, 3, 31)] * count,
            "fcf_ttm": [fcf_ttm] * count,
            "fcf_yield": yields or [0.01] * count,
            "fcf_yield_p80_3y": [p80] * count,
            "above_moving_average_200d": [True] * count,
            "raw_close": [10.0] * count,
        },
        schema_overrides={
            "score_percentile": pl.Float64,
            "forensic_veto": pl.Boolean,
            "fcf_yield": pl.Float64,
            "fcf_yield_p80_3y": pl.Float64,
        },
    )


def _with_flags(scores: pl.DataFrame, flags: list[str]) -> pl.DataFrame:
    return scores.with_columns(
        pl.Series("red_flags", flags),
        pl.Series("forensic_veto", [bool(flag) for flag in flags]),
    )


def _decisions(definition, scores: pl.DataFrame) -> list[tuple[int, str]]:
    result = build_strategy_decisions(definition, add_strategy_state(definition, scores))
    return [(row["as_of_date"].day - START.day, row["decision"]) for row in result.to_dicts()]


def test_hysteresis_holds_between_exit_and_entry_thresholds() -> None:
    scores = _scores([0.95, 0.60, 0.55, 0.45])
    state = add_strategy_state(SESSION_V1, scores)
    assert state["thesis_active"].to_list() == [True, True, True, False]
    assert _decisions(SESSION_V1, scores) == [(0, "enter"), (3, "exit_thesis_break")]
    assert _decisions(SESSION_V1, _scores([0.85, 0.85, 0.30])) == []


def test_session_confirmation_resets_and_ignores_null_rows() -> None:
    definition = replace(QVM_V1, exit_confirmation=3)
    percentiles = [0.95, 0.40, 0.40, 0.70, 0.40, None, 0.40, 0.40]
    state = add_strategy_state(definition, _scores(percentiles))
    assert state["exit_confirmed"].to_list() == [False, False, False, False, False, None, False, True]
    assert _decisions(definition, _scores(percentiles)) == [(0, "enter"), (7, "exit_thesis_break")]


def test_own_filing_trigger_only_evaluates_new_filings() -> None:
    old, new, newer = date(2024, 4, 15), date(2024, 5, 2), date(2024, 8, 1)
    scores = _scores([0.95, 0.40, 0.40, 0.40], filings=[old, old, new, new])
    state = add_strategy_state(QUALITY_V1, scores)
    assert state["exit_confirmed"].to_list() == [False, None, True, None]
    assert _decisions(QUALITY_V1, scores) == [(0, "enter"), (2, "exit_thesis_break")]

    two = replace(QUALITY_V1, exit_confirmation=2)
    percentiles = [0.95, 0.40, 0.40, 0.70, 0.40, 0.40]
    filings = [old, new, new, newer, date(2024, 11, 1), date(2024, 11, 1)]
    assert _decisions(two, _scores(percentiles, filings=filings)) == [(0, "enter")]
    percentiles = [0.95, 0.40, 0.40, 0.40, 0.40]
    filings = [old, new, new, newer, newer]
    assert _decisions(two, _scores(percentiles, filings=filings)) == [
        (0, "enter"),
        (3, "exit_thesis_break"),
    ]


def test_veto_exits_once_and_blocks_reentry_until_cleared() -> None:
    percentiles = [0.95, 0.95, 0.95, 0.95, 0.95, 0.95]
    vetoes = [False, True, True, True, False, False]
    scores = _scores(percentiles, vetoes=vetoes)
    state = add_strategy_state(SESSION_V1, scores)
    assert state["thesis_active"].to_list() == [True, False, False, False, True, True]
    assert _decisions(SESSION_V1, scores) == [
        (0, "enter"),
        (1, "exit_veto"),
        (4, "enter"),
    ]


def test_veto_after_thesis_break_still_emits_exit_veto() -> None:
    scores = _scores([0.95, 0.30, 0.30, 0.30], vetoes=[False, False, False, True])
    assert _decisions(SESSION_V1, scores) == [
        (0, "enter"),
        (1, "exit_thesis_break"),
        (3, "exit_veto"),
    ]


def test_never_active_vetoed_company_emits_nothing() -> None:
    scores = _scores([0.95, 0.95, 0.30], vetoes=[True, True, None])
    assert _decisions(SESSION_V1, scores) == []
    assert add_strategy_state(SESSION_V1, scores)["ever_active"].to_list() == [False] * 3


def test_opportunity_fires_once_at_onset_when_active_and_cheap() -> None:
    scores = _scores(
        [0.95, 0.95, 0.95, 0.95], yields=[0.05, 0.07, 0.08, 0.05], p80=0.06
    )
    assert _decisions(SESSION_V1, scores) == [
        (0, "enter"),
        (1, "opportunity"),
    ]


def test_opportunity_requires_history_positive_fcf_and_active_thesis() -> None:
    cheap = [0.07, 0.07, 0.07]
    assert _decisions(SESSION_V1, _scores([0.95] * 3, yields=cheap, p80=None)) == [(0, "enter")]
    assert _decisions(SESSION_V1, _scores([0.95] * 3, yields=cheap, p80=0.06, fcf_ttm=0.0)) == [
        (0, "enter")
    ]
    assert _decisions(SESSION_V1, _scores([0.85] * 3, yields=cheap, p80=0.06)) == []


def test_enter_and_opportunity_on_same_day_emit_two_rows() -> None:
    scores = _scores([0.95, 0.95], yields=[0.07, 0.07], p80=0.06)
    assert _decisions(SESSION_V1, scores) == [(0, "enter"), (0, "opportunity")]


def test_trend_gate_applies_only_when_required() -> None:
    scores = _scores([0.95, 0.95]).with_columns(pl.lit(False).alias("above_moving_average_200d"))
    assert _decisions(SESSION_V1, scores) == [(0, "enter")]
    gated = replace(SESSION_V1, require_above_moving_average_200d=True)
    assert _decisions(gated, scores) == []


def test_state_carries_across_missing_sessions_per_company() -> None:
    scores = pl.concat(
        [_scores([0.95, 0.30], cik="1"), _scores([0.95, 0.95], cik="2")]
    ).filter(~((pl.col("cik") == "1") & (pl.col("as_of_date") == START + timedelta(days=1))))
    decisions = build_strategy_decisions(SESSION_V1, add_strategy_state(SESSION_V1, scores))
    assert decisions.select("cik", "decision").rows() == [("1", "enter"), ("2", "enter")]
    assert decisions["as_of_date"].is_sorted()


def test_reasons_contain_formatted_values() -> None:
    reasons = {}
    filings = [date(2024, 4, 15), date(2024, 5, 2), date(2024, 5, 2)]
    for definition, scores in (
        (QUALITY_V1, _scores([0.93, 0.41, 0.41], filings=filings, yields=[0.071] * 3, p80=0.064)),
        (replace(QVM_V1, exit_confirmation=2), _scores([0.93, 0.41, 0.41])),
        (SESSION_V1, _scores([0.95, 0.95], vetoes=[False, True])),
    ):
        result = build_strategy_decisions(definition, add_strategy_state(definition, scores))
        reasons.update(
            {
                (definition.exit_trigger, row["decision"]): row["reason"]
                for row in result.to_dicts()
            }
        )
    assert reasons[("own_filing", "enter")] == "score percentile 0.93 >= 0.90, no red flags"
    assert reasons[("own_filing", "opportunity")] == (
        "FCF yield 7.1% >= own 3-year 80th percentile 6.4%, positive TTM FCF"
    )
    assert reasons[("own_filing", "exit_thesis_break")] == (
        "score percentile 0.41 < 0.50 on filing 2024-05-02 (1 consecutive filing)"
    )
    assert reasons[("session", "exit_veto")] == (
        "red flags: beneish_m_score_flag, sloan_accruals_flag"
    )
    session_break = build_strategy_decisions(
        replace(QVM_V1, exit_confirmation=2),
        add_strategy_state(replace(QVM_V1, exit_confirmation=2), _scores([0.93, 0.41, 0.41])),
    )
    assert session_break.filter(pl.col("decision") == "exit_thesis_break")["reason"].to_list() == [
        "score percentile 0.41 < 0.50 for 2 consecutive sessions"
    ]


SESSION_V2 = replace(QVM_V2, exit_confirmation=1)
MINOR = "dso_trend_flag"


def test_v2_minor_flag_blocks_buying_but_does_not_force_exit() -> None:
    flags = ["", "", MINOR, MINOR, f"{MINOR}, beneish_m_score_flag", ""]
    scores = _with_flags(
        _scores([0.95] * 6, yields=[0.05, 0.05, 0.07, 0.07, 0.07, 0.07], p80=0.06), flags
    )
    state = add_strategy_state(SESSION_V2, scores)
    assert state["thesis_active"].to_list() == [True, True, True, True, False, True]
    assert state["exit_veto"].to_list() == [False, False, False, False, True, False]
    assert state["buyable"].to_list() == [True, True, False, False, False, True]
    assert state["opportunity_active"].to_list() == [False, False, False, False, False, True]
    result = build_strategy_decisions(SESSION_V2, state)
    assert result.select("as_of_date", "decision").rows() == [
        (START, "enter"),
        (START + timedelta(days=4), "exit_veto"),
        (START + timedelta(days=5), "enter"),
        (START + timedelta(days=5), "opportunity"),
    ]
    reason = result.filter(pl.col("decision") == "exit_veto")["reason"].item()
    assert reason == "red flags: beneish_m_score_flag"


def test_v2_minor_flag_company_cannot_enter() -> None:
    scores = _with_flags(_scores([0.95] * 3), [MINOR] * 3)
    state = add_strategy_state(SESSION_V2, scores)
    assert state["thesis_active"].to_list() == [False] * 3
    assert _decisions(SESSION_V2, scores) == []


def test_v1_minor_flag_still_exits_via_exit_veto() -> None:
    scores = _with_flags(_scores([0.95] * 3), ["", MINOR, MINOR])
    state = add_strategy_state(SESSION_V1, scores)
    assert state["exit_veto"].to_list() == state["forensic_veto"].to_list() == [False, True, True]
    assert state["buyable"].to_list() == state["thesis_active"].to_list() == [True, False, False]
    assert _decisions(SESSION_V1, scores) == [(0, "enter"), (1, "exit_veto")]


def test_exit_veto_flag_columns_must_be_a_nonempty_subset_of_red_flags() -> None:
    with pytest.raises(ValueError, match="subset"):
        replace(QUALITY_V1, exit_veto_flag_columns=("not_a_flag",))
    with pytest.raises(ValueError, match="empty"):
        replace(QUALITY_V1, exit_veto_flag_columns=())
    assert QUALITY_V1.exit_veto_flag_columns is None
    assert QUALITY_V2.as_dict()["exit_veto_flag_columns"] == list(QUALITY_V2.exit_veto_flag_columns)
    assert isinstance(QUALITY_V2.as_dict()["quality_weights"], dict)


def test_growth_entry_gate_and_trend_block_entry_and_buying_but_not_exit() -> None:
    growth = replace(GROWTH_V1, exit_confirmation=1)
    scores = _scores([0.95] * 5).with_columns(
        pl.Series("entry_gate", [False, True, False, True, True]),
        pl.Series("above_moving_average_200d", [True, True, True, False, True]),
    )
    state = add_strategy_state(growth, scores)
    assert state["thesis_active"].to_list() == [False, True, True, True, True]
    assert state["buyable"].to_list() == [False, True, False, False, True]
    assert _decisions(growth, scores) == [(1, "enter")]
