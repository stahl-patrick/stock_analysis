from __future__ import annotations

import streamlit as st

import _data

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
if status is None:
    st.info("No scheduled refresh status found yet.")
else:
    cols = st.columns(3)
    cols[0].metric("Last scheduled refresh", status.get("status", "unknown"))
    cols[1].metric("Mode", status.get("mode", "—"))
    cols[2].metric("Finished (UTC)", str(status.get("finished_at", "—"))[:16].replace("T", " "))
    if status.get("status") == "failed":
        st.error(f"The last refresh failed: {status.get('error', 'unknown error')}")

available = {name: _data.load_table(name) is not None for name in _data.TABLES}
missing = [name for name, present in available.items() if not present]
st.caption(f"Data directory: `{_data.DATA_DIR}`")
if missing:
    st.warning("Missing tables: " + ", ".join(missing))

st.caption(_data.DISCLAIMER)
