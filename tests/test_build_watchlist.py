"""Unit tests for the dual-strategy watchlist model."""
from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from stock_analysis.watchlist.build_watchlist import (
    QUALITY_SCORE_COLUMNS,
    RED_FLAG_COLUMNS,
    build_watchlist,
)

# cik -> (ticker, quarters as (period_end, filing_date, quality_value))
# A strictly dominates B strictly dominates C on quality, so ranking must be A, B, C.
# C has an earlier, artificially strong quarter to prove the latest quarter is scored.
_COMPANIES = {
    "0000000001": ("AAA", [(date(2025, 3, 31), date(2025, 4, 30), 0.9)]),
    "0000000002": ("BBB", [(date(2025, 3, 31), date(2025, 4, 30), 0.5)]),
    "0000000003": ("CCC", [
        (date(2024, 3, 31), date(2024, 4, 30), 0.99),
        (date(2025, 3, 31), date(2025, 4, 30), 0.1),
    ]),
}
_FLAGGED = {("0000000002", date(2025, 3, 31)): ["altman_z_score_flag"]}


def _quality_features() -> pl.DataFrame:
    rows = []
    for cik, (_ticker, quarters) in _COMPANIES.items():
        for period_end, filing_date, q in quarters:
            row = {"cik": cik, "period_end": period_end, "filing_date": filing_date}
            for col in QUALITY_SCORE_COLUMNS:
                row[col] = q
            rows.append(row)
    return pl.DataFrame(rows)


def _red_flags() -> pl.DataFrame:
    rows = []
    for cik, (_ticker, quarters) in _COMPANIES.items():
        for period_end, _filing_date, _q in quarters:
            row = {"cik": cik, "period_end": period_end}
            active = _FLAGGED.get((cik, period_end), [])
            for flag in RED_FLAG_COLUMNS:
                row[flag] = flag in active
            rows.append(row)
    return pl.DataFrame(rows)


def _companies() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "cik": list(_COMPANIES),
            "name": [f"{t} Inc" for t, _ in _COMPANIES.values()],
            "sector": ["manufacturing"] * len(_COMPANIES),
            "tickers": [t for t, _ in _COMPANIES.values()],
        }
    )


def _market_features() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "cik": list(_COMPANIES),
            "trade_date": [date(2025, 5, 1)] * 3,
            "close": [10.0, 11.0, 12.0],
            "market_cap": [500_000_000.0] * 3,
            "market_cap_shares_date": [date(2025, 3, 31)] * 3,
            "fcf_yield": [0.03, 0.02, 0.01],
            "median_dollar_volume_63d": [2_000_000.0] * 3,
            "moving_average_200d": [9.0] * 3,
            "above_moving_average_200d": [True] * 3,
            "momentum_12_1_price_return": [0.3, 0.2, 0.1],
        }
    )


def _build(top_n, market_features=None):
    return build_watchlist(
        _quality_features(),
        _red_flags(),
        _companies(),
        top_n=top_n,
        market_features=_market_features() if market_features is None else market_features,
    )


def test_top_n_selection_and_ranking():
    wl = _build(2)
    assert wl.height == 4
    assert wl["strategy"].to_list() == ["quality", "quality", "qvm", "qvm"]
    assert wl["company_ticker"].to_list() == ["AAA", "CCC", "AAA", "CCC"]
    assert wl["score_rank"].to_list() == [1, 2, 1, 2]


def test_top_n_remains_fourth_positional_argument():
    wl = build_watchlist(_quality_features(), _red_flags(), _companies(), 2)
    assert wl.height == 2


def test_one_row_per_company_and_latest_quarter_used():
    wl = _build(3)
    assert wl.height == 4
    assert wl.select("strategy", "cik").unique().height == wl.height
    # C's latest (weak) quarter is used, so it ranks last despite the strong early quarter
    assert (
        wl.filter(pl.col("company_ticker") == "CCC")["score_rank"].to_list()
        == [2, 2]
    )


def test_published_percentiles_explain_the_scores():
    from stock_analysis.watchlist.score_watchlist_strategies import QUALITY_WEIGHTS

    wl = _build(3)
    weighted = pl.sum_horizontal(
        [pl.col(f"{column}_percentile") * weight for column, weight in QUALITY_WEIGHTS.items()]
    )
    assert wl.select((weighted - pl.col("quality_score")).abs().max()).item() < 1e-12
    aaa = wl.filter(pl.col("company_ticker") == "AAA")
    assert aaa["gross_profitability_percentile"].to_list() == [1.0, 1.0]
    # All three companies, including vetoed BBB, form the ranked sector cross-section.
    assert aaa["sector_peer_count"].to_list() == [3, 3]
    qvm = wl.filter(pl.col("strategy") == "qvm")
    assert qvm["value_score"].to_list() == qvm["fcf_yield_percentile"].to_list()
    assert qvm["momentum_score"].to_list() == qvm["momentum_12_1_price_return_percentile"].to_list()


def test_reason_event_date_and_red_flags_populated():
    wl = _build(3)
    assert all("placeholder" not in reason for reason in wl["reason"])
    assert any(reason.startswith("Quality:") for reason in wl["reason"])
    assert any(reason.startswith("QVM:") for reason in wl["reason"])
    a = wl.filter(
        (pl.col("company_ticker") == "AAA") & (pl.col("strategy") == "quality")
    ).row(0, named=True)
    assert a["event_date"] == date(2025, 4, 30)  # latest quarter's filing_date
    assert a["strategy_date"] == date(2025, 5, 1)
    assert a["red_flag_count"] == 0
    assert a["red_flags"] == ""
    assert "BBB" not in wl["company_ticker"].to_list()


def test_market_filters_apply_when_market_columns_are_present():
    market_features = _market_features().with_columns(
        pl.when(pl.col("cik") == "0000000001").then(10.0).otherwise(4.0).alias("close")
    )

    wl = _build(3, market_features)

    assert wl["company_ticker"].to_list() == ["AAA", "AAA"]
    assert wl["close"].to_list() == [10.0, 10.0]


def test_partial_market_columns_raise():
    market_features = _quality_features().select("cik").unique().with_columns(
        pl.lit(10.0).alias("close")
    )

    with pytest.raises(ValueError, match="market screening columns are incomplete"):
        _build(3, market_features)


def test_watchlist_carries_market_freshness_and_source():
    market = _market_features().with_columns(
        pl.when(pl.col("cik") == "0000000003").then(True).otherwise(False).alias("market_data_is_stale"),
        pl.lit(date(2025, 5, 1)).alias("market_data_reference_date"),
        pl.lit("alpaca_sip").alias("source"),
        pl.lit("raw").alias("adjustment"),
    )
    watchlist = _build(3, market)
    stale = watchlist.filter(pl.col("cik") == "0000000003")
    assert stale["market_data_is_stale"].to_list() == [True, True]
    assert stale["source"].to_list() == ["alpaca_sip", "alpaca_sip"]
