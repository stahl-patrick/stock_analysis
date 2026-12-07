from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import altair as alt
import polars as pl
import streamlit as st

import _data
from stock_analysis.activism.campaign_data import (
    financial_baseline,
    financial_series,
    load_campaign_catalog,
    load_campaign_people,
    relative_price_series,
)
from stock_analysis.dashboard.format_values import format_value

st.set_page_config(page_title="Activist campaigns", layout="wide")
st.title("Activist campaigns")
st.caption(
    "Research case studies. Financial and market changes are descriptive and do not establish "
    "that a campaign caused them."
)

campaigns, events = load_campaign_catalog()
people = load_campaign_people(campaigns=campaigns)
campaign_ids = campaigns["campaign_id"].to_list()
campaign_by_id = {row["campaign_id"]: row for row in campaigns.to_dicts()}
labels = {
    row["campaign_id"]: f"{row['target_ticker']} — {row['activist']} ({row['start_date']})"
    for row in campaigns.to_dicts()
}
selected_id = st.selectbox(
    "Campaign",
    campaign_ids,
    format_func=labels.__getitem__,
)
campaign: dict[str, Any] = campaign_by_id[selected_id]
campaign_events = events.filter(pl.col("campaign_id") == selected_id).sort("event_date")

st.subheader(f"{campaign['target_name']} · {campaign['activist']}")
st.write(f"**Stated focus:** {campaign['demands']}")
st.write(f"**Outcome:** {campaign['outcome']}")
st.write(
    f"**Start-date basis:** {campaign['start_date_basis']} · "
    f"**Review status:** {campaign['review_status']}"
)
if campaign["review_status"] != "reviewed":
    st.warning(
        "Pilot candidate only: the start date, demands, event sequence, and outcome have not "
        "yet been verified against primary sources. Treat the markers below as research leads."
    )
st.link_button("Open primary SEC filing", campaign["source_url"])


def _table_path(name: str) -> Path | None:
    path = _data.DATA_DIR / _data.TABLES[name]
    return path if path.exists() else None


# Filtered scans keep memory to one campaign's rows; the full tables are large.
@st.cache_data(show_spinner=False, max_entries=64)
def _financials(path: str, modified: float, cik: str, metric: str) -> pl.DataFrame:
    return financial_series(pl.scan_parquet(path), cik, metric)


@st.cache_data(show_spinner=False, max_entries=16)
def _performance(path: str, modified: float, ticker: str) -> pl.DataFrame:
    return relative_price_series(pl.scan_parquet(path), ticker)


basics_path = _table_path("basics")
prices_path = _table_path("daily_prices")
basics_columns = pl.scan_parquet(basics_path).collect_schema().names() if basics_path else []

financial_columns = [
    ("revenue", "Revenue"),
    ("operating_income", "Operating income"),
    ("net_income", "Net income"),
    ("operating_cash_flow", "Operating cash flow"),
    ("total_assets", "Total assets"),
    ("long_term_debt", "Long-term debt"),
]
available_metrics = (
    [(column, label) for column, label in financial_columns if column in basics_columns]
)
if basics_path is None:
    st.info("Quarterly fundamentals are not available in the configured data directory.")
elif not available_metrics:
    st.info("No supported financial metrics are available.")
else:
    metric, label = st.selectbox(
        "Quarterly financial metric",
        available_metrics,
        format_func=lambda item: item[1],
    )
    financials = _financials(
        str(basics_path), basics_path.stat().st_mtime, campaign["target_cik"], metric
    )
    if financials.is_empty():
        st.info("No financial observations are available for this target.")
    else:
        start_date = campaign["start_date"]
        baseline_row = financial_baseline(financials, start_date)
        if baseline_row is not None:
            st.metric(
                f"{label} at pre-campaign baseline",
                format_value(baseline_row[metric], "money"),
                help=(
                    "Latest quarter with filing_date strictly before the campaign start date; "
                    "bulk fundamentals still reflect latest (possibly restated) values."
                ),
            )
            lag_days = (start_date - baseline_row["period_end"]).days
            st.caption(
                f"Baseline period ended {baseline_row['period_end']} "
                f"(filed {baseline_row['filing_date']}); campaign start is {start_date}."
            )
            if lag_days > 180:
                st.warning(
                    f"Baseline quarter ended {lag_days} days before campaign start — "
                    "check whether the loaded basics snapshot has stale filing dates."
                )
        else:
            st.info(
                "No quarter in the loaded basics table was filed strictly before "
                f"{start_date}."
            )
        financials = financials.rename({metric: "value"}).with_columns(
            pl.lit(label).alias("metric")
        )
        event_rules = campaign_events.select(
            pl.col("event_date").alias("date"),
            pl.col("title"),
            pl.col("party"),
            pl.col("confidence"),
        )
        chart = alt.Chart(financials.to_pandas()).mark_line(point=True).encode(
            x=alt.X("period_end:T", title="Financial period end"),
            y=alt.Y("value:Q", title=label),
            tooltip=[
                alt.Tooltip("period_end:T", title="Period end"),
                alt.Tooltip("filing_date:T", title="Filing date"),
                alt.Tooltip("value:Q", title=label, format=",.2f"),
            ],
        )
        if not event_rules.is_empty():
            rules = alt.Chart(event_rules.to_pandas()).mark_rule(
                strokeDash=[5, 3]
            ).encode(
                x=alt.X("date:T"),
                color=alt.Color(
                    "party:N",
                    title="Event side",
                    scale=alt.Scale(
                        domain=["activist", "management", "board", "outcome"],
                        range=["#d95f02", "#1b9e77", "#7570b3", "#e7298a"],
                    ),
                ),
                tooltip=[
                    alt.Tooltip("date:T", title="Event date"),
                    alt.Tooltip("title:N", title="Event"),
                    alt.Tooltip("party:N", title="Side"),
                    alt.Tooltip("confidence:N", title="Confidence"),
                ],
            )
            chart = chart + rules
        st.altair_chart(chart.properties(height=320), width="stretch")
        st.caption(
            "Quarterly period-end values are plotted by period end; bulk fundamentals can "
            "include later restatements."
        )

