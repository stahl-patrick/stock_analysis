from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import altair as alt
import polars as pl
import streamlit as st

import _data
from stock_analysis.dashboard.build_company_timeseries import build_company_timeseries
from stock_analysis.dashboard.company_sector_percentiles import company_sector_percentiles
from stock_analysis.dashboard.format_values import format_value
from stock_analysis.watchlist.score_watchlist_strategies import RED_FLAG_COLUMNS

st.set_page_config(page_title="Company analysis", layout="wide")

# Red-flag thresholds are literals in the feature modules (no exported constants); keep in sync.
SLOAN_LIMIT = 0.10  # red_flag_sloan_accruals.py: |accruals| > 0.10
ALTMAN_DISTRESS, ALTMAN_SAFE = 1.1, 2.6  # red_flag_altman_z_score.py: zones
BENEISH_LIMIT = -1.78  # red_flag_beneish_m_score.py: M > -1.78
RULE_OF_40 = 40  # add_rule_of_40.py: >= 40 is healthy
RED_FLAG_RULES = {
    "sloan_accruals_flag": "Sloan accruals: |TTM net income − TTM operating cash flow| > 10% of average assets",
    "cfo_ni_divergence_flag": "CFO/NI divergence: net income exceeded operating cash flow in ≥ 6 of the last 8 quarters",
    "dso_trend_flag": "DSO trend: days sales outstanding rising YoY while TTM revenue growth ≤ 5%",
    "beneish_m_score_flag": "Beneish M-score above −1.78 (elevated manipulation risk)",
    "altman_z_score_flag": "Altman Z'' below 1.1 (distress zone)",
    "goodwill_impairment_flag_3y": "Goodwill impairment recorded in the trailing 3 years",
    "inventory_revenue_divergence_flag": "Inventory growth exceeds TTM revenue growth by > 10 pp YoY",
}
RANGES = {"3 years": 3, "5 years": 5, "10 years": 10, "All": None}
PERIOD_GAP_DAYS = 120
MAX_FILING_LAG_DAYS = 120  # 10-K/10-Q deadlines plus NT extensions are at most ~105 days

# One color per concept, reused by every chart.
COLORS = {
    "Revenue (quarter)": "#9ecae1",
    "Revenue TTM": "#1f77b4",
    "Net income TTM": "#2ca02c",
    "Operating cash flow TTM": "#8c564b",
    "FCF TTM": "#9467bd",
    "Gross margin": "#1f77b4",
    "Operating margin": "#ff7f0e",
    "Net margin": "#2ca02c",
    "FCF margin": "#9467bd",
    "Revenue growth YoY": "#1f77b4",
    "Revenue acceleration": "#6baed6",
    "Rule of 40": "#17becf",
    "ROA TTM": "#2ca02c",
    "Gross profitability": "#1f77b4",
    "Piotroski F-score": "#7f7f7f",
    "Sloan accruals": "#8c564b",
    "Total assets": "#1f77b4",
    "Total liabilities": "#d62728",
    "Stockholders' equity": "#2ca02c",
    "Long-term debt": "#7f7f7f",
    "Current ratio": "#17becf",
    "Liabilities / equity": "#d62728",
    "Debt / equity": "#7f7f7f",
    "Altman Z''": "#1f77b4",
    "Beneish M": "#ff7f0e",
    "DSO (days)": "#8c564b",
    "Adjusted close": "#1f77b4",
    "200-day moving average": "#ff7f0e",
    "Market cap": "#1f77b4",
    "FCF yield": "#9467bd",
}
FLAG_COLOR = "#d62728"
AXIS_FORMATS = {"money": "$.3~s", "price": "$,.0f", "percent": ".0%", "ratio": ".2f", "count": "d", "number": ".0f"}
TOOLTIP_FORMATS = {"money": "$.4~s", "price": "$,.2f", "percent": ".1%", "ratio": ".2f", "count": "d", "number": ".1f"}


def _data_version(*names: str) -> tuple[float, ...]:
    return tuple(_data._mtime(name) for name in names)


@st.cache_data(show_spinner=False, max_entries=64)
def _company_timeseries(cik: str, version: tuple[float, ...]) -> pl.DataFrame:
    return build_company_timeseries(
        cik,
        _data.load_table("basics"),
        _data.load_table("quality"),
        _data.load_table("red_flags"),
        _data.load_table("market_quarterly"),
    )


