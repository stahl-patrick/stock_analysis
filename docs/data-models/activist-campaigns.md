# Activist campaign case studies

## Current implementation

The catalog is a small, manually curated, version-controlled reference dataset verified
against primary SEC EDGAR filings:

- [`campaigns.csv`](../../reference/activism/campaigns.csv) has one row per campaign,
  keyed by `campaign_id`, with `target_cik`, `start_date`, `start_date_basis`, `demands`,
  `outcome`, `review_status`, and a primary SEC filing URL.
- [`events.csv`](../../reference/activism/events.csv) has source-backed event markers keyed
  by `campaign_id`; each row records both `event_date` and `filing_date`, `event_type`,
  `party` (`activist`, `management`, `board`, `outcome`), `accession_number`, and an
  accession-specific SEC EDGAR index URL.
- [`people.csv`](../../reference/activism/people.csv) lists key participants per campaign
  (activist principals, nominees, CEO/chair, and board appointments/departures) with
  `role`, `side`, `notes`, and SEC source URL.

The catalog loaders in
[`campaign_data.py`](../../src/stock_analysis/activism/campaign_data.py) validate required
columns, unique campaign ids, and foreign keys. A campaign references the existing `basics`
data by zero-padded target CIK using filtered `pl.scan_parquet` queries (so the dashboard
does not load full tables into memory). Missing metric values are excluded, not replaced
with zero.

To avoid look-ahead bias, `financial_baseline()` selects the latest quarter whose
`filing_date` is strictly before the campaign `start_date` (same-day filings excluded
conservatively), rather than filtering by `period_end` alone. Both `period_end` and
`filing_date` are displayed, and the page warns when the baseline period is more than 180
days before campaign start (for example on an older snapshot with stale filing dates).

The return comparison selects dividend-adjusted (`adjustment == "all"`) target and `IVV`
closes on common trading dates via a filtered scan and rebases both to 100 on their first
common date. If either series is missing, the page reports that comparison as unavailable;
it does not substitute raw prices or another data source.

## Limitations

- Bulk fundamentals are the latest reported values and may be restated; `filing_date`
  identifies when the period first became available, not necessarily when the current
  numbers were reported.
- Exxon Mobil (`0000034088`, Engine No. 1 campaign) currently has no rows in bulk `basics`
  or `daily_prices` because the `XOM` ticker in SEC's current `company_tickers.json` maps
  to `ExxonMobil Holdings Corp` (`0002115436`), leaving `0000034088` with `tickers = None`.
  Its timeline and people still render; financials and prices show as unavailable.
- Stake observations are currently only captured as discrete events where filed (for
  example Elliott's Schedule 13D / 13D-A on Southwest); campaigns below 5% have no 13D
  trail.
- The present price data are a current-universe history and are not point-in-time or
  survivorship-free. Returns and fundamentals are descriptive, not causal estimates.
