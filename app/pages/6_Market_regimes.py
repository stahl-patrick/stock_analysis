from __future__ import annotations

from datetime import date, timedelta
from html import escape
from typing import Any

import altair as alt
import polars as pl
import streamlit as st

import _data
from stock_analysis.dashboard.format_values import format_value
from stock_analysis.dashboard.regime_views import (
    LAYER_A_DESCRIPTIONS,
    LAYER_A_ORDER,
    LAYER_B_DESCRIPTIONS,
    LAYER_B_ORDER,
    PILLAR_EXPLANATIONS,
    REGIME_CONCEPTS,
    build_overall_picture,
    build_pillar_summary_table,
    latest_regime_snapshot,
    regime_distribution,
    regime_spans,
)

st.set_page_config(page_title="Market Regimes — Stock Analysis", layout="wide")

_TIP_CSS = """
<style>
.mr-tip {
  position: relative; display: inline-block; cursor: help; outline: none;
  border-bottom: 1.5px dotted rgba(100,116,139,0.85);
}
.mr-tip:focus-visible { outline: 2px solid #1f6feb; outline-offset: 2px; border-radius: 2px; }
.mr-tip-body {
  display: none; position: absolute; z-index: 1000; top: calc(100% + 6px); left: 0;
  width: min(22rem, 82vw); white-space: normal; text-align: left;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  font-style: normal; font-weight: 400; font-size: 0.8rem; line-height: 1.42;
  background: #181c26; color: #e5e7eb;
  border: 1px solid rgba(255,255,255,0.12); border-top: 3px solid #3b82f6;
  border-radius: 0.55rem; padding: 0.65rem 0.8rem;
  box-shadow: 0 12px 28px rgba(0,0,0,0.42), 0 2px 6px rgba(0,0,0,0.25);
}
.mr-tip-right .mr-tip-body { left: auto; right: 0; }
.mr-tip:hover .mr-tip-body, .mr-tip:focus .mr-tip-body { display: block; }
.mr-tip-title { font-size: 0.88rem; font-weight: 700; color: #ffffff; margin-bottom: 0.25rem; }
.mr-tip-formula {
  background: rgba(255,255,255,0.07); border: 1px dashed rgba(255,255,255,0.2);
  border-radius: 0.35rem; padding: 0.24rem 0.45rem; margin: 0.3rem 0;
  font-size: 0.74rem; font-weight: 600; color: #e2e8f0;
}
.mr-tip-effect {
  border-left: 2.5px solid #3b82f6; padding-left: 0.5rem; margin-top: 0.38rem;
  color: #dbeafe; font-size: 0.78rem;
}
.mr-chart-title { font-size: 0.96rem; font-weight: 700; margin: 0.25rem 0 0.35rem; }
</style>
"""


def _tip(label: str, concept_key: str, *, align_right: bool = False) -> str:
    """Render an inline hover/focus tooltip span for a concept in REGIME_CONCEPTS."""
    meta = REGIME_CONCEPTS.get(concept_key)
    if not meta:
        return escape(label)
    parts = [f'<div class="mr-tip-title">{escape(meta["title"])}</div>']
    if "formula" in meta:
        parts.append(f'<div class="mr-tip-formula">{escape(meta["formula"])}</div>')
    parts.append(f'<div>{escape(meta["summary"])}</div>')
    parts.append(
        f'<div class="mr-tip-effect"><strong>Market effect:</strong> {escape(meta["market_effect"])}</div>'
    )
    cls = "mr-tip mr-tip-right" if align_right else "mr-tip"
    return (
        f'<span class="{cls}" tabindex="0">{escape(label)}'
        f'<span class="mr-tip-body" role="tooltip">{"".join(parts)}</span></span>'
    )


st.markdown(_TIP_CSS, unsafe_allow_html=True)
st.title("Market Regimes")
st.caption(
    f"{_data.DISCLAIMER} Hover over (or tab to) any underlined term for a plain-English explanation."
)

daily = _data.load_table("market_regime_daily")
if daily is None or daily.is_empty():
    st.warning(
        "`market_regime_daily.parquet` is not available yet. Run "
        "`.venv/bin/python scripts/refresh_market_regimes.py --fetch-fred` "
        "to build the macro and market-structure regime datasets."
    )
    st.stop()


