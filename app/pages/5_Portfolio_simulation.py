from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import altair as alt
import polars as pl
import streamlit as st

import _data
from stock_analysis.dashboard.format_values import format_value
from stock_analysis.dashboard.simulation_views import (
    BENCHMARK_POLICY,
    BENCHMARK_SERIES,
    CASH_LABEL,
    CONTRIBUTIONS_SERIES,
    CONTROL_STRATEGY,
    SELECTED_SERIES,
    action_markers,
    allocation_on,
    cash_share_series,
    holdings_on,
    limitation_notes,
    list_simulation_runs,
    point_selection,
    selection_window,
    summary_with_benchmark_difference,
    trade_log,
    value_comparison,
    window_change,
)

RUNS_ROOT = _data.DATA_DIR / "backtest" / "runs"
ACTION_SIDES = ["buy", "sell", "delisting"]
CASH_COLOR = "#2ca25f"
CASH_PIE_COLOR = "#a1d99b"
BRUSH_COLOR = "#1f4e79"
SERIES_COLORS = {SELECTED_SERIES: "#1f77b4", BENCHMARK_SERIES: "#ff7f0e", CONTRIBUTIONS_SERIES: "#7f7f7f"}
# Tableau 20, strong shades first so neighbouring (similar-sized) slices differ; a run holds at most
# 20 names, and the palette repeats beyond that.
ALLOCATION_PALETTE = [
    "#4c78a8", "#f58518", "#54a24b", "#e45756", "#b79a20", "#439894", "#d67195", "#b279a2",
    "#9e765f", "#79706e", "#9ecae9", "#ffbf79", "#88d27a", "#ff9d98", "#f2cf5b", "#83bcb6",
    "#fcbfd2", "#d6a5c9", "#d8b5a5", "#bab0ac",
]
IVV_DIFFERENCE = "difference_vs_ivv_monthly"
THESIS_SUMMARIES = {
    "quality": (
        "Quality",
        "Durably profitable, cash-generative businesses were expected to outperform. "
        "The score looks for gross profitability, free cash flow margin, financial strength, "
        "return on assets and accelerating revenue. It does not check whether those businesses "
        "are already expensive.",
    ),
    "qvm": (
        "Quality, Value & Momentum (QVM)",
        "Combining financially strong, inexpensive stocks with positive price momentum was "
        "expected to work better than betting on each factor separately. Value and momentum "
        "can offset each other's weak periods, while quality aims to filter out fragile "
        "momentum picks. The score weights quality at 50%, free cash flow yield at 25% and "
        "12-1 momentum at 25%. A high yield can still signal a falling price, not a bargain.",
    ),
    "growth": (
        "Growth (emerging leaders)",
        "Fast, self-funding growers whose price trend confirms the market is starting to agree "
        "were expected to include tomorrow's leaders. The score weights revenue growth at 35%, "
        "12-1 momentum at 30%, gross profitability at 15%, and revenue acceleration and FCF-margin "
        "trend at 10% each. It has no valuation check, and momentum can reverse sharply at "
        "market turning points.",
    ),
}
STRATEGY_LABELS = {
    "quality_v1": "Quality v1",
    "quality_v2": "Quality v2",
    "qvm_v1": "QVM v1",
    "qvm_v2": "QVM v2",
    "growth_v1": "Growth v1",
}
STRATEGY_SUMMARIES = {
    "quality_v1": (
        "Ranks profitable, cash-generative businesses. Any red flag blocks buying and forces a sale."
    ),
    "quality_v2": (
        "Ranks profitable, cash-generative businesses. Only severe red flags force a sale."
    ),
    "qvm_v1": (
        "Combines quality, cash-flow value and momentum. Any red flag can force an exit."
    ),
    "qvm_v2": (
        "Combines quality, cash-flow value and momentum. Only severe flags force an exit."
    ),
    "growth_v1": (
        "Ranks fast, self-funding growers in an uptrend. Only severe red flags count."
    ),
}
STRATEGY_DETAILS = {
    "quality_v1": {
        "Score": "Gross profitability 25%, FCF margin 25%, Piotroski F-score 20%, ROA 20%, "
        "revenue acceleration 10%.",
        "Entry": "The top decile (90th percentile or better), with no red flags.",
        "Exit": "Sell after a new company filing drops the score below the 50th percentile; "
        "also sell on any of the seven red flags.",
    },
    "quality_v2": {
        "Score": "Gross profitability 25%, FCF margin 25%, Piotroski F-score 20%, ROA 20%, "
        "revenue acceleration 10%.",
        "Entry": "The top decile (90th percentile or better), with no red flags.",
        "Exit": "Sell after a new company filing drops the score below the 50th percentile, or on "
        "a severe flag (Beneish M-score, Altman Z-score, or CFO/NI divergence). Minor flags only "
        "block further buying.",
    },
    "qvm_v1": {
        "Score": "Quality 50%, free-cash-flow yield 25%, and 12-1 momentum 25%.",
        "Entry": "The top decile (90th percentile or better), with no red flags and all required "
        "quality, value and momentum inputs.",
        "Exit": "Sell after 21 consecutive sessions below the 50th percentile; also sell on any "
        "of the seven red flags.",
    },
    "qvm_v2": {
        "Score": "Quality 50%, free-cash-flow yield 25%, and 12-1 momentum 25%.",
        "Entry": "The top decile (90th percentile or better), with no red flags and all required "
        "quality, value and momentum inputs.",
        "Exit": "Sell after 21 consecutive sessions below the 50th percentile, or on a severe "
        "flag. Minor flags only block further buying.",
    },
    "growth_v1": {
        "Score": "Revenue growth 35%, 12-1 momentum 30%, gross profitability 15%, revenue "
        "acceleration 10%, FCF-margin trend 10%.",
        "Entry": "The top decile (90th percentile or better), with revenue growth of at least 10%, "
        "positive operating cash flow, price above its 200-day average and no severe flag. "
        "Failing a gate later only blocks further buying.",
        "Exit": "Sell after 21 consecutive sessions below the 50th percentile, or on a severe "
        "flag (Beneish M-score, Altman Z-score, or CFO/NI divergence). Other flags are ignored.",
    },
}
POLICY_LABELS = {
    "new_hold": "New / hold",
    "new_thesis_break": "New / thesis break",
    "add_hold": "Add / hold",
    "add_thesis_break": "Add / thesis break",
    "wait_hold": "Wait / hold",
    "wait_thesis_break": "Wait / thesis break",
    "top3_hold": "Top 3 / hold",
    "top3_thesis_break": "Top 3 / thesis break",
}
POLICY_SUMMARIES = {
    "new_hold": "Use monthly cash to open a new position. Sell only on a strategy veto.",
    "new_thesis_break": "Use monthly cash to open a new position. Sell on thesis breaks and vetoes.",
    "add_hold": "Prefer topping up an existing holding with monthly cash. Ignore thesis-break exits.",
    "add_thesis_break": "Prefer topping up an existing holding. Sell on thesis breaks and vetoes.",
    "wait_hold": "Wait for a high-value opportunity and buy on any session. Ignore thesis-break exits.",
    "wait_thesis_break": "Wait for a high-value opportunity, but sell on thesis breaks and vetoes.",
    "top3_hold": "Split monthly cash across the three best-ranked names. Sell only on a strategy veto.",
    "top3_thesis_break": "Split monthly cash across the three best-ranked names. Sell on thesis breaks "
    "and vetoes.",
}
POLICY_DETAILS = {
    "new": "On a contribution day, open the highest-ranked eligible position not already held. "
    "If the portfolio already has the maximum 20 holdings, it uses Add behaviour instead.",
    "add": "On a contribution day, first add to the highest-ranked existing holding below its "
    "position cap. If none qualifies, open a new holding while fewer than 20 are held.",
    "wait": "Keep monthly cash available and buy on any session when a candidate's FCF yield is in "
    "the strongest fifth of its own three-year history. It may buy several times in one session.",
    "top3": "On a contribution day, split the cash equally across the three highest-ranked eligible "
    "names that are below their position cap, held or not. A name whose share price exceeds its "
    "budget is skipped for the next one. Orders pay a USD 1 fee (IBKR Pro Fixed minimum) with a "
    "USD 300 minimum purchase.",
}
EXIT_RULE_DETAILS = {
    "hold": "Keep a holding after an ordinary thesis-break decision. Red-flag veto exits still sell.",
    "thesis_break": "Sell after the strategy's thesis-break decision as well as on red-flag vetoes.",
}

