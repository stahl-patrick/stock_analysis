# Portfolio simulation

The implemented monthly-contribution simulator: inputs, policies, rules, outputs and summary
metrics. Code: [src/stock_analysis/simulation/](../../src/stock_analysis/simulation/); run notebook:
[portfolio_simulation.ipynb](../../notebooks/portfolio_simulation.ipynb). Plan and frozen values:
[roadmap](../roadmap/portfolio-simulation.md). Decision inputs: [strategies.md](strategies.md).

**LIMITED retrospective research:** today's universe, restated fundamentals, not point-in-time,
survivorship not controlled, pre-tax, zero slippage, no settlement delay. Results show differences
between policies, not a proven best policy.

## Inputs

`build_simulation_prices(raw_daily_prices, total_return, listing_history, *, ciks, start_date, end_date)`
returns `(prices, delistings)`.

- **Prices:** one source on the `raw` basis (the notebook uses `alpaca_sip`). Companies are keyed
  `instrument_id` = 10-digit CIK; the benchmark is keyed by its ticker, `IVV`. Only `open` and
  `close` are used. The notebook loads only CIKs that were ever `buyable` in any strategy.
- **Corporate actions:** `split_ratio` and `cash_dividend` joined from `total_return` on
  `(ticker, trade_date)`; nulls become 1.0 and 0.0. `unhandled_actions` (for example spin-offs)
  are carried as a list.
- **Delistings:** `listing_history` rows with `status = delisted`, matched on each instrument's last
  ticker and kept when `end_date` is on or after its last bar. `delisting_value` is null when
  `consideration_ambiguous`. `end_date` is required (the notebook passes 2021-12-31), so later
  delistings are excluded and their holdings stay valued at last close.
- **Strategy inputs** (`simulate_portfolio(strategy_state=, decisions=)`), read from
  `data/modelled/strategies/<key>/`: `strategy_state` (`buyable`, `opportunity_active`,
  `score_percentile`, `raw_close`, `ticker`, `fcf_yield`, `fcf_yield_p80_3y`) and `decisions`
  (`exit_veto`, `exit_thesis_break`, with `reason`), both keyed by `as_of_date`.

## Policies

`PortfolioPolicy` is a frozen dataclass:

| Field | Default | Meaning |
|---|---|---|
| `new_money` | — | `new`, `add`, `wait` (strategy policies); `benchmark` (IVV control); `cash` (cash control) |
| `exits` | `hold` | `hold` acts on `exit_veto`; `thesis_break` also acts on `exit_thesis_break` |
| `monthly_contribution` | 1,000 | USD added on the first session of each calendar month |
| `order_fee` | 15 | USD per executed order |
| `max_holdings` | 20 | Cap on distinct holdings |
| `max_weight` | 0.10 | Buy limit as a share of portfolio value |
| `minimum_purchase` | 1,000 | Minimum buy budget |
| `trim_above_weight` | None | Off in the MVP. When set, positions above it are sold back to `max_weight`; must exceed `max_weight` |
| `benchmark_instrument` | `IVV` | Benchmark and contribution calendar |

`MVP_POLICIES` are `new`, `add` and `wait` × `hold` and `thesis_break`, named `<new_money>_<exits>`.
`CONTROL_POLICIES` are `ivv_monthly` (buys IVV with all cash on each contribution) and `cash`
(never invests).

## Session timeline

Sessions are the `IVV` trading dates in the run window.

**Open** (executes orders decided at the previous close)
1. Dividends are credited (shares × `cash_dividend`). Splits multiply shares by `split_ratio`. An
   unhandled action is logged as `unhandled_action`: shares are unchanged, and dividends are still paid.
2. On the first session of a month, the contribution is added to cash.
3. Sells execute first, then buys, at the open.

**Close**
4. Delistings settle: a held instrument with no bar whose `end_date` has passed is paid at
   `delisting_value`. With no value, the position is marked unresolved and kept at last close.
5. Positions are valued at the close (a missing close uses the last close and marks the position stale).
   Weights are value ÷ total value.
6. Decisions are made from the close and executed at the next session's open.

## Buy rules