def _badge_html(label: str, color: str) -> str:
    return (
        f'<span style="display:inline-block;padding:0.2rem 0.65rem;border-radius:0.4rem;'
        f'background:{color};color:#ffffff;font-weight:600;font-size:0.95rem;">{label}</span>'
    )


def _pillar_legend(frame: pl.DataFrame, pillar: str) -> str:
    def available(column: str, *, with_column: str | None = None) -> bool:
        if column not in frame.columns:
            return False
        data = frame if with_column is None else frame.filter(pl.col(with_column).is_not_null())
        return data[column].is_not_null().any()

    items: list[tuple[str, str, str]] = []
    if pillar == "liquidity":
        items.append(("Net liquidity ($T)", "#1f77b4", "solid"))
        if available("net_liquidity_change_126d_pct", with_column="net_liquidity"):
            items.extend([
                ("6-month change (%)", "#2ca02c", "area"),
                ("Zero change", "#888888", "dashed"),
            ])
    elif pillar == "rates":
        for column, label, color in (
            ("dgs10", "10Y nominal", "#1f77b4"),
            ("dfii10", "10Y real TIPS", "#d62728"),
            ("t10y2y", "10Y–2Y curve", "#2ca02c"),
        ):
            if available(column):
                items.append((label, color, "solid"))
        items.append(("Zero", "#888888", "dashed"))
    elif pillar == "economy":
        if available("cpi_yoy"):
            items.append(("CPI YoY (%)", "#e45756", "solid"))
        growth = "CFNAI (3m avg)" if available("cfnai_ma3") else (
            "INDPRO YoY (%)" if available("indpro_yoy") else None
        )
        if growth:
            items.extend([(growth, "#1f77b4", "solid"), ("Zero", "#888888", "dashed")])
    elif pillar == "credit":
        spread = "baa10y" if available("baa10y") else ("hy_oas" if available("hy_oas") else None)
        if spread:
            label = "Baa credit spread" if spread == "baa10y" else "HY OAS"
            items.append((label, "#d62728", "solid"))
            if available(f"{spread}_median_756d", with_column=spread):
                items.append((f"{label}: 3-year median", "#d62728", "dashed"))
        volatility = "vix_close" if available("vix_close") else (
            "volatility_value" if available("volatility_value") else None
        )
        if volatility:
            label = "VIX" if volatility == "vix_close" else "Volatility"
            items.append((label, "#7570b3", "solid"))
            if available("volatility_median_252d", with_column=volatility):
                items.append((f"{label}: 1-year median", "#7570b3", "dashed"))

    entries = []
    for label, color, style in items:
        line = f"border-top: 3px {'dashed' if style == 'dashed' else 'solid'} {color};"
        if style == "area":
            line = f"border-top: 6px solid {color}; opacity: 0.35;"
        entries.append(
            '<span style="display:inline-flex;align-items:center;gap:0.35rem;white-space:nowrap;">'
            f'<span aria-hidden="true" style="display:inline-block;width:1.5rem;{line}"></span>'
            f'{escape(label)}</span>'
        )
    return (
        '<div role="group" aria-label="Chart legend" '
        'style="display:flex;flex-wrap:wrap;gap:0.35rem 1rem;font-size:0.8rem;'
        f'margin:0.25rem 0 0.5rem;">{"".join(entries)}</div>'
    )


def _date_window(frame: pl.DataFrame, preset: str) -> tuple[date | None, date | None]:
    max_date = frame["observation_date"].max()
    if not isinstance(max_date, date):
        return None, None
    if preset == "Last 5Y":
        return max_date - timedelta(days=365 * 5), max_date
    if preset == "Last 2Y":
        return max_date - timedelta(days=365 * 2), max_date
    if preset == "2020–2023":
        return date(2020, 1, 1), date(2023, 12, 31)
    if preset == "2022+":
        return date(2022, 1, 1), max_date
    return None, None