st.set_page_config(page_title="Portfolio simulation", layout="wide")
st.title("Portfolio simulation")
st.caption(
    "Saved simulation runs of the watchlist strategies with monthly contributions, compared "
    "with buying IVV every month. Research results, not a forecast."
)


@st.cache_data(show_spinner=False, max_entries=16)
def _read_parquet(path: str, modified: float) -> pl.DataFrame:
    # `modified` is part of the cache key so re-saved runs are re-read.
    return pl.read_parquet(path)


@st.cache_data(show_spinner=False, max_entries=16)
def _read_positions(path: str, modified: float, strategy_key: str, policy: str) -> pl.DataFrame:
    # positions is the largest table; read only the selected run's rows.
    return pl.scan_parquet(path).filter(
        (pl.col("strategy_key") == strategy_key) & (pl.col("policy") == policy)
    ).collect()


@st.cache_data(show_spinner=False, max_entries=16)
def _read_manifest(path: str, modified: float) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _load(run_dir: Path, name: str) -> pl.DataFrame | None:
    path = run_dir / f"{name}.parquet"
    return _read_parquet(str(path), path.stat().st_mtime) if path.exists() else None


def _vega_date(day: date) -> alt.DateTime:
    # Local-time DateTime, matching how Vega parses the chart's naive date values.
    return alt.DateTime(year=day.year, month=day.month, date=day.day)


