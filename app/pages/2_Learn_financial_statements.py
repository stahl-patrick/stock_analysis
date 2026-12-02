from __future__ import annotations

import math
from datetime import date
from html import escape
from typing import Any

import polars as pl
import streamlit as st

import _data
from stock_analysis.dashboard.build_financial_statements import (
    FLOW_COLUMNS,
    STATEMENT_TITLES,
    build_financial_statements,
)
from stock_analysis.dashboard.financial_glossary import (
    FLOW_NOTE,
    GLOSSARY,
    INSTANT_NOTE,
    PROVENANCE_NOTE,
    TAG_SELECTION_NOTE,
)
from stock_analysis.dashboard.format_values import format_value

st.set_page_config(page_title="Learn: financial statements", layout="wide")
st.title("Learn: financial statements")
st.markdown(
    "Pick a company you know and read its income statement, balance sheet and cash-flow "
    "statement. **Hover over (or tab to) any line name or number** to see what it means, where "
    "the number comes from and how analysts use it. These are the project's *standardized "
    "subset* of about twenty items taken from the SEC's XBRL data, laid out like the real "
    "documents — not the full statement as filed, so many lines of the original are combined "
    "into the *implied* lines (marked **calc**) that are calculated here."
)

# Overlays are pure CSS (hover/focus) because st.html ignores JavaScript by default. They open
# left/up near the table edges; no overflow wrapper is used because it would clip them.
_CSS = """
<style>
.fs-doc { font-family: Georgia, 'Times New Roman', serif; color: inherit; margin: 0.25rem 0 1rem; }
.fs-head { text-align: center; margin-bottom: 0.5rem; }
.fs-company { font-size: 1.05rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.03em; }
.fs-title { font-size: 1.15rem; font-weight: 700; }
.fs-sub { font-size: 0.85rem; opacity: 0.75; }
.fs-table { border-collapse: collapse; width: 100%; font-size: 0.85rem; font-variant-numeric: tabular-nums; }
.fs-table th, .fs-table td { padding: 0.22rem 0.4rem; border: none; vertical-align: top; }
.fs-table thead th { text-align: right; border-bottom: 1.5px solid currentColor; font-weight: 700; white-space: nowrap; }
.fs-table thead th.fs-label-h { text-align: left; }
.fs-period-date { display: block; font-weight: 400; font-size: 0.75rem; opacity: 0.75; }
.fs-table tbody th { text-align: left; font-weight: 400; min-width: 12rem; }
.fs-table td { text-align: right; white-space: nowrap; }
.fs-section td { font-weight: 700; padding-top: 0.6rem; text-transform: uppercase; font-size: 0.8rem; letter-spacing: 0.04em; }
.fs-indent-1 { padding-left: 1.4rem !important; }
.fs-indent-2 { padding-left: 2.6rem !important; font-size: 0.85rem; }
.fs-subtotal th, .fs-subtotal td { font-weight: 700; border-top: 1px solid rgba(128,128,128,0.6); }
.fs-derived th, .fs-derived td { font-style: italic; }
.fs-badge { font-family: sans-serif; font-style: normal; font-weight: 600; font-size: 0.65rem;
  border: 1px solid #1f6feb; color: #1f6feb; border-radius: 0.6rem; padding: 0 0.35rem; margin-left: 0.35rem; }
.fs-missing { opacity: 0.55; }
.fs-table tbody tr:hover { background: rgba(31,111,235,0.06); }
.fs-tip { position: relative; display: inline-block; cursor: help; outline: none;
  border-bottom: 1px dotted rgba(128,128,128,0.7); }
.fs-tip:focus-visible { outline: 2px solid #1f6feb; outline-offset: 1px; }
.fs-tip-body { display: none; position: absolute; z-index: 1000; top: 100%; left: 0;
  width: min(24rem, 80vw); white-space: normal; text-align: left;
  font-family: sans-serif; font-style: normal; font-weight: 400; font-size: 0.8rem; line-height: 1.35;
  text-transform: none; letter-spacing: normal; background: #1f2430; color: #f3f4f6;
  border-radius: 0.4rem; padding: 0.55rem 0.7rem; box-shadow: 0 4px 14px rgba(0,0,0,0.3); }
.fs-tip-body b { color: #ffffff; }
.fs-tip-body p { margin: 0.25rem 0 0; }
.fs-tip-body .fs-k { color: #9ecbff; font-weight: 600; }
.fs-tip:hover > .fs-tip-body, .fs-tip:focus > .fs-tip-body, .fs-tip:focus-within > .fs-tip-body { display: block; }
.fs-open-left > .fs-tip-body { left: auto; right: 0; }
.fs-open-up > .fs-tip-body { top: auto; bottom: 100%; }
th .fs-tip-body { width: min(34rem, 85vw); }
.fs-read { font-family: sans-serif; font-size: 0.75rem; opacity: 0.8; max-width: 22rem; margin-top: 0.1rem; }
.fs-legend { font-family: sans-serif; font-size: 0.8rem; opacity: 0.8; margin-top: 0.4rem; }
</style>
"""

