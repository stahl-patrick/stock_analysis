from __future__ import annotations

from datetime import date
import math

import polars as pl
import pytest

from stock_analysis.dashboard.explain_watchlist import (
    add_valuation_context,
    explain_watchlist,
    feature_weights,
)
from stock_analysis.dashboard.format_values import format_value
from stock_analysis.watchlist.score_watchlist_strategies import QUALITY_WEIGHTS, QVM_BLOCK_WEIGHTS


def _watchlist() -> pl.DataFrame:
    quality_percentiles = {"gross_profitability": 0.9, "fcf_margin": 0.8, "piotroski_f_score": 0.7,
                           "roa_ttm": 0.6, "revenue_acceleration": 0.5}
    quality_score = sum(QUALITY_WEIGHTS[c] * p for c, p in quality_percentiles.items())
    value, momentum = 0.4, 0.3
    qvm_score = (QVM_BLOCK_WEIGHTS["quality_score"] * quality_score
                 + QVM_BLOCK_WEIGHTS["value_score"] * value
                 + QVM_BLOCK_WEIGHTS["momentum_score"] * momentum)
    base = {
        "cik": "0000000001", "score_rank": 1, "quality_score": quality_score,
        **{c: 0.1 for c in quality_percentiles},
        **{f"{c}_percentile": p for c, p in quality_percentiles.items()},
        "fcf_yield": 0.05, "momentum_12_1_price_return": None,
        "fcf_yield_percentile": value, "momentum_12_1_price_return_percentile": momentum,
    }
    return pl.DataFrame([
        {**base, "strategy": "quality", "watchlist_score": quality_score},
        {**base, "strategy": "qvm", "watchlist_score": qvm_score},
    ])


@pytest.mark.parametrize("strategy", ["quality", "qvm"])
def test_contributions_sum_to_score(strategy: str) -> None:
    explained = explain_watchlist(_watchlist(), strategy)
    contributions = sum(explained[f"{c}_contribution"].item() for c in feature_weights(strategy))
    assert contributions == pytest.approx(explained["watchlist_score"].item())
    assert sum(feature_weights(strategy).values()) == pytest.approx(1.0)


def test_missing_inputs_are_marked_and_old_watchlists_rejected() -> None:
    explained = explain_watchlist(_watchlist(), "qvm")
    assert explained["momentum_12_1_price_return_is_missing"].item() is True
    assert explained["fcf_yield_is_missing"].item() is False
    with pytest.raises(ValueError, match="published percentiles"):
        explain_watchlist(_watchlist().drop("fcf_margin_percentile"), "quality")


def test_format_value_keeps_missing_distinct_from_zero() -> None:
    assert format_value(None, "money") == "—"
    assert format_value(math.nan, "percent") == "—"
    assert format_value(None, "multiple") == "—"
    assert format_value(0.0, "money") == "$0.00"
    assert format_value(-1_234_000_000, "money") == "-$1.23B"
    assert format_value(0.1234, "percent") == "12.3%"
    assert format_value(24.56, "multiple") == "24.6×"


def test_add_valuation_context_computes_pe_and_ps_for_matching_period() -> None:
    explained = pl.DataFrame(
        [
            {"cik": "0000000001", "asof_period_end": date(2025, 12, 31), "market_cap": 1_000.0},
            {"cik": "0000000002", "asof_period_end": date(2025, 12, 31), "market_cap": 500.0},
            {"cik": "0000000003", "asof_period_end": date(2025, 12, 31), "market_cap": 500.0},
        ]
    )
    quality = pl.DataFrame(
        [
            {"cik": "0000000001", "period_end": date(2025, 9, 30), "net_income_ttm": 10.0, "revenue_ttm": 100.0},
            {"cik": "0000000001", "period_end": date(2025, 12, 31), "net_income_ttm": 50.0, "revenue_ttm": 250.0},
            # Negative net income must yield null P/E, not a negative multiple; zero revenue yields null P/S.
            {"cik": "0000000002", "period_end": date(2025, 12, 31), "net_income_ttm": -20.0, "revenue_ttm": 0.0},
        ]
    )

    result = add_valuation_context(explained, quality).sort("cik")
    assert result["pe_ttm"].to_list() == [pytest.approx(20.0), None, None]
    assert result["ps_ttm"].to_list() == [pytest.approx(4.0), None, None]


def test_add_valuation_context_handles_missing_quality_table() -> None:
    explained = pl.DataFrame(
        [{"cik": "0000000001", "asof_period_end": date(2025, 12, 31), "market_cap": 1_000.0}]
    )
    result = add_valuation_context(explained, None)
    assert result["pe_ttm"].to_list() == [None]
    assert result["ps_ttm"].to_list() == [None]