Per-company limit at the decision close: `L = max(max_weight × total value, minimum_purchase)`.
Candidates are `buyable` companies with a `raw_close` at the decision close, not being sold at
that open, ranked by `score_percentile` descending, then `cik`. A budget is affordable when it is at
least `minimum_purchase` and covers one share at `raw_close` plus the fee. Budgets are clipped to
cash net of budgets already reserved. At execution, the order buys whole shares that fit
`min(budget, cash) − fee` at the open; if none fit, it is cancelled.

- **new** (contribution sessions only): the first affordable candidate not held, budget
  `min(cash, L)`. At `max_holdings` it behaves as **add**.
- **add** (contribution sessions only): the held candidate with the smallest value below `L` (tie:
  `cik`), budget `min(cash, L − value)`, if affordable. Otherwise a new position while holdings
  are below `max_holdings`; otherwise cash is kept.
- **wait** (every session): candidates with `opportunity_active`, in ranking order. A held company
  gets headroom `L − value`; a new one gets `L` while holdings stay below `max_holdings`. Several
  orders per session are allowed while cash is at least `minimum_purchase`.
- **benchmark** control: on each contribution session, buys IVV with all cash.

New and add place at most one order per contribution session.

## Exit rules

Exits are read from `decisions` rows dated the session. A held company with `exit_veto` is sold
whole at the next open. `thesis_break` policies also sell on `exit_thesis_break`. When both fire on
the same session, the `exit_veto` reason is kept. Exits are checked every session, not only on
contribution sessions. A company being sold is not bought at the same open.

Trims are off in the MVP, so runners run. With `trim_above_weight` set, a position above the
threshold is sold at the next open in whole shares, back to `max_weight` at the decision close.

## Cancellations and retries

- A sell with no open bar is retried each later session (`retries`) until filled, or cancelled as
  `not_held` if the position is gone.
- A buy with no open bar is cancelled `no_price`, with no fee, and is not retried.
- A buy whose whole-share quantity is below one is cancelled `unaffordable`, with no fee.
- Sells still waiting at `end_date` are not written to `orders`.

## Outputs

The notebook writes `data/modelled/backtest/runs/<experiment_id>/` (MVP: `mvp-2017-2021`). Each
parquet file has a leading `strategy_key` column (`control` for the controls; otherwise
`quality_v1`, `qvm_v1`, `quality_v2` or `qvm_v2`).

| File | Grain | Key columns |
|---|---|---|
| `orders.parquet` | one row per order | `policy`, `decision_date`, `execution_date`, `instrument_id`, `ticker`, `side` (buy, sell, delisting), `status` (filled, cancelled), `quantity`, `price`, `gross_amount`, `fee`, `cash_effect`, `reason`, `retries` |
| `cash_ledger.parquet` | one row per cash event | `policy`, `date`, `type` (contribution, buy, sell, dividend, delisting, unhandled_action), `instrument_id`, `amount`, `cash_after`, `note` |
| `positions.parquet` | policy × date × holding | `shares`, `close`, `value`, `weight`, `stale`, `unresolved` |
| `portfolio_values.parquet` | policy × date | `cash`, `positions_value`, `total_value`, `cumulative_contributions`, `holding_count`, `max_weight`, `stale_count`, `unresolved_count` |
| `summary.parquet` | policy | the metrics below |
| `manifest.json` | run | experiment, source, dates, strategy definitions, policies, `code_revision`, `tree_dirty`, input modification times, `row_counts`, bias flags |

Orders carry no decision ID. Join to `strategy_decisions` or `strategy_state` on `strategy_key`,
`instrument_id` = `cik` and `decision_date` = `as_of_date`. The `reason` text names the rule that fired.

## Summary metrics

`summary.parquet` has one row per policy. `years` is the first-to-last portfolio date ÷ 365.25.

- `total_contributions`, `ending_value`; `gain` = ending value − contributions.
- `money_weighted_return`: annual XIRR of the contributions (outflows) and ending value, bisected
  between −99% and +1,000%. Null when the cash flows never change sign.
- `time_weighted_return_annualized`: chain of daily `(total − contribution) ÷ previous total`, so
  contributions are excluded; annualized over `years`. Null with fewer than two valid days.
