from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from stock_analysis.strategies.detect_insider_clusters import detect_insider_clusters


def _tx(rows: list[dict[str, object]]) -> pl.DataFrame:
    defaults: dict[str, object] = {
        "issuer_cik": "0000789019",
        "insider_cik": None,
        "insider_name": "Insider",
        "insider_position": "Director",
        "transaction_code": "P",
        "is_10b5_1_plan": False,
        "is_derivative": False,
        "value": 50_000.0,
        "filing_date": "2024-05-01",
    }
    return pl.DataFrame([{**defaults, **row} for row in rows])


def test_detect_insider_clusters_filters_window_and_cooldown() -> None:
    df = _tx(
        [
            # Valid 3-insider cluster within 10 days (total $180k, 1 officer)
            {"insider_cik": "0000000001", "insider_position": "Chief Executive Officer", "value": 80_000.0, "filing_date": "2024-05-01"},
            {"insider_cik": "0000000002", "insider_position": "Director", "value": 50_000.0, "filing_date": "2024-05-05"},
            {"insider_cik": "0000000003", "insider_position": "Director", "value": 50_000.0, "filing_date": "2024-05-10"},
            # 4th insider 5 days later -> suppressed by 30-day cooldown
            {"insider_cik": "0000000004", "insider_position": "CFO", "value": 60_000.0, "filing_date": "2024-05-15"},
            # Ignored trades: 10b5-1, derivative, sale
            {"issuer_cik": "0000320193", "insider_cik": "0000000010", "is_10b5_1_plan": True, "value": 200_000.0, "filing_date": "2024-05-01"},
            {"issuer_cik": "0000320193", "insider_cik": "0000000011", "is_derivative": True, "value": 200_000.0, "filing_date": "2024-05-02"},
            {"issuer_cik": "0000320193", "insider_cik": "0000000012", "transaction_code": "S", "value": 200_000.0, "filing_date": "2024-05-03"},
            {"issuer_cik": "0000320193", "insider_cik": "0000000013", "is_10b5_1_plan": None, "value": 200_000.0, "filing_date": "2024-05-04"},
        ]
    )

    clusters = detect_insider_clusters(
        df,
        min_distinct_insiders=3,
        window_days=30,
        min_cluster_value=100_000.0,
        require_officer=True,
        cooldown_days=30,
    )
    assert clusters.height == 1
    row = clusters.to_dicts()[0]
    assert row["issuer_cik"] == "0000789019"
    assert row["signal_date"] == date(2024, 5, 10)
    assert row["distinct_insiders"] == 3
    assert row["officer_insiders"] == 1
    assert row["cluster_value"] == pytest.approx(180_000.0)

    # Pre-2023 None is_10b5_1_plan is kept (not treated as True).
    singles = detect_insider_clusters(
        df,
        min_distinct_insiders=1,
        window_days=30,
        min_cluster_value=100_000.0,
        cooldown_days=30,
    )
    assert "0000320193" in singles["issuer_cik"].to_list()
