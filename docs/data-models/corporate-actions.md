# Corporate actions, total return and listing history

Dividends, splits, mergers and delistings from Alpaca's corporate-actions API, and two
tables derived from them with the raw daily bars of one price source. Written by
[../../scripts/refresh_corporate_actions.py](../../scripts/refresh_corporate_actions.py)
(also the `corporate_actions` step of `run_schedule.py --alpaca`) to
`data/modelled/market_data/`.

**Scope.** Total returns exist only for tickers with raw bars in the selected source
(default `alpaca_sip`: the primary ticker of every company with fundamentals, plus `IVV` and
the regional index ETFs listed in [market-data.md](market-data.md), from 2016). Delisting outcomes
are fetched market-wide, but a delisted security only gets a `delisting_return` when its own
last close is in the price data. Running `scripts/backfill_delisted_prices.py --fetch`
backfills missing `raw` SIP bars for dated delisted/renamed intervals in
`security_master.parquet` and rebuilds `total_return.parquet` and `listing_history.parquet`
so newly priced delisted tickers populate `delisting_return`; see
[security-master.md](security-master.md). This improves historical delisting coverage,
but remaining limitations (2016 SIP start, SEC company reference coverage, unhandled
spin-offs/rights) are documented in [security-master.md](security-master.md) and
[../roadmap/todos.md](../roadmap/todos.md).

## `corporate_actions`

[fetch_alpaca_corporate_actions()](../../src/stock_analysis/market_data/fetch_alpaca_corporate_actions.py)
calls `GET /v1/corporate-actions`, which filters by Alpaca's **process date**, in symbol
batches and one-year windows, reading all pages. Holder actions (dividends, splits, spin-offs,
rights, reorganizations) are requested for the priced tickers; mergers, worthless removals,
redemptions and name changes are requested for all symbols. Each refresh refetches the whole
range and upserts on `action_id` (incoming rows win), so Alpaca corrections replace earlier
rows. Alpaca's default `data_quality=complete` excludes unprocessed, incomplete announcements.

| Attribute | Description |
|---|---|
| `action_id` | Alpaca identifier; the key. |
| `action_type` | Alpaca type, e.g. `cash_dividend`, `forward_split`, `cash_merger`, `worthless_removal`. |
| `symbol`, `cusip` | The security the action applies to (for mergers the acquiree, for renames the old symbol). |
| `new_symbol`, `new_cusip` | Acquirer, spun-off, or renamed security. |
| `ex_date`, `effective_date`, `record_date`, `payable_date`, `process_date` | As reported; which dates exist depends on the type. |
| `cash_rate` | Cash per old share (dividend, merger cash, redemption). |
| `old_rate`, `new_rate` | `old_rate` old shares become `new_rate` new or acquirer shares (splits, stock mergers, spin-offs). Alpaca reports `stock_dividend.rate` as the post-dividend share multiplier (e.g. `1.03` for a 3% stock dividend), stored as `1 → rate` (falling back to `1 → 1 + rate` only if a fractional rate `< 1` is given). |
| `special`, `foreign`, `sub_type`, `currency` | Dividend flags (`sub_type`: `interest`, `return_of_capital`) and payment currency. |
| `source` | `alpaca`. |

