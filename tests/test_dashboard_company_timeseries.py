from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from stock_analysis.dashboard.build_company_timeseries import build_company_timeseries
from stock_analysis.dashboard.company_sector_percentiles import company_sector_percentiles

CIK = "0000000001"
OTHER = "0000000002"
# 52/53-week calendar: the period end drifts a few days each year.
PERIODS = [
    date(2023, 3, 31), date(2023, 6, 30), date(2023, 9, 30), date(2023, 12, 31),
    date(2024, 3, 30), date(2024, 6, 29), date(2024, 9, 28), date(2024, 12, 28),
]


def _basics() -> pl.DataFrame:
    n = len(PERIODS)
    company = pl.DataFrame(
        {
            "cik": [CIK] * n,
            "period_end": PERIODS,
            "filing_date": [d.replace(day=1) for d in PERIODS],
            "revenue": [100.0] * 4 + [110.0, 120.0, 130.0, 140.0],
            "cost_of_revenue": [60.0] * 4 + [60.0, 60.0, 60.0, None],
            "total_current_assets": [50.0, 50.0, 50.0, 50.0, 50.0, 50.0, 50.0, 80.0],
            "total_current_liabilities": [25.0, 25.0, 25.0, 25.0, 25.0, 25.0, 0.0, 40.0],
            "total_liabilities": [200.0] * n,
            "long_term_debt": [100.0] * n,
            "stockholders_equity": [100.0] * 6 + [0.0, -50.0],
        }
    )
    other = company.with_columns(pl.lit(OTHER).alias("cik"), pl.col("revenue") * 10)
    return pl.concat([other, company])


def _quality(basics: pl.DataFrame) -> pl.DataFrame:
    revenue_ttm = pl.col("revenue").rolling_sum(4).over("cik")
    return (
        basics.sort("cik", "period_end")
        .select(
            "cik",
            "period_end",
            "filing_date",
            revenue_ttm.alias("revenue_ttm"),
            (revenue_ttm * 0.2).alias("operating_income_ttm"),
            (revenue_ttm * 0.1).alias("net_income_ttm"),
            (revenue_ttm * 0.15).alias("operating_cash_flow_ttm"),
            pl.when(pl.col("period_end") < date(2024, 12, 1))
            .then(revenue_ttm * -0.05)
            .otherwise(revenue_ttm * 0.05)
            .alias("fcf_ttm"),
        )
        .filter(pl.col("revenue_ttm").is_not_null())
    )


def _red_flags(quality: pl.DataFrame) -> pl.DataFrame:
    return quality.select("cik", "period_end", pl.lit(0.01).alias("sloan_accruals"))


def _market(quality: pl.DataFrame) -> pl.DataFrame:
    return quality.select(
        "cik",
        "period_end",
        pl.col("filing_date").alias("trade_date"),
        pl.lit(10.0).alias("close"),
        pl.lit("alpaca_iex").alias("source"),
        pl.lit("all").alias("adjustment"),
    )


def _timeseries() -> pl.DataFrame:
    basics = _basics()
    quality = _quality(basics)
    return build_company_timeseries(CIK, basics, quality, _red_flags(quality), _market(quality))


def test_one_row_per_period_for_the_selected_company() -> None:
    result = _timeseries()

    assert result["period_end"].to_list() == PERIODS
    assert result["cik"].unique().to_list() == [CIK]
    assert result["filing_date"].to_list() == [d.replace(day=1) for d in PERIODS]
    # Quality/red-flag tables start after three quarters of history: earlier rows stay, as nulls.
    assert result["revenue_ttm"].null_count() == 3
    assert result["sloan_accruals"].null_count() == 3
    assert result["market_source"].drop_nulls().unique().to_list() == ["alpaca_iex"]


def test_duplicate_feature_keys_are_rejected() -> None:
    basics = _basics()
    quality = _quality(basics)
    with pytest.raises(pl.exceptions.ComputeError):
        build_company_timeseries(CIK, basics, pl.concat([quality, quality]), _red_flags(quality), None)