@st.cache_data(show_spinner=False, max_entries=64)
def _sector_percentiles(cik: str, version: tuple[float, ...]) -> pl.DataFrame:
    return company_sector_percentiles(cik, _data.load_table("quality"), _data.load_table("companies"))


@st.cache_data(show_spinner=False, max_entries=64)
def _adjusted_prices(cik: str, version: tuple[float, ...]) -> pl.DataFrame:
    path = _data.DATA_DIR / _data.TABLES["daily_prices"]
    columns = ["ticker", "trade_date", "close", "moving_average_200d", "source"]
    if not path.exists():
        return pl.DataFrame(schema={c: pl.String for c in columns})
    # daily_prices holds every company's history (~16M rows); read only this company's rows.
    company = (
        pl.scan_parquet(path)
        .filter((pl.col("cik") == cik) & (pl.col("adjustment") == "all") & pl.col("is_primary_series"))
        .select(columns)
        .collect()
    )
    if company.is_empty():
        return company
    # Never splice providers: keep the single source with the most observations.
    source = company.group_by("source").len().sort(["len", "source"], descending=[True, False])
    return company.filter(pl.col("source") == source["source"][0]).sort("trade_date")


def _with_period_gaps(frame: pl.DataFrame) -> pl.DataFrame:
    """Insert an all-null row inside missing quarters so lines break instead of bridging them."""
    gaps = frame.filter(
        (pl.col("period_end") - pl.col("period_end").shift(1)).dt.total_days() > PERIOD_GAP_DAYS
    ).select("cik", (pl.col("period_end") - pl.duration(days=45)).alias("period_end"))
    return pl.concat([frame, gaps], how="diagonal").sort("period_end")


def _value_chart(
    frame: pl.DataFrame,
    series: dict[str, str],
    kind: str,
    *,
    x: str = "period_end",
    rules: Sequence[tuple[float, str]] = (),
    flag: tuple[str, str] | None = None,
    bars: dict[str, str] | None = None,
    points: bool = True,
    y_domain: list[float] | None = None,
) -> alt.LayerChart:
    """Line chart of `series` (column -> label); nulls break the lines rather than drop to zero."""
    bars = bars or {}
    index = [x, *[c for c in ("period_end", "fiscal_period") if c in frame.columns and c != x]]
    long = (
        frame.select(*index, *bars, *series)
        .unpivot(index=index, on=[*bars, *series], variable_name="series", value_name="value")
        .with_columns(pl.col("series").replace_strict({**bars, **series}))
    )
    labels = [*bars.values(), *series.values()]
    color = alt.Color(
        "series:N",
        scale=alt.Scale(domain=labels, range=[COLORS[label] for label in labels]),
        legend=alt.Legend(title=None, orient="bottom"),
    )
    label_expr = "replace(datum.label, 'G', 'B')" if kind == "money" else "datum.label"
    y = alt.Y(
        "value:Q",
        title=None,
        axis=alt.Axis(format=AXIS_FORMATS[kind], labelExpr=label_expr),
        scale=alt.Scale(domain=y_domain) if y_domain else alt.Scale(zero=kind != "price"),
    )
    tooltip = [
        alt.Tooltip(f"{x}:T", title="Date" if x != "period_end" else "Period end", format="%Y-%m-%d"),
        *([alt.Tooltip("fiscal_period:N", title="Fiscal period")] if "fiscal_period" in index else []),
        alt.Tooltip("series:N", title="Metric"),
        alt.Tooltip("display:N", title="Value"),
    ]
    base = alt.Chart(long).transform_calculate(
        display=f"isValid(datum.value) ? replace(format(datum.value, '{TOOLTIP_FORMATS[kind]}'), 'G', 'B') : '—'"
    )
    x_encoding = alt.X(f"{x}:T", title=None, axis=alt.Axis(format="%b %Y", labelOverlap=True))
    layers: list[alt.Chart] = []
    if bars:
        layers.append(
            base.transform_filter(alt.FieldOneOfPredicate(field="series", oneOf=list(bars.values())))
            .mark_bar(opacity=0.7)
            .encode(x=x_encoding, y=y, color=color, tooltip=tooltip)
        )
    layers.append(
        base.transform_filter(alt.FieldOneOfPredicate(field="series", oneOf=list(series.values())))
        .mark_line(point=points, invalid="break-paths-show-domains")
        .encode(x=x_encoding, y=y, color=color, tooltip=tooltip)
    )
    if rules:
        rule_frame = pl.DataFrame({"y": [r[0] for r in rules], "rule": [r[1] for r in rules]})
        layers.append(
            alt.Chart(rule_frame)
            .mark_rule(strokeDash=[5, 4], color=FLAG_COLOR, opacity=0.7)
            .encode(y="y:Q", tooltip=alt.Tooltip("rule:N", title="Threshold"))
        )
    if flag:
        flag_column, value_column = flag
        flagged = frame.filter(pl.col(flag_column).fill_null(False)).select(
            *index, pl.col(value_column).alias("value")
        )
        if not flagged.is_empty():
            layers.append(
                alt.Chart(flagged)
                .mark_point(shape="diamond", size=110, filled=True, color=FLAG_COLOR)
                .encode(
                    x=x_encoding,
                    y="value:Q",
                    tooltip=[
                        alt.Tooltip(f"{x}:T", title="Flagged period", format="%Y-%m-%d"),
                        alt.Tooltip("value:Q", format=TOOLTIP_FORMATS[kind], title="Value"),
                    ],
                )
            )
    return alt.layer(*layers).properties(height=280)


