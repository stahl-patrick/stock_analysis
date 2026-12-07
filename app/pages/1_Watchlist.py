from __future__ import annotations

import html
from typing import Any

import altair as alt
import polars as pl
import streamlit as st

import _data
from stock_analysis.dashboard.explain_watchlist import (
    QUALITY_FEATURES,
    QVM_FEATURES,
    WatchlistFeature,
    add_valuation_context,
    explain_watchlist,
    feature_weights,
)
from stock_analysis.dashboard.format_values import format_value

st.set_page_config(page_title="Watchlist", layout="wide")
st.title("Watchlist — why were these stocks picked?")

SMALL_PEER_GROUP = 10
STRATEGIES = {
    "quality": (
        "Quality",
        "Ranks companies on five profitability and cash-flow measures. Each measure is "
        "converted to a percentile within the company's sector, and the weighted sum is the score.",
    ),
    "qvm": (
        "Quality + Value + Momentum (QVM)",
        "50% the Quality score, 25% FCF-yield percentile (value), 25% 12-1 price-momentum "
        "percentile. Requires market prices.",
    ),
}

# Overlays are pure CSS (hover/focus) because st.html does not run JavaScript.
STYLE = """
<style>
.wl-wrap { font-size: 0.85rem; }
.wl-table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
.wl-table th, .wl-table td { padding: 0.3rem 0.45rem; border-bottom: 1px solid rgba(128,128,128,0.25);
  text-align: left; vertical-align: middle; }
.wl-table thead th { font-weight: 700; border-bottom: 1.5px solid currentColor; white-space: normal;
  vertical-align: bottom; max-width: 7rem; }
.wl-table td.wl-num { text-align: right; white-space: nowrap; }
.wl-table th.wl-num { text-align: right; }
.wl-table td.wl-feature { text-align: right; white-space: nowrap; color: #111827; }
.wl-table td.wl-missing { background: #e5e7eb; color: #6b7280; }
.wl-table tbody tr:hover td:not(.wl-feature) { background: rgba(31,111,235,0.06); }
.wl-company { max-width: 11rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.wl-drivers { font-size: 0.78rem; min-width: 9rem; }
.wl-table a { color: #1f6feb; font-weight: 600; text-decoration: none; }
.wl-tip { position: relative; display: inline-block; cursor: help; outline: none; }
.wl-tip:focus-visible { outline: 2px solid #1f6feb; outline-offset: 1px; }
.wl-tip-body { display: none; position: absolute; z-index: 1000; top: 100%; left: 0;
  width: min(22rem, 80vw); white-space: normal; text-align: left; font-weight: 400;
  font-size: 0.8rem; line-height: 1.35; background: #1f2430; color: #f3f4f6;
  border-radius: 0.4rem; padding: 0.55rem 0.7rem; box-shadow: 0 4px 14px rgba(0,0,0,0.3); }
.wl-tip-body b { color: #ffffff; }
.wl-tip-body p { margin: 0.25rem 0 0; }
.wl-tip:hover > .wl-tip-body, .wl-tip:focus > .wl-tip-body { display: block; }
.wl-left > .wl-tip-body { left: auto; right: 0; }
.wl-up > .wl-tip-body { top: auto; bottom: 100%; }
.wl-warn { color: #b45309; font-weight: 700; }
.wl-legend { display: flex; gap: 0.8rem; align-items: center; font-size: 0.78rem; margin: 0.3rem 0 0.6rem; }
.wl-swatch { display: inline-block; width: 4.5rem; height: 0.7rem; border-radius: 0.2rem; vertical-align: middle;
  background: linear-gradient(to right, rgb(248,105,107), rgb(255,235,132), rgb(99,190,123)); }
.wl-grey { display: inline-block; width: 0.9rem; height: 0.7rem; background: #e5e7eb; border-radius: 0.2rem;
  vertical-align: middle; }
.wl-detail-table th { white-space: nowrap; max-width: none; }
.wl-detail-table td.wl-feature-name { font-weight: 600; white-space: nowrap; }
.wl-detail-table td.wl-desc { white-space: normal; line-height: 1.45; min-width: 18rem; }
.wl-context-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr));
  gap: 0.75rem 1.5rem; font-size: 0.85rem; font-variant-numeric: tabular-nums; }
.wl-context-group h4 { margin: 0 0 0.35rem; font-size: 0.76rem; text-transform: uppercase;
  letter-spacing: 0.04em; opacity: 0.7; }
.wl-kv { width: 100%; border-collapse: collapse; }
.wl-kv td { padding: 0.3rem 0; border-bottom: 1px solid rgba(128,128,128,0.2); }
.wl-kv td:last-child { text-align: right; font-weight: 600; white-space: nowrap; padding-left: 0.75rem; }
</style>
"""


