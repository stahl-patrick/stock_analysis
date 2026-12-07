# Ownership models

Who owns and trades the watchlist companies. **Two separate source tables at native grain** —
no harmonized view yet (deferred, KISS). Both are seeded in company context (over the current
[watchlist](watchlist.md)) by
[notebooks/refresh_ownership.ipynb](../../notebooks/refresh_ownership.ipynb), which refreshes
each company's submission index first.

Different grains, kept apart on purpose:

- **Insider transactions (Form 4)** — a *transaction* (buy/sell/award) by a person on a date
  (a flow event).
- **Beneficial owners (13D/13G)** — a *position*: a >5% holder's stake as of a date (a stock
  snapshot).

> **13F is postponed** — it's the manager-centric institutional/activist "cloning" overlay
> (needs a manager whitelist), a separate feature. See [../roadmap/todos.md](../roadmap/todos.md).
> A harmonized `ownership_activity` view over these two tables is also deferred.

## `insider_transactions` (Form 4)

One row per reported transaction, via
[extract_insider_transactions()](../../src/stock_analysis/sec_filings/extract_insider_transactions.py)
(`edgar.ownership.Form4.get_ownership_summary()`). Output:
`data/modelled/insider_transactions/insider_transactions.parquet`.

| Attribute | Description |
|---|---|
| `issuer_cik`, `issuer_name`, `issuer_ticker` | The company whose security was traded. |
| `insider_name`, `insider_position` | Reporting person and role (e.g. "Chief Executive Officer"). |
| `transaction_code` | SEC transaction code (`P` open-market buy, `S` sale, `A` award, `M` exercise, …). All codes kept. |
| `is_open_market_purchase` | `transaction_code == 'P'` — the S5 insider-buy signal. |
| `is_10b5_1_plan` | Transaction executed under a pre-set 10b5-1 plan (routine, lower signal). |
| `is_derivative` | Derivative vs. non-derivative security. |
| `security_title`, `shares`, `price_per_share`, `value` | The transacted security and size. |
| `transaction_date` | The filing's `reporting_date`. Form 4 is filed within two business days of the trade, so this equals the trade date for the common single-date filing; multi-date filings collapse to the report date (the summary API does not expose per-line dates). |
| `filing_date`, `accession_number`, `form` | Filing provenance. |

## `beneficial_owners` (Schedule 13D/13G)

One row per reporting person, via
[extract_beneficial_owners()](../../src/stock_analysis/sec_filings/extract_beneficial_owners.py)
(`edgar.beneficial_ownership.Schedule13D`/`Schedule13G`). Output:
`data/modelled/beneficial_owners/beneficial_owners.parquet`.

| Attribute | Description |
|---|---|
| `issuer_cik`, `issuer_name`, `cusip` | The subject company / security. |
| `holder_name`, `holder_cik` | The >5% beneficial owner. |
| `percent_of_class`, `shares` | Size of the stake. **See caveat below.** |
| `type_of_reporting_person` | SEC reporting-person type (e.g. `IA`, `PN`, `CO`). |
| `is_activist` | `True` for 13D (intent to influence), `False` for 13G (passive/large holder). |
| `is_amendment` | `/A` amendment. |
| `has_structured_data` | Whether the filing carried structured XML (drives numeric availability). |
| `event_date`, `filing_date`, `accession_number`, `form` | Event and filing provenance. `form` is `SCHEDULE 13D`/`SCHEDULE 13G` (and `/A`) since SEC's Dec 2024 modernization, `SC 13D`/`SC 13G` before; both are requested. |

> **Numerics caveat.** Share/percent numbers exist only for **structured-XML** 13D/G filings —
> SEC's modernization mandate took effect ~Dec 2024. Older filings parse to **identity-only**
> rows: `holder_name` is captured (e.g. Berkshire, Vanguard, activists), but `percent_of_class`
> and `shares` are `None` and `has_structured_data` is `False`. A structured filing that omits
> a figure (e.g. some amendments) also gives `None`, not `0`; a reported `0` stays `0`. Filter
> on `has_structured_data` when you need reliable sizes.

## `filing_events` (`NT 10-K/Q` and `8-K` items)

One row per tracked corporate or forensic event, via
[extract_filing_events()](../../src/stock_analysis/sec_filings/extract_filing_events.py).
Reads submission metadata only (no HTML/XBRL download). Output:
`data/modelled/filing_events/filing_events.parquet`, written by `scripts/refresh_watchlist.py`.

| Event | Trigger | `is_forensic_flag` |
|---|---|---|
| `late_filing` | `NT 10-K`, `NT 10-K/A`, `NT 10-Q`, `NT 10-Q/A` | `True` |
| `auditor_change` | `8-K` Item `4.01` | `True` |
| `non_reliance_restatement` | `8-K` Item `4.02` | `True` |
| `leadership_change` | `8-K` Item `5.02` | `False` |
| `earnings_release` | `8-K` Item `2.02` | `False` |