def _regime_timeline_chart(
    frame: pl.DataFrame,
    regime_col: str,
    descriptions: dict[str, dict[str, str]],
    order: tuple[str, ...],
) -> alt.LayerChart | None:
    if "benchmark_close" not in frame.columns:
        return None

    price_cols = ["observation_date", "benchmark_close"]
    if "benchmark_ma200" in frame.columns:
        price_cols.append("benchmark_ma200")
    prices = frame.select(price_cols).filter(pl.col("benchmark_close").is_not_null())
    if prices.is_empty():
        return None

    spans = regime_spans(frame, regime_col)
    label_map = {k: v["title"] for k, v in descriptions.items()}
    color_domain = [descriptions[k]["title"] for k in order if k in descriptions]
    color_range = [descriptions[k]["color"] for k in order if k in descriptions]

    layers: list[alt.Chart] = []
    if not spans.is_empty():
        spans_display = spans.with_columns(
            pl.col("regime")
            .replace_strict(label_map, default=pl.col("regime"), return_dtype=pl.String)
            .alias("Regime"),
            # Extend single-day spans by 1 day visually so Altair rect bands remain visible.
            (pl.col("end_date") + pl.duration(days=1)).alias("band_end"),
        )
        bands = (
            alt.Chart(spans_display.to_pandas())
            .mark_rect(opacity=0.18)
            .encode(
                x=alt.X("start_date:T", title=None),
                x2=alt.X2("band_end:T"),
                color=alt.Color(
                    "Regime:N",
                    scale=alt.Scale(domain=color_domain, range=color_range),
                    legend=alt.Legend(orient="top", title="Regime Band"),
                ),
                tooltip=[
                    alt.Tooltip("Regime:N"),
                    alt.Tooltip("start_date:T", title="Start"),
                    alt.Tooltip("end_date:T", title="End"),
                    alt.Tooltip("sessions:Q", title="Sessions"),
                ],
            )
        )
        layers.append(bands)

    price_series = prices.rename({"benchmark_close": "IVV Close"})
    value_vars = ["IVV Close"]
    if "benchmark_ma200" in price_series.columns:
        price_series = price_series.rename({"benchmark_ma200": "MA200"})
        value_vars.append("MA200")

    melted = price_series.unpivot(
        index="observation_date",
        on=value_vars,
        variable_name="Series",
        value_name="Price",
    ).filter(pl.col("Price").is_not_null())
    plotted_series = set(melted["Series"].to_list())
    series_order = [series for series in value_vars if series in plotted_series]

    lines = (
        alt.Chart(melted.to_pandas())
        .mark_line(strokeWidth=2)
        .encode(
            x=alt.X("observation_date:T", title=None),
            y=alt.Y("Price:Q", title="IVV Price ($)", scale=alt.Scale(zero=False)),
            strokeDash=alt.StrokeDash(
                "Series:N",
                scale=alt.Scale(
                    domain=series_order,
                    range=[[1, 0] if series == "IVV Close" else [5, 3] for series in series_order],
                ),
                legend=alt.Legend(orient="top", title=None),
            ),
            color=alt.value("#1f2937"),
            tooltip=[
                alt.Tooltip("observation_date:T", title="Date"),
                alt.Tooltip("Series:N"),
                alt.Tooltip("Price:Q", format="$,.2f"),
            ],
        )
    )
    layers.append(lines)
    return alt.layer(*layers).resolve_scale(color="independent").properties(height=360)


def _liquidity_chart(frame: pl.DataFrame) -> alt.Chart | None:
    if "net_liquidity" not in frame.columns:
        return None
    cols = ["observation_date", "net_liquidity"]
    has_roc = "net_liquidity_change_126d_pct" in frame.columns
    if has_roc:
        cols.append("net_liquidity_change_126d_pct")
    sub = frame.select(cols).filter(pl.col("net_liquidity").is_not_null())
    if sub.is_empty():
        return None
    sub = sub.with_columns((pl.col("net_liquidity") / 1e6).alias("net_liq_trillions"))
    pdf = sub.to_pandas()

    level_line = (
        alt.Chart(pdf)
        .mark_line(color="#1f77b4", strokeWidth=2)
        .encode(
            x=alt.X("observation_date:T", title=None),
            y=alt.Y("net_liq_trillions:Q", title="Net Liquidity ($T)", scale=alt.Scale(zero=False)),
            tooltip=[
                alt.Tooltip("observation_date:T", title="Date"),
                alt.Tooltip("net_liq_trillions:Q", title="Net Liquidity ($T)", format="$.2f"),
            ],
        )
    )
    if not has_roc or sub["net_liquidity_change_126d_pct"].null_count() == sub.height:
        return level_line.properties(height=250)

    roc_area = (
        alt.Chart(pdf)
        .mark_area(opacity=0.22, color="#2ca02c")
        .encode(
            x=alt.X("observation_date:T", title=None),
            y=alt.Y("net_liquidity_change_126d_pct:Q", title="6m Change (%)"),
            tooltip=[
                alt.Tooltip("observation_date:T", title="Date"),
                alt.Tooltip("net_liquidity_change_126d_pct:Q", title="6m Change (%)", format="+.1f"),
            ],
        )
    )
    zero_rule = alt.Chart(alt.Data(values=[{"z": 0}])).mark_rule(color="#888", strokeDash=[3, 3]).encode(y="z:Q")
    return (
        alt.layer(roc_area + zero_rule, level_line)
        .resolve_scale(y="independent")
        .properties(height=250)
    )