def _allocation_chart(allocation: pl.DataFrame) -> alt.Chart:
    labels = allocation["label"].to_list()
    colors = [
        CASH_PIE_COLOR if label == CASH_LABEL else ALLOCATION_PALETTE[index % len(ALLOCATION_PALETTE)]
        for index, label in enumerate(labels)
    ]
    holding_pick = alt.selection_point(name="holding", fields=["label"])
    base = alt.Chart(allocation.with_row_index("slice").to_pandas()).encode(
        theta=alt.Theta("value:Q", stack=True),
        order=alt.Order("slice:Q"),
        color=alt.Color(
            "label:N", title=None, scale=alt.Scale(domain=labels, range=colors), sort=labels,
        ),
        opacity=alt.condition(holding_pick, alt.value(1.0), alt.value(0.3)),
        tooltip=[
            alt.Tooltip("label:N", title="Holding"),
            alt.Tooltip("value:Q", title="Value", format="$,.0f"),
            alt.Tooltip("weight:Q", title="Weight", format=".1%"),
        ],
    )
    return base.mark_arc(innerRadius=60, outerRadius=130).add_params(holding_pick).properties(height=290)


runs = list_simulation_runs(RUNS_ROOT)
if not runs:
    st.info(
        f"No saved simulation runs were found under `{RUNS_ROOT}`. A run folder needs a "
        "`summary.parquet`."
    )
    st.stop()

run_col, tf_col, pick_col = st.columns([2, 2, 3])
with run_col:
    run_id = st.selectbox("Run", runs, help="Saved experiment folders, most recent first.")
run_dir = RUNS_ROOT / run_id
manifest_path = run_dir / "manifest.json"
manifest = _read_manifest(str(manifest_path), manifest_path.stat().st_mtime) if manifest_path.exists() else {}

summary = _read_parquet(str(run_dir / "summary.parquet"), (run_dir / "summary.parquet").stat().st_mtime)

selected_timeframe: str | None = None
if "timeframe" in summary.columns:
    timeframes = summary["timeframe"].unique(maintain_order=True).to_list()
    with tf_col:
        selected_timeframe = st.selectbox(
            "Timeframe",
            timeframes,
            help="Filter this multi-timeframe run to one window so benchmarks and bars align.",
        )
    summary = summary.filter(pl.col("timeframe") == selected_timeframe)

compared = summary_with_benchmark_difference(summary)
scenarios = compared.filter(pl.col("strategy_key") != CONTROL_STRATEGY).with_columns(
    pl.concat_str("strategy_key", "policy", separator=" / ").alias("scenario"),
)
if scenarios.is_empty():
    st.info("This run has no strategy rows to show.")
    st.stop()


def _policy_summary(policy_key: str) -> str:
    return POLICY_SUMMARIES.get(policy_key, "A portfolio rule saved in this simulation run.")