_UNIT_KIND = {"USD": "money", "shares": "number", "percent": "percent", "ratio": "ratio"}


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and not math.isfinite(value))


def _exact(value: float | None, unit: str) -> str:
    if _is_missing(value):
        return "—"
    if unit == "USD":
        return f"{'-' if value < 0 else ''}${abs(value):,.0f}"
    if unit == "shares":
        return f"{value:,.0f} shares"
    return format_value(value, _UNIT_KIND[unit])


def _short(value: float | None, unit: str) -> str:
    text = format_value(value, _UNIT_KIND[unit])
    return f"{text} shares" if unit == "shares" and not _is_missing(value) else text


def _tip(content: str, body: str, classes: str = "") -> str:
    return (
        f'<span class="fs-tip {classes}" tabindex="0">{content}'
        f'<span class="fs-tip-body" role="tooltip">{body}</span></span>'
    )


def _p(key: str, text: str) -> str:
    return f'<p><span class="fs-k">{escape(key)}:</span> {escape(text)}</p>'


def _glossary_body(line: str, note: str | None = None) -> str:
    entry = GLOSSARY[line]
    parts = [
        f"<b>{escape(entry.label)}</b> <span>({escape(entry.statement)})</span>",
        _p("What it is", entry.definition),
        _p("Why it matters", entry.why_it_matters),
        _p("Where it comes from", entry.source),
        _p("Caveats", entry.caveats),
    ]
    if entry.how_to_read:
        parts.append(_p("How to read it", entry.how_to_read))
    if note:
        parts.append(_p("Note", note))
    return "".join(parts)


def _period_text(row: dict[str, Any], annual: bool) -> str:
    if annual:
        return f"fiscal {row['fiscal_year']}, year ended {row['period_end']}"
    return f"fiscal {row['fiscal_year']} Q{row['fiscal_quarter']}, quarter ended {row['period_end']}"


def _filing_text(row: dict[str, Any]) -> str:
    if row["form"] is None:
        return "unknown."
    accession = f", accession {row['submission_number']}" if row["submission_number"] else ""
    return (
        f"{row['form']} filed {row['filing_date']}{accession} — representative filing (the one "
        "that supplied this period's revenue)."
    )


def _value_body(row: dict[str, Any], values: dict[tuple[str, int], float | None], annual: bool) -> str:
    unit = row["unit"]
    value = row["value"]
    parts = [f"<b>{escape(row['label'])} — {escape(row['period_label'])}</b>"]
    if row["formula"] is not None:
        parts.append(_p("Formula", row["formula"]))
        input_lines = [
            f"{escape(GLOSSARY[key].label)}: {escape(_exact(values.get((key, row['period_order'])), _input_unit(key)))}"
            for key in row["inputs"]
        ]
        parts.append(f'<p><span class="fs-k">Inputs:</span><br>{"<br>".join(input_lines)}</p>')
        if _is_missing(value):
            missing = [GLOSSARY[k].label for k in row["inputs"] if _is_missing(values.get((k, row["period_order"])))]
            reason = (
                "missing input(s): " + ", ".join(missing)
                if missing
                else "the denominator is zero or the result is undefined"
            )
            parts.append(_p("Result", f"not calculated — {reason}. Missing is not the same as zero."))
        else:
            parts.append(_p("Result", _exact(value, unit)))
    elif _is_missing(value):
        reason = "Not reported/tagged for this period in the SEC data, so it is shown as — (not zero)."
        quarters = row["quarters_available"]
        if annual and quarters is not None and quarters < 4:
            reason = (
                f"Only {quarters} of 4 discrete quarters are available for this fiscal year, so no "
                "annual total is shown (missing, not zero)."
            )
        parts.append(_p("Value", reason))
    else:
        parts.append(_p("Value", _exact(value, unit)))
    parts.append(_p("Period", _period_text(row, annual)))
    if row["formula"] is None and not _is_missing(value):
        if unit == "USD" and row["quarters_available"] is not None:
            parts.append(_p("How it was built", "Sum of the four discrete fiscal quarters."))
        elif annual and row["line"] not in FLOW_COLUMNS:
            parts.append(_p("How it was built", "Balance at the fiscal year-end (fiscal Q4) date."))
        elif row["fiscal_quarter"] == 4 and row["line"] in FLOW_COLUMNS:
            parts.append(_p("How it was built", "Fiscal Q4 is normally derived as the 10-K full-year amount minus the three 10-Q quarters."))
        elif row["line"] in FLOW_COLUMNS:
            parts.append(
                _p("How it was built", "Single (discrete) quarter; year-to-date 10-Q amounts are differenced when needed.")
            )
        else:
            parts.append(_p("How it was built", "Balance at the quarter-end date."))
        if row["note"]:
            parts.append(_p("Sign", row["note"]))
    parts.append(_p("Source filing", _filing_text(row)))
    return "".join(parts)


