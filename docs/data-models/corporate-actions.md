# Corporate actions, total return and listing history

Dividends, splits, mergers and delistings from Alpaca's corporate-actions API, and two
tables derived from them with the raw daily bars of one price source. Written by
[../../scripts/refresh_corporate_actions.py](../../scripts/refresh_corporate_actions.py)
(also the `corporate_actions` step of `run_schedule.py --alpaca`) to
`data/modelled/market_data/`.

**Scope.** Total returns exist only for tickers with raw bars in the selected source
(default `alpaca_iex`, currently the watchlist universe from mid-2020). Delisting outcomes
are fetched market-wide, but a delisted security only gets a `delisting_return` when its own
last close is in the price data. This adds dividends and terminal payouts; it does **not**
make the price universe survivorship-free or the history point-in-time. See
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
| `old_rate`, `new_rate` | `old_rate` old shares become `new_rate` new or acquirer shares (splits, stock mergers, spin-offs). A stock dividend of `rate` is stored as `1 → 1 + rate`. |
| `special`, `foreign`, `sub_type`, `currency` | Dividend flags (`sub_type`: `interest`, `return_of_capital`) and payment currency. |
| `source` | `alpaca`. |

Alpaca does not document its rate fields; the interpretation above was checked against
real records (see the validation note at the end). Alpaca gives no guarantee on how quickly new actions appear.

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
| `split_ratio` | Product of forward/reverse split and stock-dividend ratios on that date; 1.0 otherwise. |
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
| `successor_symbol`, `successor_shares_per_share`, `cash_rate` | Consideration per old share. |
| `successor_close_date`, `successor_close` | Acquirer's raw close on or before the end date, when priced. |
| `last_close_date`, `last_close` | The ticker's last raw close on or before the end date. |
| `delisting_value` | `cash_rate + successor_shares_per_share × successor_close`; 0.0 for a worthless removal; null when a stock component cannot be priced. |
| `delisting_return` | `delisting_value / last_close − 1`; null without both values. |

Limitations: the delisting value uses the acquirer's close, not the price on the payment
date; it ignores time between the last trade and payment, appraisal rights, and contingent
value rights. A security that leaves the exchange without an Alpaca action is only visible as
`stopped_trading`.