scenarios = scenarios.with_columns(
    pl.col("strategy_key").map_elements(
        lambda key: STRATEGY_SUMMARIES.get(key, "A strategy defined in this run."), return_dtype=pl.String
    ).alias("strategy_summary"),
    pl.col("policy").map_elements(_policy_summary, return_dtype=pl.String).alias("policy_summary"),
)
scenario_names = scenarios["scenario"].unique(maintain_order=True).to_list()
scope_id = f"{run_id}:{selected_timeframe}" if selected_timeframe else run_id
overview_key = f"simulation-overview:{scope_id}"
chosen_key = f"simulation-scenario:{scope_id}"
# The bar clicked on the previous interaction drives the deep dive; clicking empty space keeps it.
clicked = point_selection(st.session_state.get(overview_key), "scenario_pick", "scenario")
if clicked and clicked[0] in scenario_names:
    st.session_state[chosen_key] = clicked[0]
if st.session_state.get(chosen_key) not in scenario_names:
    st.session_state[chosen_key] = scenario_names[0]

with pick_col:
    scenario = st.selectbox(
        "Strategy / Policy",
        scenario_names,
        key=chosen_key,
        help="Switch strategies here or click any bar in the chart below.",
    )

if manifest:
    notes = limitation_notes(manifest)
    tf_dates = (
        manifest.get("timeframes", {}).get(selected_timeframe)
        if selected_timeframe and isinstance(manifest.get("timeframes"), dict)
        else None
    )
    period_start = tf_dates[0] if isinstance(tf_dates, list) and len(tf_dates) == 2 else manifest.get("start_date", "—")
    period_end = tf_dates[1] if isinstance(tf_dates, list) and len(tf_dates) == 2 else manifest.get("end_date", "—")
    st.warning(
        "**LIMITED retrospective research.** "
        + "; ".join(notes).capitalize()
        + f". Period {period_start} to {period_end}.",
        icon=":material/warning:",
    )
else:
    st.warning(
        "**LIMITED retrospective research.** This run has no `manifest.json`, so its "
        "limitations are unknown: assume a current company universe (survivorship not "
        "controlled), restated fundamentals, not point-in-time, pre-tax, zero slippage and "
        "no settlement delay."
    )

benchmark_rows = summary.filter(
    (pl.col("strategy_key") == CONTROL_STRATEGY) & (pl.col("policy") == BENCHMARK_POLICY)
)
benchmark = benchmark_rows.row(0, named=True) if not benchmark_rows.is_empty() else None

st.header("How did the strategies compare with IVV?")
tooltips = [
    alt.Tooltip("strategy_key:N", title="Strategy"),
    alt.Tooltip("strategy_summary:N", title="About the strategy"),
    alt.Tooltip("policy:N", title="Policy"),
    alt.Tooltip("policy_summary:N", title="About the policy"),
    alt.Tooltip("ending_value:Q", title="Ending value", format="$,.2f"),
]
if benchmark is not None:
    ahead = scenarios.filter(pl.col(IVV_DIFFERENCE) > 0).height
    st.caption(
        f"**{ahead} of {scenarios.height}** strategy-policy combinations finished ahead of buying "
        f"IVV monthly (ending value **{format_value(benchmark['ending_value'], 'money')}**). "
        "Bars to the right of zero finished ahead; bars to the left finished behind. "
        "This compares ending dollars, not risk-adjusted returns."
    )
    x = alt.X(
        f"{IVV_DIFFERENCE}:Q", title="Ending value minus IVV monthly ($)", axis=alt.Axis(format="$,.0f")
    )
    color = alt.condition(
        alt.datum[IVV_DIFFERENCE] > 0, alt.value("#167a6a"), alt.value("#b35d36")
    )
    tooltips.append(alt.Tooltip(f"{IVV_DIFFERENCE}:Q", title="vs IVV monthly", format="+$,.2f"))
else:
    st.info("This run has no `control` / `ivv_monthly` row. Showing ending values without a benchmark.")
    x = alt.X("ending_value:Q", title="Ending value ($)", axis=alt.Axis(format="$,.0f"))
    color = alt.value("#4575a5")