def _percentile_rgb(percentile: float) -> str:
    """Red (sector bottom) → yellow → green (sector top)."""
    low, mid, high = (248, 105, 107), (255, 235, 132), (99, 190, 123)
    start, end, t = (low, mid, percentile * 2) if percentile < 0.5 else (mid, high, percentile * 2 - 1)
    return "rgb({}, {}, {})".format(*(round(a + (b - a) * t) for a, b in zip(start, end)))


def _tip(content: str, body: str, classes: str = "") -> str:
    return (
        f'<span class="wl-tip {classes}" tabindex="0">{content}'
        f'<span class="wl-tip-body" role="tooltip">{body}</span></span>'
    )


def _feature_cell(row: dict[str, Any], feature: WatchlistFeature, weight: float, classes: str) -> str:
    value = format_value(row[feature.column], feature.kind)
    contribution = row[f"{feature.column}_contribution"]
    score = row["watchlist_score"]
    label = html.escape(feature.label)
    if row[f"{feature.column}_is_missing"]:
        body = (
            f"<b>{label}: not available</b><p>The input could not be computed (missing or "
            f"untagged data). The score used a neutral 50th percentile, contributing "
            f"{contribution:.1%} of the {score:.1%} score.</p>"
        )
        return f'<td class="wl-feature wl-missing">{_tip("—", body, classes)}</td>'
    percentile = row[f"{feature.column}_percentile"]
    peers = row["sector_peer_count"]
    body = (
        f"<b>{label}: {html.escape(value)}</b>"
        f"<p>Sector percentile <b>{percentile:.0%}</b> among {peers} "
        f"{html.escape(str(row['sector']))} companies.</p>"
        f"<p>Weight {weight:.1%} × percentile = <b>{contribution:.1%}</b> of the "
        f"{score:.1%} score.</p>"
    )
    return (
        f'<td class="wl-feature" style="background:{_percentile_rgb(percentile)}">'
        f"{_tip(html.escape(value), body, classes)}</td>"
    )


def _main_drivers(row: dict[str, Any], features: list[WatchlistFeature]) -> str:
    ranked = sorted(
        (f for f in features if not row[f"{f.column}_is_missing"]),
        key=lambda f: -row[f"{f.column}_contribution"],
    )
    return ", ".join(html.escape(f.label) for f in ranked[:2])