def _rates_chart(frame: pl.DataFrame) -> alt.Chart | None:
    series_map = {
        "dgs10": "10Y Nominal (DGS10)",
        "dfii10": "10Y Real TIPS (DFII10)",
        "t10y2y": "10Y–2Y Curve (T10Y2Y)",
    }
    present = [col for col in series_map if col in frame.columns]
    if not present:
        return None
    melted = (
        frame.select(["observation_date", *present])
        .unpivot(index="observation_date", on=present, variable_name="raw", value_name="Yield")
        .filter(pl.col("Yield").is_not_null())
        .with_columns(pl.col("raw").replace_strict(series_map).alias("Series"))
    )
    if melted.is_empty():
        return None

    lines = (
        alt.Chart(melted.to_pandas())
        .mark_line(strokeWidth=2)
        .encode(
            x=alt.X("observation_date:T", title=None),
            y=alt.Y("Yield:Q", title="Percent (%)"),
            color=alt.Color(
                "Series:N",
                scale=alt.Scale(
                    domain=list(series_map.values()),
                    range=["#1f77b4", "#d62728", "#2ca02c"],
                ),
                legend=None,
            ),
            tooltip=[
                alt.Tooltip("observation_date:T", title="Date"),
                alt.Tooltip("Series:N"),
                alt.Tooltip("Yield:Q", format=".2f"),
            ],
        )
    )
    zero = alt.Chart(alt.Data(values=[{"z": 0}])).mark_rule(color="#888", strokeDash=[3, 3]).encode(y="z:Q")
    return (zero + lines).properties(height=250)


def _economy_chart(frame: pl.DataFrame) -> alt.Chart | None:
    has_cpi = "cpi_yoy" in frame.columns and frame["cpi_yoy"].null_count() < frame.height
    growth_col = None
    growth_label = ""
    if "cfnai_ma3" in frame.columns and frame["cfnai_ma3"].null_count() < frame.height:
        growth_col = "cfnai_ma3"
        growth_label = "CFNAI (3m avg)"
    elif "indpro_yoy" in frame.columns and frame["indpro_yoy"].null_count() < frame.height:
        growth_col = "indpro_yoy"
        growth_label = "INDPRO YoY (%)"

    if not has_cpi and growth_col is None:
        return None

    layers: list[alt.Chart] = []
    if has_cpi:
        cpi_df = frame.select(["observation_date", "cpi_yoy"]).filter(pl.col("cpi_yoy").is_not_null())
        layers.append(
            alt.Chart(cpi_df.to_pandas())
            .mark_line(color="#e45756", strokeWidth=2)
            .encode(
                x=alt.X("observation_date:T", title=None),
                y=alt.Y("cpi_yoy:Q", title="CPI YoY (%)"),
                tooltip=[
                    alt.Tooltip("observation_date:T", title="Date"),
                    alt.Tooltip("cpi_yoy:Q", title="CPI YoY (%)", format=".2f"),
                ],
            )
        )
    if growth_col is not None:
        g_df = frame.select(["observation_date", growth_col]).filter(pl.col(growth_col).is_not_null())
        g_line = (
            alt.Chart(g_df.to_pandas())
            .mark_line(color="#1f77b4", strokeWidth=2)
            .encode(
                x=alt.X("observation_date:T", title=None),
                y=alt.Y(f"{growth_col}:Q", title=growth_label),
                tooltip=[
                    alt.Tooltip("observation_date:T", title="Date"),
                    alt.Tooltip(f"{growth_col}:Q", title=growth_label, format="+.2f"),
                ],
            )
        )
        zero = alt.Chart(alt.Data(values=[{"z": 0}])).mark_rule(color="#888", strokeDash=[3, 3]).encode(y="z:Q")
        layers.append(zero + g_line)

    if len(layers) == 1:
        return layers[0].properties(height=250)
    return alt.layer(*layers).resolve_scale(y="independent").properties(height=250)