def _show(chart: alt.LayerChart) -> None:
    st.altair_chart(chart, width="stretch")


def _has_values(frame: pl.DataFrame, *columns: str) -> bool:
    return any(frame[c].is_not_null().any() for c in columns if c in frame.columns)


def _growth_delta(value: float | None) -> str | None:
    return None if value is None else f"{value:+.1%} YoY"


def _point_delta(current: float | None, prior: float | None) -> str | None:
    if current is None or prior is None:
        return None
    return f"{(current - prior) * 100:+.1f} pp YoY"


# --- Header ---------------------------------------------------------------------------
company = _data.select_company()
cik = company["cik"]
for table in ("basics", "quality", "red_flags"):
    _data.require_table(table)
timeseries = _company_timeseries(
    cik, _data_version("basics", "quality", "red_flags", "market_quarterly")
)
if timeseries.is_empty():
    st.warning("No standardized fundamentals are available for this company.")
    st.stop()

latest = timeseries.row(-1, named=True)
prior_rows = timeseries.filter(pl.col("period_end") == latest["period_end_prior_year"])
prior = prior_rows.row(0, named=True) if not prior_rows.is_empty() else {}

companies = _data.load_table("companies")
sic_description = None
if companies is not None:
    match = companies.filter(pl.col("cik") == cik)
    sic_description = match["sic_description"][0] if not match.is_empty() else None

st.title(f"{company['name']} ({company['ticker'] or cik})")
st.caption(
    " · ".join(
        part
        for part in (
            f"CIK {cik}",
            f"Sector: {company['sector'] or 'Unknown'}",
            sic_description,
            f"Latest fiscal period {latest['fiscal_period']} (period end {latest['period_end']}, "
            f"{latest['form']} filed {latest['filing_date']})",
        )
        if part
    )
)

watchlist = _data.load_table("watchlist")
if watchlist is not None:
    for row in watchlist.filter(pl.col("cik") == cik).sort("strategy").iter_rows(named=True):
        st.success(
            f"**On the {row['strategy'].upper()} watchlist** — rank #{row['score_rank']} "
            f"(score {row['watchlist_score']:.2f}, as of {row['strategy_date']}). {row['reason']}"
        )

flag_rows = timeseries.filter(pl.any_horizontal(pl.col(RED_FLAG_COLUMNS).is_not_null()))
if flag_rows.is_empty():
    st.info("No red-flag history is available for this company yet.")
else:
    flags_latest = flag_rows.row(-1, named=True)
    active = [RED_FLAG_RULES[c] for c in RED_FLAG_COLUMNS if flags_latest[c]]
    not_applicable = [c.removesuffix("_flag") for c in RED_FLAG_COLUMNS if flags_latest[c] is None]
    as_of = f"period ending {flags_latest['period_end']}"
    if active:
        st.warning(
            f"**{len(active)} red flag(s) active** at the {as_of}:\n"
            + "\n".join(f"- {rule}" for rule in active)
        )
    else:
        st.success(
            f"No red flags active at the {as_of}. A clear flag can also mean missing inputs."
        )
    if not_applicable:
        st.caption(
            "Not applicable for this company (sector-gated): " + ", ".join(not_applicable) + "."
        )

