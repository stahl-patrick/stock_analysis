from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from stock_analysis.backtest import (
    add_forward_returns,
    add_strategy_scores,
    build_rebalance_panel,
    evaluate_strategies,
)


def _features() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "cik": ["1", "1", "2"],
            "sector": ["A", "A", "A"],
            "period_end": [date(2024, 3, 31), date(2024, 6, 30), date(2024, 3, 31)],
            "filing_date": [date(2024, 5, 1), date(2024, 8, 1), date(2024, 5, 2)],
            "common_shares_outstanding": [100.0, 100.0, 100.0],
            "fcf_ttm": [100.0, 110.0, 50.0],
            "gross_profitability": [0.8, 0.9, 0.4],
            "fcf_margin": [0.7, 0.8, 0.3],
            "piotroski_f_score": [8.0, 9.0, 4.0],
            "roa_ttm": [0.2, 0.3, 0.1],
            "revenue_acceleration": [0.1, 0.2, 0.0],
            "sloan_accruals_flag": [False, False, False],
        }
    )


def _prices() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "cik": ["1", "2", "1", "2", None, None],
            "ticker": ["A", "B", "A", "B", "IVV", "IVV"],
            "source": ["stooq"] * 6,
            "adjustment": ["unknown"] * 6,
            "instrument_type": ["STOCK"] * 4 + ["ETF"] * 2,
            "is_primary_series": [True] * 4 + [False] * 2,
            "trade_date": [
                date(2024, 6, 28),
                date(2024, 6, 28),
                date(2024, 9, 30),
                date(2024, 9, 20),
                date(2024, 6, 28),
                date(2024, 9, 30),
            ],
            "close": [10.0, 10.0, 12.0, 9.0, 100.0, 105.0],
            "median_dollar_volume_63d": [2_000_000.0] * 6,
            "momentum_12_1_price_return": [0.2, 0.1, 0.3, 0.0, None, None],
            "above_moving_average_200d": [True, True, True, False, None, None],
        }
    )


def test_rebalance_panel_prevents_filing_lookahead_and_recomputes_value() -> None:
    panel = build_rebalance_panel(
        _features(),
        _prices().filter(pl.col("cik").is_not_null()),
        rebalance_dates=[date(2024, 6, 30)],
        minimum_market_cap=0.0,
    ).sort("cik")

    assert panel["period_end"].to_list() == [date(2024, 3, 31), date(2024, 3, 31)]
    assert panel["trade_date"].to_list() == [date(2024, 6, 28), date(2024, 6, 28)]
    assert panel["market_cap"].to_list() == [1000.0, 1000.0]
    assert panel["fcf_yield"].to_list() == pytest.approx([0.1, 0.05])


def test_rebalance_panel_uses_raw_close_for_levels_when_prices_are_adjusted() -> None:
    # A 4:1 split after the rebalance date: the adjusted history is 1/4 of the raw close.
    adjusted = (
        _prices()
        .filter(pl.col("cik").is_not_null() & (pl.col("trade_date") == date(2024, 6, 28)))
        .with_columns(
            pl.lit("alpaca_sip").alias("source"),
            pl.lit("all").alias("adjustment"),
            pl.Series("close", [4.0, 10.0]),
        )
    )
    raw = adjusted.with_columns(
        pl.lit("raw").alias("adjustment"), pl.Series("close", [16.0, 10.0])
    )

    with pytest.raises(ValueError, match="raw_company_daily_prices"):
        build_rebalance_panel(_features(), adjusted, rebalance_dates=[date(2024, 6, 30)])

    panel = build_rebalance_panel(
        _features(),
        adjusted,
        raw_company_daily_prices=raw,
        rebalance_dates=[date(2024, 6, 30)],
        minimum_market_cap=0.0,
    ).sort("cik")

    assert panel["cik"].to_list() == ["1", "2"]
    assert panel["close"].to_list() == [4.0, 10.0]
    assert panel["raw_close"].to_list() == [16.0, 10.0]
    assert panel["market_cap"].to_list() == [1600.0, 1000.0]
    assert panel["fcf_yield"].to_list() == pytest.approx([100.0 / 1600.0, 0.05])