scenario_pick = alt.selection_point(name="scenario_pick", fields=["scenario"], on="click", empty=False)
overview = alt.Chart(scenarios.to_pandas()).mark_bar(size=14, cursor="pointer").encode(
    x=x,
    y=alt.Y(
        "scenario:N", title=None, sort=scenario_names,
        axis=alt.Axis(labelLimit=300, labelOverlap=False),
    ),
    color=color,
    opacity=alt.condition(alt.datum.scenario == scenario, alt.value(1.0), alt.value(0.55)),
    stroke=alt.condition(alt.datum.scenario == scenario, alt.value("#1f4e79"), alt.value(None)),
    strokeWidth=alt.value(2),
    tooltip=tooltips,
).add_params(scenario_pick)
if benchmark is not None:
    zero = alt.Chart(alt.Data(values=[{IVV_DIFFERENCE: 0}])).mark_rule(color="#888").encode(x=x)
    overview = overview + zero

chart_height = max(180, 20 * len(scenario_names))
with st.container(height=min(360, chart_height + 40)):
    st.altair_chart(
        overview.properties(height=chart_height),
        width="stretch",
        on_select="rerun",
        selection_mode="scenario_pick",
        key=overview_key,
    )
st.caption(
    f"**Click a bar** or use the **Strategy / Policy** picker above (selected: **{scenario}**). "
    "Hover a bar for what the strategy and portfolio policy do."
)

with st.expander("Full comparison table (including controls)"):
    table = compared.with_columns(
        (pl.col("buy_orders") + pl.col("sell_orders")).alias("orders"),
    ).select(
        "strategy_key",
        "policy",
        "ending_value",
        IVV_DIFFERENCE,
        "money_weighted_return",
        "time_weighted_return_annualized",
        "max_drawdown",
        "average_cash_share",
        "total_fees",
        "orders",
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={
            "strategy_key": "Strategy",
            "policy": "Policy",
            "ending_value": st.column_config.NumberColumn("Ending value", format="dollar"),
            IVV_DIFFERENCE: st.column_config.NumberColumn("vs IVV monthly", format="dollar"),
            "money_weighted_return": st.column_config.NumberColumn("MWR", format="percent"),
            "time_weighted_return_annualized": st.column_config.NumberColumn("TWR (annualized)", format="percent"),
            "max_drawdown": st.column_config.NumberColumn("Max drawdown", format="percent"),
            "average_cash_share": st.column_config.NumberColumn("Avg cash share", format="percent"),
            "total_fees": st.column_config.NumberColumn("Fees", format="dollar"),
            "orders": st.column_config.NumberColumn("Orders"),
        },
    )

strategy_keys = set(scenarios["strategy_key"])
known = {f"{family}_{version}" for family in THESIS_SUMMARIES for version in ("v1", "v2")}
unknown = strategy_keys - known

selected = scenarios.filter(pl.col("scenario") == scenario).row(0, named=True)
strategy_key, policy = selected["strategy_key"], selected["policy"]
if unknown:
    st.caption(f"No short strategy summary is available for: {', '.join(sorted(unknown))}.")

st.header(f"Deep dive: {scenario}")
with st.expander("Strategy and policy definitions"):
    strategy_detail, policy_detail = st.columns(2, gap="large")
    with strategy_detail:
        st.markdown(f"### {STRATEGY_LABELS.get(strategy_key, strategy_key)}")
        family = strategy_key.removesuffix("_v1").removesuffix("_v2")
        thesis = THESIS_SUMMARIES.get(family)
        if thesis:
            st.markdown(f"_{thesis[1]}_")
        for label, detail in STRATEGY_DETAILS.get(strategy_key, {}).items():
            st.markdown(f"#### {label}")
            st.markdown(detail)
    with policy_detail:
        st.markdown(f"### {POLICY_LABELS.get(policy, policy)}")
        if policy in POLICY_SUMMARIES:
            st.markdown(f"_{POLICY_SUMMARIES[policy]}_")
        exit_rule = "thesis_break" if policy.endswith("_thesis_break") else "hold"
        new_money = policy.removesuffix(f"_{exit_rule}")
        st.markdown("#### New money")
        st.markdown(POLICY_DETAILS.get(new_money, POLICY_SUMMARIES.get(policy, policy)))
        st.markdown("#### Exits")
        st.markdown(EXIT_RULE_DETAILS.get(exit_rule, "See the saved policy definition."))
        st.caption(
            "Shared limits: USD 1,000 contributed monthly, 20 holdings maximum, 10% per-position "
            "buy limit, USD 1,000 minimum purchase, USD 15 order fee, and no trims. Top 3 policies "
            "use a USD 300 minimum purchase and a USD 1 order fee."
        )