def test_ttm_margins_and_balance_sheet_ratios() -> None:
    row = _timeseries().row(6, named=True)  # 2024-09-28

    assert row["cost_of_revenue_ttm"] == pytest.approx(240.0)
    assert row["revenue_ttm"] == pytest.approx(460.0)
    assert row["gross_margin_ttm"] == pytest.approx((460.0 - 240.0) / 460.0)
    assert row["operating_margin_ttm"] == pytest.approx(0.2)
    assert row["net_margin_ttm"] == pytest.approx(0.1)
    assert _timeseries()["current_ratio"][0] == pytest.approx(2.0)
    assert _timeseries()["liabilities_to_equity"][0] == pytest.approx(2.0)
    assert _timeseries()["debt_to_equity"][0] == pytest.approx(1.0)


def test_undefined_ratios_are_null_not_zero_or_infinite() -> None:
    result = _timeseries()
    zero_liabilities, negative_equity = result.row(6, named=True), result.row(7, named=True)

    assert zero_liabilities["current_ratio"] is None
    assert zero_liabilities["liabilities_to_equity"] is None
    assert negative_equity["liabilities_to_equity"] is None
    assert negative_equity["debt_to_equity"] is None
    # A missing quarter of cost of revenue nulls the TTM gross margin.
    assert negative_equity["gross_margin_ttm"] is None
    assert negative_equity["current_ratio"] == pytest.approx(2.0)


def test_year_over_year_matches_by_date_despite_calendar_drift_and_gaps() -> None:
    result = _timeseries()
    last = result.row(7, named=True)

    assert last["period_end_prior_year"] == date(2023, 12, 31)
    assert last["revenue_ttm_yoy"] == pytest.approx(500.0 / 400.0 - 1)
    # Growth from a negative base uses |prior|, so a swing to positive reads as improvement.
    assert last["fcf_ttm_yoy"] == pytest.approx((25.0 - -20.0) / 20.0)
    assert result["period_end_prior_year"][:4].null_count() == 4

    without_q4_2023 = _basics().filter(pl.col("period_end") != date(2023, 12, 31))
    quality = _quality(_basics())
    gapped = build_company_timeseries(CIK, without_q4_2023, quality, _red_flags(quality), None)
    assert gapped.filter(pl.col("period_end") == date(2024, 12, 28))["period_end_prior_year"][0] is None


def _sector_inputs() -> tuple[pl.DataFrame, pl.DataFrame]:
    quality = pl.DataFrame(
        {
            "cik": ["a", "a", "b", "c", "d", "e"],
            "period_end": [
                date(2023, 12, 31), date(2024, 12, 31), date(2024, 12, 31),
                date(2024, 9, 30), date(2024, 12, 31), date(2020, 12, 31),
            ],
            "roa_ttm": [0.50, 0.10, 0.20, None, 0.90, 0.95],
            "fcf_margin": [0.1, 0.3, 0.2, 0.1, 0.5, 0.5],
        }
    )
    companies = pl.DataFrame(
        {"cik": ["a", "b", "c", "d", "e"], "sector": ["tech", "tech", "tech", "retail", "tech"]}
    )
    return quality, companies


def test_sector_percentiles_use_latest_rows_of_recent_sector_peers() -> None:
    quality, companies = _sector_inputs()

    result = company_sector_percentiles("a", quality, companies, metrics=["roa_ttm", "fcf_margin"])

    rows = {row["metric"]: row for row in result.iter_rows(named=True)}
    # Peers: a (latest row), b, c; d is another sector, e is stale; c's null ROA is not ranked.
    assert rows["roa_ttm"]["value"] == pytest.approx(0.10)
    assert rows["roa_ttm"]["percentile"] == pytest.approx(1 / 2)
    assert rows["roa_ttm"]["peer_count"] == 2
    assert rows["fcf_margin"]["percentile"] == pytest.approx(3 / 3)
    assert rows["fcf_margin"]["peer_count"] == 3
    assert result["sector"].unique().to_list() == ["tech"]


def test_sector_percentile_is_null_when_company_value_is_missing() -> None:
    quality, companies = _sector_inputs()

    result = company_sector_percentiles("c", quality, companies, metrics=["roa_ttm"])

    assert result["value"][0] is None
    assert result["percentile"][0] is None
    assert company_sector_percentiles("zzz", quality, companies).is_empty()
