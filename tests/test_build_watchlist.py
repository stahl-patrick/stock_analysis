"""Unit tests for the watchlist model.

The placeholder composite score is a mean of cross-sectional percentile ranks, so the
expected ordering is computed independently here from the raw quality inputs.
"""
from __future__ import annotations

from datetime import date

import polars as pl

from stock_analysis.watchlist.build_watchlist import (
    QUALITY_SCORE_COLUMNS,
    RED_FLAG_COLUMNS,
    build_watchlist,
)


def _features() -> pl.DataFrame:
    """Three companies. A strictly dominates B strictly dominates C on every quality
    column, so the ranking must be A, B, C. C also has an earlier, artificially strong
    quarter to prove the latest quarter is the one scored."""
    rows = []

    def row(cik, ticker, period, filing, q, flags=None):
        base = {
            "cik": cik,
            "company_ticker": ticker,
            "company_name": f"{ticker} Inc",
            "sector": "manufacturing",
            "period_end": period,
            "filing_date": filing,
        }
        for col in QUALITY_SCORE_COLUMNS:
            base[col] = q
        for flag in RED_FLAG_COLUMNS:
            base[flag] = False
        for f in flags or []:
            base[f] = True
        return base

    # A: best quality, latest quarter
    rows.append(row("0000000001", "AAA", date(2025, 3, 31), date(2025, 4, 30), 0.9))
    # B: medium, with one red flag on the latest quarter
    rows.append(row("0000000002", "BBB", date(2025, 3, 31), date(2025, 4, 30), 0.5,
                    flags=["altman_z_score_flag"]))
    # C: an early strong quarter, then a weak latest quarter (must use the weak one)
    rows.append(row("0000000003", "CCC", date(2024, 3, 31), date(2024, 4, 30), 0.99))
    rows.append(row("0000000003", "CCC", date(2025, 3, 31), date(2025, 4, 30), 0.1))
    return pl.DataFrame(rows)


def test_top_n_selection_and_ranking():
    wl = build_watchlist(_features(), top_n=2)
    assert wl.height == 2
    assert wl["company_ticker"].to_list() == ["AAA", "BBB"]  # C excluded
    assert wl["score_rank"].to_list() == [1, 2]
    # score strictly decreasing with rank
    assert wl["watchlist_score"][0] > wl["watchlist_score"][1]


def test_one_row_per_company_and_latest_quarter_used():
    wl = build_watchlist(_features(), top_n=3)
    assert wl.height == 3
    assert wl["cik"].n_unique() == 3
    # C's latest (weak) quarter is used, so it ranks last despite the strong early quarter
    assert wl.sort("score_rank")["company_ticker"].to_list()[-1] == "CCC"


def test_reason_event_date_and_red_flags_populated():
    wl = build_watchlist(_features(), top_n=3)
    # placeholder reason present on every row
    assert wl["reason"].n_unique() == 1
    assert "placeholder" in wl["reason"][0]
    # event_date is the latest quarter's filing_date
    a = wl.filter(pl.col("company_ticker") == "AAA").row(0, named=True)
    assert a["event_date"] == date(2025, 4, 30)
    # B carries its one active red flag; A carries none
    b = wl.filter(pl.col("company_ticker") == "BBB").row(0, named=True)
    assert b["red_flag_count"] == 1
    assert b["red_flags"] == "altman_z_score_flag"
    assert a["red_flag_count"] == 0
    assert a["red_flags"] == ""