def _render_table(rows: list[dict[str, Any]], features: list[WatchlistFeature], weights: dict[str, float]) -> str:
    header_cells = [
        '<th class="wl-num">Rank</th>', "<th>Ticker</th>", "<th>Company</th>", "<th>Sector</th>",
        '<th class="wl-num">' + _tip(
            "Peers",
            "<b>Sector peers</b><p>Companies in the same sector that passed the market filters "
            "and were ranked together, including this one. Fewer than "
            f"{SMALL_PEER_GROUP} makes percentiles unreliable (⚠).</p>",
        ) + "</th>",
        '<th class="wl-num">' + _tip(
            "Score",
            "<b>Strategy score</b><p>Weighted sum of sector percentiles (0–100%). It ranks "
            "companies against each other; it is not a probability or a forecast.</p>",
        ) + "</th>",
    ]
    for index, feature in enumerate(features):
        side = "wl-left" if index >= len(features) - 2 else ""
        header_cells.append(
            '<th class="wl-num">' + _tip(
                html.escape(feature.label),
                f"<b>{html.escape(feature.label)}</b><p>{html.escape(feature.description)}</p>"
                f"<p>Weight in this strategy: <b>{weights[feature.column]:.1%}</b>.</p>",
                side,
            ) + "</th>"
        )
    header_cells.append("<th>Main drivers</th>")

    body_rows = []
    for row_index, row in enumerate(rows):
        up = "wl-up" if row_index >= max(len(rows) - 4, 4) else ""
        ticker = html.escape(str(row["company_ticker"] or row["cik"]))
        name = html.escape(str(row["company_name"] or ""))
        peers = row["sector_peer_count"]
        peers_text = f'<span class="wl-warn">⚠ {peers}</span>' if peers < SMALL_PEER_GROUP else str(peers)
        cells = [
            f'<td class="wl-num">{row["score_rank"]}</td>',
            f'<td><a href="./Company_analysis?cik={row["cik"]}" target="_self" '
            f'title="Open company analysis">{ticker}</a></td>',
            f'<td><div class="wl-company" title="{name}">{name}</div></td>',
            f"<td>{html.escape(str(row['sector']))}</td>",
            f'<td class="wl-num">{peers_text}</td>',
            f'<td class="wl-num"><b>{row["watchlist_score"]:.1%}</b></td>',
        ]
        for index, feature in enumerate(features):
            side = "wl-left" if index >= len(features) - 2 else ""
            cells.append(_feature_cell(row, feature, weights[feature.column], f"{side} {up}"))
        cells.append(f'<td class="wl-drivers">{_main_drivers(row, features)}</td>')
        body_rows.append("<tr>" + "".join(cells) + "</tr>")

    legend = (
        '<div class="wl-legend"><span>Sector percentile:</span><span>bottom</span>'
        '<span class="wl-swatch"></span><span>top</span>'
        '<span class="wl-grey"></span><span>missing (scored as 50th percentile)</span></div>'
    )
    return (
        f'{STYLE}<div class="wl-wrap">{legend}<table class="wl-table"><thead><tr>'
        + "".join(header_cells)
        + "</tr></thead><tbody>"
        + "".join(body_rows)
        + "</tbody></table></div>"
    )


def _render_market_context(row: dict[str, Any]) -> str:
    groups = [
        (
            "Valuation & momentum",
            [
                ("P/E (TTM)", format_value(row.get("pe_ttm"), "multiple")),
                ("P/S (TTM)", format_value(row.get("ps_ttm"), "multiple")),
                ("FCF yield (TTM)", format_value(row.get("fcf_yield"), "percent")),
                ("12-1 momentum", format_value(row.get("momentum_12_1_price_return"), "percent")),
            ],
        ),
        (
            "Price & liquidity",
            [
                ("Close", format_value(row.get("close"), "money")),
                ("Market cap", format_value(row.get("market_cap"), "money")),
                (
                    "Above 200-day average",
                    {True: "yes", False: "no"}.get(row.get("above_moving_average_200d"), "—"),
                ),
                ("Median daily $ volume (63d)", format_value(row.get("median_dollar_volume_63d"), "money")),
            ],
        ),
    ]
    blocks = []
    for title, items in groups:
        rows_html = "".join(
            f"<tr><td>{html.escape(label)}</td><td>{html.escape(value)}</td></tr>"
            for label, value in items
        )
        blocks.append(
            f'<div class="wl-context-group"><h4>{html.escape(title)}</h4>'
            f'<table class="wl-kv"><tbody>{rows_html}</tbody></table></div>'
        )
    return f'{STYLE}<div class="wl-context-grid">{"".join(blocks)}</div>'