- `max_drawdown`: worst peak-to-trough fall of that chained index (≤ 0).
- `average_cash_share`: mean of cash ÷ total over days with positive value.
- `total_fees`, `dividends`, `buy_orders` and `sell_orders` (filled; delistings are not sells),
  `cancelled_orders`.
- `turnover`: gross proceeds of filled sells (before fee) ÷ mean total value.
- `max_holdings`; `max_weight`, the largest single weight on any day; `ending_unresolved`;
  `stale_valuation_days` (days with any stale position).

## Limitations

- **LIMITED:** see the header. Companies that stopped trading before the universe was built are
  absent. In the MVP, no delisting hit a company that was ever buyable.
- Fundamentals are restated; there is no filing acceptance time; bars are daily.
- Pre-tax, zero slippage, flat USD 15 fee, no settlement delay.
- One start date (April 2017) and one price path.
- The MVP manifest has `tree_dirty: true`: it ran with uncommitted changes.

## Local execution

On demand, locally, against `data/` synced from the home-lab server. It is not part of
`scripts/run_schedule.py`. The MVP ran 26 policies (2 controls and 4 versions × 6 policies) from
2017-04-01 to 2021-12-31 in about 4.5 minutes, with peak RSS near 2.8 GB.

## Dashboard

`app/pages/5_Portfolio_simulation.py` only reads saved runs; it never runs a simulation. Its run
selector lists folders with a `summary.parquet`, latest first. The page shows a limitation banner
from the manifest flags, with the run period and "2022+ not yet evaluated". The overview charts
each strategy-version and policy by ending value minus `ivv_monthly` (ending value alone if the
benchmark is missing); the expandable comparison table also includes the controls. The
strategy-policy comparison uses two adjacent panels: selectable strategy options on the left and
portfolio policies on the right. Each option has a short description; the selected pair has full
definitions underneath, keeping the [Quality](../thesis/quality/README.md) and
[QVM](../thesis/qvm/README.md) hypotheses separate from performance. The selected pair drives the deep dive: whole-run key metrics against
`ivv_monthly`, then one chart of value vs. IVV monthly and contributions with cash share as a green
area on a right-hand axis and each filled order marked on the run's value line (buy ▲, sell ▼, with
ticker, amount and reason on hover). Dragging across that chart selects a time window; dragging
inside it moves it, scrolling over it resizes it, and double-click resets to the whole run. A
date-range slider below the chart is the precise control for the same window: a brush change
updates the slider, and a slider change redraws the brush (whichever changed last wins). The window
drives value at its first and last valuation, contributions added and
market gain (value change minus contributions), each beside IVV monthly; a donut with one slice
per holding plus cash on the window's last valuation date (the full table is in an expander); and
the orders executed in the window with each order's reason, filterable by side. Clicking a donut
slice (Shift-click for more) limits both the order table and the chart markers to that holding.
Both chart selections are read
from session state at the start of each rerun so the chart drawn first can follow the donut.
Helpers:
`src/stock_analysis/dashboard/simulation_views.py`.

## MVP run mvp-2017-2021 (2026-12-08)

Code revision `60eb2cf`. Contributions total USD 57,000 (57 monthly contributions). The cash control
ends at USD 57,000 by construction: it has no orders and no fees.

| Run | Policies | Ending value (USD) | TWR annualized |
|---|---|---|---|
| `ivv_monthly` (control) | — | 92,317 | 16.3% |
| `quality_v1` | six policies | 89–94k | 12–17% |
| `quality_v2` | six policies | 100–109k | 14–22% |
| `qvm_v1` | six policies | 78–89k | 5–12% |
| `qvm_v2` | six policies | 88–101k | 9–15% |

Observations:

- v2 beat v1 for both strategies. All six `quality_v2` policies end above `ivv_monthly`.
- Hold and thesis-break results are mixed; neither wins consistently.
- Wait did not beat monthly buying. Wait runs averaged about 18% cash and placed more orders.
- Add policies with many sales accumulate cash because only one capped order per month is placed:
  `quality_v1` `add_hold` averages 25% cash.
- The summary `max_weight` of about 0.97 comes from the first month, when one purchase is the whole
  portfolio. It is not a concentration finding.
- No conclusions yet: one start date, and the 2022+ holdout is unopened.
