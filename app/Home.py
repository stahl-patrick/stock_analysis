from __future__ import annotations

import polars as pl
import streamlit as st

import _data
from stock_analysis.dashboard.run_history import (
    format_utc_timestamp,
    summarize_recent_runs,
    summarize_table_syncs,
)

st.set_page_config(page_title="Stock analysis", layout="wide")
st.title("Stock analysis")
st.markdown(
    "Explore SEC-filing fundamentals and market data for US public companies, see why companies "
    "reached the watchlist, and learn how to read financial statements using companies you know."
)

pages = st.columns(3)
with pages[0]:
    st.page_link("pages/1_Watchlist.py", label="Watchlist", icon=":material/format_list_numbered:")
    st.caption("The current picks, the features behind each score, and how each pick compares with its sector.")
with pages[1]:
    st.page_link("pages/2_Learn_financial_statements.py", label="Learn: financial statements", icon=":material/school:")
    st.caption("Income statement, balance sheet and cash flow for any covered company, with explanations on hover.")
with pages[2]:
    st.page_link("pages/3_Company_analysis.py", label="Company analysis", icon=":material/monitoring:")
    st.caption("Quarterly and yearly trends of a single company's key measures and risk signals.")

st.subheader("Data status")
status = _data.load_run_status()
recent_runs = summarize_recent_runs(_data.load_run_history(), status, limit=5)
if status is None and not recent_runs:
    st.info("No scheduled refresh status found yet.")
else:
    if status is not None:
        cols = st.columns(3)
        cols[0].metric("Last scheduled refresh", status.get("status", "unknown"))
        cols[1].metric("Mode", status.get("mode", "—"))
        cols[2].metric("Finished (UTC)", format_utc_timestamp(status.get("finished_at")))
        if status.get("status") == "failed":
            st.error(f"The last refresh failed: {status.get('error', 'unknown error')}")

    st.markdown("**Recent scheduled executions (last 5)**")
    st.dataframe(pl.DataFrame(recent_runs), hide_index=True, width="stretch")

table_mtimes = _data.table_modified_times()
missing = [name for name, mtime in table_mtimes.items() if mtime is None]
if missing:
    st.warning("Missing tables: " + ", ".join(missing))

with st.expander("Latest table sync times", expanded=False):
    st.dataframe(
        pl.DataFrame(summarize_table_syncs(table_mtimes)),
        hide_index=True,
        width="stretch",
    )
    st.caption(f"Data directory: `{_data.DATA_DIR}`")

st.caption(_data.DISCLAIMER)