st.subheader("Key metrics (whole run)")


def _metric(column: Any, label: str, field: str, kind: str, help_text: str | None = None) -> None:
    delta = None
    if benchmark is not None:
        delta = f"IVV monthly: {format_value(benchmark[field], kind)}"
    column.metric(label, format_value(selected[field], kind), delta=delta, delta_color="off", help=help_text)


top = st.columns(4)
_metric(top[0], "Ending value", "ending_value", "money")
_metric(top[1], "Total contributions", "total_contributions", "money")
_metric(
    top[2], "Money-weighted return", "money_weighted_return", "percent",
    "Annualized return that accounts for the timing of each monthly contribution.",
)
_metric(
    top[3], "Time-weighted return (annualized)", "time_weighted_return_annualized", "percent",
    "Annualized return that ignores the size and timing of contributions.",
)
bottom = st.columns(4)
_metric(bottom[0], "Max drawdown", "max_drawdown", "percent")
_metric(bottom[1], "Average cash share", "average_cash_share", "percent")
_metric(bottom[2], "Fees", "total_fees", "money")
bottom[3].metric(
    "Buy / sell orders",
    f"{format_value(selected['buy_orders'], 'count')} / {format_value(selected['sell_orders'], 'count')}",
    delta=(
        f"IVV monthly: {format_value(benchmark['buy_orders'], 'count')} / "
        f"{format_value(benchmark['sell_orders'], 'count')}"
        if benchmark is not None
        else None
    ),
    delta_color="off",
)
portfolio_values = _load(run_dir, "portfolio_values")
if portfolio_values is None:
    st.error("This run has no `portfolio_values.parquet`, so portfolio history cannot be displayed.")
    st.stop()

st.subheader("What happened in the portfolio")
values = value_comparison(portfolio_values, strategy_key, policy)
run_values = values.filter(pl.col("series") == SELECTED_SERIES)
if run_values.is_empty():
    st.info("No portfolio values were saved for this strategy and policy.")
    st.caption(_data.DISCLAIMER)
    st.stop()

window_key = f"simulation-window:{run_id}:{scenario}"
range_key = f"simulation-window-range:{run_id}:{scenario}"
brush_seen_key = f"simulation-window-brush:{run_id}:{scenario}"
holding_key = f"simulation-holding:{run_id}:{scenario}"
# Read both chart selections from the previous interaction before drawing, so the value chart's
# markers can follow the holding picked in the donut that is drawn below it.
first_date, last_date = run_values["date"].min(), run_values["date"].max()
window_state = st.session_state.get(window_key) or {}
brush_window = selection_window(window_state.get("selection") or {}, first_date, last_date)
# The window is shared by the chart brush and the date slider: whichever changed last wins.
if st.session_state.get(brush_seen_key) != brush_window:
    st.session_state[brush_seen_key] = brush_window
    st.session_state[range_key] = brush_window
window_start, window_end = st.session_state.get(range_key, (first_date, last_date))

positions_path = run_dir / "positions.parquet"
if positions_path.exists():
    positions = _read_positions(str(positions_path), positions_path.stat().st_mtime, strategy_key, policy)
else:
    positions = pl.DataFrame(schema={
        "strategy_key": pl.String, "policy": pl.String, "date": pl.Date, "ticker": pl.String,
        "shares": pl.Float64, "close": pl.Float64, "value": pl.Float64, "weight": pl.Float64,
    })
allocation = allocation_on(positions, portfolio_values, strategy_key, policy, window_end)
picked_labels = [
    label
    for label in point_selection(st.session_state.get(holding_key), "holding", "label")
    if label in allocation["label"].to_list()
]
picked_tickers = [label for label in picked_labels if label != CASH_LABEL] or None
orders = _load(run_dir, "orders")

