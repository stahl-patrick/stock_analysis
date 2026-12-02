from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from stock_analysis.features.safe_ratio import safe_ratio

FLOW_COLUMNS = (
    "revenue",
    "cost_of_revenue",
    "sga_expense",
    "goodwill_impairment",
    "operating_income",
    "net_income",
    "depreciation_and_amortization",
    "operating_cash_flow",
    "capex",
)
STOCK_COLUMNS = (
    "total_current_assets",
    "accounts_receivable",
    "inventory",
    "property_plant_equipment",
    "goodwill",
    "total_assets",
    "total_current_liabilities",
    "long_term_debt",
    "total_liabilities",
    "retained_earnings",
    "stockholders_equity",
    "common_shares_outstanding",
)
_PROVENANCE_COLUMNS = ("period_end", "form", "filing_date", "submission_number")
# Within 0.1% of total assets counts as balanced (rounding in filings).
_IDENTITY_TOLERANCE = 0.001


@dataclass(frozen=True)
class _Line:
    line: str
    label: str
    section: str
    indent: int
    kind: str  # reported | derived | subtotal | ratio
    unit: str  # USD | shares | percent | ratio
    expr: pl.Expr
    formula: str | None = None
    inputs: tuple[str, ...] = ()
    note: str | None = None


def _col(name: str) -> pl.Expr:
    return pl.col(name)


def _reported(line: str, label: str, section: str, indent: int, kind: str = "reported", unit: str = "USD") -> _Line:
    return _Line(line, label, section, indent, kind, unit, _col(line))


_revenue, _cost = _col("revenue"), _col("cost_of_revenue")
_gross_profit = _revenue - _cost
_free_cash_flow = _col("operating_cash_flow") - _col("capex")

_STATEMENTS: dict[str, tuple[_Line, ...]] = {
    "income_statement": (
        _reported("revenue", "Revenue", "", 0, "subtotal"),
        _reported("cost_of_revenue", "Cost of revenue", "", 1),
        _Line("gross_profit", "Gross profit", "", 0, "subtotal", "USD", _gross_profit,
              "Revenue − Cost of revenue", ("revenue", "cost_of_revenue")),
        _Line("operating_expenses", "Operating expenses (implied)", "", 1, "derived", "USD",
              _gross_profit - _col("operating_income"),
              "Revenue − Cost of revenue − Operating income",
              ("revenue", "cost_of_revenue", "operating_income")),
        _reported("sga_expense", "of which: Selling, general & administrative", "", 2),
        _reported("goodwill_impairment", "of which: Goodwill impairment", "", 2),
        _reported("operating_income", "Operating income", "", 0, "subtotal"),
        _Line("non_operating_and_taxes", "Other income/expense and taxes, net (implied)", "", 1,
              "derived", "USD", _col("net_income") - _col("operating_income"),
              "Net income − Operating income", ("net_income", "operating_income")),
        _reported("net_income", "Net income", "", 0, "subtotal"),
    ),
    "balance_sheet": (
        _reported("total_current_assets", "Total current assets", "Assets", 1),
        _reported("accounts_receivable", "of which: Accounts receivable", "Assets", 2),
        _reported("inventory", "of which: Inventory", "Assets", 2),
        _Line("non_current_assets", "Non-current assets (implied)", "Assets", 1, "derived", "USD",
              _col("total_assets") - _col("total_current_assets"),
              "Total assets − Total current assets", ("total_assets", "total_current_assets")),
        _reported("property_plant_equipment", "of which: Property, plant & equipment", "Assets", 2),
        _reported("goodwill", "of which: Goodwill", "Assets", 2),
        _reported("total_assets", "Total assets", "Assets", 0, "subtotal"),
        _reported("total_current_liabilities", "Total current liabilities", "Liabilities", 1),
        _Line("non_current_liabilities", "Non-current liabilities (implied)", "Liabilities", 1,
              "derived", "USD", _col("total_liabilities") - _col("total_current_liabilities"),
              "Total liabilities − Total current liabilities",
              ("total_liabilities", "total_current_liabilities")),
        _reported("long_term_debt", "of which: Long-term debt", "Liabilities", 2),
        _reported("total_liabilities", "Total liabilities", "Liabilities", 0, "subtotal"),
        _reported("retained_earnings", "Retained earnings (accumulated deficit)", "Equity", 1),
        _reported("stockholders_equity", "Total stockholders' equity", "Equity", 0, "subtotal"),
        _Line("liabilities_and_equity", "Total liabilities and equity", "Equity", 0, "subtotal",
              "USD", _col("total_liabilities") + _col("stockholders_equity"),
              "Total liabilities + Stockholders' equity",
              ("total_liabilities", "stockholders_equity")),
        _reported("common_shares_outstanding", "Common shares outstanding", "Other information",
                  1, unit="shares"),
    ),
    "cash_flow": (
        _reported("net_income", "Net income", "Operating activities", 1),
        _reported("depreciation_and_amortization", "Depreciation & amortization", "Operating activities", 1),
        _Line("other_operating_cash_items", "Working capital and other adjustments (implied)",
              "Operating activities", 1, "derived", "USD",
              _col("operating_cash_flow") - _col("net_income") - _col("depreciation_and_amortization"),
              "Operating cash flow − Net income − Depreciation & amortization",
              ("operating_cash_flow", "net_income", "depreciation_and_amortization")),
        _reported("operating_cash_flow", "Net cash from operating activities", "Operating activities", 0, "subtotal"),
        _Line("capex", "Capital expenditures", "Investing activities", 1, "reported", "USD",
              -_col("capex"),
              note="Shown negative as a cash outflow; the tagged payment is a positive number."),
        _Line("free_cash_flow", "Free cash flow", "Free cash flow", 0, "subtotal", "USD",
              _free_cash_flow, "Operating cash flow + Capital expenditures (negative outflow)",
              ("operating_cash_flow", "capex")),
    ),
    "key_ratios": (
        _Line("gross_margin", "Gross margin", "Profitability", 0, "ratio", "percent",
              safe_ratio(_gross_profit, _revenue), "Gross profit ÷ Revenue", ("gross_profit", "revenue")),
        _Line("operating_margin", "Operating margin", "Profitability", 0, "ratio", "percent",
              safe_ratio(_col("operating_income"), _revenue), "Operating income ÷ Revenue",
              ("operating_income", "revenue")),
        _Line("net_margin", "Net margin", "Profitability", 0, "ratio", "percent",
              safe_ratio(_col("net_income"), _revenue), "Net income ÷ Revenue", ("net_income", "revenue")),
        _Line("fcf_margin", "Free-cash-flow margin", "Cash generation", 0, "ratio", "percent",
              safe_ratio(_free_cash_flow, _revenue), "Free cash flow ÷ Revenue",
              ("free_cash_flow", "revenue")),
        _Line("current_ratio", "Current ratio", "Liquidity and leverage", 0, "ratio", "ratio",
              safe_ratio(_col("total_current_assets"), _col("total_current_liabilities")),
              "Total current assets ÷ Total current liabilities",
              ("total_current_assets", "total_current_liabilities")),
        _Line("liabilities_to_equity", "Liabilities to equity", "Liquidity and leverage", 0, "ratio",
              "ratio", safe_ratio(_col("total_liabilities"), _col("stockholders_equity")),
              "Total liabilities ÷ Stockholders' equity", ("total_liabilities", "stockholders_equity")),
    ),
}

