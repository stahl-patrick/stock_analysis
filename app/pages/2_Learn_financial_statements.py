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
    "statement. **Hover over (or tab to) any line name or number** for a plain-English "
    "explanation of what it actually means, what can be hiding inside it, and how the number "
    "was put together. These are the project's *standardized subset* of about twenty items "
    "from SEC filings, laid out like the real documents — lines marked **calc** are computed "
    "here from the reported lines."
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
.fs-tip-body { display: none; position: absolute; z-index: 1000; top: calc(100% + 4px); left: 0;
  width: min(23rem, 84vw); white-space: normal; text-align: left;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  font-style: normal; font-weight: 400; font-size: 0.8rem; line-height: 1.42;
  text-transform: none; letter-spacing: normal; background: #181c26; color: #e5e7eb;
  border: 1px solid rgba(255,255,255,0.1); border-top: 3px solid var(--fs-accent, #3b82f6);
  border-radius: 0.6rem; padding: 0.7rem 0.85rem;
  box-shadow: 0 12px 28px rgba(0,0,0,0.42), 0 2px 6px rgba(0,0,0,0.25); }
.fs-accent-income { --fs-accent: #3b82f6; }
.fs-accent-balance { --fs-accent: #f59e0b; }
.fs-accent-cash { --fs-accent: #10b981; }
.fs-accent-ratio { --fs-accent: #a855f7; }
.fs-tip-head { display: flex; align-items: flex-start; gap: 0.55rem; margin-bottom: 0.45rem; }
.fs-tip-icon { font-size: 1.45rem; line-height: 1.1; flex: 0 0 auto; }
.fs-tip-title { font-size: 0.92rem; font-weight: 700; color: #ffffff; line-height: 1.2; }
.fs-tip-tagline { font-size: 0.76rem; color: #cbd5e1; font-style: italic; margin-top: 0.1rem; }
.fs-tip-pill { display: inline-block; font-size: 0.66rem; font-weight: 600; padding: 0.08rem 0.42rem;
  border-radius: 999px; background: rgba(255,255,255,0.09); color: #cbd5e1; white-space: nowrap; }
.fs-tip-def { margin: 0.35rem 0 0.5rem; color: #f3f4f6; }
.fs-tip-formula { background: rgba(255,255,255,0.06); border: 1px dashed rgba(255,255,255,0.18);
  border-radius: 0.4rem; padding: 0.32rem 0.55rem; margin: 0.4rem 0;
  font-size: 0.76rem; font-weight: 600; color: #e2e8f0; }
.fs-tip-inside { background: rgba(255,255,255,0.045); border-radius: 0.45rem;
  padding: 0.45rem 0.6rem; margin: 0.45rem 0; }
.fs-tip-kicker { font-size: 0.66rem; font-weight: 700; text-transform: uppercase;
  letter-spacing: 0.05em; color: var(--fs-accent, #93c5fd); margin-bottom: 0.25rem; }
.fs-tip-inside ul { margin: 0; padding-left: 1rem; font-size: 0.77rem; line-height: 1.36; }
.fs-tip-inside li { margin: 0.14rem 0; color: #e5e7eb; font-size: 0.77rem; line-height: 1.36; }
.fs-tip-watch { border-left: 2.5px solid var(--fs-accent, #3b82f6); padding: 0.15rem 0 0.15rem 0.55rem;
  margin: 0.45rem 0; color: #dbeafe; font-size: 0.78rem; }
.fs-tip-read { margin-top: 0.28rem; color: #ffffff; font-weight: 600; }
.fs-tip-foot { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 0.35rem; margin-top: 0.5rem; padding-top: 0.4rem;
  border-top: 1px solid rgba(255,255,255,0.09); font-size: 0.72rem; color: #94a3b8; }
.fs-val-hero { font-size: 1.15rem; font-weight: 700; color: #ffffff; font-variant-numeric: tabular-nums;
  margin: 0.2rem 0 0.4rem; }
.fs-val-missing { font-size: 0.82rem; color: #fbbf24; background: rgba(251,191,36,0.1);
  border-radius: 0.4rem; padding: 0.35rem 0.55rem; margin: 0.35rem 0; }
.fs-math-table { width: 100%; border-collapse: collapse; margin: 0.35rem 0; font-size: 0.76rem; }
.fs-math-table td { padding: 0.16rem 0; border: none; color: #e5e7eb; white-space: normal; text-align: left; }
.fs-math-table td.fs-math-num { text-align: right; font-variant-numeric: tabular-nums;
  white-space: nowrap; padding-left: 0.6rem; color: #ffffff; font-weight: 500; }
.fs-math-table tr.fs-math-total td { border-top: 1px solid rgba(255,255,255,0.2);
  padding-top: 0.25rem; font-weight: 700; color: #ffffff; }
.fs-tip:hover > .fs-tip-body, .fs-tip:focus > .fs-tip-body, .fs-tip:focus-within > .fs-tip-body { display: block; }
.fs-open-left > .fs-tip-body { left: auto; right: 0; }
.fs-open-up > .fs-tip-body { top: auto; bottom: calc(100% + 4px); }
th .fs-tip-body { width: min(29rem, 86vw); }
.fs-read { font-family: sans-serif; font-size: 0.75rem; opacity: 0.8; max-width: 22rem; margin-top: 0.1rem; }
.fs-legend { font-family: sans-serif; font-size: 0.8rem; opacity: 0.8; margin-top: 0.4rem; }
</style>
"""

_UNIT_KIND = {"USD": "money", "shares": "number", "percent": "percent", "ratio": "ratio"}
_STATEMENT_ACCENT = {
    "Income statement": "fs-accent-income",
    "Balance sheet": "fs-accent-balance",
    "Cash-flow statement": "fs-accent-cash",
    "Key ratios": "fs-accent-ratio",
}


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


def _tip(content: str, body: str, classes: str = "", accent: str = "") -> str:
    return (
        f'<span class="fs-tip {classes}" tabindex="0">{content}'
        f'<span class="fs-tip-body {accent}" role="tooltip">{body}</span></span>'
    )


def _glossary_body(line: str, note: str | None = None) -> str:
    entry = GLOSSARY[line]
    icon_html = f'<span class="fs-tip-icon">{escape(entry.icon)}</span>' if entry.icon else ""
    tagline_html = f'<div class="fs-tip-tagline">{escape(entry.tagline)}</div>' if entry.tagline else ""
    parts = [
        f'<div class="fs-tip-head">{icon_html}<div>'
        f'<div class="fs-tip-title">{escape(entry.label)}</div>{tagline_html}</div></div>',
        f'<div class="fs-tip-def">{escape(entry.definition)}</div>',
    ]
    if not entry.xbrl_concepts and entry.source:
        parts.append(f'<div class="fs-tip-formula">🧮 {escape(entry.source)}</div>')
    if entry.whats_inside:
        bullets = "".join(f"<li>{escape(item)}</li>" for item in entry.whats_inside)
        parts.append(
            '<div class="fs-tip-inside">'
            '<div class="fs-tip-kicker">What can be inside &amp; why it varies</div>'
            f"<ul>{bullets}</ul></div>"
        )
    watch_html = escape(entry.why_it_matters)
    if entry.how_to_read:
        watch_html += f'<div class="fs-tip-read">👉 {escape(entry.how_to_read)}</div>'
    parts.append(
        '<div class="fs-tip-watch">'
        '<div class="fs-tip-kicker">Why you care</div>'
        f"{watch_html}</div>"
    )
    foot_note = " ".join(text for text in (entry.caveats, note) if text)
    badge = f'<span class="fs-tip-pill">{escape(entry.kind_badge)}</span>' if entry.kind_badge else ""
    if foot_note or badge:
        parts.append(f'<div class="fs-tip-foot"><span>{escape(foot_note)}</span>{badge}</div>')
    return "".join(parts)


def _filing_pill(row: dict[str, Any]) -> str:
    if row["form"] is None:
        return "📄 Filing unknown"
    return f"📄 {row['form']} · filed {row['filing_date']}"


def _build_note(row: dict[str, Any], annual: bool) -> str:
    unit = row["unit"]
    if unit == "USD" and row["quarters_available"] is not None:
        return "Added up across all 4 fiscal quarters."
    if annual and row["line"] not in FLOW_COLUMNS:
        return f"One-day snapshot at fiscal year-end ({row['period_end']})."
    if row["fiscal_quarter"] == 4 and row["line"] in FLOW_COLUMNS:
        return "Single Q4 figure (10-K full year minus Q1–Q3)."
    if row["line"] in FLOW_COLUMNS:
        return "Single-quarter total."
    return f"One-day snapshot on {row['period_end']}."


def _value_body(row: dict[str, Any], values: dict[tuple[str, int], float | None], annual: bool) -> str:
    entry = GLOSSARY[row["line"]]
    unit = row["unit"]
    value = row["value"]
    icon_html = f'<span class="fs-tip-icon">{escape(entry.icon)}</span>' if entry.icon else ""
    parts = [
        f'<div class="fs-tip-head">{icon_html}<div>'
        f'<div class="fs-tip-title">{escape(row["label"])}</div>'
        f'<div class="fs-tip-tagline">{escape(row["period_label"])} · ended {escape(str(row["period_end"]))}</div>'
        "</div></div>"
    ]
    if row["formula"] is not None:
        if not _is_missing(value):
            parts.append(f'<div class="fs-val-hero">{escape(_exact(value, unit))}</div>')
        parts.append(f'<div class="fs-tip-formula">🧮 {escape(row["formula"])}</div>')
        math_rows = "".join(
            f"<tr><td>{escape(GLOSSARY[key].label)}</td>"
            f'<td class="fs-math-num">{escape(_exact(values.get((key, row["period_order"])), _input_unit(key)))}</td></tr>'
            for key in row["inputs"]
        )
        if _is_missing(value):
            missing = [GLOSSARY[k].label for k in row["inputs"] if _is_missing(values.get((k, row["period_order"])))]
            reason = (
                "Missing " + ", ".join(missing)
                if missing
                else "Cannot divide by zero (or undefined)"
            )
            parts.append(f'<table class="fs-math-table">{math_rows}</table>')
            parts.append(f'<div class="fs-val-missing">Blank ≠ zero — {escape(reason)}.</div>')
        else:
            math_rows += (
                f'<tr class="fs-math-total"><td>Result</td>'
                f'<td class="fs-math-num">{escape(_exact(value, unit))}</td></tr>'
            )
            parts.append(f'<table class="fs-math-table">{math_rows}</table>')
    elif _is_missing(value):
        quarters = row["quarters_available"]
        if annual and quarters is not None and quarters < 4:
            reason = f"Only {quarters} of 4 quarters are in the data, so we leave the full year blank rather than guessing."
        else:
            reason = "Not reported by the company for this period — blank means missing, not zero."
        parts.append(f'<div class="fs-val-missing">🤷 {escape(reason)}</div>')
    else:
        parts.append(f'<div class="fs-val-hero">{escape(_exact(value, unit))}</div>')
        note_parts = [_build_note(row, annual)]
        if row["note"]:
            note_parts.append(row["note"])
        parts.append(f'<div class="fs-tip-def">{" ".join(escape(n) for n in note_parts)}</div>')
    parts.append(f'<div class="fs-tip-foot"><span>{escape(_filing_pill(row))}</span></div>')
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
        accent = _STATEMENT_ACCENT.get(GLOSSARY[first["line"]].statement, "")
        label = _tip(
            f"{escape(first['label'])}{badge}",
            _glossary_body(first["line"], first["note"]),
            open_up,
            accent,
        )
        value_cells = []
        for column, cell in enumerate(cells):
            missing = _is_missing(cell["value"])
            direction = "fs-open-left" if column >= len(cells) / 2 else ""
            content = '<span class="fs-missing">—</span>' if missing else escape(_short(cell["value"], cell["unit"]))
            value_cells.append(
                f"<td>{_tip(content, _value_body(cell, values, annual), f'{direction} {open_up}', accent)}</td>"
            )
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
    accent = _STATEMENT_ACCENT[entry.statement]
    label = _tip(escape(entry.label), _glossary_body("balance_sheet_identity"), accent=accent)
    rows = check.sort("period_order").to_dicts()
    header = "".join(f'<th scope="col">{escape(r["period_label"])}</th>' for r in rows)
    cells = []
    status_text = {
        "balanced": "Balances",
        "gap": "Gap",
        "missing": "Cannot check",
    }
    status_badge = {
        "balanced": "✅ Balances",
        "gap": "⚠️ Small gap",
        "missing": "❔ Cannot check",
    }
    for column, r in enumerate(rows):
        direction = "fs-open-left" if column >= len(rows) / 2 else ""
        if r["status"] == "missing":
            explanation = "One of the three totals wasn't reported for this period, so we can't run the check."
        elif r["status"] == "balanced":
            explanation = (
                "Assets equal Liabilities + Equity"
                + (
                    " to the penny — either reported cleanly, or liabilities were filled in as Assets − Equity."
                    if r["is_exact"]
                    else " (within 0.1% of assets)."
                )
            )
        else:
            explanation = (
                "Assets don't quite match Liabilities + Equity — usually because of minority partners' "
                "stakes or temporary equity tucked outside the main equity line."
            )
        diff_text = _exact(r["difference"], "USD") + (
            "" if _is_missing(r["difference_pct"]) else f" ({r['difference_pct']:.2%})"
        )
        body = "".join(
            [
                f'<div class="fs-tip-head"><span class="fs-tip-icon">{escape(entry.icon)}</span><div>'
                f'<div class="fs-tip-title">{escape(entry.label)} — {escape(r["period_label"])}</div>'
                f'<span class="fs-tip-pill">{escape(status_badge[r["status"]])}</span></div></div>',
                '<table class="fs-math-table">'
                f'<tr><td>Total assets</td><td class="fs-math-num">{escape(_exact(r["total_assets"], "USD"))}</td></tr>'
                f'<tr><td>Total liabilities</td><td class="fs-math-num">{escape(_exact(r["total_liabilities"], "USD"))}</td></tr>'
                f'<tr><td>Stockholders\' equity</td><td class="fs-math-num">{escape(_exact(r["stockholders_equity"], "USD"))}</td></tr>'
                f'<tr class="fs-math-total"><td>Liabilities + equity</td><td class="fs-math-num">{escape(_exact(r["liabilities_and_equity"], "USD"))}</td></tr>'
                f'<tr><td>Difference</td><td class="fs-math-num">{escape(diff_text)}</td></tr>'
                "</table>",
                f'<div class="fs-tip-watch">{escape(explanation)}</div>',
            ]
        )
        shown = status_text[r["status"]]
        if r["status"] == "gap":
            shown = f"Gap {format_value(r['difference'], 'money')}"
        cells.append(f"<td>{_tip(escape(shown), body, f'{direction} fs-open-up', accent)}</td>")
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

with st.expander("How these numbers are built (technical details & XBRL tags)"):
    st.markdown(
        "\n".join(
            f"- {text}"
            for text in (TAG_SELECTION_NOTE, FLOW_NOTE, INSTANT_NOTE, PROVENANCE_NOTE)
        )
        + "\n- Lines marked **calc** are calculated here from the reported lines; they are empty "
        "whenever an input is missing. Because only a subset of lines is extracted, the *implied* "
        "lines group together everything the company reports in between."
    )
    tag_rows = [
        f"| {entry.label} | `{', '.join(entry.xbrl_concepts)}` |"
        for entry in GLOSSARY.values()
        if entry.xbrl_concepts
    ]
    st.markdown(
        "\n**SEC XBRL concepts tried (in priority order):**\n\n"
        "| Line | Concepts |\n|---|---|\n" + "\n".join(tag_rows)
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