date_axis = alt.X("date:T", title="Date")
whole_run = (window_start, window_end) == (first_date, last_date)
window_brush = alt.selection_interval(
    name="window",
    encodings=["x"],
    value=None if whole_run else {"x": [_vega_date(window_start), _vega_date(window_end)]},
    mark=alt.BrushConfig(fill=BRUSH_COLOR, fillOpacity=0.08, stroke=BRUSH_COLOR, strokeOpacity=0.7),
)
cash_area = alt.Chart(cash_share_series(portfolio_values, strategy_key, policy).to_pandas()).mark_area(
    opacity=0.3, color=CASH_COLOR, line=alt.LineConfig(color=CASH_COLOR, strokeWidth=1),
).encode(
    x=date_axis,
    y=alt.Y(
        "cash_share:Q",
        title="Cash share (green)",
        scale=alt.Scale(domain=[0, 1]),
        axis=alt.Axis(format="%", orient="right", titleColor=CASH_COLOR, labelColor=CASH_COLOR),
    ),
    tooltip=[
        alt.Tooltip("date:T", title="Date"),
        alt.Tooltip("cash_share:Q", title="Cash share", format=".1%"),
    ],
)
value_lines = alt.Chart(values.to_pandas()).mark_line().encode(
    x=date_axis,
    y=alt.Y("value:Q", title="Total value ($)", axis=alt.Axis(format="$,.0f")),
    color=alt.Color(
        "series:N",
        title="Series",
        scale=alt.Scale(domain=list(SERIES_COLORS), range=list(SERIES_COLORS.values())),
        legend=alt.Legend(orient="top"),
    ),
    strokeDash=alt.StrokeDash(
        "series:N",
        scale=alt.Scale(domain=list(SERIES_COLORS), range=[[1, 0], [6, 3], [2, 2]]),
        legend=None,
    ),
    strokeWidth=alt.condition(
        alt.datum.series == SELECTED_SERIES, alt.value(2.5), alt.value(1.5)
    ),
    tooltip=[
        alt.Tooltip("date:T", title="Date"),
        alt.Tooltip("series:N", title="Series"),
        alt.Tooltip("value:Q", title="Value", format="$,.0f"),
    ],
).add_params(window_brush)
markers = (
    action_markers(orders, portfolio_values, strategy_key, policy, picked_tickers)
    if orders is not None
    else pl.DataFrame(schema={
        "date": pl.Date, "ticker": pl.String, "side": pl.String, "gross_amount": pl.Float64,
        "reason": pl.String, "value": pl.Float64,
    })
)
action_layer = alt.Chart(markers.to_pandas()).mark_point(filled=True, size=70, opacity=0.9).encode(
    x=date_axis,
    y=alt.Y("value:Q"),
    shape=alt.Shape(
        "side:N",
        title="Action",
        scale=alt.Scale(domain=ACTION_SIDES, range=["triangle-up", "triangle-down", "cross"]),
        legend=alt.Legend(orient="top", symbolSize=90),
    ),
    color=alt.Color(
        "side:N",
        title="Action",
        scale=alt.Scale(domain=ACTION_SIDES, range=["#1b5e20", "#c0392b", "#555555"]),
        legend=alt.Legend(orient="top", symbolSize=90),
    ),
    stroke=alt.value("white"),
    strokeWidth=alt.value(0.8),
    tooltip=[
        alt.Tooltip("date:T", title="Executed"),
        alt.Tooltip("ticker:N", title="Ticker"),
        alt.Tooltip("side:N", title="Side"),
        alt.Tooltip("gross_amount:Q", title="Amount", format="$,.0f"),
        alt.Tooltip("reason:N", title="Reason"),
    ],
)
value_chart = alt.layer(
    cash_area,
    alt.layer(value_lines, action_layer).resolve_scale(color="independent", shape="independent"),
).resolve_scale(y="independent")
st.altair_chart(
    value_chart.properties(height=380),
    width="stretch",
    on_select="rerun",
    selection_mode="window",
    key=window_key,
)
if first_date < last_date:
    st.slider(
        "Time window",
        min_value=first_date,
        max_value=last_date,
        format="YYYY-MM-DD",
        key=range_key,
        help="Set the window precisely. Dragging on the chart updates this slider and vice versa.",
    )
marker_scope = f"for **{', '.join(picked_labels)}**" if picked_tickers else "for all holdings"
if whole_run:
    st.caption(
        f"Showing the whole run; markers are filled orders {marker_scope}. **Drag across the "
        "chart** or use the slider to inspect a time window; the figures, holdings and actions "
        "below follow it. Drag inside the window to move it, scroll over it to resize it, "
        "double-click the chart to reset. Green is the share held as cash (right axis). Values "
        "are pre-tax and include fees."
    )
