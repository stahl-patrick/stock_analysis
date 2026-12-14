from __future__ import annotations

import json
from collections import Counter
from collections.abc import Set
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from edgar.entity.models import FinancialFact
from edgar.standardization import get_synonym_groups
from edgar.ttm import TTMCalculator

from stock_analysis.basics.fiscal_coordinates import (
    anchor_period_end,
    derive_fiscal_coordinates,
    derive_fiscal_year_end_month,
)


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
_WEIGHTED_AVERAGE_DILUTED_SHARES = (
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingDiluted",
    "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
)
_MIN_COMMON_QUARTERS = 4
# Look-back for deciding whether two synonym tags are aliases around a missing quarter.
_ALIAS_WINDOW_DAYS = 450


def _ensure_custom_synonym_groups(synonym_groups: Any) -> None:
    """Register project-specific synonym groups idempotently at extraction time."""
    if synonym_groups.get_group("goodwill_impairment") is None:
        synonym_groups.register_group(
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
        ("form", pa.string()),
        ("is_amendment", pa.bool_()),
        ("filing_date", pa.date32()),
        ("period_end", pa.date32()),
        ("fiscal_year", pa.int32()),
        ("fiscal_quarter", pa.int8()),
        ("calendar_quarter", pa.int8()),
        ("fiscal_period", pa.string()),
        ("calendar_period", pa.string()),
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
        ("shares_source", pa.string()),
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
    publicly_traded_only: bool = False,
    diagnostics_path: Path | None = None,
    workers: int = 1,
) -> BulkExtractionSummary:
    """Build the bulk `basics` frame from the SEC bulk Company Facts snapshot.

    Parses every `CIK*.json` file directly (no `Filing`/XBRL objects), quarterizes
    flow metrics via `edgar.ttm.TTMCalculator`, and aligns balance-sheet metrics to
    the same period_end dates. Output columns match the per-submission `basics`
    schema (see `basics_modelling.ipynb`) so both pipelines can feed the same
    `src/stock_analysis/features/` functions for TTM/trend/rule_of_40.

    Includes delisted/unlisted SEC 10-K/10-Q filers by default (`publicly_traded_only=False`).
    Set `publicly_traded_only=True` to restrict to CIKs in `ticker_reference_path`.

    `diagnostics_path` is the directory for the concept-inventory parquet and the
    run summary json (parsing diagnostics, not part of the `basics` data model).
    Defaults to `output_path`'s own directory if not given.
    `workers` controls independent company extraction processes; 1 runs serially.
    Writing and diagnostic aggregation remain in the parent process.
    """
    if workers < 1:
        raise ValueError("workers must be at least 1")
    company_facts_path = company_facts_path.expanduser().resolve()
    output_path = output_path.expanduser().resolve()

    all_source_files = sorted(company_facts_path.glob("CIK*.json"))
    if not all_source_files:
        raise FileNotFoundError(f"No CIK*.json files found under {company_facts_path}")

    source_files = all_source_files
    excluded_source_files = 0
    if publicly_traded_only:
        if ticker_reference_path is None:
            ticker_reference_path = company_facts_path.parent / "reference" / "company_tickers.json"
        ticker_by_cik = _load_tickers(ticker_reference_path.expanduser())
        if not ticker_by_cik:
            raise FileNotFoundError(
                f"A non-empty SEC ticker reference is required: {ticker_reference_path}"
            )
        source_files = [
            source_path
            for source_path in all_source_files
            if int(source_path.stem.removeprefix("CIK")) in ticker_by_cik
        ]
        excluded_source_files = len(all_source_files) - len(source_files)

    synonym_groups = get_synonym_groups()
    _ensure_custom_synonym_groups(synonym_groups)
    metric_concepts = {}
    for metric in (*_FLOW_METRICS, *_OPTIONAL_FLOW_METRICS, *_INSTANT_METRICS):
        group = synonym_groups.get_group(metric)
        if group is None:
            raise ValueError(f"EdgarTools has no synonym group for {metric!r}")
        metric_concepts[metric] = list(group.synonyms)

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

    extract_source = partial(_extract_source_file, metric_concepts=metric_concepts)
    with ExitStack() as stack:
        if workers == 1 or not source_files:
            results = map(extract_source, source_files)
        else:
            pool = stack.enter_context(get_context("spawn").Pool(processes=workers))
            results = pool.imap(extract_source, source_files, chunksize=1)
        writer = stack.enter_context(
            pq.ParquetWriter(temporary_output_path, _BASICS_SCHEMA, compression="zstd")
        )
        for rows, skip_reason, company_counts, fact_counts in results:
            concept_company_counts.update(company_counts)
            concept_fact_counts.update(fact_counts)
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


