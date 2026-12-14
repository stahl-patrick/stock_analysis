from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from stock_analysis.dashboard.regime_views import (
    LAYER_A_DESCRIPTIONS,
    LAYER_B_DESCRIPTIONS,
    PILLAR_EXPLANATIONS,
    build_overall_picture,
    build_pillar_summary_table,
    latest_regime_snapshot,
    regime_distribution,
    regime_spans,
)


def _sample_daily() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "observation_date": [
                date(2024, 1, 2),
                date(2024, 1, 3),
                date(2024, 1, 4),
                date(2024, 1, 5),
                date(2024, 1, 8),
            ],
            "benchmark_ticker": ["IVV"] * 5,
            "benchmark_close": [470.0, 472.0, 468.0, 475.0, 480.0],
            "benchmark_ma200": [440.0, 441.0, 442.0, 443.0, 444.0],
            "trend_is_bull": [True, True, True, True, True],
            "vix_close": [13.5, 14.0, 15.2, 13.8, 13.0],
            "vix_available_date": [
                date(2024, 1, 2),
                date(2024, 1, 3),
                date(2024, 1, 4),
                date(2024, 1, 5),
                date(2024, 1, 8),
            ],
            "volatility_value": [13.5, 14.0, 15.2, 13.8, 13.0],
            "volatility_median_252d": [16.0, 16.0, 16.0, 16.0, 16.0],
            "volatility_source": ["vix_fred"] * 5,
            "is_high_vol": [False, False, False, False, False],
            "r4_volatility": ["r4_low_vol"] * 5,
            "layer_b_market_structure": [
                "low_vol_bull",
                "low_vol_bull",
                "high_vol_bull",
                "low_vol_bull",
                "low_vol_bull",
            ],
            "net_liquidity": [6_100_000.0, 6_120_000.0, 6_150_000.0, 6_180_000.0, 6_200_000.0],
            "net_liquidity_change_126d_pct": [2.0, 2.1, 2.3, 2.4, 2.5],
            "liquidity_expanding": [True] * 5,
            "r5_liquidity": ["r5_expanding"] * 5,
            "dgs10": [3.95, 3.92, 3.98, 4.01, 4.02],
            "dgs10_change_126d": [-0.15, -0.18, -0.12, -0.10, -0.08],
            "dfii10": [1.72, 1.70, 1.74, 1.75, 1.76],
            "dfii10_change_126d": [-0.05, -0.06, -0.04, -0.03, -0.02],
            "t10y2y": [-0.35, -0.34, -0.32, -0.31, -0.30],
            "rates_rising": [False] * 5,
            "r3_rate_direction": ["r3_falling"] * 5,
            "cpi_yoy": [3.1, 3.1, 3.1, 2.9, 2.9],
            "cpi_yoy_change_6m": [-0.4, -0.4, -0.4, -0.5, -0.5],
            "cpi_available_date": [
                date(2023, 12, 12),
                date(2023, 12, 12),
                date(2023, 12, 12),
                date(2024, 1, 5),
                date(2024, 1, 5),
            ],
            "cfnai_ma3": [0.10, 0.10, 0.10, 0.15, 0.15],
            "cfnai_available_date": [date(2023, 12, 21)] * 5,
            "indpro_yoy": [1.2] * 5,
            "indpro_available_date": [date(2023, 12, 15)] * 5,
            "growth_expanding": [True] * 5,
            "growth_crisis": [False] * 5,
            "inflation_rising_or_sticky": [False] * 5,
            "hy_oas": [3.4, 3.45, 3.5, 3.42, 3.38],
            "hy_oas_median_756d": [4.1] * 5,
            "hy_oas_stress": [False] * 5,
            "r2_credit_stress": ["r2_calm"] * 5,
            "layer_a_macro_regime": [
                "goldilocks",
                "goldilocks",
                "reflation",
                "reflation",
                "goldilocks",
            ],
        }
    )


def test_metadata_dictionaries_complete() -> None:
    assert set(LAYER_A_DESCRIPTIONS) == {"goldilocks", "reflation", "tightening", "crisis"}
    assert set(LAYER_B_DESCRIPTIONS) == {
        "low_vol_bull",
        "high_vol_bull",
        "low_vol_bear",
        "high_vol_bear",
    }
    assert set(PILLAR_EXPLANATIONS) == {"liquidity", "rates", "economy", "credit"}


def test_latest_regime_snapshot_extracts_latest_row_and_provenance() -> None:
    # Reverse input order and add a null observation_date row to verify sorting & filtering.
    unsorted = pl.concat(
        [
            _sample_daily().reverse(),
            pl.DataFrame({"observation_date": [None]}).cast({"observation_date": pl.Date}),
        ],
        how="diagonal_relaxed",
    )
    snap = latest_regime_snapshot(unsorted)

    assert snap["observation_date"] == date(2024, 1, 8)
    assert snap["layer_a_macro_regime"] == "goldilocks"
    assert snap["layer_b_market_structure"] == "low_vol_bull"
    # Derived R1 from trend_is_bull when r1_market_trend column is absent
    assert snap["r1_market_trend"] == "r1_on"
    assert snap["net_liquidity"] == pytest.approx(6_200_000.0)
    assert snap["net_liquidity_change_126d_pct"] == pytest.approx(2.5)
    assert snap["benchmark_vs_ma200_pct"] == pytest.approx((480.0 / 444.0 - 1.0) * 100.0)
    assert snap["cpi_available_date"] == date(2024, 1, 5)
    assert snap["cfnai_available_date"] == date(2023, 12, 21)
    assert snap["indpro_available_date"] == date(2023, 12, 15)
    assert snap["vix_available_date"] == date(2024, 1, 8)