def _credit_vol_chart(frame: pl.DataFrame) -> alt.Chart | None:
    has_baa = "baa10y" in frame.columns and frame["baa10y"].null_count() < frame.height
    has_hy = "hy_oas" in frame.columns and frame["hy_oas"].null_count() < frame.height
    spread_col = "baa10y" if has_baa else ("hy_oas" if has_hy else None)
    spread_med_col = "baa10y_median_756d" if has_baa else "hy_oas_median_756d"
    spread_label = "Baa Credit Spread (%)" if has_baa else "HY OAS (%)"
    vol_col = "vix_close" if ("vix_close" in frame.columns and frame["vix_close"].null_count() < frame.height) else (
        "volatility_value" if ("volatility_value" in frame.columns and frame["volatility_value"].null_count() < frame.height) else None
    )
    if spread_col is None and vol_col is None:
        return None

    layers: list[alt.Chart] = []
    if spread_col is not None:
        sp_cols = ["observation_date", spread_col]
        if spread_med_col in frame.columns:
            sp_cols.append(spread_med_col)
        sp_df = frame.select(sp_cols).filter(pl.col(spread_col).is_not_null()).to_pandas()
        sp_line = (
            alt.Chart(sp_df)
            .mark_line(color="#d62728", strokeWidth=2)
            .encode(
                x=alt.X("observation_date:T", title=None),
                y=alt.Y(f"{spread_col}:Q", title=spread_label),
                tooltip=[
                    alt.Tooltip("observation_date:T", title="Date"),
                    alt.Tooltip(f"{spread_col}:Q", title=spread_label, format=".2f"),
                ],
            )
        )
        if spread_med_col in sp_cols:
            sp_med = (
                alt.Chart(sp_df)
                .mark_line(color="#d62728", strokeDash=[4, 3], opacity=0.6)
                .encode(x="observation_date:T", y=f"{spread_med_col}:Q")
            )
            layers.append(sp_med + sp_line)
        else:
            layers.append(sp_line)

    if vol_col is not None:
        vol_cols = ["observation_date", vol_col]
        if "volatility_median_252d" in frame.columns:
            vol_cols.append("volatility_median_252d")
        vol_df = frame.select(vol_cols).filter(pl.col(vol_col).is_not_null()).to_pandas()
        vol_label = "VIX" if vol_col == "vix_close" else "Volatility"
        v_line = (
            alt.Chart(vol_df)
            .mark_line(color="#7570b3", strokeWidth=1.8)
            .encode(
                x=alt.X("observation_date:T", title=None),
                y=alt.Y(f"{vol_col}:Q", title=vol_label),
                tooltip=[
                    alt.Tooltip("observation_date:T", title="Date"),
                    alt.Tooltip(f"{vol_col}:Q", title=vol_label, format=".1f"),
                ],
            )
        )
        if "volatility_median_252d" in vol_cols:
            v_med = (
                alt.Chart(vol_df)
                .mark_line(color="#7570b3", strokeDash=[4, 3], opacity=0.6)
                .encode(x="observation_date:T", y="volatility_median_252d:Q")
            )
            layers.append(v_med + v_line)
        else:
            layers.append(v_line)

    if len(layers) == 1:
        return layers[0].properties(height=250)
    return alt.layer(*layers).resolve_scale(y="independent").properties(height=250)


# ---------------------------------------------------------------------------
# Section 1 — Current Market Picture (Two-Layer Compass)
# ---------------------------------------------------------------------------
snapshot = latest_regime_snapshot(daily)
st.header("1. Current Market Picture (Two-Layer Compass)")

col_a, col_b = st.columns(2)