def _extract_source_file(
    source_path: Path,
    metric_concepts: dict[str, list[str]],
) -> tuple[
    list[dict[str, Any]],
    str | None,
    Counter[tuple[str, str, str]],
    Counter[tuple[str, str, str]],
]:
    company_counts: Counter[tuple[str, str, str]] = Counter()
    fact_counts: Counter[tuple[str, str, str]] = Counter()
    try:
        payload = json.loads(source_path.read_text())
    except (OSError, json.JSONDecodeError):
        return [], "invalid_json", company_counts, fact_counts
    payload.setdefault("cik", int(source_path.stem.removeprefix("CIK")))
    _update_concept_inventory(payload, company_counts, fact_counts)
    rows, skip_reason = _extract_company_basics_rows(payload, metric_concepts)
    return rows, skip_reason, company_counts, fact_counts


def _extract_company_basics_rows(
    payload: dict[str, Any],
    metric_concepts: dict[str, list[str]],
) -> tuple[list[dict[str, Any]], str | None]:
    quarterized: dict[str, dict[date, FinancialFact]] = {}
    first_reported: dict[str, dict[date, FinancialFact]] = {}
    for metric in _FLOW_METRICS:
        facts_by_date, first_reported[metric] = _quarterize_metric(payload, metric_concepts[metric])
        if not facts_by_date:
            return [], f"missing_{metric}"
        quarterized[metric] = facts_by_date

    all_common_dates = sorted(set.intersection(*(set(facts) for facts in quarterized.values())))
    if len(all_common_dates) < _MIN_COMMON_QUARTERS:
        return [], "fewer_than_4_common_quarters"
    # Row-based TTM/YoY features need consecutive quarters, so history before the most
    # recent gap is dropped rather than the whole company.
    common_dates = _latest_contiguous_run(all_common_dates)
    if len(common_dates) < _MIN_COMMON_QUARTERS:
        return [], "non_contiguous_common_quarters"

    # Optional: quarterize best-effort, but a missing one only nulls its column
    # for a period (via .get() below) instead of dropping the company.
    for metric in _OPTIONAL_FLOW_METRICS:
        quarterized[metric], _ = _quarterize_metric(payload, metric_concepts[metric])

    instant_values = {
        metric: _align_instant_metric(
            payload,
            metric_concepts[metric],
            set(common_dates),
            allowed_units={"USD"},
        )
        for metric in _INSTANT_METRICS
        if metric != "common_shares_outstanding"
    }

    fiscal_year_end_month = _fiscal_year_end_month(payload, metric_concepts["revenue"])
    cik = str(payload.get("cik", "")).zfill(10)
    provenance_by_period: dict[date, FinancialFact] = {}
    for period_end in common_dates:
        first_reports = [first_reported[metric].get(period_end) for metric in _FLOW_METRICS]
        provenance_by_period[period_end] = max(
            (fact for fact in first_reports if fact is not None),
            key=_report_order,
            default=quarterized["revenue"][period_end],
        )
    shares_by_period = _resolve_common_shares_outstanding(
        payload,
        metric_concepts["common_shares_outstanding"],
        provenance_by_period,
    )
    rows: list[dict[str, Any]] = []

    for period_end in common_dates:
        fiscal_year, fiscal_quarter = derive_fiscal_coordinates(period_end, fiscal_year_end_month)
        calendar_anchor = anchor_period_end(period_end)
        calendar_quarter = (calendar_anchor.month - 1) // 3 + 1

        # Provenance (submission_number/form/filing_date/is_amendment) is the filing
        # that made the period available: the latest of the mandatory flow metrics'
        # first reports. Values are the latest reported ones, so a later restatement
        # changes the value but not this date.
        revenue_fact = quarterized["revenue"][period_end]
        provenance = provenance_by_period[period_end]

        total_assets = instant_values["total_assets"].get(period_end)
        total_liabilities = instant_values["total_liabilities"].get(period_end)
        stockholders_equity = instant_values["stockholders_equity"].get(period_end)
        if total_liabilities is None and total_assets is not None and stockholders_equity is not None:
            total_liabilities = total_assets - stockholders_equity

        rows.append(
            {
                "submission_number": provenance.accession or None,
                "cik": cik,
                "form": provenance.form_type or None,
                "is_amendment": bool(
                    provenance.form_type and provenance.form_type.endswith("/A")
                ),
                "filing_date": provenance.filing_date,
                "period_end": period_end,
                "fiscal_year": fiscal_year,
                "fiscal_quarter": fiscal_quarter,
                "calendar_quarter": calendar_quarter,
                "fiscal_period": f"{fiscal_year}{fiscal_quarter:02d}",
                "calendar_period": f"{calendar_anchor.year}{calendar_quarter:02d}",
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
                "total_assets": total_assets,
                "total_liabilities": total_liabilities,
                "stockholders_equity": stockholders_equity,
                "total_current_assets": instant_values["total_current_assets"].get(period_end),
                "total_current_liabilities": instant_values["total_current_liabilities"].get(period_end),
                "accounts_receivable": instant_values["accounts_receivable"].get(period_end),
                "inventory": instant_values["inventory"].get(period_end),
                "goodwill": instant_values["goodwill"].get(period_end),
                "long_term_debt": instant_values["long_term_debt"].get(period_end),
                "retained_earnings": instant_values["retained_earnings"].get(period_end),
                "property_plant_equipment": instant_values["property_plant_equipment"].get(period_end),
                "common_shares_outstanding": shares_by_period[period_end][0],
                "shares_source": shares_by_period[period_end][1],
            }
        )

    return rows, None