def test_latest_regime_snapshot_handles_empty_missing_and_nan() -> None:
    empty_snap = latest_regime_snapshot(pl.DataFrame())
    assert empty_snap["observation_date"] is None
    assert empty_snap["layer_a_macro_regime"] is None
    assert empty_snap["r1_market_trend"] is None

    nan_df = pl.DataFrame(
        {
            "observation_date": [date(2024, 1, 2)],
            "dgs10": [float("nan")],
            "trend_is_bull": [False],
        }
    )
    snap = latest_regime_snapshot(nan_df)
    assert snap["dgs10"] is None
    assert snap["r1_market_trend"] == "r1_off"
    assert snap["cpi_available_date"] is None


def test_build_pillar_summary_table_formats_values_and_handles_missing() -> None:
    snap = latest_regime_snapshot(_sample_daily())
    table = build_pillar_summary_table(snap)

    assert table.height == 4
    assert table.columns == [
        "Pillar",
        "Key Indicator",
        "Current Level",
        "Trend / Rate of Change",
        "Signal",
        "Market Effect",
    ]
    liq_row = table.filter(pl.col("Pillar") == "Liquidity").row(0, named=True)
    assert liq_row["Current Level"] == "$6.20T"
    assert "+2.5%" in liq_row["Trend / Rate of Change"]
    assert liq_row["Signal"] == "Expanding"

    # Empty snapshot should produce 4 rows with em-dash placeholders and no errors
    empty_table = build_pillar_summary_table({})
    assert empty_table.height == 4
    assert all(val == "—" for val in empty_table["Current Level"].to_list())
    assert all(val == "—" for val in empty_table["Signal"].to_list())


def test_build_overall_picture_combines_layers_and_dates() -> None:
    snap = latest_regime_snapshot(_sample_daily())
    text = build_overall_picture(snap)
    assert "2024-01-08" in text
    assert "Goldilocks" in text
    assert "Low-Vol Bull" in text
    assert "CPI 2024-01-05" in text


def test_regime_distribution_counts_filters_and_flags_thin_buckets() -> None:
    df = _sample_daily()
    dist = regime_distribution(df, "layer_a_macro_regime", thin_threshold=3)
    assert dist["regime"].to_list() == ["goldilocks", "reflation"]
    assert dist["sessions"].to_list() == [3, 2]
    assert dist["share_pct"].to_list() == [60.0, 40.0]
    assert dist["sample_note"].to_list() == ["", "Thin sample (<3 sessions)"]

    # Date filtering
    sub = regime_distribution(
        df,
        "layer_a_macro_regime",
        start_date=date(2024, 1, 4),
        end_date=date(2024, 1, 5),
    )
    assert sub["regime"].to_list() == ["reflation"]
    assert sub["sessions"].to_list() == [2]
    assert sub["share_pct"].to_list() == [100.0]

    # Missing column / empty input
    assert regime_distribution(df, "nonexistent").is_empty()
    assert regime_distribution(pl.DataFrame(), "layer_a_macro_regime").is_empty()


def test_regime_spans_collapses_consecutive_and_splits_on_null_or_change() -> None:
    df = pl.DataFrame(
        {
            "observation_date": [
                date(2024, 1, 2),
                date(2024, 1, 3),
                date(2024, 1, 4),
                date(2024, 1, 5),
                date(2024, 1, 8),
                date(2024, 1, 9),
                date(2024, 1, 10),
            ],
            "layer_a_macro_regime": [
                "goldilocks",
                "goldilocks",
                None,
                "goldilocks",
                "reflation",
                "reflation",
                "crisis",
            ],
        }
    )
    # Shuffle rows to verify internal date sorting
    spans = regime_spans(df.reverse(), "layer_a_macro_regime")

    assert spans.columns == ["regime", "start_date", "end_date", "sessions"]
    assert spans.to_dicts() == [
        {
            "regime": "goldilocks",
            "start_date": date(2024, 1, 2),
            "end_date": date(2024, 1, 3),
            "sessions": 2,
        },
        {
            "regime": "goldilocks",
            "start_date": date(2024, 1, 5),
            "end_date": date(2024, 1, 5),
            "sessions": 1,
        },
        {
            "regime": "reflation",
            "start_date": date(2024, 1, 8),
            "end_date": date(2024, 1, 9),
            "sessions": 2,
        },
        {
            "regime": "crisis",
            "start_date": date(2024, 1, 10),
            "end_date": date(2024, 1, 10),
            "sessions": 1,
        },
    ]

    # All-null / missing column / empty DataFrame
    all_null = pl.DataFrame(
        {"observation_date": [date(2024, 1, 2)], "layer_a_macro_regime": [None]}
    ).cast({"layer_a_macro_regime": pl.String})
    assert regime_spans(all_null, "layer_a_macro_regime").is_empty()
    assert regime_spans(df, "missing_col").is_empty()
    assert regime_spans(pl.DataFrame(), "layer_a_macro_regime").is_empty()