# --- KPIs -----------------------------------------------------------------------------
st.subheader(f"Latest period vs one year earlier ({latest['period_end_prior_year'] or 'n/a'})")
kpis = [*st.columns(3), *st.columns(3)]
kpis[0].metric(
    "Revenue TTM",
    format_value(latest["revenue_ttm"], "money"),
    _growth_delta(latest["revenue_ttm_yoy"]),
)
kpis[1].metric(
    "Net income TTM",
    format_value(latest["net_income_ttm"], "money"),
    _growth_delta(latest["net_income_ttm_yoy"]),
)
kpis[2].metric(
    "Free cash flow TTM",
    format_value(latest["fcf_ttm"], "money"),
    _growth_delta(latest["fcf_ttm_yoy"]),
    help="Operating cash flow − capex, trailing four quarters. Growth uses |prior| as base.",
)
kpis[3].metric(
    "Gross margin TTM",
    format_value(latest["gross_margin_ttm"], "percent"),
    _point_delta(latest["gross_margin_ttm"], prior.get("gross_margin_ttm")),
)
kpis[4].metric(
    "ROA TTM",
    format_value(latest["roa_ttm"], "percent"),
    _point_delta(latest["roa_ttm"], prior.get("roa_ttm")),
    help="TTM net income / average total assets of the last four quarters.",
)
piotroski_delta = (
    None
    if latest["piotroski_f_score"] is None or prior.get("piotroski_f_score") is None
    else f"{latest['piotroski_f_score'] - prior['piotroski_f_score']:+d} YoY"
)
kpis[5].metric(
    "Piotroski F-score",
    format_value(latest["piotroski_f_score"], "count") + " / 9"
    if latest["piotroski_f_score"] is not None
    else "—",
    piotroski_delta,
    help="TTM adaptation of the 9 Piotroski tests; missing inputs count as not met.",
)

percentiles = _sector_percentiles(cik, _data_version("quality", "companies"))
if not percentiles.is_empty():
    labels = {
        "gross_profitability": ("Gross profitability", "percent"),
        "fcf_margin": ("FCF margin", "percent"),
        "piotroski_f_score": ("Piotroski F-score", "count"),
        "roa_ttm": ("ROA TTM", "percent"),
        "revenue_acceleration": ("Revenue acceleration", "percent"),
        "revenue_trend_rolling_12_months": ("Revenue growth YoY (TTM)", "percent"),
    }
    with st.expander(
        f"Sector percentiles — {percentiles['sector'][0]}, period ending {percentiles['period_end'][0]}"
    ):
        st.dataframe(
            percentiles.select(
                pl.col("metric").replace_strict({k: v[0] for k, v in labels.items()}, default=pl.col("metric")).alias("Metric"),
                pl.struct("metric", "value")
                .map_elements(
                    lambda r: format_value(r["value"], labels.get(r["metric"], ("", "number"))[1]),
                    return_dtype=pl.String,
                )
                .alias("Value"),
                pl.col("percentile").alias("Sector percentile"),
                pl.col("peer_count").alias("Peers with value"),
            ),
            hide_index=True,
            column_config={
                "Sector percentile": st.column_config.ProgressColumn(
                    format="percent", min_value=0.0, max_value=1.0
                )
            },
        )
        st.caption(
            "Each company's latest quarter, peers in the same sector that filed within a year "
            "of this company's latest period. Higher is better; a blank percentile means the "
            "metric is missing. The watchlist additionally applies price/size/liquidity filters."
        )

# --- Time range -----------------------------------------------------------------------
st.divider()
range_label = st.radio("Time range", list(RANGES), index=1, horizontal=True)
years = RANGES[range_label]
end = latest["period_end"]
start: date = (
    pl.Series([end]).dt.offset_by(f"-{years}y")[0] if years else timeseries["period_end"].min()
)
view = _with_period_gaps(timeseries.filter(pl.col("period_end") >= start))
missing_quarters = view.height - timeseries.filter(pl.col("period_end") >= start).height
if missing_quarters:
    st.caption(
        f"{missing_quarters} gap(s) in the quarterly history fall in this range; lines break there. "
        "TTM values next to a gap may span more than twelve months."
    )

# (a) Revenue & earnings
st.subheader("Revenue and earnings")
st.caption(
    "Bars are single-quarter revenue (seasonality shows here); lines are trailing-twelve-month "
    "totals, which smooth seasonality. Look for TTM revenue and net income rising together."
)
_show(
    _value_chart(
        view,
        {"revenue_ttm": "Revenue TTM", "net_income_ttm": "Net income TTM"},
        "money",
        bars={"revenue": "Revenue (quarter)"},
    )
)