def _optional_value(facts_by_date: dict[date, FinancialFact], period_end: date) -> float | None:
    fact = facts_by_date.get(period_end)
    return fact.numeric_value if fact is not None else None


def _report_order(fact: FinancialFact) -> tuple[date, str]:
    return fact.filing_date or date.min, fact.accession or ""


def _quarterize_metric(
    payload: dict[str, Any], concepts: list[str]
) -> tuple[dict[date, FinancialFact], dict[date, FinancialFact]]:
    """Return the latest discrete-quarter fact per period_end, and the earliest filed
    duration fact ending on each period_end.

    `TTMCalculator` keeps the most recently filed fact per period, usually a later
    report's comparative column, so the original report is taken from the raw facts.
    A fact filed before its period ends is invalid and never counts as the first report.
    Quarters are derived per tag first; gaps are then filled across alias tags.
    """
    quarterized: dict[date, tuple[int, FinancialFact]] = {}
    first_reported: dict[date, FinancialFact] = {}
    facts_by_taxonomy = payload.get("facts", {})
    facts_by_concept: list[list[FinancialFact]] = []

    for priority, concept in enumerate(concepts):
        concept_facts = _read_concept_facts(facts_by_taxonomy, concept)
        if not concept_facts:
            continue
        facts_by_concept.append(concept_facts)
        for fact in concept_facts:
            if (
                fact.period_type != "duration"
                or fact.filing_date is None
                or fact.filing_date < fact.period_end
            ):
                continue
            existing_first = first_reported.get(fact.period_end)
            if existing_first is None or _report_order(fact) < _report_order(existing_first):
                first_reported[fact.period_end] = fact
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
            if existing_key is None or candidate_key > existing_key:
                quarterized[fact.period_end] = (priority, fact)

    selected = {period_end: item[1] for period_end, item in quarterized.items()}
    if len(facts_by_concept) > 1:
        _fill_gaps_across_alias_tags(selected, facts_by_concept)
    return selected, first_reported


