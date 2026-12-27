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


def test_evaluation_reports_per_regime_slices_veto_effect_and_overlap_flag() -> None:
    # Two rebalances (one above_ma200, one below_ma200) across 3m and 6m horizons.
    # On each rebalance, CIK 1 has the top score but is forensic-vetoed; CIK 2 is unvetoed.
    forward_returns = pl.DataFrame(
        {
            "sample": ["all"] * 16,
            "strategy": (["quality"] * 4 + ["qvm"] * 4) * 2,
            "strategy_date": [
                date(2024, 3, 31),
                date(2024, 3, 31),
                date(2024, 6, 30),
                date(2024, 6, 30),
            ]
            * 4,
            "horizon_months": [3] * 8 + [6] * 8,
            "cik": ["1", "2"] * 8,
            "watchlist_score": [90.0, 50.0] * 8,
            "forensic_veto": [True, False] * 8,
            "above_moving_average_200d": [True, True] * 8,
            "forward_return": [
                # 3m quality: above_ma200 (vetoed CIK2=+0.15, unvetoed CIK1=+0.05 -> diff=+0.10)
                #             below_ma200 (vetoed CIK2=+0.02, unvetoed CIK1=-0.08 -> diff=+0.10)
                0.05, 0.15, -0.08, 0.02,
                # 3m qvm: above_ma200 (vetoed=+0.20, unvetoed=+0.05), below_ma200 (vetoed=0.00, unvetoed=-0.10)
                0.05, 0.20, -0.10, 0.00,
                # 6m quality
                0.10, 0.25, -0.05, 0.05,
                # 6m qvm
                0.10, 0.30, -0.05, 0.01,
            ],
            "eligible_universe_return": [0.05] * 16,
            "benchmark_return": [0.04] * 16,
        }
    )
    regimes = pl.DataFrame(
        {
            "observation_date": [date(2024, 3, 28), date(2024, 6, 28)],
            "indicator": ["benchmark_above_ma200", "benchmark_above_ma200"],
            "regime": ["above_ma200", "below_ma200"],
        }
    )

    portfolio, evaluation = evaluate_strategies(
        forward_returns, top_n=1, market_regimes=regimes
    )

    assert "benchmark_above_ma200" in portfolio.columns
    assert "benchmark_above_ma200_observation_date" in portfolio.columns
    assert set(portfolio.filter(pl.col("strategy_date") == date(2024, 3, 31))["benchmark_above_ma200"]) == {"above_ma200"}
    assert set(portfolio.filter(pl.col("strategy_date") == date(2024, 6, 30))["benchmark_above_ma200"]) == {"below_ma200"}

    subperiods = set(evaluation["subperiod"])
    assert {"all", "2022-present", "regime:above_ma200", "regime:below_ma200"}.issubset(subperiods)
    assert "regime:ma200_unknown" not in subperiods

    # Overlap flag: False for 3m, True for 6m
    assert evaluation.filter(pl.col("horizon_months") == 3)["horizons_overlap"].to_list() == [
        False
    ] * evaluation.filter(pl.col("horizon_months") == 3).height
    assert evaluation.filter(pl.col("horizon_months") == 6)["horizons_overlap"].to_list() == [
        True
    ] * evaluation.filter(pl.col("horizon_months") == 6).height

    # Regime slice counts, returns, paired veto effect, and paired QVM - Quality
    q_on_3m = evaluation.filter(
        (pl.col("strategy") == "quality")
        & (pl.col("variant") == "vetoed")
        & (pl.col("horizon_months") == 3)
        & (pl.col("subperiod") == "regime:above_ma200")
    ).row(0, named=True)
    assert q_on_3m["quarter_count"] == 1
    assert q_on_3m["top_100_return"] == pytest.approx(0.15)
    assert q_on_3m["paired_vetoed_minus_unvetoed_return"] == pytest.approx(0.10)
    assert q_on_3m["paired_qvm_minus_quality_return"] == pytest.approx(0.05)

    q_off_3m = evaluation.filter(
        (pl.col("strategy") == "quality")
        & (pl.col("variant") == "vetoed")
        & (pl.col("horizon_months") == 3)
        & (pl.col("subperiod") == "regime:below_ma200")
    ).row(0, named=True)
    assert q_off_3m["quarter_count"] == 1
    assert q_off_3m["top_100_return"] == pytest.approx(0.02)
    assert q_off_3m["paired_vetoed_minus_unvetoed_return"] == pytest.approx(0.10)
    assert q_off_3m["paired_qvm_minus_quality_return"] == pytest.approx(-0.02)


def test_evaluation_emits_unknown_regime_only_when_null_and_keeps_none_compat() -> None:
    panel = build_rebalance_panel(
        _features(),
        _prices().filter(pl.col("cik").is_not_null()),
        rebalance_dates=[date(2024, 6, 30)],
        minimum_market_cap=0.0,
    )
    returns = add_forward_returns(
        add_strategy_scores(panel), _prices(), source="stooq", adjustment="unknown", horizons=(3,)
    )

    # Backward compatibility with market_regimes=None
    portfolio_none, eval_none = evaluate_strategies(returns, top_n=1)
    assert "benchmark_above_ma200" not in portfolio_none.columns
    assert not any(sp.startswith("regime:") for sp in eval_none["subperiod"].to_list())
    assert "horizons_overlap" in eval_none.columns
    assert "paired_vetoed_minus_unvetoed_return" in eval_none.columns

    # When regime table starts after strategy_date, rebalance gets null -> regime:ma200_unknown
    later_regimes = pl.DataFrame(
        {
            "observation_date": [date(2024, 6, 30)],
            "indicator": ["benchmark_above_ma200"],
            "regime": ["above_ma200"],
        }
    )
    portfolio_unk, eval_unk = evaluate_strategies(
        returns, top_n=1, market_regimes=later_regimes
    )
    assert portfolio_unk["benchmark_above_ma200"].null_count() == portfolio_unk.height
    assert "regime:ma200_unknown" in set(eval_unk["subperiod"])
    assert "regime:above_ma200" not in set(eval_unk["subperiod"])
