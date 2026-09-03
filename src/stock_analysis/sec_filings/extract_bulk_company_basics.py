from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from edgar.entity.models import FinancialFact
from edgar.standardization import get_synonym_groups
from edgar.ttm import TTMCalculator


_SUPPORTED_FORMS = {"10-K", "10-K/A", "10-Q", "10-Q/A"}
# Mandatory: a company is skipped entirely if any of these is missing (see
# _extract_company_basics_rows). These also define `common_dates`, the set of
# period ends every row is built from.
_FLOW_METRICS = ("revenue", "net_income", "operating_income", "operating_cash_flow")
# Best-effort: not every filer tags these (e.g. MSFT has no combined SG&A concept),
# so a missing one only nulls that column instead of dropping the company.
_OPTIONAL_FLOW_METRICS = (
    "cost_of_revenue",
    "sga_expense",
    "depreciation_and_amortization",
    "capex",
    "goodwill_impairment",
)
_INSTANT_METRICS = (
    "total_assets",
    "total_liabilities",
    "stockholders_equity",
    "total_current_assets",
    "total_current_liabilities",
    "accounts_receivable",
    "inventory",
    "goodwill",
    "long_term_debt",
    "retained_earnings",
    "property_plant_equipment",
    "common_shares_outstanding",
)
_MIN_COMMON_QUARTERS = 4

# No built-in synonym group for goodwill impairment; register one so the bulk
# pipeline can look it up like any other optional flow metric.
get_synonym_groups().register_group(
    name="goodwill_impairment",
    synonyms=["GoodwillImpairmentLoss", "GoodwillAndIntangibleAssetImpairment"],
    description="Goodwill impairment loss",
    category="income_statement",
)

# Matches the per-submission `basics` schema (see basics_modelling.ipynb) so both
# pipelines can feed the same `src/stock_analysis/features/` functions.
_BASICS_SCHEMA = pa.schema(
    [
        ("submission_number", pa.string()),
        ("cik", pa.string()),
        ("company_name", pa.string()),
        ("company_ticker", pa.string()),
        ("form", pa.string()),
        ("is_amendment", pa.bool_()),
        ("filing_date", pa.date32()),
        ("period_of_report", pa.string()),
        ("period_end", pa.date32()),
        ("fiscal_year", pa.int32()),
        ("fiscal_quarter", pa.int8()),
        ("calendar_quarter", pa.int8()),
        ("fiscal_period", pa.string()),
        ("calendar_period", pa.string()),
        ("has_xbrl_financials", pa.bool_()),
        ("revenue", pa.float64()),
        ("net_income", pa.float64()),
        ("operating_income", pa.float64()),
        ("operating_cash_flow", pa.float64()),
        ("cost_of_revenue", pa.float64()),
        ("sga_expense", pa.float64()),
        ("depreciation_and_amortization", pa.float64()),
        ("capex", pa.float64()),
        ("goodwill_impairment", pa.float64()),
        ("total_assets", pa.float64()),
        ("total_liabilities", pa.float64()),
        ("stockholders_equity", pa.float64()),
        ("total_current_assets", pa.float64()),
        ("total_current_liabilities", pa.float64()),
        ("accounts_receivable", pa.float64()),
        ("inventory", pa.float64()),
        ("goodwill", pa.float64()),
        ("long_term_debt", pa.float64()),
        ("retained_earnings", pa.float64()),
        ("property_plant_equipment", pa.float64()),
        ("common_shares_outstanding", pa.float64()),
    ]
)


@dataclass(frozen=True)
class BulkExtractionSummary:
    source_files: int
    companies_written: int
    companies_skipped: int
    rows_written: int
    skip_reasons: dict[str, int]
    output_path: str
    concept_inventory_path: str
    summary_path: str


