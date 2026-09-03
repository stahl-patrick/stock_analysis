# `basics`

One row per SEC submission (10-K/10-Q) in the per-submission pipeline, or one row per
company/quarter in the bulk pipeline. Same columns either way. A **slim fact table**, keyed on
`cik` × `period_end`: raw/normalized facts + period/time-intelligence columns + sector gate
flags only. **No company descriptions** (name/ticker/sector/SIC live on the
[companies dimension](companies.md)) and **no derived metrics** (those live in
[features.md](features.md)).

## Submission & fiscal metadata

| Attribute | Description |
|---|---|
| `submission_number` | Accession number; unique key for the filing. |
| `cik` | Zero-padded 10-digit SEC CIK. Join key to the [companies dimension](companies.md). |
| `form` | `10-K`, `10-K/A`, `10-Q`, or `10-Q/A`. |
| `is_amendment` | True if `form` ends in `/A`. |
| `filing_date` | Date the submission was filed with the SEC. |
| `period_of_report` / `period_end` | Fiscal period end date the filing covers. |
| `fiscal_year` | Fiscal year as tagged (or derived) by the filer. |
| `fiscal_quarter` | `1`–`4`; `FY` (10-K) is mapped to `4`. |
| `calendar_quarter` | Calendar quarter (1–4) the period actually covers, anchored 15 days back from `period_end` so companies with different fiscal calendars are comparable. |
| `fiscal_period` | `{fiscal_year}{fiscal_quarter:02d}` label, e.g. `202601`, for chart axes. |
| `calendar_period` | Same label built from the calendar-anchored year/quarter. |
| `has_xbrl_financials` | Whether XBRL financials were found for this filing. |

## Flow (period-sum) metrics

Normalized to a single discrete quarter: 10-K annual figures are reduced to discrete Q4;
cumulative YTD 10-Q cash flow is reduced to a discrete quarter. See
[building-blocks.md](building-blocks.md) for the normalization rules.

| Attribute | Notes |
|---|---|
| `revenue`, `net_income`, `operating_income`, `operating_cash_flow` | Core flow metrics. |
| `cost_of_revenue`, `sga_expense`, `depreciation_and_amortization`, `capex`, `goodwill_impairment` | Added for the Track A/B quality and red-flag features. Best-effort: not every filer tags them (e.g. MSFT has no combined SG&A concept), so they are legitimately `None` more often than the core four — a missing value nulls only the features that depend on it, it does not drop the row. |

## Stock (point-in-time) metrics

Unadjusted balance-sheet values at `period_end`.

| Attribute | Notes |
|---|---|
| `total_assets`, `total_liabilities`, `stockholders_equity` | Core balance-sheet metrics. |
| `total_current_assets`, `total_current_liabilities`, `accounts_receivable`, `inventory`, `goodwill`, `long_term_debt`, `retained_earnings`, `property_plant_equipment`, `common_shares_outstanding` | Added for Track A/B features. Same best-effort `None` caveat as the extra flow metrics. |

## Sector gate flags

The three boolean gate flags the sector-sensitive red-flag features need are attached to
`basics` by [add_company_sector()](../../src/stock_analysis/basics/add_company_sector.py) —
a left-join of the [companies dimension](companies.md) on `cik`, as the last basics-assembly
step. Only the **flags** are attached here; the descriptive `sector`/`sic` themselves live on
the dimension. A `cik` with no match (or null/invalid SIC) keeps its row with all flags `False`.

| Attribute | Notes |
|---|---|
| `is_financial` | SIC 6000–6999. Financials are **excluded** from the Altman Z-score (their balance-sheet structure breaks its assumptions). |
| `is_utility` | SIC 4900–4999. Marker for treating regulated leverage/capex separately. |
| `is_physical_goods` | SIC 2000–3999 or 5000–5999 (manufacturing/wholesale/retail). Gates the inventory-vs-revenue divergence feature. |

The `sector` label + the SIC-division → sector mapping live on the
[companies dimension](companies.md).

## Extraction strategy

`extract_company_facts()` uses edgartools' standardization system to map standard financial
concept names to company-specific XBRL tags:

1. **Standard names → XBRL concepts.** Maps user-friendly names like "Total Liabilities" to
   XBRL concepts (`us-gaap:Liabilities`, `us-gaap:LiabilitiesTotal`) via
   `edgar.xbrl.standardization.get_default_store()`.
2. **Concept matching.** Searches XBRL facts for consolidated (non-dimensioned) values
   matching the filing's period end date.
3. **Fallback calculations.** When a concept is absent (e.g. Amazon doesn't tag
   `us-gaap:Liabilities`), derive it from the accounting equation, e.g.
   `total_liabilities = total_assets - stockholders_equity`.
4. **Error tracking.** Extraction failures are recorded per concept with reasons.

## Not carried into `basics`

Extraction-process-only columns (`accession_number`, `extracted_at`,
`extraction_errors_json`) exist on the raw per-submission parquet files under
`data/parsed_submissions/` but are dropped when building `basics`.