st.subheader("Market performance")
if prices_path is None:
    st.info("Daily prices are not available in the configured data directory.")
else:
    performance = _performance(
        str(prices_path), prices_path.stat().st_mtime, campaign["target_ticker"]
    )
    if performance.is_empty():
        st.info(
            f"No overlapping dividend-adjusted {campaign['target_ticker']} and IVV price "
            "history is available. The chart will appear after both series are present."
        )
    else:
        long_prices = performance.unpivot(
            index="trade_date",
            on=["target_index", "benchmark_index"],
            variable_name="series",
            value_name="index",
        )
        chart = alt.Chart(long_prices.to_pandas()).mark_line().encode(
            x=alt.X("trade_date:T", title="Trading date"),
            y=alt.Y("index:Q", title="Total-return index (first common date = 100)"),
            color=alt.Color("series:N", title="Series"),
            tooltip=[
                alt.Tooltip("trade_date:T", title="Date"),
                alt.Tooltip("series:N", title="Series"),
                alt.Tooltip("index:Q", title="Index", format=".1f"),
            ],
        )
        event_rules = campaign_events.select(
            pl.col("event_date").alias("date"),
            pl.col("title"),
            pl.col("party"),
            pl.col("confidence"),
        )
        if not event_rules.is_empty():
            rules = alt.Chart(event_rules.to_pandas()).mark_rule(
                color="#d95f02", strokeDash=[5, 3]
            ).encode(
                x=alt.X("date:T"),
                tooltip=[
                    alt.Tooltip("date:T", title="Event date"),
                    alt.Tooltip("title:N", title="Event"),
                    alt.Tooltip("party:N", title="Side"),
                    alt.Tooltip("confidence:N", title="Confidence"),
                ],
            )
            chart = chart + rules
        st.altair_chart(chart.properties(height=280), width="stretch")
        st.caption(
            f"Dividend-adjusted close, rebased at the first common available trading date "
            f"({performance['trade_date'].min()}); this is not guaranteed to be the campaign "
            "start date."
        )

st.subheader("Campaign timeline")
if campaign_events.is_empty():
    st.info("No events have been annotated for this campaign.")
else:
    for event in campaign_events.to_dicts():
        event_date = event["event_date"]
        event_date_text = event_date.isoformat() if isinstance(event_date, date) else str(event_date)
        filing_date = event.get("filing_date")
        filing_text = (
            f" · filed {filing_date.isoformat() if isinstance(filing_date, date) else filing_date}"
            if filing_date
            else ""
        )
        accession = event.get("accession_number")
        acc_text = f" (`{accession}`)" if accession else ""
        st.markdown(
            f"- **{event_date_text}{filing_text} — {event['title']}** ({event['party']}; "
            f"{event['confidence']} confidence). {event.get('details') or ''} "
            f"[{event['source_label']}]({event['source_url']}){acc_text}"
        )

st.subheader("Key people")
campaign_people = people.filter(pl.col("campaign_id") == selected_id).drop("campaign_id")
if campaign_people.is_empty():
    st.info("No key people have been annotated for this campaign.")
else:
    st.dataframe(
        campaign_people,
        hide_index=True,
        width="stretch",
        column_config={"source_url": st.column_config.LinkColumn("SEC source")},
    )

st.subheader("Campaign record")
st.dataframe(
    campaigns.filter(pl.col("campaign_id") == selected_id).drop("campaign_id"),
    hide_index=True,
    width="stretch",
)
