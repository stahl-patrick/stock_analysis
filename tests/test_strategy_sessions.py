from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from stock_analysis.backtest import add_strategy_scores, build_rebalance_panel
from stock_analysis.strategies import GROWTH_V1, QUALITY_V1, QVM_V1, score_strategy_sessions
from stock_analysis.watchlist.score_watchlist_strategies import QUALITY_WEIGHTS

D = date(2024, 9, 30)


def _features(rows: list[dict[str, object]]) -> pl.DataFrame:
    defaults: dict[str, object] = {
        "sector": "A",
        "period_end": date(2024, 3, 31),
        "filing_date": date(2024, 5, 1),
        "common_shares_outstanding": 100.0,
        "fcf_ttm": 100.0,
        "gross_profitability": 0.5,
        "fcf_margin": 0.5,
        "piotroski_f_score": 5.0,
        "roa_ttm": 0.5,
        "revenue_acceleration": 0.5,
        "sloan_accruals_flag": False,
    }
    return pl.DataFrame(
        [{**defaults, **row} for row in rows],
        schema_overrides={column: pl.Float64 for column in (*QUALITY_WEIGHTS, "fcf_ttm")},
    )


def _prices(rows: list[dict[str, object]]) -> tuple[pl.DataFrame, pl.DataFrame]:
    defaults: dict[str, object] = {
        "source": "alpaca_sip",
        "median_dollar_volume_63d": 2_000_000.0,
        "momentum_12_1_price_return": 0.1,
        "above_moving_average_200d": True,
    }
    adjusted = pl.DataFrame(
        [{**defaults, "adjustment": "all", **row} for row in rows],
        schema_overrides={"close": pl.Float64, "momentum_12_1_price_return": pl.Float64},
    )
    raw = adjusted.with_columns(pl.lit("raw").alias("adjustment"))
    if any("raw_close" in row for row in rows):
        raw = raw.with_columns(pl.col("raw_close").alias("close"))
    return adjusted.drop("raw_close", strict=False), raw.drop("raw_close", strict=False)


def _sessions(cik: str, closes: list[float], first: date = D - timedelta(days=4)) -> list[dict[str, object]]:
    return [
        {"cik": cik, "ticker": f"T{cik}", "trade_date": first + timedelta(days=i), "close": close}
        for i, close in enumerate(closes)
    ]


@pytest.mark.parametrize("definition", [QUALITY_V1, QVM_V1], ids=lambda d: d.strategy_id)
def test_session_scores_match_quarter_end_panel(definition) -> None:
    definition = replace(definition, minimum_market_cap=0.0)
    features = _features(
        [
            {"cik": "1", "fcf_ttm": 100.0, "gross_profitability": 0.9, "roa_ttm": 0.3},
            {"cik": "2", "fcf_ttm": 50.0, "gross_profitability": 0.4, "piotroski_f_score": 8.0},
            {"cik": "3", "sector": "B", "fcf_ttm": 80.0, "fcf_margin": 0.9},
            {"cik": "4", "sector": "B", "fcf_ttm": 20.0, "roa_ttm": 0.1},
        ]
    )
    adjusted_rows: list[dict[str, object]] = []
    raw_closes = {"1": 16.0, "2": 10.0, "3": 12.0, "4": 8.0}
    for cik, raw_close in raw_closes.items():
        for row in _sessions(cik, [raw_close] * 5):
            # A later 4:1 split: adjusted history is a quarter of the raw close.
            adjusted_rows.append(
                {
                    **row,
                    "close": raw_close / 4,
                    "raw_close": raw_close,
                    "momentum_12_1_price_return": 0.05 * int(cik),
                }
            )
    adjusted, raw = _prices(adjusted_rows)
    assert adjusted["close"].to_list() != raw["close"].to_list()

    sessions = score_strategy_sessions(definition, features, adjusted, raw)
    expected = add_strategy_scores(
        build_rebalance_panel(
            features,
            adjusted,
            raw_company_daily_prices=raw,
            rebalance_dates=[D],
            minimum_market_cap=0.0,
        )
    ).filter(pl.col("strategy") == definition.strategy_id)

    actual = sessions.filter(pl.col("as_of_date") == D).sort("cik")
    expected = expected.sort("cik")
    assert actual["cik"].to_list() == expected["cik"].to_list() == ["1", "2", "3", "4"]
    for actual_column, expected_column in (
        ("strategy_score", "watchlist_score"),
        ("market_cap", "market_cap"),
        ("fcf_yield", "fcf_yield"),
    ):
        assert actual[actual_column].to_list() == pytest.approx(expected[expected_column].to_list())
    assert actual["market_cap"].to_list() == [1600.0, 1000.0, 1200.0, 800.0]
    assert actual["close"].to_list() == [4.0, 2.5, 3.0, 2.0]
    assert actual.columns[:4] == ["strategy_id", "version", "as_of_date", "cik"]