with col_a:
    with st.container(border=True):
        st.markdown(
            f"### {_tip('Layer A: Slow Macro & Liquidity', 'layer_a')}",
            unsafe_allow_html=True,
        )
        layer_a_key = snapshot.get("macro_regime")
        a_meta = LAYER_A_DESCRIPTIONS.get(layer_a_key) if isinstance(layer_a_key, str) else None
        if a_meta:
            st.markdown(_badge_html(a_meta["title"], a_meta["color"]), unsafe_allow_html=True)
            st.markdown(a_meta["summary"])
            st.markdown(f"**Earnings & Multiples:** {a_meta['earnings_and_multiples']}")
            st.markdown(f"**Tends to outperform:** {a_meta['tends_to_outperform']}")
            st.markdown(f"**Tends to struggle:** {a_meta['tends_to_struggle']}")
        else:
            st.info("Layer A macro classification is unavailable for the latest session.")

with col_b:
    with st.container(border=True):
        st.markdown(
            f"### {_tip('Layer B: Fast Market Structure (Trend × Volatility)', 'layer_b', align_right=True)}",
            unsafe_allow_html=True,
        )
        layer_b_key = snapshot.get("market_structure_regime")
        b_meta = LAYER_B_DESCRIPTIONS.get(layer_b_key) if isinstance(layer_b_key, str) else None
        if b_meta:
            st.markdown(_badge_html(b_meta["title"], b_meta["color"]), unsafe_allow_html=True)
            st.markdown(b_meta["summary"])
        else:
            st.info("Layer B market structure classification is unavailable for the latest session.")

        m1, m2 = st.columns(2)
        ticker = snapshot.get("benchmark_ticker") or "IVV"
        vs_ma200 = snapshot.get("benchmark_vs_ma200_pct")
        m1.metric(
            f"{ticker} vs MA200",
            format_value(snapshot.get("benchmark_close"), "money"),
            delta=f"{vs_ma200:+.1f}% vs MA200" if isinstance(vs_ma200, (int, float)) else None,
            help=REGIME_CONCEPTS["ma200"]["summary"],
        )
        vol_val = snapshot.get("volatility_value")
        vol_med = snapshot.get("volatility_median_252d")
        vol_name = "VIX" if snapshot.get("volatility_source") == "vix_fred" else "21d Realized Vol"
        vol_delta = (
            f"{vol_val - vol_med:+.1f} vs 1y med"
            if isinstance(vol_val, (int, float)) and isinstance(vol_med, (int, float))
            else None
        )
        m2.metric(
            f"{vol_name} vs 252d median",
            f"{vol_val:.1f}" if isinstance(vol_val, (int, float)) else "—",
            delta=vol_delta,
            delta_color="inverse",
            help=REGIME_CONCEPTS["vix"]["summary"],
        )
        if b_meta:
            st.markdown(f"**Posture:** {b_meta['posture']}")

st.info(build_overall_picture(snapshot))


# ---------------------------------------------------------------------------
# Section 2 — The Four Pillars: What's Moving & How It Affects Markets
# ---------------------------------------------------------------------------
st.header("2. The Four Pillars: What's Moving & How It Affects Markets")
st.markdown(
    "Every stock price can be decomposed as **Stock Price = Corporate Earnings × Valuation Multiple**. "
    "The four pillars below track which part of that equation is currently being pushed or pulled."
)

pillar_guides = {
    "liquidity": (
        "The blue line is the liquidity level; the green area is its 6-month percentage "
        "change on a separate axis.",
        "The model calls a 6-month change above 0% expanding and a change at or below 0% "
        "contracting. There is no universal cutoff for the dollar level.",
    ),
    "rates": (
        "Compare nominal and real 10-year yields with the 10Y–2Y yield curve. "
        "Rising yields can increase the discount rate; a falling curve signals flattening.",
        "A 10Y–2Y spread below 0% is an inverted curve, not a timing signal. The model "
        "calls the 10-year nominal yield rising when its 6-month change is above zero, "
        "and falling otherwise; there is no universal yield cutoff.",
    ),
    "economy": (
        "Compare CPI inflation with CFNAI activity, or industrial production growth when "
        "CFNAI is unavailable. The two series use separate axes when both are shown.",
        "The model treats CFNAI at or above 0 as expanding, and below -0.7 as deep "
        "contraction; without CFNAI, industrial production growth above 0% is expanding. "
        "It flags inflation as rising or sticky when CPI is at least 3% or its 6-month "
        "change is positive. These are model rules, not universal recession or inflation thresholds.",
    ),
    "credit": (
        "Compare the solid credit spread and volatility lines with their matching dashed "
        "3-year and 1-year medians. Higher readings indicate more stress relative to "
        "recent history; the series use separate axes.",
        "The model flags credit stress above the 3-year median, using HY OAS when "
        "available and Baa otherwise. Its default crisis rules include HY OAS at or above "
        "5% or Baa at or above 3%; volatility above its 1-year median is high for Layer B. "
        "The chart prefers Baa when available, so it may differ from the credit stress signal. "
        "These are model thresholds, not universal cutoffs.",
    ),
}

