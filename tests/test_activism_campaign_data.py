from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from stock_analysis.activism.campaign_data import (
    financial_baseline,
    financial_series,
    load_campaign_catalog,
    load_campaign_people,
    relative_price_series,
)


def test_campaign_catalog_has_unique_ids_and_resolvable_events() -> None:
    campaigns, events = load_campaign_catalog()
    people = load_campaign_people(campaigns=campaigns)

    assert campaigns["campaign_id"].n_unique() == campaigns.height
    assert all(len(cik) == 10 for cik in campaigns["target_cik"].to_list())
    assert events.join(campaigns.select("campaign_id"), on="campaign_id", how="anti").is_empty()
    assert people.join(campaigns.select("campaign_id"), on="campaign_id", how="anti").is_empty()
    assert set(campaigns["review_status"]) == {"reviewed"}
    assert events["accession_number"].null_count() == 0


def test_financial_series_filters_company_and_keeps_nulls_missing() -> None:
    basics = pl.DataFrame(
        {
            "cik": ["1", "1", "2"],
            "period_end": [date(2024, 3, 31), date(2024, 6, 30), date(2024, 3, 31)],
            "filing_date": [date(2024, 4, 25), date(2024, 7, 25), date(2024, 4, 20)],
            "revenue": [10.0, None, 90.0],
        }
    )

    result = financial_series(basics, "1", "revenue")

    assert result.to_dicts() == [
        {"period_end": date(2024, 3, 31), "filing_date": date(2024, 4, 25), "revenue": 10.0}
    ]
    with pytest.raises(ValueError, match="Unknown basics metric"):
        financial_series(basics, "1", "not_a_metric")


def test_financial_baseline_excludes_unfiled_and_same_day_quarters() -> None:
    financials = pl.DataFrame(
        {
            "period_end": [date(2024, 3, 31), date(2024, 6, 30), date(2024, 9, 30)],
            "filing_date": [date(2024, 4, 25), date(2024, 7, 29), date(2024, 10, 28)],
            "revenue": [100.0, 110.0, 120.0],
        }
    )

    # Same-day filing (2024-07-29) and later-filed quarter are excluded to avoid look-ahead.
    baseline = financial_baseline(financials, date(2024, 7, 29))
    assert baseline is not None
    assert baseline["period_end"] == date(2024, 3, 31)
    assert baseline["filing_date"] == date(2024, 4, 25)

    # Before any filing exists -> None.
    assert financial_baseline(financials, date(2024, 4, 1)) is None

    # Missing filing_date column -> ValueError.
    with pytest.raises(ValueError, match="filing_date"):
        financial_baseline(financials.drop("filing_date"), date(2024, 7, 29))


def test_relative_price_series_requires_common_adjusted_dates() -> None:
    prices = pl.DataFrame(
        {
            "ticker": ["ABC", "ABC", "IVV", "IVV", "ABC"],
            "trade_date": [
                date(2024, 1, 2),
                date(2024, 1, 3),
                date(2024, 1, 2),
                date(2024, 1, 3),
                date(2024, 1, 2),
            ],
            "close": [20.0, 22.0, 100.0, 105.0, 200.0],
            "adjustment": ["all", "all", "all", "all", "raw"],
        }
    )

    result = relative_price_series(prices, "ABC")

    rows = result.to_dicts()
    assert rows[0] == {
        "trade_date": date(2024, 1, 2),
        "target_index": 100.0,
        "benchmark_index": 100.0,
    }
    assert rows[1]["trade_date"] == date(2024, 1, 3)
    assert rows[1]["target_index"] == pytest.approx(110.0)
    assert rows[1]["benchmark_index"] == 105.0
