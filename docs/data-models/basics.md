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
| `submission_number` | Accession number. In the bulk pipeline this is the filing that first made the period available (see [bulk filing provenance](#bulk-filing-provenance)) — provenance, not a key (the grain is `cik` × `period_end`). |
| `cik` | Zero-padded 10-digit SEC CIK. Join key to the [companies dimension](companies.md). |
| `form` | `10-K`, `10-K/A`, `10-Q`, or `10-Q/A`. |
| `is_amendment` | True if `form` ends in `/A`. |
| `filing_date` | Date the submission was filed with the SEC. In the bulk pipeline, the date the period was first available (see below). |
| `period_end` | Fiscal period end date the filing covers. |
| `fiscal_year` | Fiscal year **derived from `period_end`**, not read from the filer's tags. |
| `fiscal_quarter` | `1`–`4`, derived alongside `fiscal_year`. |
| `calendar_quarter` | Calendar quarter (1–4) the period actually covers, anchored 15 days back from `period_end` so companies with different fiscal calendars are comparable. |
| `fiscal_period` | `{fiscal_year}{fiscal_quarter:02d}` label, e.g. `202601`, for chart axes. |
| `calendar_period` | Same label built from the calendar-anchored year/quarter. |

Both pipelines derive `fiscal_year`/`fiscal_quarter` through the same shared
[derive_fiscal_coordinates()](../../src/stock_analysis/basics/fiscal_coordinates.py) rule — see
[building-blocks.md](building-blocks.md#fiscal-coordinates) for why filer-supplied fiscal tags
are not trusted.

### Bulk filing provenance

Company Facts repeats each quarter in later reports as a comparative column, and
`edgar.ttm.TTMCalculator` keeps the most recently filed fact per period. The bulk pipeline
therefore takes `submission_number`/`form`/`is_amendment`/`filing_date` from the raw facts,
not from the selected values:

- For each mandatory flow metric (revenue, net income, operating income, operating cash
  flow), the **first report** of a period is the earliest-filed 10-K/10-Q (or amendment)
  duration fact ending on its `period_end` — any synonym concept, any duration (quarter, YTD
  or fiscal year). A derived Q4 is therefore first reported by the 10-K.
- The row's provenance is the **latest of those four first reports**: the period is complete
  only once all mandatory metrics are public. Usually all four come from the same filing.
- Facts with a filing date before their own period end are data errors and are ignored.

**Values are not point-in-time.** Each metric's value is the most recently reported one, so a
later restatement changes the value but not `filing_date`. Quarters that were filed before
the company tagged XBRL (roughly before 2009–2011, by filer size) or before it went public
get the date of the first later report that included them; they keep a long
`filing_date` − `period_end` lag. On three real Company Facts snapshots (Mastercard,
e.l.f. Beauty, Snowflake), 9 of 138 rows had a lag above 120 days, all for those reasons;
the median lag was 31–39 days.

## Flow (period-sum) metrics

Normalized to a single discrete quarter: 10-K annual figures are reduced to discrete Q4;
cumulative YTD 10-Q cash flow is reduced to a discrete quarter. See
[building-blocks.md](building-blocks.md) for the normalization rules.

In the bulk pipeline each synonym tag is quarterized separately (EdgarTools
`TTMCalculator`). When a filer moves a line to another tag mid-year (e.g. AMETEK's nine
months under `RevenueFromContractWithCustomerExcludingAssessedTax` and its fiscal year under
`…IncludingAssessedTax`), no single tag can derive that quarter. Such gaps alone are filled
from the combined facts of tags that act as aliases around the gap: tags whose latest amounts
agree (within 0.5%) on every period they share ending within 450 days before it. Tags with
different amounts (e.g. Mastercard's gross versus net revenue) are never combined, and a gap is
left unfilled when any of those tags was restated within the window (e.g. continuing
operations recast after a spin-off), because the operands may be on different bases.

The features use row-based TTM and year-over-year windows, so a company needs consecutive
quarters. A company keeps its **latest unbroken run** of at least four quarters common to the
four mandatory flow metrics; history before the most recent gap is dropped. A company with no
such run is skipped (`non_contiguous_common_quarters`).

`extract_bulk_company_basics()` includes delisted and unlisted SEC 10-K/10-Q filers by default
(`publicly_traded_only=False`) so historical backtests are not limited to currently listed
tickers. Pass `publicly_traded_only=True` to restrict extraction to CIKs in
`company_tickers.json` (`not_publicly_traded`).

| Attribute | Notes |
|---|---|
| `revenue`, `net_income`, `operating_income`, `operating_cash_flow` | Core flow metrics. |
| `cost_of_revenue`, `sga_expense`, `depreciation_and_amortization`, `capex`, `goodwill_impairment` | Added for the Track A/B quality and red-flag features. Best-effort: not every filer tags them (e.g. MSFT has no combined SG&A concept), so they are legitimately `None` more often than the core four — a missing value nulls only the features that depend on it, it does not drop the row. |

## Stock (point-in-time) metrics

Unadjusted balance-sheet values at `period_end`.

| Attribute | Notes |
|---|---|
| `total_assets`, `total_liabilities`, `stockholders_equity` | Core balance-sheet metrics. |
| `total_current_assets`, `total_current_liabilities`, `accounts_receivable`, `inventory`, `goodwill`, `long_term_debt`, `retained_earnings`, `property_plant_equipment`, `common_shares_outstanding` | Added for Track A/B features. `common_shares_outstanding` uses the reported instant fact, then a cover-page DEI count from the period-reporting filing, a one-quarter carry-forward, and weighted-average diluted shares as the final fallback. Same best-effort `None` caveat as the extra flow metrics. |
| `shares_source` | Source of `common_shares_outstanding`: the selected XBRL tag, `dei:EntityCommonStockSharesOutstanding`, `carry_forward`, or `weighted_average_diluted:<tag>`. The DEI fallback is matched by accession because its cover-page date can be after `period_end`; distinct class counts in the same filing are summed. |

## Sector gate flags

The three boolean gate flags the sector-sensitive red-flag features need are attached to
`basics` by [add_company_sector()](../../src/stock_analysis/basics/add_company_sector.py) —
a left-join of the [companies dimension](companies.md) on `cik`, as the last basics-assembly
step. Only the **flags** are attached here; the descriptive `sector`/`sic` themselves live on
the dimension. A `cik` with no match (or null/invalid SIC) keeps its row with all flags `False`.

| Attribute | Notes |
|---|---|
| `is_financial` | SIC 6000–6999. Excludes financials from Altman Z, Sloan accruals, CFO/NI divergence, DSO trend, and Beneish. |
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

Extraction-process-only columns exist on the raw per-submission parquet files under
`data/parsed_submissions/` but are dropped when building `basics`:

| Column | Why it is dropped |
|---|---|
| `accession_number`, `extracted_at`, `extraction_errors_json` | Extraction provenance, not part of the data model. |
| `company_name`, `company_ticker` | Company descriptions; they live on the [companies dimension](companies.md). |
| `period_of_report` | A string copy of `period_end` — identical on every row. |
| `has_xbrl_financials` | Always true by construction: a filing with no XBRL yields no facts and never reaches `basics`. |
| `fiscal_year_end_month`, `fiscal_year_end_day` | Inputs to the fiscal-coordinate derivation, not outputs. |