left, right = st.columns(2)
with left:
    # (b) Margins
    st.subheader("Margins (TTM)")
    st.caption(
        "Stable or widening margins suggest pricing power and cost control; a falling gross "
        "margin while revenue grows can mean growth is being bought."
    )
    _show(
        _value_chart(
            view,
            {
                "gross_margin_ttm": "Gross margin",
                "operating_margin_ttm": "Operating margin",
                "net_margin_ttm": "Net margin",
                "fcf_margin": "FCF margin",
            },
            "percent",
            rules=[(0.0, "Zero")],
        )
    )
with right:
    # (c) Growth
    st.subheader("Growth")
    st.caption(
        "TTM revenue growth vs the same quarter a year earlier; acceleration is the change in "
        "that growth rate from the prior quarter (positive = speeding up)."
    )
    _show(
        _value_chart(
            view,
            {
                "revenue_trend_rolling_12_months": "Revenue growth YoY",
                "revenue_acceleration": "Revenue acceleration",
            },
            "percent",
            rules=[(0.0, "Zero")],
        )
    )

left, right = st.columns(2)
with left:
    st.caption(
        "Rule of 40 = TTM revenue growth % + TTM operating margin % (GAAP, so it differs from "
        "headline non-GAAP figures). At or above 40 is considered healthy for growth companies."
    )
    _show(
        _value_chart(
            view,
            {"rule_of_40": "Rule of 40"},
            "number",
            rules=[(RULE_OF_40, "Rule of 40 threshold")],
        )
    )
with right:
    # (d) Quality
    st.subheader("Quality")
    st.caption(
        "ROA = TTM net income / average assets; gross profitability = TTM gross profit / "
        "average assets (Novy-Marx). Higher and steadier is better."
    )
    _show(
        _value_chart(
            view,
            {"roa_ttm": "ROA TTM", "gross_profitability": "Gross profitability"},
            "percent",
            rules=[(0.0, "Zero")],
        )
    )

st.caption(
    "Piotroski F-score (0–9) each quarter: 8–9 is strong, 0–2 weak. Missing inputs count as "
    "'not met', so a low score can partly reflect missing data."
)
_show(
    _value_chart(
        view,
        {"piotroski_f_score": "Piotroski F-score"},
        "count",
        y_domain=[0, 9],
    )
)

# (e) Cash vs earnings
left, right = st.columns(2)
with left:
    st.subheader("Cash vs earnings")
    st.caption(
        "Operating cash flow should track or exceed net income. Earnings persistently above "
        "cash flow are lower quality and can reverse."
    )
    _show(
        _value_chart(
            view,
            {
                "operating_cash_flow_ttm": "Operating cash flow TTM",
                "net_income_ttm": "Net income TTM",
                "fcf_ttm": "FCF TTM",
            },
            "money",
        )
    )
with right:
    st.subheader("Sloan accruals")
    if _has_values(view, "sloan_accruals"):
        st.caption(
            f"(TTM net income − TTM operating cash flow) / average assets. Beyond ±{SLOAN_LIMIT:.0%} "
            "(dashed lines) is flagged; red diamonds mark flagged quarters."
        )
        _show(
            _value_chart(
                view,
                {"sloan_accruals": "Sloan accruals"},
                "percent",
                rules=[(SLOAN_LIMIT, "Flag above +10%"), (-SLOAN_LIMIT, "Flag below −10%")],
                flag=("sloan_accruals_flag", "sloan_accruals"),
            )
        )
    else:
        st.info("Sloan accruals are not available (not computed for financial companies or missing inputs).")

# (f) Balance sheet
st.subheader("Balance sheet")
left, right = st.columns(2)
with left:
    st.caption(
        "Quarter-end balances. Watch liabilities growing faster than assets, or equity "
        "shrinking (buybacks can also reduce equity)."
    )
    _show(
        _value_chart(
            view,
            {
                "total_assets": "Total assets",
                "total_liabilities": "Total liabilities",
                "stockholders_equity": "Stockholders' equity",
                "long_term_debt": "Long-term debt",
            },
            "money",
        )
    )
with right:
    st.caption(
        "Current ratio = current assets / current liabilities (below 1 means short-term "
        "obligations exceed liquid assets). Leverage ratios are blank when equity is zero or negative."
    )
    _show(
        _value_chart(
            view,
            {
                "current_ratio": "Current ratio",
                "liabilities_to_equity": "Liabilities / equity",
                "debt_to_equity": "Debt / equity",
            },
            "ratio",
            rules=[(1.0, "Ratio of 1")],
        )
    )