def test_filings_are_used_from_their_filing_date_and_expire() -> None:
    definition = replace(QUALITY_V1, minimum_market_cap=0.0)
    old_filing = date(2024, 5, 1)
    new_filing = date(2024, 9, 10)
    features = _features(
        [
            {"cik": "1", "period_end": date(2024, 3, 31), "filing_date": old_filing},
            {
                "cik": "1",
                "period_end": date(2024, 6, 30),
                "filing_date": new_filing,
                "fcf_ttm": 500.0,
            },
            {"cik": "2", "period_end": date(2024, 3, 31), "filing_date": old_filing},
        ]
    )
    dates = [
        new_filing - timedelta(days=1),
        new_filing,
        old_filing + timedelta(days=180),
        old_filing + timedelta(days=181),
    ]
    rows = [
        {"cik": cik, "ticker": f"T{cik}", "trade_date": d, "close": 10.0}
        for cik in ("1", "2")
        for d in dates
    ]
    adjusted, raw = _prices(rows)

    result = score_strategy_sessions(definition, features, adjusted, raw)
    by_key = {(r["cik"], r["as_of_date"]): r for r in result.iter_rows(named=True)}

    before = by_key[("1", new_filing - timedelta(days=1))]
    assert (before["filing_date"], before["period_end"], before["fcf_ttm"]) == (
        old_filing,
        date(2024, 3, 31),
        100.0,
    )
    on_filing_day = by_key[("1", new_filing)]
    assert (on_filing_day["filing_date"], on_filing_day["fcf_ttm"]) == (new_filing, 500.0)
    assert ("2", old_filing + timedelta(days=180)) in by_key
    assert ("2", old_filing + timedelta(days=181)) not in by_key
    assert ("1", old_filing + timedelta(days=181)) in by_key


def test_opportunity_quantile_ignores_sessions_without_fcf_yield_and_uses_prestart_history() -> None:
    definition = replace(
        QUALITY_V1,
        minimum_market_cap=0.0,
        opportunity_lookback_sessions=4,
        opportunity_minimum_history_sessions=3,
    )
    first = date(2024, 6, 3)
    closes = [10.0, 10.0, 5.0, 6.0, 8.0, 10.0, 20.0]
    # No filing exists for the first session, so its FCF yield is null and must not count.
    features = _features([{"cik": "1", "filing_date": first + timedelta(days=1)}])
    adjusted, raw = _prices(_sessions("1", closes, first))
    start = first + timedelta(days=4)

    full = score_strategy_sessions(definition, features, adjusted, raw)
    assert full["fcf_yield_history_sessions"].to_list() == [1, 2, 3, 4, 4, 4]
    yields = [1.0 / close for close in closes]
    expected = [float(np.quantile(yields[max(i - 3, 1) : i + 1], 0.8)) for i in (3, 4, 5, 6)]
    assert full["fcf_yield_p80_3y"].to_list()[:2] == [None, None]
    assert full["fcf_yield_p80_3y"].to_list()[2:] == pytest.approx(expected)

    from_start = score_strategy_sessions(definition, features, adjusted, raw, start_date=start)
    assert from_start["as_of_date"].min() == start
    assert from_start["fcf_yield_p80_3y"].to_list() == pytest.approx(expected[1:])
    assert from_start["fcf_yield_history_sessions"].to_list() == [4, 4, 4]