else:
    st.caption(
        f"Window **{window_start} to {window_end}**; markers are filled orders {marker_scope}. "
        "Drag inside the window to move it, scroll over it or use the slider to resize it, "
        "double-click the chart to reset. Green is the share held as cash (right axis)."
    )

change = window_change(portfolio_values, strategy_key, policy, window_start, window_end)
benchmark_change = window_change(
    portfolio_values, CONTROL_STRATEGY, BENCHMARK_POLICY, window_start, window_end
)
if change is not None:
    window_metrics = st.columns(4)
    for column, label, field, help_text in (
        (window_metrics[0], f"Value on {change['start_date']}", "start_value", None),
        (window_metrics[1], f"Value on {change['end_date']}", "end_value", None),
        (window_metrics[2], "Contributions added", "contributions",
         "Money contributed after the first day of the window."),
        (window_metrics[3], "Market gain", "market_gain",
         "Change in value not explained by contributions: investment gains and losses after fees."),
    ):
        column.metric(
            label,
            format_value(change[field], "money"),
            delta=(
                f"IVV monthly: {format_value(benchmark_change[field], 'money')}"
                if benchmark_change is not None
                else None
            ),
            delta_color="off",
            help=help_text,
        )

holdings_column, actions_column = st.columns([2, 3], gap="large")
with holdings_column:
    if allocation.is_empty():
        st.info("Nothing was held at the end of this window.")
    else:
        as_of = allocation["date"][0]
        st.markdown(f"**Holdings on {as_of}**")
        st.altair_chart(
            _allocation_chart(allocation),
            width="stretch",
            on_select="rerun",
            selection_mode="holding",
            key=holding_key,
        )
        holdings = holdings_on(positions, strategy_key, policy, as_of)
        with st.expander(f"All {holdings.height} holdings"):
            st.dataframe(
                holdings.drop("date"),
                hide_index=True,
                width="stretch",
                column_config={
                    "ticker": "Ticker",
                    "shares": st.column_config.NumberColumn("Shares", format="localized"),
                    "close": st.column_config.NumberColumn("Close", format="dollar"),
                    "value": st.column_config.NumberColumn("Value", format="dollar"),
                    "weight": st.column_config.NumberColumn("Weight", format="percent"),
                },
            )
        if positions_path.exists():
            st.caption(
                "Click a slice to show only its orders here and on the chart (Shift-click to add "
                "more); click empty space beside the donut to clear."
            )
        else:
            st.caption("This run has no `positions.parquet`, so only cash is shown.")

with actions_column:
    picked_title = f" — {', '.join(picked_labels)}" if picked_tickers else ""
    st.markdown(f"**Actions {window_start} to {window_end}{picked_title}**")
    if orders is None:
        st.info("No orders were saved for this run.")
    else:
        sides = sorted(orders["side"].drop_nulls().unique().to_list())
        chosen_sides = st.multiselect("Side", sides, default=sides, key=f"simulation-sides:{run_id}")
        trades = trade_log(
            orders, strategy_key, policy, chosen_sides, window_start, window_end, picked_tickers
        )
        if trades.is_empty():
            st.info("No orders in this window match the selected holding and sides.")
        else:
            st.dataframe(
                trades,
                hide_index=True,
                width="stretch",
                height=420,
                column_order=[
                    "execution_date", "ticker", "side", "gross_amount", "reason", "quantity",
                    "price", "fee", "decision_date", "status",
                ],
                column_config={
                    "execution_date": st.column_config.DateColumn("Executed", format="YYYY-MM-DD"),
                    "decision_date": st.column_config.DateColumn("Decided", format="YYYY-MM-DD"),
                    "ticker": "Ticker",
                    "side": "Side",
                    "status": "Status",
                    "quantity": st.column_config.NumberColumn("Quantity", format="localized"),
                    "price": st.column_config.NumberColumn("Price", format="dollar"),
                    "gross_amount": st.column_config.NumberColumn("Amount", format="dollar"),
                    "fee": st.column_config.NumberColumn("Fee", format="dollar"),
                    "reason": st.column_config.TextColumn("Reason", width="large"),
                },
            )
        st.caption(f"{trades.height:,} orders. The reason is the strategy's decision for each trade.")

st.caption(_data.DISCLAIMER)