def extract_bulk_company_basics(
    company_facts_path: Path,
    output_path: Path,
    ticker_reference_path: Path | None = None,
    publicly_traded_only: bool = True,
    diagnostics_path: Path | None = None,
) -> BulkExtractionSummary:
    """Build the bulk `basics` frame from the SEC bulk Company Facts snapshot.

    Parses every `CIK*.json` file directly (no `Filing`/XBRL objects), quarterizes
    flow metrics via `edgar.ttm.TTMCalculator`, and aligns balance-sheet metrics to
    the same period_end dates. Output columns match the per-submission `basics`
    schema (see `basics_modelling.ipynb`) so both pipelines can feed the same
    `src/stock_analysis/features/` functions for TTM/trend/rule_of_40.

    `diagnostics_path` is the directory for the concept-inventory parquet and the
    run summary json (parsing diagnostics, not part of the `basics` data model).
    Defaults to `output_path`'s own directory if not given.
    """
    company_facts_path = company_facts_path.expanduser().resolve()
    output_path = output_path.expanduser().resolve()
    if ticker_reference_path is None:
        ticker_reference_path = company_facts_path.parent / "reference" / "company_tickers.json"

    all_source_files = sorted(company_facts_path.glob("CIK*.json"))
    if not all_source_files:
        raise FileNotFoundError(f"No CIK*.json files found under {company_facts_path}")

    ticker_by_cik = _load_tickers(ticker_reference_path.expanduser())
    if publicly_traded_only and not ticker_by_cik:
        raise FileNotFoundError(
            f"A non-empty SEC ticker reference is required: {ticker_reference_path}"
        )

    source_files = all_source_files
    excluded_source_files = 0
    if publicly_traded_only:
        source_files = [
            source_path
            for source_path in all_source_files
            if int(source_path.stem.removeprefix("CIK")) in ticker_by_cik
        ]
        excluded_source_files = len(all_source_files) - len(source_files)

    synonym_groups = get_synonym_groups()
    metric_concepts = {
        metric: list(synonym_groups.get_group(metric).synonyms)
        for metric in (*_FLOW_METRICS, *_OPTIONAL_FLOW_METRICS, *_INSTANT_METRICS)
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_output_path = output_path.with_suffix(output_path.suffix + ".tmp")
    diagnostics_dir = (
        diagnostics_path.expanduser().resolve() if diagnostics_path is not None else output_path.parent
    )
    diagnostics_dir.mkdir(parents=True, exist_ok=True)
    concept_inventory_path = diagnostics_dir / f"{output_path.stem}_concepts.parquet"
    summary_path = diagnostics_dir / f"{output_path.stem}_summary.json"

    concept_company_counts: Counter[tuple[str, str, str]] = Counter()
    concept_fact_counts: Counter[tuple[str, str, str]] = Counter()
    skip_reasons: Counter[str] = Counter()
    if excluded_source_files:
        skip_reasons["not_publicly_traded"] = excluded_source_files
    companies_written = 0
    rows_written = 0
    row_buffer: list[dict[str, Any]] = []

    with pq.ParquetWriter(temporary_output_path, _BASICS_SCHEMA, compression="zstd") as writer:
        for source_path in source_files:
            try:
                payload = json.loads(source_path.read_text())
            except (OSError, json.JSONDecodeError):
                skip_reasons["invalid_json"] += 1
                continue

            source_cik = int(source_path.stem.removeprefix("CIK"))
            payload.setdefault("cik", source_cik)
            _update_concept_inventory(payload, concept_company_counts, concept_fact_counts)
            rows, skip_reason = _extract_company_basics_rows(
                payload=payload,
                ticker=ticker_by_cik.get(source_cik),
                metric_concepts=metric_concepts,
            )
            if not rows:
                skip_reasons[skip_reason or "no_usable_facts"] += 1
                continue

            companies_written += 1
            rows_written += len(rows)
            row_buffer.extend(rows)
            if len(row_buffer) >= 50_000:
                writer.write_table(pa.Table.from_pylist(row_buffer, schema=_BASICS_SCHEMA))
                row_buffer.clear()

        if row_buffer:
            writer.write_table(pa.Table.from_pylist(row_buffer, schema=_BASICS_SCHEMA))

    temporary_output_path.replace(output_path)
    _write_concept_inventory(
        concept_inventory_path,
        concept_company_counts=concept_company_counts,
        concept_fact_counts=concept_fact_counts,
    )

    summary = BulkExtractionSummary(
        source_files=len(all_source_files),
        companies_written=companies_written,
        companies_skipped=len(all_source_files) - companies_written,
        rows_written=rows_written,
        skip_reasons=dict(sorted(skip_reasons.items())),
        output_path=str(output_path),
        concept_inventory_path=str(concept_inventory_path),
        summary_path=str(summary_path),
    )
    summary_path.write_text(json.dumps(asdict(summary), indent=2, ensure_ascii=False) + "\n")
    return summary


def _extract_company_basics_rows(
    payload: dict[str, Any],
    ticker: str | None,
    metric_concepts: dict[str, list[str]],
) -> tuple[list[dict[str, Any]], str | None]:
    quarterized: dict[str, dict[date, FinancialFact]] = {}
    for metric in _FLOW_METRICS:
        facts_by_date = _quarterize_metric(payload, metric_concepts[metric])
        if not facts_by_date:
            return [], f"missing_{metric}"
        quarterized[metric] = facts_by_date

    common_dates = sorted(set.intersection(*(set(facts) for facts in quarterized.values())))
    if len(common_dates) < _MIN_COMMON_QUARTERS:
        return [], "fewer_than_4_common_quarters"
    if not _is_contiguous_quarter_window(common_dates):
        return [], "non_contiguous_common_quarters"

    # Optional: quarterize best-effort, but a missing one only nulls its column
    # for a period (via .get() below) instead of dropping the company.
    for metric in _OPTIONAL_FLOW_METRICS:
        quarterized[metric] = _quarterize_metric(payload, metric_concepts[metric])

    instant_values = {
        metric: _align_instant_metric(
            payload,
            metric_concepts[metric],
            set(common_dates),
            allowed_units={"shares"} if metric == "common_shares_outstanding" else {"USD"},
        )
        for metric in _INSTANT_METRICS
    }

    fiscal_year_end_month = _fiscal_year_end_month(payload, metric_concepts["revenue"])
    cik = str(payload.get("cik", "")).zfill(10)
    company_name = str(payload.get("entityName", ""))
    rows: list[dict[str, Any]] = []

    for period_end in common_dates:
        fiscal_year, fiscal_quarter = _fiscal_coordinates(period_end, fiscal_year_end_month)
        calendar_anchor = date.fromordinal(period_end.toordinal() - 15)
        calendar_quarter = (calendar_anchor.month - 1) // 3 + 1

        # Provenance (submission_number/form/filing_date/is_amendment) is taken from
        # the revenue fact for this period. Other metrics for the same period_end
        # can, in principle, come from a different accession (e.g. a restatement),
        # so this is a representative, not exhaustive, attribution.
        revenue_fact = quarterized["revenue"][period_end]

        rows.append(
            {
                "submission_number": revenue_fact.accession or None,
                "cik": cik,
                "company_name": company_name,
                "company_ticker": ticker,
                "form": revenue_fact.form_type or None,
                "is_amendment": bool(
                    revenue_fact.form_type and revenue_fact.form_type.endswith("/A")
                ),
                "filing_date": revenue_fact.filing_date,
                "period_of_report": period_end.isoformat(),
                "period_end": period_end,
                "fiscal_year": fiscal_year,
                "fiscal_quarter": fiscal_quarter,
                "calendar_quarter": calendar_quarter,
                "fiscal_period": f"{fiscal_year}{fiscal_quarter:02d}",
                "calendar_period": f"{calendar_anchor.year}{calendar_quarter:02d}",
                "has_xbrl_financials": True,
                "revenue": revenue_fact.numeric_value,
                "net_income": quarterized["net_income"][period_end].numeric_value,
                "operating_income": quarterized["operating_income"][period_end].numeric_value,
                "operating_cash_flow": quarterized["operating_cash_flow"][period_end].numeric_value,
                "cost_of_revenue": _optional_value(quarterized["cost_of_revenue"], period_end),
                "sga_expense": _optional_value(quarterized["sga_expense"], period_end),
                "depreciation_and_amortization": _optional_value(
                    quarterized["depreciation_and_amortization"], period_end
                ),
                "capex": _optional_value(quarterized["capex"], period_end),
                "goodwill_impairment": _optional_value(quarterized["goodwill_impairment"], period_end),
                "total_assets": instant_values["total_assets"].get(period_end),
                "total_liabilities": instant_values["total_liabilities"].get(period_end),
                "stockholders_equity": instant_values["stockholders_equity"].get(period_end),
                "total_current_assets": instant_values["total_current_assets"].get(period_end),
                "total_current_liabilities": instant_values["total_current_liabilities"].get(period_end),
                "accounts_receivable": instant_values["accounts_receivable"].get(period_end),
                "inventory": instant_values["inventory"].get(period_end),
                "goodwill": instant_values["goodwill"].get(period_end),
                "long_term_debt": instant_values["long_term_debt"].get(period_end),
                "retained_earnings": instant_values["retained_earnings"].get(period_end),
                "property_plant_equipment": instant_values["property_plant_equipment"].get(period_end),
                "common_shares_outstanding": instant_values["common_shares_outstanding"].get(period_end),
            }
        )

    return rows, None


def _optional_value(facts_by_date: dict[date, FinancialFact], period_end: date) -> float | None:
    fact = facts_by_date.get(period_end)
    return fact.numeric_value if fact is not None else None


def _quarterize_metric(payload: dict[str, Any], concepts: list[str]) -> dict[date, FinancialFact]:
    quarterized: dict[date, tuple[int, FinancialFact]] = {}
    facts_by_taxonomy = payload.get("facts", {})

    for priority, concept in enumerate(concepts):
        concept_facts = _read_concept_facts(facts_by_taxonomy, concept)
        if not concept_facts:
            continue
        try:
            facts = TTMCalculator(concept_facts).quarterize()
        except (TypeError, ValueError):
            continue
        for fact in facts:
            if fact.period_end is None or fact.numeric_value is None:
                continue
            existing = quarterized.get(fact.period_end)
            candidate_key = (fact.filing_date or date.min, -priority)
            existing_key = (
                (existing[1].filing_date or date.min),
                -existing[0],
            ) if existing else None
            if existing is None or candidate_key > existing_key:
                quarterized[fact.period_end] = (priority, fact)

    return {period_end: item[1] for period_end, item in quarterized.items()}


def _align_instant_metric(
    payload: dict[str, Any],
    concepts: list[str],
    target_dates: set[date],
    allowed_units: set[str] = frozenset({"USD"}),
) -> dict[date, float]:
    """Pick the best instant (point-in-time) fact for each target period_end.

    Unlike flow metrics, instant facts (balance-sheet items) need no
    quarterization - just the value reported as of each period_end, preferring
    the most recently filed value when more than one concept/filing reports it.
    """
    best: dict[date, tuple[int, FinancialFact]] = {}
    facts_by_taxonomy = payload.get("facts", {})

    for priority, concept in enumerate(concepts):
        for fact in _read_concept_facts(facts_by_taxonomy, concept, allowed_units=allowed_units):
            if fact.period_type != "instant" or fact.period_end not in target_dates:
                continue
            existing = best.get(fact.period_end)
            candidate_key = (fact.filing_date or date.min, -priority)
            existing_key = (
                (existing[1].filing_date or date.min),
                -existing[0],
            ) if existing else None
            if existing is None or candidate_key > existing_key:
                best[fact.period_end] = (priority, fact)

    return {period_end: item[1].numeric_value for period_end, item in best.items()}


def _read_concept_facts(
    facts_by_taxonomy: dict[str, Any],
    concept: str,
    allowed_units: set[str] = frozenset({"USD"}),
) -> list[FinancialFact]:
    output: list[FinancialFact] = []
    for taxonomy, taxonomy_facts in facts_by_taxonomy.items():
        concept_data = taxonomy_facts.get(concept)
        if not concept_data:
            continue
        for unit, records in concept_data.get("units", {}).items():
            if unit.upper() not in {u.upper() for u in allowed_units}:
                continue
            for record in records:
                if record.get("form") not in _SUPPORTED_FORMS:
                    continue
                value = record.get("val")
                period_end = _parse_date(record.get("end"))
                if not isinstance(value, (int, float)) or period_end is None:
                    continue
                period_start = _parse_date(record.get("start"))
                output.append(
                    FinancialFact(
                        concept=f"{taxonomy}:{concept}",
                        taxonomy=taxonomy,
                        label=str(concept_data.get("label", concept)),
                        value=value,
                        numeric_value=float(value),
                        unit=unit,
                        period_start=period_start,
                        period_end=period_end,
                        period_type="duration" if period_start else "instant",
                        fiscal_year=int(record.get("fy") or 0),
                        fiscal_period=str(record.get("fp") or ""),
                        filing_date=_parse_date(record.get("filed")),
                        form_type=str(record.get("form") or ""),
                        accession=str(record.get("accn") or ""),
                    )
                )
    return output


def _fiscal_year_end_month(payload: dict[str, Any], revenue_concepts: list[str]) -> int:
    months: Counter[int] = Counter()
    facts_by_taxonomy = payload.get("facts", {})
    for concept in revenue_concepts:
        for fact in _read_concept_facts(facts_by_taxonomy, concept):
            if fact.fiscal_period == "FY" and fact.period_end:
                months[fact.period_end.month] += 1
    return months.most_common(1)[0][0] if months else 12


def _fiscal_coordinates(period_end: date, fiscal_year_end_month: int) -> tuple[int, int]:
    anchor = date.fromordinal(period_end.toordinal() - 15)
    months_after_year_end = (anchor.month - fiscal_year_end_month) % 12
    fiscal_quarter = 4 if months_after_year_end == 0 else round(months_after_year_end / 3)
    fiscal_year = anchor.year + int(fiscal_year_end_month != 12 and anchor.month > fiscal_year_end_month)
    return fiscal_year, fiscal_quarter


def _is_contiguous_quarter_window(periods: list[date]) -> bool:
    return all(60 <= (current - previous).days <= 130 for previous, current in zip(periods, periods[1:]))


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except ValueError:
        return None


def _load_tickers(path: Path) -> dict[int, str]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text())
    output: dict[int, str] = {}
    for record in payload.values():
        cik = int(record["cik_str"])
        output.setdefault(cik, str(record["ticker"]))
    return output


def _update_concept_inventory(
    payload: dict[str, Any],
    company_counts: Counter[tuple[str, str, str]],
    fact_counts: Counter[tuple[str, str, str]],
) -> None:
    for taxonomy, taxonomy_facts in payload.get("facts", {}).items():
        for concept, concept_data in taxonomy_facts.items():
            key = (taxonomy, concept, str(concept_data.get("label", concept)))
            company_counts[key] += 1
            fact_counts[key] += sum(len(records) for records in concept_data.get("units", {}).values())


def _write_concept_inventory(
    path: Path,
    concept_company_counts: Counter[tuple[str, str, str]],
    concept_fact_counts: Counter[tuple[str, str, str]],
) -> None:
    rows = [
        {
            "taxonomy": key[0],
            "concept": key[1],
            "label": key[2],
            "company_count": company_count,
            "fact_count": concept_fact_counts[key],
        }
        for key, company_count in concept_company_counts.most_common()
    ]
    pq.write_table(pa.Table.from_pylist(rows), path, compression="zstd")