STATEMENT_TITLES = {
    "income_statement": "Income statement",
    "balance_sheet": "Balance sheet",
    "cash_flow": "Cash-flow statement",
    "key_ratios": "Key ratios",
}

STATEMENT_SCHEMA = {
    "statement": pl.String,
    "line_order": pl.Int32,
    "line": pl.String,
    "label": pl.String,
    "section": pl.String,
    "indent": pl.Int8,
    "kind": pl.String,
    "unit": pl.String,
    "formula": pl.String,
    "inputs": pl.List(pl.String),
    "note": pl.String,
    "period_order": pl.Int32,
    "period_label": pl.String,
    "period_end": pl.Date,
    "fiscal_year": pl.Int32,
    "fiscal_quarter": pl.Int8,
    "value": pl.Float64,
    "quarters_available": pl.Int8,
    "form": pl.String,
    "filing_date": pl.Date,
    "submission_number": pl.String,
}


def build_financial_statements(
    basics: pl.DataFrame,
    cik: str,
    *,
    frequency: str = "quarterly",
    periods: int = 8,
) -> dict[str, pl.DataFrame]:
    """Lay out one company's `basics` rows as income statement, balance sheet and cash flow.

    Returns tidy line × period tables keyed `income_statement`, `balance_sheet`, `cash_flow` and
    `key_ratios` (schema `STATEMENT_SCHEMA`, lines in document order, `period_order` 0 = most
    recent), plus `identity_check` (assets vs liabilities + equity per period).

    `frequency="quarterly"` shows the latest discrete quarters. `"annual"` shows fiscal years that
    have a fiscal Q4 row: flow lines are the sum of four discrete quarters only when the year has
    exactly fiscal quarters 1–4 and all four values exist (otherwise null); balance-sheet lines
    and provenance come from the fiscal Q4 row. Derived lines and ratios are null whenever an
    input is null; missing values are never treated as zero.
    """
    if frequency not in ("quarterly", "annual"):
        raise ValueError("frequency must be 'quarterly' or 'annual'")
    if periods < 1:
        raise ValueError("periods must be at least 1")

    company = basics.filter(pl.col("cik") == cik).sort("period_end")
    wide = _annual_periods(company) if frequency == "annual" else _quarterly_periods(company)
    wide = (
        wide.sort("period_end", descending=True)
        .head(periods)
        .with_row_index("period_order")
        .with_columns(pl.col("period_order").cast(pl.Int32))
    )
    output = {name: _tidy_statement(wide, name, lines) for name, lines in _STATEMENTS.items()}
    output["identity_check"] = _identity_check(wide)
    return output