# (g) Risk scores
st.subheader("Risk scores")
if _has_values(view, "altman_z_double_prime_score", "beneish_m_score", "dso"):
    left, middle, right = st.columns(3)
    with left:
        st.caption(
            f"Altman Z'' (book-value variant): below {ALTMAN_DISTRESS} is the distress zone "
            f"(flagged, red diamonds), {ALTMAN_DISTRESS}–{ALTMAN_SAFE} grey, above {ALTMAN_SAFE} safe."
        )
        _show(
            _value_chart(
                view,
                {"altman_z_double_prime_score": "Altman Z''"},
                "ratio",
                rules=[(ALTMAN_DISTRESS, "Distress below 1.1"), (ALTMAN_SAFE, "Safe above 2.6")],
                flag=("altman_z_score_flag", "altman_z_double_prime_score"),
            )
        )
    with middle:
        st.caption(
            f"Beneish M-score: above {BENEISH_LIMIT} flags elevated earnings-manipulation risk. "
            "Blank when SG&A is not reported. High false-positive rate by design."
        )
        _show(
            _value_chart(
                view,
                {"beneish_m_score": "Beneish M"},
                "ratio",
                rules=[(BENEISH_LIMIT, "Flag above −1.78")],
                flag=("beneish_m_score_flag", "beneish_m_score"),
            )
        )
    with right:
        st.caption(
            "Days sales outstanding vs TTM revenue. Flagged (red) when DSO rises YoY while "
            "TTM revenue growth is 5% or less — possible collection or channel-stuffing issues."
        )
        _show(
            _value_chart(view, {"dso": "DSO (days)"}, "number", flag=("dso_trend_flag", "dso"))
        )
else:
    st.info(
        "Altman Z'', Beneish M and DSO are not computed for financial companies "
        "(SIC 6000–6999), or their inputs are missing for this company."
    )

# (h) Market
st.subheader("Market")
prices = _adjusted_prices(cik, _data_version("daily_prices"))
if prices.is_empty():
    st.info(
        "No daily prices are available for this company. Prices cover the primary ticker of "
        "each company with fundamentals on US exchanges; OTC-only listings have none."
    )
else:
    price_view = prices.filter(pl.col("trade_date") >= start)
    st.caption(
        f"{prices['ticker'][0]} split/dividend-adjusted daily close with its 200-day moving "
        f"average, source `{prices['source'][0]}` from {prices['trade_date'].min()} "
        "(Alpaca SIP, all US exchanges; history begins in 2016)."
    )
    _show(
        _value_chart(
            price_view,
            {"close": "Adjusted close", "moving_average_200d": "200-day moving average"},
            "price",
            x="trade_date",
            points=False,
        )
    )
priced = view.filter(pl.col("market_cap").is_not_null() | pl.col("fcf_yield").is_not_null())
if not priced.is_empty():
    # Quarters filed before XBRL tagging or a listing carry a later report's filing date, so
    # their "filing-date" price is from much later; show only timely rows.
    market_view = priced.filter(
        (pl.col("filing_date") - pl.col("period_end")).dt.total_days() <= MAX_FILING_LAG_DAYS
    ).sort("trade_date")
    st.caption(
        f"Valuation at filing dates: {market_view.height} of {priced.height} priced quarters in "
        f"range were filed within {MAX_FILING_LAG_DAYS} days of period end. The others are "
        "omitted because they were first reported in a later filing (for example before the "
        "company tagged XBRL data or went public), so their price would come from a later date."
    )
    if not market_view.is_empty():
        left, right = st.columns(2)
        with left:
            st.caption(
                "Market cap = close on the last trading day on or before the filing date × "
                "period-end shares outstanding. The market table uses adjusted closes, so values "
                "before a split or dividends can be misstated."
            )
            _show(_value_chart(market_view, {"market_cap": "Market cap"}, "money", x="trade_date"))
        with right:
            st.caption(
                "FCF yield = TTM free cash flow / market cap at the filing date. Higher means "
                "cheaper relative to cash generation."
            )
            _show(
                _value_chart(
                    market_view, {"fcf_yield": "FCF yield"}, "percent", x="trade_date", rules=[(0.0, "Zero")]
                )
            )

st.divider()
st.caption(
    "All flow metrics are trailing twelve months from discrete quarters reported in 10-K/10-Q "
    "XBRL; balance-sheet values are at quarter end. Missing values are shown as gaps, never "
    "as zero. Filing dates are when each quarter was first available in a 10-K/10-Q; values "
    "are the latest reported and may include later restatements."
)
st.caption(_data.DISCLAIMER)