def test_score_percentile_ranks_only_eligible_rows_across_sectors() -> None:
    definition = replace(QUALITY_V1, minimum_market_cap=0.0)
    features = _features(
        [
            {"cik": "1", "sector": "A"},
            {
                "cik": "2",
                "sector": "A",
                "gross_profitability": 0.1,
                "fcf_margin": 0.1,
                "piotroski_f_score": 1.0,
                "roa_ttm": 0.1,
                "revenue_acceleration": 0.1,
            },
            {"cik": "3", "sector": "B", "gross_profitability": 0.2, "fcf_margin": 0.2},
            {
                "cik": "4",
                "sector": "B",
                "gross_profitability": 0.9,
                "fcf_margin": 0.9,
                "piotroski_f_score": None,
                "roa_ttm": None,
                "revenue_acceleration": None,
            },
        ]
    )
    rows = [row for cik in ("1", "2", "3", "4") for row in _sessions(cik, [10.0], D)]
    adjusted, raw = _prices(rows)

    result = score_strategy_sessions(definition, features, adjusted, raw).sort("cik")

    assert result["strategy_eligible"].to_list() == [True, True, True, False]
    assert result["strategy_score"].to_list()[:3] == pytest.approx([1.0, 0.5, 0.75])
    assert result["score_percentile"].to_list() == pytest.approx([1.0, 1 / 3, 2 / 3, None])


def test_definitions_with_unimplemented_weights_or_ids_are_rejected() -> None:
    features = _features([{"cik": "1"}])
    adjusted, raw = _prices(_sessions("1", [10.0], D))
    changed_quality = replace(QUALITY_V1, quality_weights={**QUALITY_WEIGHTS, "roa_ttm": 0.3})
    changed_blocks = replace(
        QVM_V1, block_weights={"quality_score": 0.4, "value_score": 0.3, "momentum_score": 0.3}
    )
    for definition in (changed_quality, changed_blocks):
        with pytest.raises(NotImplementedError):
            score_strategy_sessions(definition, features, adjusted, raw)
    with pytest.raises(ValueError, match="strategy_id"):
        score_strategy_sessions(replace(QUALITY_V1, strategy_id="other"), features, adjusted, raw)


def test_growth_scores_gates_and_severe_only_veto() -> None:
    definition = replace(GROWTH_V1, minimum_market_cap=0.0)
    growth_defaults = {
        "revenue_trend_rolling_12_months": 0.30,
        "fcf_margin_trend": 0.01,
        "operating_cash_flow_ttm": 100.0,
        "beneish_m_score_flag": False,
        "altman_z_score_flag": False,
        "cfo_ni_divergence_flag": False,
    }
    features = _features(
        [
            {**growth_defaults, "cik": "1", "revenue_trend_rolling_12_months": 0.50},
            {**growth_defaults, "cik": "2", "revenue_trend_rolling_12_months": 0.05},
            {**growth_defaults, "cik": "3", "operating_cash_flow_ttm": -5.0},
            {**growth_defaults, "cik": "4", "sloan_accruals_flag": True},
            {**growth_defaults, "cik": "5", "beneish_m_score_flag": True},
            {**growth_defaults, "cik": "6", "fcf_margin_trend": None, "gross_profitability": None},
        ]
    )
    rows = [row for cik in "123456" for row in _sessions(cik, [10.0], D)]
    adjusted, raw = _prices(rows)
    adjusted = adjusted.with_columns(
        pl.when(pl.col("cik") == "4").then(None).otherwise(pl.col("momentum_12_1_price_return"))
        .alias("momentum_12_1_price_return")
    )

    result = score_strategy_sessions(definition, features, adjusted, raw).sort("cik")

    assert result["entry_gate"].to_list() == [True, False, False, True, True, True]
    # Minor flags are ignored; only the severe flags veto.
    assert result["forensic_veto"].to_list() == [False, False, False, False, True, False]
    assert result["red_flags"].to_list() == ["", "", "", "", "beneish_m_score_flag", ""]
    # Eligibility needs momentum and >= 3 of the 4 fundamental inputs.
    assert result["strategy_eligible"].to_list() == [True, True, True, False, True, False]
    # cik 1 has the highest revenue growth; other inputs tie (average rank / non-null count).
    assert result["revenue_trend_rolling_12_months_percentile"][0] == 1.0
    assert result["strategy_score"][0] == pytest.approx(
        0.35 * 1.0 + 0.30 * 3 / 5 + 0.15 * 3 / 5 + 0.10 * 3.5 / 6 + 0.10 * 3 / 5
    )
    assert result["score_percentile"][0] == 1.0