def _input_unit(key: str) -> str:
    return "shares" if key == "common_shares_outstanding" else "USD"


def _period_headers(statement: pl.DataFrame) -> list[dict[str, Any]]:
    return (
        statement.select("period_order", "period_label", "period_end", "form")
        .unique("period_order")
        .sort("period_order")
        .to_dicts()
    )


def _render_table(
    statement: pl.DataFrame,
    title: str,
    company: str,
    subtitle: str,
    values: dict[tuple[str, int], float | None],
    annual: bool,
    how_to_read: bool = False,
) -> str:
    periods = _period_headers(statement)
    header_cells = "".join(
        f'<th scope="col">{escape(p["period_label"])}'
        f'<span class="fs-period-date">{escape(_date_label(p["period_end"]))}</span></th>'
        for p in periods
    )
    rows_html = []
    lines = statement.sort("line_order", "period_order").partition_by("line_order", maintain_order=True)
    section = None
    n_cols = len(periods) + 1
    for index, line_rows in enumerate(lines):
        cells = line_rows.to_dicts()
        first = cells[0]
        if first["section"] and first["section"] != section:
            section = first["section"]
            rows_html.append(f'<tr class="fs-section"><td colspan="{n_cols}" style="text-align:left">{escape(section)}</td></tr>')
        open_up = "fs-open-up" if index >= len(lines) - 3 and len(lines) > 4 else ""
        row_class = {"subtotal": "fs-subtotal", "derived": "fs-derived"}.get(first["kind"], "")
        badge = '<span class="fs-badge">calc</span>' if first["formula"] is not None and first["kind"] != "ratio" else ""
        label = _tip(f"{escape(first['label'])}{badge}", _glossary_body(first["line"], first["note"]), open_up)
        value_cells = []
        for column, cell in enumerate(cells):
            missing = _is_missing(cell["value"])
            direction = "fs-open-left" if column >= len(cells) / 2 else ""
            content = '<span class="fs-missing">—</span>' if missing else escape(_short(cell["value"], cell["unit"]))
            value_cells.append(f"<td>{_tip(content, _value_body(cell, values, annual), f'{direction} {open_up}')}</td>")
        if how_to_read:
            label += f'<div class="fs-read">{escape(GLOSSARY[first["line"]].how_to_read)}</div>'
        rows_html.append(
            f'<tr class="{row_class}"><th scope="row" class="fs-indent-{first["indent"]}">{label}</th>'
            f'{"".join(value_cells)}</tr>'
        )
    return (
        f'{_CSS}<div class="fs-doc"><div class="fs-head"><div class="fs-company">{escape(company)}</div>'
        f'<div class="fs-title">{escape(title)}</div><div class="fs-sub">{escape(subtitle)}</div></div>'
        f'<table class="fs-table"><thead><tr><th scope="col" class="fs-label-h"></th>'
        f"{header_cells}</tr></thead><tbody>{''.join(rows_html)}</tbody></table>"
        '<div class="fs-legend"><b>Bold</b> = total/subtotal · <i>italic</i> with '
        '<span class="fs-badge">calc</span> = calculated on this page from other lines · '
        "— = not reported/tagged (missing, not zero)</div></div>"
    )


def _date_label(value: date | None) -> str:
    return f"to {value:%Y-%m-%d}" if value is not None else ""