def test_forward_returns_use_last_close_within_tolerance_and_keep_missing_exits() -> None:
    panel = build_rebalance_panel(
        _features(),
        _prices().filter(pl.col("cik").is_not_null()),
        rebalance_dates=[date(2024, 6, 30)],
        minimum_market_cap=0.0,
    )
    scored = add_strategy_scores(panel)
    returns = add_forward_returns(scored, _prices(), source="stooq", adjustment="unknown", horizons=(3,)).sort(
        ["strategy", "cik"]
    )

    cik1 = returns.filter(pl.col("cik") == "1")
    cik2 = returns.filter(pl.col("cik") == "2")
    assert cik1["forward_return"].to_list() == pytest.approx([0.2, 0.2])
    assert cik1["benchmark_return"].to_list() == pytest.approx([0.05, 0.05])
    assert cik2["forward_return"].null_count() == 2
    assert cik2["missing_return"].to_list() == [True, True]


def test_forward_returns_select_one_basis_and_ignore_secondary_stock_rows() -> None:
    panel = build_rebalance_panel(
        _features(), _prices().filter(pl.col("cik").is_not_null()),
        rebalance_dates=[date(2024, 6, 30)], minimum_market_cap=0.0,
    )
    secondary = _prices().filter(pl.col("ticker") == "A").with_columns(
        pl.lit("A2").alias("ticker"), pl.lit(False).alias("is_primary_series"),
        pl.lit(999.0).alias("close"),
    )
    alternative = _prices().with_columns(
        pl.lit("alpaca").alias("source"), pl.lit("raw").alias("adjustment"),
        pl.lit(999.0).alias("close"),
    )
    combined = pl.concat([_prices(), secondary, alternative])
    result = add_forward_returns(add_strategy_scores(panel), combined, source="stooq", adjustment="unknown", horizons=(3,))
    assert result.filter(pl.col("cik") == "1")["forward_return"].to_list() == pytest.approx([0.2, 0.2])
    assert result["benchmark_return"].to_list() == pytest.approx([0.05] * 4)
    with pytest.raises(ValueError, match="does not match"):
        add_forward_returns(add_strategy_scores(panel), combined, source="alpaca", adjustment="raw", horizons=(3,))
    with pytest.raises(ValueError, match="duplicate"):
        add_forward_returns(add_strategy_scores(panel), pl.concat([_prices(), _prices().filter(pl.col("ticker") == "IVV")]), source="stooq", adjustment="unknown", horizons=(3,))
    missing_benchmark = add_forward_returns(
        add_strategy_scores(panel), _prices().filter(pl.col("ticker") != "IVV"),
        source="stooq", adjustment="unknown", horizons=(3,),
    )
    assert missing_benchmark.height == 4
    assert missing_benchmark["benchmark_return"].null_count() == 4


def test_evaluation_reports_ic_top_book_and_bias_limitations() -> None:
    panel = build_rebalance_panel(
        _features(),
        _prices().filter(pl.col("cik").is_not_null()),
        rebalance_dates=[date(2024, 6, 30)],
        minimum_market_cap=0.0,
    )
    returns = add_forward_returns(add_strategy_scores(panel), _prices(), source="stooq", adjustment="unknown", horizons=(3,))

    portfolio, evaluation = evaluate_strategies(returns, top_n=1)

    quality = portfolio.filter(
        (pl.col("strategy") == "quality") & (pl.col("variant") == "vetoed")
    ).row(0, named=True)
    assert quality["top_100_return"] == pytest.approx(0.2)
    assert quality["missing_return_rate"] == pytest.approx(0.5)
    assert quality["point_in_time_safe"] is False
    assert {"vetoed", "unvetoed", "qvm_plus_ma200"}.issubset(
        set(portfolio["variant"])
    )
    assert evaluation.filter(pl.col("subperiod") == "all").height > 0
    assert not evaluation["total_return"].any()


def test_evaluation_separates_samples_and_excludes_incomplete_horizons() -> None:
    panel = build_rebalance_panel(
        _features(),
        _prices().filter(pl.col("cik").is_not_null()),
        rebalance_dates=[date(2024, 6, 30)],
        minimum_market_cap=0.0,
    )
    returns = add_forward_returns(add_strategy_scores(panel), _prices(), source="stooq", adjustment="unknown", horizons=(3,))
    sampled = pl.concat(
        [
            returns.with_columns(pl.lit("development").alias("sample")),
            returns.with_columns(
                pl.lit("holdout").alias("sample"),
                pl.lit(date(2024, 9, 30)).alias("strategy_date"),
            ),
            returns.with_columns(pl.lit("incomplete_12m").alias("sample")),
        ]
    )

    portfolio, evaluation = evaluate_strategies(sampled, top_n=1)

    assert set(portfolio["sample"]) == {"development", "holdout"}
    assert set(evaluation["sample"]) == {"development", "holdout"}
