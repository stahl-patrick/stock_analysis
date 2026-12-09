from __future__ import annotations

from typing import Any, Mapping

import pandas as pd

from stock_analysis.company_facts import CompanyFacts, NumericFact


COMPANY_FACTS_SCHEMA: dict[str, dict[str, Any]] = {
    "revenue": {
        "standard_names": ["Contract Revenue", "Revenue"],
        "fallback_concepts": [
            "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
            "us-gaap:Revenues",
            "us-gaap:SalesRevenueNet",
        ],
        "period_type": "duration",
    },
    "net_income": {
        "standard_names": ["Net Income"],
        "fallback_concepts": ["us-gaap:NetIncomeLoss"],
        "period_type": "duration",
    },
    "operating_income": {
        "standard_names": ["Operating Income", "Operating Income (Loss)"],
        "fallback_concepts": ["us-gaap:OperatingIncomeLoss"],
        "period_type": "duration",
    },
    "total_assets": {
        "standard_names": ["Total Assets"],
        "fallback_concepts": ["us-gaap:Assets"],
        "period_type": "instant",
    },
    "total_liabilities": {
        "standard_names": ["Total Liabilities"],
        "fallback_concepts": ["us-gaap:Liabilities"],
        "period_type": "instant",
    },
    "stockholders_equity": {
        "standard_names": ["Stockholders Equity"],
        "fallback_concepts": [
            "us-gaap:StockholdersEquity",
            "us-gaap:StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ],
        "period_type": "instant",
    },
    "operating_cash_flow": {
        "standard_names": ["Net Cash from Operating Activities"],
        "fallback_concepts": ["us-gaap:NetCashProvidedByUsedInOperatingActivities"],
        "period_type": "duration",
    },
    "cost_of_revenue": {
        "standard_names": ["Total Cost of Revenue", "Cost of Goods Sold", "Cost of Goods and Services Sold", "Cost of Sales"],
        "fallback_concepts": [
            "us-gaap:CostOfRevenue",
            "us-gaap:CostOfGoodsAndServicesSold",
            "us-gaap:CostOfGoodsSold",
            "us-gaap:CostOfSales",
        ],
        "period_type": "duration",
    },
    "sga_expense": {
        "standard_names": ["Selling, General and Administrative Expense"],
        "fallback_concepts": ["us-gaap:SellingGeneralAndAdministrativeExpense"],
        "period_type": "duration",
    },
    "depreciation_and_amortization": {
        "standard_names": ["Depreciation and Amortization"],
        "fallback_concepts": [
            "us-gaap:DepreciationAndAmortization",
            "us-gaap:DepreciationDepletionAndAmortization",
            "us-gaap:Depreciation",
            "us-gaap:AmortizationOfIntangibleAssets",
        ],
        "period_type": "duration",
    },
    "capex": {
        "standard_names": ["Payments for Property, Plant and Equipment"],
        "fallback_concepts": [
            "us-gaap:PaymentsToAcquirePropertyPlantAndEquipment",
            "us-gaap:PaymentsToAcquireProductiveAssets",
        ],
        "period_type": "duration",
    },
    "goodwill_impairment": {
        "standard_names": [],
        "fallback_concepts": ["us-gaap:GoodwillImpairmentLoss"],
        "period_type": "duration",
    },
    "total_current_assets": {
        "standard_names": ["Total Current Assets"],
        "fallback_concepts": ["us-gaap:AssetsCurrent"],
        "period_type": "instant",
    },
    "total_current_liabilities": {
        "standard_names": ["Total Current Liabilities"],
        "fallback_concepts": ["us-gaap:LiabilitiesCurrent"],
        "period_type": "instant",
    },
    "accounts_receivable": {
        "standard_names": ["Accounts Receivable"],
        "fallback_concepts": [
            "us-gaap:AccountsReceivableNetCurrent",
            "us-gaap:ReceivablesNetCurrent",
            "us-gaap:AccountsReceivableNet",
            "us-gaap:AccountsReceivableGross",
        ],
        "period_type": "instant",
    },
    "inventory": {
        "standard_names": ["Inventory"],
        "fallback_concepts": [
            "us-gaap:InventoryNet",
            "us-gaap:InventoryGross",
            "us-gaap:InventoryFinishedGoods",
        ],
        "period_type": "instant",
    },
    "goodwill": {
        "standard_names": ["Goodwill"],
        "fallback_concepts": ["us-gaap:Goodwill"],
        "period_type": "instant",
    },
    "long_term_debt": {
        "standard_names": ["Long Term Debt"],
        "fallback_concepts": [
            "us-gaap:LongTermDebtNoncurrent",
            "us-gaap:LongTermDebt",
            "us-gaap:LongTermDebtAndCapitalLeaseObligations",
            "us-gaap:LongTermBorrowings",
        ],
        "period_type": "instant",
    },
    "retained_earnings": {
        "standard_names": ["Retained Earnings"],
        "fallback_concepts": [
            "us-gaap:RetainedEarningsAccumulatedDeficit",
            "us-gaap:RetainedEarnings",
        ],
        "period_type": "instant",
    },
    "property_plant_equipment": {
        "standard_names": ["Property, Plant and Equipment"],
        "fallback_concepts": [
            "us-gaap:PropertyPlantAndEquipmentNet",
            "us-gaap:PropertyPlantAndEquipmentGross",
            "us-gaap:FixedAssets",
        ],
        "period_type": "instant",
    },
    "common_shares_outstanding": {
        "standard_names": ["Common Stock Shares Outstanding"],
        "fallback_concepts": ["us-gaap:CommonStockSharesOutstanding"],
        "period_type": "instant",
    },
}

SUPPORTED_FORMS = {"10-Q", "10-Q/A", "10-K", "10-K/A"}


def extract_company_facts(
    submission_or_filing: Any,
    company_facts_schema: Mapping[str, Mapping[str, Any]] = COMPANY_FACTS_SCHEMA,
) -> CompanyFacts:
    filing, company_ticker = _unwrap_submission(submission_or_filing)

    if filing.form not in SUPPORTED_FORMS:
        raise ValueError(f"Unsupported form {filing.form}. Expected one of {sorted(SUPPORTED_FORMS)}")

    financials = _get_financials(filing)
    xb = getattr(financials, "xb", None) if financials is not None else None
    entity_info = getattr(xb, "entity_info", {}) if xb is not None else {}

    filing_period_end = str(filing.period_of_report) if filing.period_of_report else None
    if not filing_period_end:
        raise ValueError(f"Filing {filing.accession_number} has no period_of_report")

    is_annual = filing.form in {"10-K", "10-K/A"}
    fiscal_period = entity_info.get("fiscal_period")
    fiscal_year_end_month = entity_info.get("fiscal_year_end_month")

    if is_annual:
        fiscal_period = fiscal_period or "FY"
    elif fiscal_period not in {"Q1", "Q2", "Q3", "Q4"}:
        # Filings before ~2013 often omit DocumentFiscalPeriodFocus. Derive the
        # quarter from the period end date relative to the fiscal year end.
        fiscal_period = _derive_fiscal_quarter(filing_period_end, fiscal_year_end_month)

    facts: dict[str, NumericFact] = {}
    extraction_errors: dict[str, str] = {}
    shares_source: str | None = None

    for fact_name, spec in company_facts_schema.items():
        concepts = _concept_candidates_from_standard_names(
            standard_names=list(spec["standard_names"]),
            fallback_concepts=list(spec["fallback_concepts"]),
        )
        value, source = _extract_quarterly_fact_value(
            xb=xb,
            concept_candidates=concepts,
            filing_period_end=filing_period_end,
            value_period_type=str(spec["period_type"]),
            is_annual=is_annual,
        )
        facts[fact_name] = value
        if fact_name == "common_shares_outstanding":
            shares_source = source
        if value is None:
            extraction_errors[fact_name] = "No matching fact found for the filing period."

    # Fallback: calculate total_liabilities from assets - equity if not found
    assets = facts.get("total_assets")
    equity = facts.get("stockholders_equity")
    if facts.get("total_liabilities") is None and assets is not None and equity is not None:
        facts["total_liabilities"] = assets - equity
        if "total_liabilities" in extraction_errors:
            extraction_errors["total_liabilities"] = "Calculated as total_assets - stockholders_equity (concept not found)."

    fiscal_year = entity_info.get("fiscal_year")
    # Map FY to Q4 for easier visualization/grouping; quarterly filings get their quarter number
    if fiscal_period == "FY":
        fiscal_quarter = "4"
    elif fiscal_period and fiscal_period.startswith("Q"):
        fiscal_quarter = fiscal_period.replace("Q", "")
    else:
        fiscal_quarter = None

    return CompanyFacts(
        submission_number=filing.accession_number,
        cik=str(filing.cik).zfill(10),
        company_name=filing.company,
        company_ticker=company_ticker,
        form=filing.form,
        filing_date=str(filing.filing_date) if filing.filing_date else None,
        period_of_report=filing_period_end,
        is_amendment=filing.form.endswith("/A"),
        fiscal_year=str(fiscal_year) if fiscal_year is not None else None,
        fiscal_period=fiscal_period,
        fiscal_quarter=fiscal_quarter,
        fiscal_year_end_month=entity_info.get("fiscal_year_end_month"),
        fiscal_year_end_day=entity_info.get("fiscal_year_end_day"),
        facts=facts,
        extraction_errors=extraction_errors,
        has_xbrl_financials=financials is not None,
        shares_source=shares_source,
    )


def _unwrap_submission(submission_or_filing: Any) -> tuple[Any, str | None]:
    filing = getattr(submission_or_filing, "filing", submission_or_filing)
    company_ticker = getattr(submission_or_filing, "company_ticker", None)
    return filing, company_ticker


def _derive_fiscal_quarter(period_end: str, fiscal_year_end_month: Any | None) -> str:
    """Derive Q1-Q4 from the period end date relative to the fiscal year end.

    Used for older 10-Q filings that omit the DocumentFiscalPeriodFocus tag.
    Falls back to a calendar year end (December) when the fiscal year end month
    is unknown.
    """
    period_end_month = pd.to_datetime(period_end, errors="coerce").month
    if period_end_month is None or pd.isna(period_end_month):
        raise ValueError(f"Cannot derive fiscal quarter from period_of_report={period_end!r}")

    fye_month = int(fiscal_year_end_month) if fiscal_year_end_month else 12
    months_into_year = (int(period_end_month) - fye_month) % 12
    quarter = round(months_into_year / 3)
    # months_into_year == 0 means the period ends on the fiscal year end (Q4/FY);
    # for a 10-Q the next-closest quarter is Q4.
    quarter = 4 if quarter in (0, 4) else quarter
    return f"Q{quarter}"


def _get_financials(filing: Any) -> Any | None:
    try:
        report = filing.obj()
        financials = getattr(report, "financials", None) if report is not None else None
        if financials is not None:
            return financials
    except Exception:
        pass

    try:
        from edgar.financials import Financials

        return Financials.extract(filing)
    except Exception:
        return None


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen = set()
    output = []
    for item in items:
        if item not in seen:
            seen.add(item)
            output.append(item)
    return output


def _concept_candidates_from_standard_names(standard_names: list[str], fallback_concepts: list[str]) -> list[str]:
    from edgar.xbrl.standardization import get_default_store

    store = get_default_store()
    mapped: list[str] = []
    for name in standard_names:
        mapped.extend(store.mappings.get(name, []))

    return _dedupe_preserve_order(mapped + fallback_concepts)


def _extract_quarterly_fact_value(
    xb: Any,
    concept_candidates: list[str],
    filing_period_end: str | None,
    value_period_type: str,
    is_annual: bool,
) -> tuple[NumericFact, str | None]:
    if xb is None or not filing_period_end:
        return None, None

    for concept_name in concept_candidates:
        try:
            df = xb.facts.query().by_concept(concept_name, exact=True).to_dataframe()
        except Exception:
            continue

        if df is None or len(df) == 0 or "numeric_value" not in df.columns:
            continue

        # Consolidated totals only: drop segment/dimension breakdowns.
        if "is_dimensioned" in df.columns:
            df = df[~df["is_dimensioned"].fillna(False)]

        if "period_type" in df.columns:
            df = df[df["period_type"] == value_period_type]

        if value_period_type == "instant":
            if "period_instant" in df.columns:
                df = df[df["period_instant"] == filing_period_end]
        else:
            if "period_end" in df.columns:
                df = df[df["period_end"] == filing_period_end]
            # Multiple durations can end at the same date (discrete quarter vs
            # year-to-date vs full year). Pick the full-year span for annual
            # filings and the shortest (discrete quarter) span otherwise.
            if len(df) > 1 and "period_start" in df.columns and "period_end" in df.columns:
                span = (
                    pd.to_datetime(df["period_end"], errors="coerce")
                    - pd.to_datetime(df["period_start"], errors="coerce")
                ).dt.days
                target_span = span.max() if is_annual else span.min()
                df = df[span == target_span]

        numeric = df["numeric_value"].dropna()
        if len(numeric) > 0:
            return float(numeric.iloc[0]), concept_name

    return None, None