Responses group records under plural keys (`cash_dividends`); they are stored under the
request type names above. Alpaca does not document its rate fields; the interpretation above
was checked against real records (see [Validation](#validation)). Alpaca gives no guarantee on
how quickly new actions appear.

## `total_return`

[build_total_return_series()](../../src/stock_analysis/market_data/build_total_return_series.py)
takes one raw (unadjusted) series per ticker. Each action counts on the first observed
trading date on or after its ex-date. On that date a holder of one share before the action
holds `split_ratio` shares and received `cash_dividend` per pre-action share:

```text
price_return = close × split_ratio / previous_close − 1
total_return = (close × split_ratio + cash_dividend) / previous_close − 1
```

| Attribute | Description |
|---|---|
| `ticker`, `trade_date`, `source`, `close` | Raw bar. |
| `previous_trade_date`, `previous_close` | Previous observed row; gaps are visible, not filled. |
| `split_ratio` | Product of forward/reverse split and stock-dividend ratios on that date (deduplicating a `stock_dividend` that duplicates a `forward_split` with the same ratio on the same `ex_date`); 1.0 otherwise. |
| `cash_dividend` | Sum of USD cash dividends and capital-gains distributions per pre-action share; 0.0 otherwise. Special and return-of-capital dividends are included. |
| `unhandled_actions` | Action types the series cannot value on that date: spin-off, unit split, rights, reorganization, a non-USD or missing cash amount, or an invalid share ratio. |
| `price_return`, `total_return` | Null on each ticker's first row and on any date with `unhandled_actions`. A missing value is never reported as a zero return. |
| `total_return_index` | 1.0 on the first row, compounded by `total_return`; null from the first null return onwards. |

Dividends are added on the ex-date (not reinvested at a later price, and not taxed).
Returns use raw closes only, so they do not depend on a provider's adjusted series.

## `listing_history`

[build_listing_history()](../../src/stock_analysis/market_data/build_listing_history.py)
returns one row per ticker that has prices or a terminal/rename action. The latest terminal
action (merger, worthless removal, redemption), or failing that a name change, defines the
end; its date is the effective date, else the payable date, else the process date.

| Attribute | Description |
|---|---|
| `ticker` | Symbol. Symbols can be reused by later companies; this table does not distinguish them. |
| `status` | `delisted`, `renamed`, `active` (priced within 10 days of the refresh end date), `stopped_trading` (prices end earlier with no known action: an unexplained gap), or `no_prices`. |
| `first_trade_date`, `last_trade_date` | Observed raw-bar span in the selected source. |
| `end_date`, `end_action_type`, `end_action_id`, `terminal_action_count` | The action that ended the listing and how many terminal actions the symbol has. |
| `consideration_ambiguous` | True when the symbol has terminal actions of different types within 31 days of its end. Alpaca records a cash-or-stock election (e.g. VMW → AVGO: $142.50 or 0.252 AVGO, prorated) as separate legs, so no single leg is the holder's outcome. |
| `successor_symbol`, `successor_shares_per_share`, `cash_rate` | Consideration per old share. |
| `successor_close_date`, `successor_close` | Acquirer's raw close on or before the end date, when priced. |
| `last_close_date`, `last_close` | The ticker's last raw close on or before the end date. |
| `delisting_value` | `cash_rate + successor_shares_per_share × successor_close`; 0.0 for a worthless removal; null when a stock component cannot be priced or `consideration_ambiguous`. |
| `delisting_return` | `delisting_value / last_close − 1`; null without both values. |

Limitations: the delisting value uses the acquirer's close, not the price on the payment
date; it ignores time between the last trade and payment, appraisal rights, and contingent
value rights. A security that leaves the exchange without an Alpaca action is only visible as
`stopped_trading`.

## Validation

Checked on 2026-12-07 on the home-lab data, before the switch to SIP: 99 tickers of the
earlier provisional `alpaca_iex` source (the watchlist universe), 2020-07-27 to 2026-12-06.
The rate semantics do not depend on the price feed; the total-return comparison has not been
repeated on SIP.

- **Rate semantics**, from raw records: ISRG's 2021 3-for-1 split is `old_rate 1 → new_rate 3`;
  PXD → XOM is `1 → 2.3234`; ANSS → SNPS is `cash_rate 199.91` plus `1 → 0.3399`; DHR's VLTO
  spin-off is `1 → 0.333333333`. These match the published deal terms.
- **Total returns** against Alpaca's own `all`-adjusted IEX closes: 152,703 daily returns
  compared, median absolute difference 0.001%. Dividend days differ by up to ~0.5% because the
  adjusted series scales earlier prices instead of adding the cash.
- **Source gaps:** Alpaca's adjusted prices include dividends its corporate-actions feed lacks,
  e.g. GIC's December 2020 special dividend and an apparent SPOK distribution in November 2026
  (the only two days that differ by more than 1%). Those total returns are understated.
- Several cash dividends on one ex-date are summed. This is correct for base-plus-variable
  distributions (CQP), but Alpaca also lists GIC's 2026-11-16 payment as $1.00 special,
  $1.28 special and $0.28 regular, which looks like a total plus its parts. The data does not
  say which; treat such days with care.