def _identity_html(check: pl.DataFrame) -> str:
    entry = GLOSSARY["balance_sheet_identity"]
    label = _tip(escape(entry.label), _glossary_body("balance_sheet_identity"))
    rows = check.sort("period_order").to_dicts()
    header = "".join(f'<th scope="col">{escape(r["period_label"])}</th>' for r in rows)
    cells = []
    status_text = {
        "balanced": "Balances",
        "gap": "Gap",
        "missing": "Cannot check",
    }
    for column, r in enumerate(rows):
        direction = "fs-open-left" if column >= len(rows) / 2 else ""
        if r["status"] == "missing":
            explanation = "Total assets, total liabilities or equity is not available for this period."
        elif r["status"] == "balanced":
            explanation = (
                "Assets equal liabilities plus equity"
                + (" exactly — possibly because liabilities were computed as assets − equity." if r["is_exact"] else " within 0.1% of assets.")
            )
        else:
            explanation = (
                "Assets differ from liabilities plus equity, typically because of noncontrolling "
                "interests or temporary (mezzanine) equity outside the tagged equity total."
            )
        body = "".join(
            [
                f"<b>{escape(entry.label)} — {escape(r['period_label'])}</b>",
                _p("Total assets", _exact(r["total_assets"], "USD")),
                _p("Total liabilities", _exact(r["total_liabilities"], "USD")),
                _p("Stockholders' equity", _exact(r["stockholders_equity"], "USD")),
                _p("Liabilities + equity", _exact(r["liabilities_and_equity"], "USD")),
                _p("Difference", _exact(r["difference"], "USD")
                   + ("" if _is_missing(r["difference_pct"]) else f" ({r['difference_pct']:.2%} of assets)")),
                _p("Result", explanation),
            ]
        )
        shown = status_text[r["status"]]
        if r["status"] == "gap":
            shown = f"Gap {format_value(r['difference'], 'money')}"
        cells.append(f"<td>{_tip(escape(shown), body, f'{direction} fs-open-up')}</td>")
    return (
        f'{_CSS}<div class="fs-doc"><table class="fs-table"><thead><tr>'
        f'<th scope="col" class="fs-label-h"></th>{header}</tr></thead><tbody>'
        f'<tr class="fs-subtotal"><th scope="row">{label}</th>{"".join(cells)}</tr></tbody></table></div>'
    )


company = _data.select_company()
basics = _data.require_table("basics")

controls = st.columns([1, 2])
frequency = controls[0].radio(
    "Frequency",
    ["quarterly", "annual"],
    format_func=str.capitalize,
    horizontal=True,
    help="Quarterly shows single (discrete) quarters. Annual shows fiscal years built from four quarters.",
)
periods = controls[1].slider("Number of periods", min_value=2, max_value=12, value=8 if frequency == "quarterly" else 5)
annual = frequency == "annual"

statements = build_financial_statements(basics, company["cik"], frequency=frequency, periods=periods)
if statements["income_statement"].is_empty():
    st.warning(
        "No periods to show for this company"
        + (" — it has no fiscal year with a fiscal Q4 in the data." if annual else ".")
    )
    st.caption(_data.DISCLAIMER)
    st.stop()

values = {
    (row["line"], row["period_order"]): row["value"]
    for name in ("income_statement", "balance_sheet", "cash_flow", "key_ratios")
    for row in statements[name].select("line", "period_order", "value").to_dicts()
}
company_name = company["name"] or company["label"]
subtitle = (
    "Fiscal years (sum of four discrete quarters) · USD · most recent first"
    if annual
    else "Discrete fiscal quarters · USD · most recent first"
)

with st.expander("How these numbers are built"):
    st.markdown(
        "\n".join(
            f"- {text}"
            for text in (TAG_SELECTION_NOTE, FLOW_NOTE, INSTANT_NOTE, PROVENANCE_NOTE)
        )
        + "\n- Lines marked **calc** are calculated here from the reported lines; they are empty "
        "whenever an input is missing. Because only a subset of lines is extracted, the *implied* "
        "lines group together everything the company reports in between."
    )

tabs = st.tabs([STATEMENT_TITLES[name] for name in ("income_statement", "balance_sheet", "cash_flow")])
for tab, name in zip(tabs, ("income_statement", "balance_sheet", "cash_flow")):
    with tab:
        balance_subtitle = subtitle.replace("(sum of four discrete quarters)", "(balances at fiscal year-end)")
        st.html(
            _render_table(
                statements[name],
                STATEMENT_TITLES[name],
                company_name,
                balance_subtitle if name == "balance_sheet" else subtitle,
                values,
                annual,
            )
        )

st.subheader("Key ratios")
st.caption(
    "Ratios put the statement numbers in proportion. Hover over a ratio name or value for its "
    "formula and the actual inputs used."
)
st.html(
    _render_table(
        statements["key_ratios"],
        "Key ratios",
        company_name,
        "Computed from the statement lines above · same periods",
        values,
        annual,
        how_to_read=True,
    )
)

st.subheader("Does the balance sheet balance?")
check = statements["identity_check"]
st.html(_identity_html(check))
exact = check.filter(pl.col("is_exact")).height
gaps = check.filter(pl.col("status") == "gap").height
notes = []
if exact:
    notes.append(
        f"{exact} of {check.height} periods balance exactly. That is expected for real balance sheets, "
        "but it is also what happens when the company did not tag total liabilities and the "
        "extractor computed them as assets − equity."
    )
if gaps:
    notes.append(
        f"{gaps} period(s) show a gap, usually noncontrolling interests or temporary equity that "
        "are not part of the tagged equity total."
    )
unchecked = check.filter(pl.col("status") == "missing").height
if unchecked:
    notes.append(f"{unchecked} period(s) cannot be checked because a total is not reported/tagged.")
if notes:
    st.caption(" ".join(notes))

st.caption(_data.DISCLAIMER)