def _quarterly_periods(company: pl.DataFrame) -> pl.DataFrame:
    return company.select(
        *_PROVENANCE_COLUMNS,
        "fiscal_year",
        "fiscal_quarter",
        pl.format("FY{} Q{}", "fiscal_year", "fiscal_quarter").alias("period_label"),
        *FLOW_COLUMNS,
        *STOCK_COLUMNS,
        *[pl.lit(None, pl.Int8).alias(f"{column}__quarters") for column in FLOW_COLUMNS],
    )


def _annual_periods(company: pl.DataFrame) -> pl.DataFrame:
    is_q4 = pl.col("fiscal_quarter") == 4
    complete_year = (pl.len() == 4) & (pl.col("fiscal_quarter").n_unique() == 4)
    return (
        company.group_by("fiscal_year")
        .agg(
            *[pl.col(column).filter(is_q4).last() for column in (*_PROVENANCE_COLUMNS, *STOCK_COLUMNS)],
            *[
                pl.when(complete_year & pl.col(column).is_not_null().all())
                .then(pl.col(column).sum())
                .alias(column)
                for column in FLOW_COLUMNS
            ],
            *[pl.col(column).count().cast(pl.Int8).alias(f"{column}__quarters") for column in FLOW_COLUMNS],
        )
        .filter(pl.col("period_end").is_not_null())
        .with_columns(
            pl.lit(None, pl.Int8).alias("fiscal_quarter"),
            pl.format("FY{}", "fiscal_year").alias("period_label"),
        )
    )


def _tidy_statement(wide: pl.DataFrame, statement: str, lines: tuple[_Line, ...]) -> pl.DataFrame:
    meta = ("period_order", "period_label", *_PROVENANCE_COLUMNS, "fiscal_year", "fiscal_quarter")
    line_keys = [line.line for line in lines]
    values = wide.select(*meta, *[line.expr.alias(line.line) for line in lines]).unpivot(
        index=list(meta), on=line_keys, variable_name="line", value_name="value"
    )
    quarter_columns = [f"{key}__quarters" for key in line_keys if key in FLOW_COLUMNS]
    quarters = wide.select(
        "period_order", *[pl.col(column).alias(column.removesuffix("__quarters")) for column in quarter_columns]
    ).unpivot(index="period_order", variable_name="line", value_name="quarters_available")
    layout = pl.DataFrame(
        {
            "line_order": list(range(len(lines))),
            "line": line_keys,
            "label": [line.label for line in lines],
            "section": [line.section for line in lines],
            "indent": [line.indent for line in lines],
            "kind": [line.kind for line in lines],
            "unit": [line.unit for line in lines],
            "formula": [line.formula for line in lines],
            "inputs": [list(line.inputs) for line in lines],
            "note": [line.note for line in lines],
        },
        schema={key: STATEMENT_SCHEMA[key] for key in (
            "line_order", "line", "label", "section", "indent", "kind", "unit", "formula", "inputs", "note"
        )},
    )
    # Derived lines (and the sign-flipped capex line) are not plain sums of quarters.
    reported_lines = [line.line for line in lines if line.kind != "ratio" and line.formula is None]
    return (
        layout.join(values, on="line", how="left")
        .join(quarters, on=["period_order", "line"], how="left")
        .with_columns(
            pl.lit(statement).alias("statement"),
            pl.when(pl.col("line").is_in(reported_lines)).then(pl.col("quarters_available")),
        )
        .filter(pl.col("period_order").is_not_null())
        .select([pl.col(name).cast(dtype) for name, dtype in STATEMENT_SCHEMA.items()])
        .sort("line_order", "period_order")
    )


def _identity_check(wide: pl.DataFrame) -> pl.DataFrame:
    liabilities_and_equity = pl.col("total_liabilities") + pl.col("stockholders_equity")
    difference = pl.col("total_assets") - liabilities_and_equity
    return (
        wide.select(
            "period_order",
            "period_label",
            "period_end",
            "total_assets",
            "total_liabilities",
            "stockholders_equity",
            liabilities_and_equity.alias("liabilities_and_equity"),
            difference.alias("difference"),
            safe_ratio(difference, pl.col("total_assets")).alias("difference_pct"),
        )
        .with_columns(
            pl.when(pl.col("difference").is_null())
            .then(pl.lit("missing"))
            .when((pl.col("difference") == 0) | (pl.col("difference_pct").abs() <= _IDENTITY_TOLERANCE))
            .then(pl.lit("balanced"))
            .otherwise(pl.lit("gap"))
            .alias("status"),
            (pl.col("difference") == 0).alias("is_exact"),
        )
        .sort("period_order")
    )
