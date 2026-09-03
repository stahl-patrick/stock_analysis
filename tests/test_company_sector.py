"""Unit tests for `add_company_sector` and the sector gates it feeds.

Ground truth for the SIC-to-sector mapping is the plain-Python `sic_to_sector`
oracle and hand-written flag expectations, kept independent of the Polars
expression under test. The gate tests confirm the two sector-sensitive red-flag
features null their outputs outside their in-scope sector.
"""
from __future__ import annotations

import polars as pl
import pytest

from stock_analysis.basics.add_company_sector import (
    GATE_FLAG_COLUMNS,
    add_company_sector,
    add_sector_classification,
    sic_to_sector,
)
from stock_analysis.features.red_flag_altman_z_score import add_altman_z_score
from stock_analysis.features.red_flag_inventory_revenue_divergence import (
    add_inventory_revenue_divergence,
)


# (sic, expected_sector, is_financial, is_utility, is_physical_goods)
SECTOR_CASES = [
    (700, "agriculture", False, False, False),
    (1311, "mining", False, False, False),
    (1600, "construction", False, False, False),
    (3531, "manufacturing", False, False, True),   # Caterpillar
    (3571, "manufacturing", False, False, True),   # Apple
    (4011, "transportation_utilities", False, False, False),  # railroad
    (4911, "transportation_utilities", False, True, False),   # electric utility
    (4931, "transportation_utilities", False, True, False),   # Duke Energy
    (5122, "wholesale", False, False, True),
    (5331, "retail", False, False, True),          # Walmart
    (6021, "finance", True, False, False),         # JPMorgan (national bank)
    (6798, "finance", True, False, False),         # REIT
    (7372, "services", False, False, False),       # Microsoft (software)
    (9411, "public_admin", False, False, False),
    (0, "unknown", False, False, False),           # invalid SIC
]


def _companies() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "cik": [f"{i:010d}" for i in range(len(SECTOR_CASES))],
            "sic": [sic for sic, *_ in SECTOR_CASES],
            "sic_description": [f"desc-{sic}" for sic, *_ in SECTOR_CASES],
        }
    )


def _basics() -> pl.DataFrame:
    return pl.DataFrame({"cik": [f"{i:010d}" for i in range(len(SECTOR_CASES))]})


def test_sic_to_sector_oracle():
    for sic, expected_sector, *_ in SECTOR_CASES:
        assert sic_to_sector(sic) == expected_sector
    assert sic_to_sector(None) == "unknown"


def test_add_sector_classification_maps_dimension():
    """Sector + flags are derived onto the company dimension (source of truth)."""
    result = add_sector_classification(_companies()).sort("cik")
    for i, (sic, sector, is_fin, is_util, is_goods) in enumerate(SECTOR_CASES):
        row = result.row(i, named=True)
        assert row["sic"] == sic
        assert row["sector"] == sector, f"sic {sic}"
        assert row["is_financial"] == is_fin, f"sic {sic}"
        assert row["is_utility"] == is_util, f"sic {sic}"
        assert row["is_physical_goods"] == is_goods, f"sic {sic}"


def test_add_company_sector_attaches_flags_only():
    """The compute join attaches only the gate flags to basics — sector/sic stay on
    the dimension, not duplicated onto fact rows."""
    result = add_company_sector(_basics(), _companies()).sort("cik")
    assert set(GATE_FLAG_COLUMNS).issubset(result.columns)
    assert "sector" not in result.columns
    assert "sic" not in result.columns
    for i, (sic, _sector, is_fin, is_util, is_goods) in enumerate(SECTOR_CASES):
        row = result.row(i, named=True)
        assert row["is_financial"] == is_fin, f"sic {sic}"
        assert row["is_utility"] == is_util, f"sic {sic}"
        assert row["is_physical_goods"] == is_goods, f"sic {sic}"


def test_add_company_sector_is_additive_and_never_drops_rows():
    basics = _basics()
    result = add_company_sector(basics, _companies())
    assert result.height == basics.height
    assert set(basics.columns).issubset(set(result.columns))


def test_add_company_sector_left_join_keeps_unmatched_cik():
    """A CIK absent from the company dimension keeps its row with all gate flags False."""
    basics = pl.DataFrame({"cik": ["9999999999"]})  # not in _companies()
    row = add_company_sector(basics, _companies()).row(0, named=True)
    assert row["is_financial"] is False
    assert row["is_utility"] is False
    assert row["is_physical_goods"] is False


# --- Gate behaviour on the two sector-sensitive red-flag features -------------

def _twelve_quarter_frame(is_financial: bool, is_physical_goods: bool) -> pl.DataFrame:
    """Minimal 12-quarter single-company frame with just the columns the two
    gated features need, plus the sector flags under test."""
    n = 12
    rows = []
    for i in range(n):
        rows.append(
            {
                "cik": "0000000001",
                "company_ticker": "TESTCO",
                "period_end": i,
                # inputs for both features
                "revenue": 100 + 5 * i,
                "operating_income": 15 + 0.5 * i,
                "inventory": 20 + 2 * i,
                "total_current_assets": 300 + 3 * i,
                "total_current_liabilities": 150 + i,
                "total_assets": 1000 + 10 * i,
                "retained_earnings": 500 + 8 * i,
                "stockholders_equity": 600 + 8 * i,
                "total_liabilities": 400 + 2 * i,
                "is_financial": is_financial,
                "is_physical_goods": is_physical_goods,
            }
        )
    return pl.DataFrame(rows)


def test_altman_z_computed_for_non_financial():
    result = add_altman_z_score(_twelve_quarter_frame(is_financial=False, is_physical_goods=True))
    assert result["altman_z_double_prime_score"][11] is not None
    assert result["altman_z_score_flag"][11] is not None


def test_altman_z_nulled_for_financial():
    result = add_altman_z_score(_twelve_quarter_frame(is_financial=True, is_physical_goods=False))
    assert result["altman_z_double_prime_score"][11] is None
    assert result["altman_z_score_flag"][11] is None


def test_inventory_divergence_computed_for_physical_goods():
    result = add_inventory_revenue_divergence(
        _twelve_quarter_frame(is_financial=False, is_physical_goods=True)
    )
    assert result["inventory_revenue_divergence"][11] is not None
    assert result["inventory_revenue_divergence_flag"][11] is not None


def test_inventory_divergence_nulled_for_non_goods():
    result = add_inventory_revenue_divergence(
        _twelve_quarter_frame(is_financial=False, is_physical_goods=False)
    )
    assert result["inventory_revenue_divergence"][11] is None
    assert result["inventory_revenue_divergence_flag"][11] is None
