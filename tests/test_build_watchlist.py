"""Unit tests for the watchlist model.

The placeholder composite score is a mean of cross-sectional percentile ranks, so the
expected ordering is computed independently here from the raw quality inputs. The watchlist
is built from the star-schema fact tables (quality_features + red_flags) joined to the
companies dimension.
"""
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


def _build(top_n, market_features=None):
    return build_watchlist(
        _quality_features(),
        _red_flags(),
        _companies(),
        top_n=top_n,
        market_features=market_features,
    )


def test_top_n_selection_and_ranking():
    wl = _build(2)
    assert wl.height == 2
    assert wl["company_ticker"].to_list() == ["AAA", "BBB"]  # C excluded
    assert wl["score_rank"].to_list() == [1, 2]
    assert wl["watchlist_score"][0] > wl["watchlist_score"][1]


def test_top_n_remains_fourth_positional_argument():
    wl = build_watchlist(_quality_features(), _red_flags(), _companies(), 2)
    assert wl.height == 2


def test_one_row_per_company_and_latest_quarter_used():
    wl = _build(3)
    assert wl.height == 3
    assert wl["cik"].n_unique() == 3
    # C's latest (weak) quarter is used, so it ranks last despite the strong early quarter
    assert wl.sort("score_rank")["company_ticker"].to_list()[-1] == "CCC"


def test_reason_event_date_and_red_flags_populated():
    wl = _build(3)
    assert wl["reason"].n_unique() == 1
    assert "placeholder" in wl["reason"][0]
    a = wl.filter(pl.col("company_ticker") == "AAA").row(0, named=True)
    assert a["event_date"] == date(2025, 4, 30)  # latest quarter's filing_date
    b = wl.filter(pl.col("company_ticker") == "BBB").row(0, named=True)
    assert b["red_flag_count"] == 1
    assert b["red_flags"] == "altman_z_score_flag"
    assert a["red_flag_count"] == 0
    assert a["red_flags"] == ""


def test_market_filters_apply_when_market_columns_are_present():
    market_features = _quality_features().select("cik").unique().with_columns(
        pl.when(pl.col("cik") == "0000000001").then(10.0).otherwise(4.0).alias("close"),
        pl.lit(500_000_000.0).alias("market_cap"),
        pl.lit(2_000_000.0).alias("median_dollar_volume_63d"),
    )

    wl = _build(3, market_features)

    assert wl["company_ticker"].to_list() == ["AAA"]
    assert wl["close"].to_list() == [10.0]


def test_partial_market_columns_raise():
    market_features = _quality_features().select("cik").unique().with_columns(
        pl.lit(10.0).alias("close")
    )

    with pytest.raises(ValueError, match="market screening columns are incomplete"):
        _build(3, market_features)