pillar_table = build_pillar_summary_table(snapshot)
st.dataframe(pillar_table, hide_index=True, width="stretch")

date_preset = st.radio(
    "Date range for pillar charts and regime timelines",
    options=["All (2016+)", "Last 5Y", "Last 2Y", "2020–2023", "2022+"],
    horizontal=True,
)
st.caption("The summary table above always shows the latest session, regardless of the selected range.")

start_dt, end_dt = _date_window(daily, date_preset)
filtered = daily
if start_dt is not None:
    filtered = filtered.filter(pl.col("observation_date").cast(pl.Date) >= start_dt)
if end_dt is not None:
    filtered = filtered.filter(pl.col("observation_date").cast(pl.Date) <= end_dt)

has_baa_title = "baa10y" in filtered.columns and filtered["baa10y"].null_count() < filtered.height
spread_title = "Baa Credit Spread" if has_baa_title else "HY OAS"
has_vix = "vix_close" in filtered.columns and filtered["vix_close"].null_count() < filtered.height
vol_title = "VIX" if has_vix else "Volatility"
pillar_charts = (
    (
        "liquidity",
        f'US Fed {_tip("Net Liquidity", "net_liquidity")} ($T) &amp; 6m Change (%)',
        _liquidity_chart(filtered),
        "Fed Net Liquidity series not available in this window.",
    ),
    (
        "rates",
        f'{_tip("10Y Nominal", "dgs10")}, '
        f'{_tip("Real TIPS", "dfii10")} &amp; {_tip("10Y–2Y Curve", "t10y2y")}',
        _rates_chart(filtered),
        "Interest rate series not available in this window.",
    ),
    (
        "economy",
        f'{_tip("CPI YoY", "cpi_yoy")} (%) &amp; '
        f'{_tip("Growth Activity (CFNAI / INDPRO)", "cfnai_indpro")}',
        _economy_chart(filtered),
        "Economic growth/inflation series not available in this window.",
    ),
    (
        "credit",
        f'{_tip(spread_title, "credit_spread")} (vs 3y Med) &amp; '
        f'{_tip(vol_title, "vix")} (vs 1y Med)',
        _credit_vol_chart(filtered),
        "Credit spread and volatility series not available in this window.",
    ),
)
for key, chart_title, chart, unavailable in pillar_charts:
    meta = PILLAR_EXPLANATIONS[key]
    reading, boundaries = pillar_guides[key]
    st.subheader(meta["title"])
    chart_col, explanation_col = st.columns([3, 2])
    with chart_col:
        st.markdown(f'<div class="mr-chart-title">{chart_title}</div>', unsafe_allow_html=True)
        if chart is not None:
            st.markdown(_pillar_legend(filtered, key), unsafe_allow_html=True)
            st.altair_chart(chart, width="stretch")
        else:
            st.caption(unavailable)
    with explanation_col:
        st.markdown(f"**Primary transmission:** {meta['transmission']}")
        st.markdown(f"**What it measures:** {meta['measures']}")
        st.markdown(f"**Why it matters:** {meta['why_roc_matters']}")
        st.markdown(f"**How to read:** {reading}")
        st.markdown(f"**Interpretation boundaries:** {boundaries}")


# ---------------------------------------------------------------------------
# Section 3 — Historical Regime Timeline & Factor Explorer
# ---------------------------------------------------------------------------
st.header("3. Historical Regime Timeline & Factor Explorer")
st.caption("Uses the date range selected in the Four Pillars section above.")