def _render_feature_detail(
    row: dict[str, Any], features: list[WatchlistFeature], weights: dict[str, float]
) -> str:
    body_rows = []
    for feature in features:
        is_missing = row[f"{feature.column}_is_missing"]
        if is_missing:
            pct_cell = '<td class="wl-feature wl-missing">missing → 50%</td>'
        else:
            percentile = row[f"{feature.column}_percentile"]
            pct_cell = (
                f'<td class="wl-feature" style="background:{_percentile_rgb(percentile)}">'
                f"{html.escape(format_value(percentile, 'percent'))}</td>"
            )
        body_rows.append(
            "<tr>"
            f'<td class="wl-feature-name">{html.escape(feature.label)}</td>'
            f'<td class="wl-num">{html.escape(format_value(row[feature.column], feature.kind))}</td>'
            f"{pct_cell}"
            f'<td class="wl-num">{html.escape(format_value(weights[feature.column], "percent"))}</td>'
            f'<td class="wl-num"><b>{html.escape(format_value(row[f"{feature.column}_contribution"], "percent"))}</b></td>'
            f'<td class="wl-desc">{html.escape(feature.description)}</td>'
            "</tr>"
        )
    return (
        f'{STYLE}<div class="wl-wrap"><table class="wl-table wl-detail-table"><thead><tr>'
        '<th>Feature</th><th class="wl-num">Value</th><th class="wl-num">Sector percentile</th>'
        '<th class="wl-num">Weight</th><th class="wl-num">Contribution</th>'
        "<th>What it measures</th></tr></thead><tbody>"
        + "".join(body_rows)
        + "</tbody></table></div>"
    )


watchlist = _data.require_table("watchlist")
strategy = st.radio(
    "Strategy",
    list(STRATEGIES),
    format_func=lambda key: STRATEGIES[key][0],
    horizontal=True,
)
st.caption(STRATEGIES[strategy][1])

try:
    explained = explain_watchlist(watchlist, strategy)
except ValueError as error:
    st.error(f"{error}. Run `scripts/refresh_watchlist.py --skip-ownership --skip-events`.")
    st.stop()
if explained.is_empty():
    st.info("No companies are currently selected by this strategy.")
    st.stop()
explained = add_valuation_context(explained, _data.load_table("quality"))

features = QUALITY_FEATURES + (QVM_FEATURES if strategy == "qvm" else [])
weights = feature_weights(strategy)
latest = explained.row(0, named=True)

columns = st.columns(5)
columns[0].metric("Companies selected", explained.height)
columns[1].metric("Ranking date", str(latest["strategy_date"]))
columns[2].metric("Latest fiscal period", str(explained["asof_period_end"].max()))
if "market_data_reference_date" in explained.columns:
    columns[3].metric("Market data as of", str(explained["market_data_reference_date"].max()))
if "flagged_at" in explained.columns:
    columns[4].metric("Watchlist built", str(explained["flagged_at"].max()))

small_groups = explained.filter(pl.col("sector_peer_count") < SMALL_PEER_GROUP)
if not small_groups.is_empty():
    st.warning(
        f"{small_groups.height} of {explained.height} companies were ranked against fewer than "
        f"{SMALL_PEER_GROUP} sector peers. A high percentile then means little — in the smallest "
        f"group a company had only {explained['sector_peer_count'].min()} peer(s), itself "
        "included. Peers are the companies that passed the price, market-cap and liquidity "
        "filters, which currently requires market prices; see *Data caveats* below."
    )

# --- Main table: raw values coloured by sector percentile ---------------------------------
st.subheader("Selection features")
st.markdown(
    "Each cell shows the company's actual value, coloured by its **percentile within its "
    "sector**. Hover (or tab to) a cell to see the percentile, the feature's weight and how "
    "much it added to the score; hover a column header for its definition. Click a ticker to "
    "open its company analysis."
)
st.html(_render_table(explained.to_dicts(), features, weights))