def _fill_gaps_across_alias_tags(
    selected: dict[date, FinancialFact], facts_by_concept: list[list[FinancialFact]]
) -> None:
    """Derive quarters no single tag can, from tags that agree around the gap.

    A filer that moves a line to another synonym tag mid-year (nine months under one
    tag, the fiscal year under another) leaves a quarter no single tag can derive. For
    each such period end, tags count as aliases when their latest amounts agree on every
    period they share that ends within `_ALIAS_WINDOW_DAYS` before it; older differences
    (e.g. while there were discontinued operations) do not matter. A restatement within
    that window (e.g. after a spin-off) signals a changed basis, so the gap stays unfilled
    rather than mixing measures. Only gaps are filled.
    """
    gaps = sorted(
        {
            fact.period_end
            for facts in facts_by_concept
            for fact in facts
            if fact.period_type == "duration" and fact.period_end is not None
        }
        - selected.keys()
    )
    for gap in gaps:
        window_start = gap - timedelta(days=_ALIAS_WINDOW_DAYS)
        alias_facts: list[FinancialFact] = []
        alias_values: list[dict[tuple[date | None, date], float]] = []
        for facts in facts_by_concept:
            window = [fact for fact in facts if window_start < fact.period_end <= gap]
            if not window:
                continue
            values = _latest_values(window)
            if all(_agree(values, other) for other in alias_values):
                alias_values.append(values)
                alias_facts.extend(window)
        if len(alias_values) < 2 or _restated(alias_facts):
            continue
        try:
            combined = TTMCalculator(alias_facts).quarterize()
        except (TypeError, ValueError):
            continue
        fill = next(
            (fact for fact in combined if fact.period_end == gap and fact.numeric_value is not None),
            None,
        )
        if fill is not None:
            selected[gap] = fill


def _latest_values(facts: list[FinancialFact]) -> dict[tuple[date | None, date], float]:
    latest: dict[tuple[date | None, date], FinancialFact] = {}
    for fact in facts:
        key = (fact.period_start, fact.period_end)
        if key not in latest or _report_order(fact) > _report_order(latest[key]):
            latest[key] = fact
    return {key: fact.numeric_value for key, fact in latest.items()}


def _restated(facts: list[FinancialFact]) -> bool:
    """True when one tag reports different amounts for the same period in different filings."""
    amounts: dict[tuple[str, date | None, date], float] = {}
    for fact in facts:
        key = (fact.concept, fact.period_start, fact.period_end)
        previous = amounts.setdefault(key, fact.numeric_value)
        if abs(previous - fact.numeric_value) > 0.005 * max(abs(previous), abs(fact.numeric_value), 1.0):
            return True
    return False


def _agree(
    left: dict[tuple[date | None, date], float],
    right: dict[tuple[date | None, date], float],
) -> bool:
    """True when two tags report the same amount wherever they cover the same period."""
    return all(
        abs(value - right[key]) <= 0.005 * max(abs(value), abs(right[key]), 1.0)
        for key, value in left.items()
        if key in right
    )


