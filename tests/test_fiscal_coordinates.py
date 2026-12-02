"""Fiscal coordinate derivation, shared by both `basics` pipelines.

`derive_fiscal_coordinates()` is the single definition; the bulk extractor calls it per
row and `add_fiscal_coordinates()` reproduces it as Polars expressions. These tests pin
the known coordinates of real filers with different fiscal year ends and assert the two
implementations agree.
"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from stock_analysis.basics.fiscal_coordinates import (
    add_fiscal_coordinates,
    derive_fiscal_coordinates,
    derive_fiscal_year_end_month,
)

# (label, fiscal_year_end_month, period_end, expected_fiscal_year, expected_fiscal_quarter)
KNOWN_COORDINATES = [
    # Calendar-year filer (KO, GOOGL, ...).
    ("calendar", 12, date(2023, 3, 31), 2023, 1),
    ("calendar", 12, date(2023, 6, 30), 2023, 2),
    ("calendar", 12, date(2023, 9, 30), 2023, 3),
    ("calendar", 12, date(2023, 12, 31), 2023, 4),
    # MSFT: fiscal year ends in June.
    ("msft", 6, date(2023, 9, 30), 2024, 1),
    ("msft", 6, date(2023, 12, 31), 2024, 2),
    ("msft", 6, date(2024, 3, 31), 2024, 3),
    ("msft", 6, date(2024, 6, 30), 2024, 4),
    # AAPL: fiscal year ends in September, on the weekday closest to month end.
    ("aapl", 9, date(2023, 9, 30), 2023, 4),
    ("aapl", 9, date(2023, 12, 30), 2024, 1),
    ("aapl", 9, date(2024, 3, 30), 2024, 2),
    ("aapl", 9, date(2024, 6, 29), 2024, 3),
    # NVDA: fiscal year ends in late January, one year ahead of the calendar year.
    ("nvda", 1, date(2024, 1, 28), 2024, 4),
    ("nvda", 1, date(2024, 4, 28), 2025, 1),
    ("nvda", 1, date(2024, 7, 28), 2025, 2),
    ("nvda", 1, date(2024, 10, 27), 2025, 3),
    # A period ending a day or two into the next month still belongs to the quarter it
    # actually covers; the 15-day anchor is what pulls it back.
    ("anchored", 12, date(2023, 4, 1), 2023, 1),
    ("anchored", 12, date(2023, 7, 2), 2023, 2),
]


@pytest.mark.parametrize(
    "label,fiscal_year_end_month,period_end,expected_year,expected_quarter", KNOWN_COORDINATES
)
def test_derive_fiscal_coordinates_matches_known_filers(
    label: str,
    fiscal_year_end_month: int,
    period_end: date,
    expected_year: int,
    expected_quarter: int,
) -> None:
    assert derive_fiscal_coordinates(period_end, fiscal_year_end_month) == (
        expected_year,
        expected_quarter,
    )


def test_fiscal_quarter_is_always_in_range_for_any_month_offset() -> None:
    """An off-cycle period end must still land in 1-4, never 0."""
    for fiscal_year_end_month in range(1, 13):
        for month in range(1, 13):
            _, fiscal_quarter = derive_fiscal_coordinates(
                date(2023, month, 20), fiscal_year_end_month
            )
            assert 1 <= fiscal_quarter <= 4


def test_derive_fiscal_year_end_month_takes_the_anchored_mode() -> None:
    assert derive_fiscal_year_end_month([date(2023, 6, 30), date(2024, 6, 30)]) == 6
    # A 52/53-week year end that slips into January belongs to December.
    assert derive_fiscal_year_end_month([date(2023, 1, 1)]) == 12
    # Nothing to learn from -> calendar year end.
    assert derive_fiscal_year_end_month([]) == 12
    assert derive_fiscal_year_end_month([None]) == 12


def _filing_frame() -> pl.DataFrame:
    """Two filers with different fiscal year ends, with deliberately wrong and missing
    filer-supplied fiscal tags of the kind seen on older submissions."""
    rows = [
        # MSFT, fiscal year ending June.
        ("0000789019", "10-Q", date(2023, 9, 30)),
        ("0000789019", "10-Q", date(2023, 12, 31)),
        ("0000789019", "10-Q", date(2024, 3, 31)),
        ("0000789019", "10-K", date(2024, 6, 30)),
        # NVDA, fiscal year ending late January.
        ("0001045810", "10-Q", date(2024, 4, 28)),
        ("0001045810", "10-Q", date(2024, 7, 28)),
        ("0001045810", "10-Q", date(2024, 10, 27)),
        ("0001045810", "10-K", date(2025, 1, 26)),
    ]
    return pl.DataFrame(
        {
            "cik": [row[0] for row in rows],
            "form": [row[1] for row in rows],
            "period_end": [row[2] for row in rows],
            "fiscal_year": [None] * len(rows),
            "fiscal_quarter": [99] * len(rows),
        }
    )


def test_add_fiscal_coordinates_agrees_with_the_scalar_definition() -> None:
    frame = add_fiscal_coordinates(_filing_frame())

    fiscal_year_end_months = {"0000789019": 6, "0001045810": 1}
    for row in frame.to_dicts():
        expected_year, expected_quarter = derive_fiscal_coordinates(
            row["period_end"], fiscal_year_end_months[row["cik"]]
        )
        assert (row["fiscal_year"], row["fiscal_quarter"]) == (expected_year, expected_quarter)


def test_add_fiscal_coordinates_overwrites_missing_and_wrong_filer_tags() -> None:
    frame = add_fiscal_coordinates(_filing_frame())

    assert frame["fiscal_year"].null_count() == 0
    assert frame["fiscal_quarter"].is_between(1, 4).all()
    msft = frame.filter(pl.col("cik") == "0000789019").sort("period_end")
    assert msft["fiscal_year"].to_list() == [2024, 2024, 2024, 2024]
    assert msft["fiscal_quarter"].to_list() == [1, 2, 3, 4]


def test_add_fiscal_coordinates_falls_back_to_a_december_year_end_without_a_10k() -> None:
    only_quarterlies = _filing_frame().filter(pl.col("form") == "10-Q")
    frame = add_fiscal_coordinates(only_quarterlies)

    nvda = frame.filter(pl.col("cik") == "0001045810").sort("period_end")
    assert nvda["fiscal_year"].to_list() == [2024, 2024, 2024]
    assert nvda["fiscal_quarter"].to_list() == [2, 3, 4]