# --- Score breakdown chart ----------------------------------------------------------------
st.subheader("Score breakdown")
st.caption(
    "Each bar is one company's score split into the contribution of each feature "
    "(weight × sector percentile). Long segments are the main reasons it ranks highly."
)
order = explained["company_ticker"].to_list()
feature_order = {feature.label: index for index, feature in enumerate(features)}
contributions = (
    explained.select(
        "company_ticker",
        "watchlist_score",
        *[
            pl.struct(
                pl.col(f"{feature.column}_contribution").alias("contribution"),
                pl.col(f"{feature.column}_percentile").alias("percentile"),
                pl.col(f"{feature.column}_is_missing").alias("missing"),
            ).alias(feature.label)
            for feature in features
        ],
    )
    .unpivot(index=["company_ticker", "watchlist_score"], variable_name="feature")
    .unnest("value")
    .with_columns(pl.col("feature").replace_strict(feature_order).alias("feature_order"))
)
chart = (
    alt.Chart(contributions.to_pandas())
    .mark_bar()
    .encode(
        y=alt.Y(
            "company_ticker:N", sort=order, title=None,
            axis=alt.Axis(labelOverlap=False, labelFontSize=11),
        ),
        x=alt.X("contribution:Q", title="Score contribution", axis=alt.Axis(format=".0%")),
        color=alt.Color(
            "feature:N", title="Feature", sort=list(feature_order),
            scale=alt.Scale(scheme="tableau10"),
        ),
        order=alt.Order("feature_order:Q"),
        tooltip=[
            alt.Tooltip("company_ticker:N", title="Ticker"),
            alt.Tooltip("feature:N", title="Feature"),
            alt.Tooltip("percentile:Q", title="Sector percentile", format=".0%"),
            alt.Tooltip("contribution:Q", title="Contribution", format=".1%"),
            alt.Tooltip("missing:N", title="Input missing (neutral 50%)"),
            alt.Tooltip("watchlist_score:Q", title="Total score", format=".1%"),
        ],
    )
    .properties(height=24 * explained.height + 40)
)
st.altair_chart(chart, width="stretch")

# --- Single-company explanation -----------------------------------------------------------
st.subheader("Explain one pick")
labels = {
    row["cik"]: f"#{row['score_rank']} {row['company_ticker']} — {row['company_name']}"
    for row in explained.select("cik", "score_rank", "company_ticker", "company_name").to_dicts()
}
cik = st.selectbox("Company", list(labels), format_func=labels.__getitem__)
row = explained.filter(pl.col("cik") == cik).row(0, named=True)

summary_col, market_col = st.columns([5, 6], gap="large")
with summary_col:
    st.markdown(f"**{row['company_name']}** ({row['company_ticker']}) · {row['sector']}")
    st.markdown(
        f"Score **{format_value(row['watchlist_score'], 'percent')}**, rank "
        f"**{row['score_rank']}** of {explained.height}. Ranked against "
        f"**{row['sector_peer_count']}** {row['sector']} companies."
    )
    st.info(row["reason"])
    st.markdown(
        f"**Red flags:** none active at {row['asof_period_end']} — companies with an active "
        "red flag (accruals, Beneish, Altman, DSO, …) are excluded from both strategies."
    )
    if st.button("Open company analysis", type="primary"):
        st.session_state["cik"] = cik
        st.switch_page("pages/3_Company_analysis.py")
with market_col:
    st.markdown("**Market & valuation context**")
    st.html(_render_market_context(row))
    st.caption(
        f"Price date: {row.get('trade_date') or '—'} · "
        f"Source: {row.get('source') or '—'} ({row.get('adjustment') or '—'}) · "
        f"P/E and P/S use market cap ÷ TTM net income / revenue at {row['asof_period_end']} "
        "(— when ≤ 0 or missing)."
    )

st.markdown("**Feature breakdown**")
st.html(_render_feature_detail(row, features, weights))

with st.expander("Data caveats"):
    st.markdown(
        "- Percentiles compare companies **within the same sector** among those that passed the "
        "market filters (close ≥ $5, market cap ≥ $300M, 63-day median dollar volume ≥ $1M). "
        "Companies without market prices are not ranked.\n"
        "- Prices are Alpaca **SIP** daily bars (all US exchanges) for the primary ticker of every "
        "company with fundamentals; OTC-only companies have no prices.\n"
        "- Fundamentals are the standardized SEC Company Facts subset; values can differ from "
        "the as-filed statements. Scores rank companies; they are not validated predictions."
    )
st.caption(_data.DISCLAIMER)
