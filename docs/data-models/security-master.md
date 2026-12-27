# Security master and delisted-bar backfill

Dated mapping from SEC companies (`cik`) to Alpaca ticker intervals (`[valid_from, valid_to]`),
plus an explicit backfill workflow for historical `raw` SIP bars of delisted and renamed
securities. Published by [../../scripts/backfill_delisted_prices.py](../../scripts/backfill_delisted_prices.py)
to `data/modelled/market_data/security_master.parquet`; the scheduled weekly run executes it as
its `delisted_prices` step.

## `security_master`

[build_security_master()](../../src/stock_analysis/market_data/build_security_master.py)
starts from each SEC company's primary non-OTC ticker (`companies.parquet`, optionally
filtered to CIKs in `bulk_company_basics.parquet`), converts SEC share-class hyphens to
Alpaca dots (`BRK-B` → `BRK.B`), and reconstructs dated ticker history from
`corporate_actions.parquet`.

| Attribute | Type | Description |
|---|---|---|
| `cik` | `String` | Zero-padded 10-digit SEC CIK. |
| `ticker` | `String` | Alpaca symbol form (uppercase, `.` for share classes). |
| `company_ticker` | `String` | Company's primary SEC ticker (e.g. `BRK-B`). |
| `cusip` | `String` | CUSIP from matching corporate action, when reported; null otherwise. |
| `valid_from` | `Date` | Inclusive start date of the interval (null = unbounded start). |
| `valid_to` | `Date` | Inclusive end date of the interval (null = unbounded end). |
| `status` | `String` | `active`, `delisted`, `renamed`, or `inactive_unknown` (when `listing_history` reports `stopped_trading` or `no_prices` with no corporate action). |
| `end_action_type` | `String` | Terminal action type (`cash_merger`, `stock_merger`, `stock_and_cash_merger`, `worthless_removal`, `redemption`) or `name_change`; null if active/unknown. |
| `end_action_id` | `String` | Alpaca `action_id` that bounded the interval end. |
| `successor_ticker` | `String` | New symbol on a `name_change` or acquirer symbol on a merger. |
| `symbol_reused` | `Boolean` | `true` when more than one distinct `cik` (or more than one distinct non-null `cusip`) shares `ticker`. |
| `mapping_source` | `String` | `sec_companies` for the company's current SEC ticker; `corporate_actions_name_change` for predecessor intervals. |
| `mapping_confidence` | `String` | `verified_chain` (date-bounded by a corporate action), `sec_current_ticker` (unbounded SEC ticker), or `ambiguous` (overlapping intervals across distinct CIKs). |

### Rename chains and terminal actions

- **Backward rename walk:** Starting from each company's primary ticker, `name_change`
  actions (`symbol` → `new_symbol`, dated by `coalesce(effective_date, payable_date, process_date)`)
  are walked backward up to 10 hops with a per-company cycle guard. For `OLD → NEW`
  effective on `D`, `OLD` receives `valid_to = D - 1 day`, `status = "renamed"`,
  `successor_ticker = NEW`, and `NEW` receives `valid_from = D`.
- **Date-bounded terminal actions:** Mergers, worthless removals, and redemptions are
  attached only to non-renamed rows whose `[valid_from, valid_to]` contains the action
  date, preventing an older delisting on a reused symbol from being attributed to a later
  company.

### Symbol reuse and ambiguity

Two intervals `[s1, e1]` and `[s2, e2]` (with null bounds treated as `±∞`) overlap when
`(s1 is None or e2 is None or s1 <= e2) and (s2 is None or e1 is None or s2 <= e1)`.

- **Non-overlapping reuse** (e.g. Company A delisted `2019-06-01`, Company B renamed onto
  the symbol `2021-01-15`): both rows keep their dated bounds with `symbol_reused = True`
  and `mapping_confidence = "verified_chain"`.
- **Overlapping reuse**: both rows are flagged `symbol_reused = True` and
  `mapping_confidence = "ambiguous"`. Ambiguous rows are never silently attributed.

## Resolving prices by CIK and date

[select_security_master_prices()](../../src/stock_analysis/market_data/build_security_master.py)
selects one exact `(source, adjustment)` series via `select_daily_price_series`, drops
`mapping_confidence == "ambiguous"` rows, joins on `ticker` clamped to
`[valid_from, valid_to]`, replaces `cik` and `company_ticker` from `security_master`,
retains `security_status`, `symbol_reused`, and `mapping_confidence`, and raises
`ValueError` if any duplicate `(cik, trade_date)` rows occur.

## Delisted-bar backfill

[identify_missing_delisted_intervals()](../../src/stock_analysis/market_data/backfill_delisted_bars.py)
clamps non-ambiguous intervals to `[max(start_date, valid_from), min(end_date, valid_to)]`
and selects those with zero existing `raw` bars for the target source inside their bounded
window. [backfill_delisted_bars()](../../src/stock_analysis/market_data/backfill_delisted_bars.py)
fetches `raw` SIP bars in chunks, clamps returned bars to each interval's
`[fetch_start, fetch_end]`, annotates them with `mapping_status = "security_master_historical"`
and `is_primary_series = False` (leaving `cik` null when `symbol_reused = True` so
`select_security_master_prices` resolves CIK by date), computes rolling features, and
merges only new `(ticker, trade_date, source, adjustment)` rows atomically while leaving
existing active/primary rows unchanged.

### CLI

The weekly scheduled run executes the live backfill as its `delisted_prices` step
(`scripts/run_schedule.py weekly --alpaca`, see [../homelab-schedule.md](../homelab-schedule.md)).
Each run only fetches intervals that still have no `raw` bars, so after the first fill it
fetches newly delisted tickers only. The script can also be run on its own:

```bash
# Offline dry-run (default): writes security_master.parquet and reports missing intervals.
.venv/bin/python scripts/backfill_delisted_prices.py

# Live backfill: fetches missing raw SIP bars and rebuilds total_return.parquet + listing_history.parquet.
.venv/bin/python scripts/backfill_delisted_prices.py --fetch
```

## Limitations

- **Alpaca SIP starts in 2016:** Securities delisted before `2016-01-01` have no SIP bars.
- **SEC bulk fundamentals coverage:** Only companies present in SEC `companies.parquet`
  (and `bulk_company_basics.parquet` when filtered) are seeded; delisted issuers absent
  from SEC's current company reference are not reconstructed here.
- **Unhandled corporate actions:** Spin-offs, rights distributions, unit splits, and
  reorganizations still produce null returns on the action date in `total_return.parquet`.
- **Ambiguous reuse:** Overlapping CIK claims on the same ticker without distinguishing
  rename/terminal dates remain excluded (`mapping_confidence = "ambiguous"`).
