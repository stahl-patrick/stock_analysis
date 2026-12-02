from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from stock_analysis.watchlist.score_watchlist_strategies import add_strategy_scores


def test_strategy_scores_use_fixed_weights_and_sector_date_ranks() -> None:
    frame = pl.DataFrame(
        {
            "cik": ["1", "2", "3"],
            "sector": ["A", "A", "B"],
            "strategy_date": [date(2025, 3, 31)] * 3,
            "gross_profitability": [1.0, 0.0, 5.0],
            "fcf_margin": [1.0, 0.0, 5.0],
            "piotroski_f_score": [9.0, 1.0, 5.0],
            "roa_ttm": [1.0, 0.0, 5.0],
            "revenue_acceleration": [1.0, 0.0, 5.0],
            "fcf_yield": [0.0, 1.0, 5.0],
            "momentum_12_1_price_return": [0.0, 1.0, 5.0],
            "sloan_accruals_flag": [False, True, None],
        }
    )

    result = add_strategy_scores(frame)
    quality = result.filter((pl.col("strategy") == "quality") & (pl.col("cik") == "1")).row(
        0, named=True
    )
    qvm = result.filter((pl.col("strategy") == "qvm") & (pl.col("cik") == "1")).row(
        0, named=True
    )

    assert quality["quality_score"] == pytest.approx(1.0)
    assert qvm["value_score"] == pytest.approx(0.5)
    assert qvm["momentum_score"] == pytest.approx(0.5)
    assert qvm["watchlist_score"] == pytest.approx(0.75)
    assert result.filter(pl.col("cik") == "2")["forensic_veto"].to_list() == [True, True]
    assert result.filter(pl.col("cik") == "3")["quality_score"].to_list() == pytest.approx(
        [1.0, 1.0]
    )


def test_qvm_requires_value_and_momentum_but_quality_allows_three_inputs() -> None:
    frame = pl.DataFrame(
        {
            "cik": ["1"],
            "sector": [None],
            "strategy_date": [date(2025, 3, 31)],
            "gross_profitability": [1.0],
            "fcf_margin": [1.0],
            "piotroski_f_score": [1.0],
            "roa_ttm": [None],
            "revenue_acceleration": [None],
            "fcf_yield": [None],
            "momentum_12_1_price_return": [0.2],
        }
    )

    result = add_strategy_scores(frame)

    assert result.filter(pl.col("strategy") == "quality")["strategy_eligible"].item()
    assert not result.filter(pl.col("strategy") == "qvm")["strategy_eligible"].item()