layers = (
    ("Layer A — Macro & Liquidity", "macro_regime", LAYER_A_DESCRIPTIONS, LAYER_A_ORDER),
    ("Layer B — Trend × Volatility", "market_structure_regime", LAYER_B_DESCRIPTIONS, LAYER_B_ORDER),
)

for title, column, descriptions, order in layers:
    st.subheader(title)
    timeline = _regime_timeline_chart(filtered, column, descriptions, order)
    if timeline is not None:
        st.altair_chart(timeline, width="stretch")
        if regime_spans(filtered, column).is_empty():
            st.caption("Regime classifications are unavailable in this window.")
    else:
        st.info("No benchmark price data available in the selected window.")

st.subheader("Regime Distribution")
for title, column, descriptions, _ in layers:
    st.markdown(f"**{title}**")
    dist = regime_distribution(filtered, column)
    if not dist.is_empty():
        label_map = {k: v["title"] for k, v in descriptions.items()}
        dist_display = dist.with_columns(
            pl.col("regime")
            .replace_strict(label_map, default=pl.col("regime"), return_dtype=pl.String)
            .alias("Regime")
        ).select(
            "Regime",
            pl.col("sessions").alias("Trading Sessions"),
            pl.col("share_pct").alias("Share of Time (%)"),
            pl.col("sample_note").alias("Sample Note"),
        )
        st.dataframe(dist_display, hide_index=True, width="stretch")
    else:
        st.caption("Regime classifications are unavailable in this window.")


# ---------------------------------------------------------------------------
# Section 4 — How to Read This Framework
# ---------------------------------------------------------------------------
with st.expander("How to Read This Framework", expanded=False):
    st.markdown("### Valuation Decomposition")
    st.markdown(
        "**Stock Price = Corporate Earnings × Valuation Multiple**\n\n"
        "- **Liquidity** and **Interest Rates** primarily move the **Valuation Multiple** "
        "(what investors are willing to pay per dollar of earnings).\n"
        "- **Economic Growth & Inflation** primarily drive **Corporate Earnings & Margins**.\n"
        "- **Credit Spreads & Volatility** capture **Real-Time Stress**, often repricing weeks "
        "before monthly economic releases turn."
    )

    st.markdown("### Layer A — Four Slow Macro Buckets")
    layer_a_ref = pl.DataFrame(
        [
            {
                "Bucket": LAYER_A_DESCRIPTIONS[k]["title"],
                "Conditions": LAYER_A_DESCRIPTIONS[k]["summary"],
                "Tends to Outperform": LAYER_A_DESCRIPTIONS[k]["tends_to_outperform"],
                "Tends to Struggle": LAYER_A_DESCRIPTIONS[k]["tends_to_struggle"],
            }
            for k in LAYER_A_ORDER
        ]
    )
    st.dataframe(layer_a_ref, hide_index=True, width="stretch")

    st.markdown("### Layer B — Four Fast Market Structure States")
    layer_b_ref = pl.DataFrame(
        [
            {
                "State": LAYER_B_DESCRIPTIONS[k]["title"],
                "Definition": LAYER_B_DESCRIPTIONS[k]["summary"],
                "Strategy Posture": LAYER_B_DESCRIPTIONS[k]["posture"],
            }
            for k in LAYER_B_ORDER
        ]
    )
    st.dataframe(layer_b_ref, hide_index=True, width="stretch")

    st.markdown("### Point-in-Time & Sample-Size Caveats")
    st.markdown(
        "- **Point-in-time macro inputs:** Monthly macro series (CPI, CFNAI, Industrial Production) "
        "use ALFRED first-release dates (`available_date`) joined backward onto trading dates, so "
        "historical regime labels never use future data revisions.\n"
        "- **Strictly trailing windows:** Moving averages (MA200) and rolling medians (252d for "
        "volatility, 756d for HY OAS) use trailing observations only; early warm-up periods remain "
        "null rather than guessed.\n"
        "- **Sample-size caution:** US equity history in `daily_prices.parquet` starts in 2016. "
        "Rare states such as `crisis` or `low_vol_bear` contain relatively few sessions — treat "
        "regime labels as descriptive context and research aids, not mechanical market-timing rules."
    )
