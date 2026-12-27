from __future__ import annotations

import json
from datetime import date
from pathlib import Path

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
            "volatility_vs_1y_median": ["low_volatility"] * 5,
            "market_structure_regime": [
                "low_vol_bull",
                "low_vol_bull",
                "high_vol_bull",
                "low_vol_bull",
                "low_vol_bull",
            ],
            "net_liquidity": [6_100_000.0, 6_120_000.0, 6_150_000.0, 6_180_000.0, 6_200_000.0],
            "net_liquidity_change_126d_pct": [2.0, 2.1, 2.3, 2.4, 2.5],
            "liquidity_expanding": [True] * 5,
            "fed_net_liquidity_direction": ["liquidity_expanding"] * 5,
            "dgs10": [3.95, 3.92, 3.98, 4.01, 4.02],
            "dgs10_change_126d": [-0.15, -0.18, -0.12, -0.10, -0.08],
            "dfii10": [1.72, 1.70, 1.74, 1.75, 1.76],
            "dfii10_change_126d": [-0.05, -0.06, -0.04, -0.03, -0.02],
            "t10y2y": [-0.35, -0.34, -0.32, -0.31, -0.30],
            "rates_rising": [False] * 5,
            "rate_direction_10y": ["rates_falling"] * 5,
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
            "credit_spread_stress": ["credit_calm"] * 5,
            "macro_regime": [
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
    assert snap["macro_regime"] == "goldilocks"
    assert snap["market_structure_regime"] == "low_vol_bull"
    # Derived R1 from trend_is_bull when benchmark_above_ma200 column is absent
    assert snap["benchmark_above_ma200"] == "above_ma200"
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
    assert empty_snap["macro_regime"] is None
    assert empty_snap["benchmark_above_ma200"] is None

    nan_df = pl.DataFrame(
        {
            "observation_date": [date(2024, 1, 2)],
            "dgs10": [float("nan")],
            "trend_is_bull": [False],
        }
    )
    snap = latest_regime_snapshot(nan_df)
    assert snap["dgs10"] is None
    assert snap["benchmark_above_ma200"] == "below_ma200"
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
    dist = regime_distribution(df, "macro_regime", thin_threshold=3)
    assert dist["regime"].to_list() == ["goldilocks", "reflation"]
    assert dist["sessions"].to_list() == [3, 2]
    assert dist["share_pct"].to_list() == [60.0, 40.0]
    assert dist["sample_note"].to_list() == ["", "Thin sample (<3 sessions)"]

    # Date filtering
    sub = regime_distribution(
        df,
        "macro_regime",
        start_date=date(2024, 1, 4),
        end_date=date(2024, 1, 5),
    )
    assert sub["regime"].to_list() == ["reflation"]
    assert sub["sessions"].to_list() == [2]
    assert sub["share_pct"].to_list() == [100.0]

    # Missing column / empty input
    assert regime_distribution(df, "nonexistent").is_empty()
    assert regime_distribution(pl.DataFrame(), "macro_regime").is_empty()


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
            "macro_regime": [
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
    spans = regime_spans(df.reverse(), "macro_regime")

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
        {"observation_date": [date(2024, 1, 2)], "macro_regime": [None]}
    ).cast({"macro_regime": pl.String})
    assert regime_spans(all_null, "macro_regime").is_empty()
    assert regime_spans(df, "missing_col").is_empty()
    assert regime_spans(pl.DataFrame(), "macro_regime").is_empty()


@pytest.mark.parametrize("missing_macro", [False, True])
def test_market_regime_timelines_share_date_range(
    monkeypatch: pytest.MonkeyPatch, missing_macro: bool,
) -> None:
    pytest.importorskip("streamlit")
    import pyarrow.ipc as ipc
    from streamlit.testing.v1 import AppTest

    app_dir = Path(__file__).resolve().parents[1] / "app"
    monkeypatch.syspath_prepend(str(app_dir))
    import _data

    daily = pl.DataFrame({
        "observation_date": [date(2020, 1, 2), date(2024, 1, 2)],
        "benchmark_close": [100.0, 200.0],
        "macro_regime": [None, None] if missing_macro else ["goldilocks", "crisis"],
        "market_structure_regime": ["low_vol_bull", "high_vol_bear"],
    })
    monkeypatch.setattr(_data, "load_table", lambda name: daily)
    app = AppTest.from_file(str(app_dir / "pages" / "6_Market_regimes.py")).run()

    assert not app.exception
    assert len(app.radio) == 1
    assert len(app.get("vega_lite_chart")) == 2
    app.radio[0].set_value("Last 2Y").run()
    assert not app.exception
    charts = app.get("vega_lite_chart")
    assert len(charts) == 2
    for index, chart in enumerate(charts):
        spec = json.loads(chart.proto.spec)
        line = next(layer for layer in spec["layer"] if layer["mark"]["type"] == "line")
        data_name = line.get("data", spec.get("data"))["name"]
        dataset = next(d for d in chart.proto.datasets if d.name == data_name)
        dates = ipc.open_stream(dataset.data.data).read_all().column("observation_date").to_pylist()
        assert [value.date() for value in dates] == [date(2024, 1, 2)]
        bands = [layer for layer in spec["layer"] if layer["mark"]["type"] == "rect"]
        if index == 0 and missing_macro:
            assert not bands
        else:
            band_dataset = next(d for d in chart.proto.datasets if d.name == bands[0]["data"]["name"])
            labels = ipc.open_stream(band_dataset.data.data).read_all().column("Regime").to_pylist()
            assert labels == [["Crisis / Credit Stress"], ["High-Vol Bear"]][index]

    distributions = [frame.value for frame in app.dataframe if "Regime" in frame.value.columns]
    assert distributions[-1]["Regime"].tolist() == ["High-Vol Bear"]
    if missing_macro:
        assert len(distributions) == 1
        assert any("classifications are unavailable" in caption.value for caption in app.caption)
    else:
        assert distributions[0]["Regime"].tolist() == ["Crisis / Credit Stress"]


def test_pillar_charts_and_timelines_share_date_range_and_guides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("streamlit")
    import pyarrow.ipc as ipc
    from streamlit.testing.v1 import AppTest

    app_dir = Path(__file__).resolve().parents[1] / "app"
    monkeypatch.syspath_prepend(str(app_dir))
    import _data

    daily = pl.DataFrame({
        "observation_date": [date(2020, 1, 2), date(2024, 1, 2)],
        "benchmark_close": [100.0, 200.0],
        "macro_regime": ["goldilocks", "crisis"],
        "market_structure_regime": ["low_vol_bull", "high_vol_bear"],
        "net_liquidity": [1_000_000.0, 2_000_000.0],
        "net_liquidity_change_126d_pct": [1.0, -1.0],
        "dgs10": [2.0, 4.0],
        "cpi_yoy": [2.0, 3.0],
        "cfnai_ma3": [0.1, -0.5],
        "baa10y": [2.0, 3.0],
        "baa10y_median_756d": [1.5, 2.5],
        "volatility_value": [15.0, 25.0],
        "volatility_median_252d": [14.0, 20.0],
    })
    monkeypatch.setattr(_data, "load_table", lambda name: daily)
    app = AppTest.from_file(str(app_dir / "pages" / "6_Market_regimes.py")).run()

    assert not app.exception
    assert len(app.get("vega_lite_chart")) == 6
    assert len([m for m in app.markdown if m.value.startswith("**How to read:**")]) == 4
    assert len([m for m in app.markdown if m.value.startswith("**Interpretation boundaries:**")]) == 4
    assert not app.tabs
    legends = [m.value for m in app.markdown if 'aria-label="Chart legend"' in m.value]
    assert len(legends) == 4
    assert all(label in legends[0] for label in ("Net liquidity ($T)", "6-month change (%)"))
    assert "10Y nominal" in legends[1] and "10Y real TIPS" not in legends[1]
    assert "CPI YoY (%)" in legends[2] and "CFNAI (3m avg)" in legends[2]
    assert all(label in legends[3] for label in (
        "Baa credit spread", "Baa credit spread: 3-year median",
        "Volatility", "Volatility: 1-year median",
    ))
    for chart in app.get("vega_lite_chart")[-2:]:
        spec = json.loads(chart.proto.spec)
        assert spec["layer"][0]["encoding"]["color"]["legend"]["title"] == "Regime Band"
        assert spec["layer"][1]["encoding"]["strokeDash"]["legend"] is not None
        assert spec["layer"][1]["encoding"]["strokeDash"]["scale"]["domain"] == ["IVV Close"]
    elements = list(app.main)
    section_3 = next(
        index for index, element in enumerate(elements)
        if element.type == "header" and element.value.startswith("3.")
    )
    assert sum(element.type == "vega_lite_chart" for element in elements[:section_3]) == 4
    app.radio[0].set_value("Last 2Y").run()
    assert not app.exception
    for chart in app.get("vega_lite_chart"):
        dated_datasets = 0
        for dataset in chart.proto.datasets:
            data = ipc.open_stream(dataset.data.data).read_all()
            if "observation_date" in data.column_names:
                dated_datasets += 1
                assert {value.date() for value in data.column("observation_date").to_pylist()} == {
                    date(2024, 1, 2)
                }
        assert dated_datasets


def test_pillar_legends_match_available_fallback_series(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    app_dir = Path(__file__).resolve().parents[1] / "app"
    monkeypatch.syspath_prepend(str(app_dir))
    import _data

    daily = pl.DataFrame({
        "observation_date": [date(2024, 1, 2)],
        "benchmark_close": [100.0],
        "net_liquidity": [1_000_000.0],
        "indpro_yoy": [1.0],
        "hy_oas": [4.0],
        "vix_close": [18.0],
    })
    monkeypatch.setattr(_data, "load_table", lambda name: daily)
    app = AppTest.from_file(str(app_dir / "pages" / "6_Market_regimes.py")).run()

    assert not app.exception
    legends = [m.value for m in app.markdown if 'aria-label="Chart legend"' in m.value]
    assert len(legends) == 3
    assert "Net liquidity ($T)" in legends[0] and "6-month change" not in legends[0]
    assert "INDPRO YoY (%)" in legends[1] and "CPI YoY (%)" not in legends[1]
    assert "HY OAS" in legends[2] and "VIX" in legends[2]
    assert "median" not in legends[2] and "Baa" not in legends[2]


def test_pillar_guides_work_with_previously_imported_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    import stock_analysis.dashboard.regime_views as regime_views

    app_dir = Path(__file__).resolve().parents[1] / "app"
    monkeypatch.syspath_prepend(str(app_dir))
    import _data

    monkeypatch.setattr(_data, "load_table", lambda name: _sample_daily())
    old_metadata = {
        key: {name: value for name, value in meta.items() if name not in {"reading", "boundaries"}}
        for key, meta in regime_views.PILLAR_EXPLANATIONS.items()
    }
    monkeypatch.setattr(regime_views, "PILLAR_EXPLANATIONS", old_metadata)

    app = AppTest.from_file(str(app_dir / "pages" / "6_Market_regimes.py")).run()

    assert not app.exception
    assert len([m for m in app.markdown if m.value.startswith("**How to read:**")]) == 4
    assert len([m for m in app.markdown if m.value.startswith("**Interpretation boundaries:**")]) == 4