def _align_instant_metric(
    payload: dict[str, Any],
    concepts: list[str],
    target_dates: set[date],
    allowed_units: Set[str] = frozenset({"USD"}),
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
            if existing_key is None or candidate_key > existing_key:
                best[fact.period_end] = (priority, fact)

    return {
        period_end: value
        for period_end, (_, fact) in best.items()
        if (value := fact.numeric_value) is not None
    }


def _resolve_common_shares_outstanding(
    payload: dict[str, Any],
    common_share_concepts: list[str],
    provenance_by_period: dict[date, FinancialFact],
) -> dict[date, tuple[float | None, str | None]]:
    """Resolve point-in-time shares, then filing-cover, carry-forward and diluted fallbacks."""
    facts_by_taxonomy = payload.get("facts", {})
    direct_candidates: dict[date, list[tuple[int, FinancialFact]]] = {}
    for priority, concept in enumerate(common_share_concepts):
        for fact in _read_concept_facts(facts_by_taxonomy, concept, allowed_units={"shares"}):
            if fact.period_type != "instant" or fact.numeric_value <= 0:
                continue
            direct_candidates.setdefault(fact.period_end, []).append((priority, fact))

    direct: dict[date, tuple[float, str]] = {}
    for period_end, candidates in direct_candidates.items():
        priority, selected = max(
            candidates,
            key=lambda item: (item[1].filing_date or date.min, -item[0]),
        )
        accession = _normalize_accession(selected.accession)
        filing_facts = [
            fact for candidate_priority, fact in candidates
            if candidate_priority == priority
            and accession
            and _normalize_accession(fact.accession) == accession
        ]
        if not filing_facts:
            filing_facts = [selected]
        # Multiple distinct cover facts in one filing can represent separate share classes.
        direct[period_end] = (
            sum({fact.numeric_value for fact in filing_facts}),
            selected.concept,
        )

    dei_facts = [
        fact
        for fact in _read_concept_facts(
            facts_by_taxonomy,
            "EntityCommonStockSharesOutstanding",
            allowed_units={"shares"},
        )
        if fact.taxonomy == "dei" and fact.period_type == "instant" and fact.numeric_value > 0
    ]
    diluted_facts = [
        fact
        for concept in _WEIGHTED_AVERAGE_DILUTED_SHARES
        for fact in _read_concept_facts(facts_by_taxonomy, concept, allowed_units={"shares"})
        if fact.period_type == "duration" and fact.numeric_value > 0
    ]

    resolved: dict[date, tuple[float | None, str | None]] = {}
    last_reported: tuple[date, float] | None = None
    for period_end in sorted(provenance_by_period):
        direct_fact = direct.get(period_end)
        if direct_fact is not None:
            value, source = direct_fact
            last_reported = (period_end, value)
        else:
            accession = _normalize_accession(provenance_by_period[period_end].accession)
            matching_dei = [
                fact for fact in dei_facts
                if accession and _normalize_accession(fact.accession) == accession
            ]
            if matching_dei:
                cover_date = max(fact.period_end for fact in matching_dei)
                # SEC Company Facts may include the same cover-page fact more than once.
                # Deduplicate identical values while summing distinct class counts.
                class_counts = {
                    fact.numeric_value for fact in matching_dei if fact.period_end == cover_date
                }
                value = sum(class_counts)
                source = "dei:EntityCommonStockSharesOutstanding"
                last_reported = (period_end, value)
            elif (
                last_reported is not None
                and 60 <= (period_end - last_reported[0]).days <= 130
            ):
                value, source = last_reported[1], "carry_forward"
            else:
                matching_diluted = [
                    fact for fact in diluted_facts if fact.period_end == period_end
                ]
                if matching_diluted:
                    quarter_facts = [
                        fact for fact in matching_diluted
                        if fact.period_start is not None
                        and 60 <= (period_end - fact.period_start).days <= 130
                    ]
                    candidates = quarter_facts or matching_diluted
                    fact = min(
                        candidates,
                        key=lambda candidate: (
                            (period_end - candidate.period_start).days
                            if candidate.period_start is not None else float("inf"),
                            -((candidate.filing_date or date.min).toordinal()),
                            candidate.concept,
                        ),
                    )
                    value, source = fact.numeric_value, f"weighted_average_diluted:{fact.concept}"
                else:
                    value, source = None, None
        resolved[period_end] = (value, source)

    return resolved


def _normalize_accession(accession: str) -> str:
    return accession.replace("-", "")


def _read_concept_facts(
    facts_by_taxonomy: dict[str, Any],
    concept: str,
    allowed_units: Set[str] = frozenset({"USD"}),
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
                filing_date = _parse_date(record.get("filed"))
                fact = FinancialFact(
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
                    form_type=str(record.get("form") or ""),
                    accession=str(record.get("accn") or ""),
                )
                if filing_date is not None:
                    fact.filing_date = filing_date
                output.append(fact)
    return output


def _fiscal_year_end_month(payload: dict[str, Any], revenue_concepts: list[str]) -> int:
    facts_by_taxonomy = payload.get("facts", {})
    period_ends = [
        fact.period_end
        for concept in revenue_concepts
        for fact in _read_concept_facts(facts_by_taxonomy, concept)
        if fact.fiscal_period == "FY"
    ]
    return derive_fiscal_year_end_month(period_ends)


def _latest_contiguous_run(periods: list[date]) -> list[date]:
    """The trailing run of sorted period ends whose steps are each one quarter (60-130 days)."""
    start = len(periods) - 1
    while start > 0 and 60 <= (periods[start] - periods[start - 1]).days <= 130:
        start -= 1
    return periods[max(start, 0):]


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
