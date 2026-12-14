# Portfolio simulation

The implemented monthly-contribution simulator: inputs, policies, rules, outputs and summary
metrics. Code: [src/stock_analysis/simulation/](../../src/stock_analysis/simulation/); run notebook:
[portfolio_simulation.ipynb](../../notebooks/portfolio_simulation.ipynb). Plan and frozen values:
[roadmap](../roadmap/portfolio-simulation.md). Decision inputs: [strategies.md](strategies.md).

**LIMITED retrospective research:** today's universe, restated fundamentals, not point-in-time,
survivorship not controlled, pre-tax, zero slippage, no settlement delay. Results show differences
between policies, not a proven best policy.

## Inputs

`build_simulation_prices(raw_daily_prices, total_return, listing_history, *, ciks, start_date, end_date, security_master=None)`
returns `(prices, delistings)`.

- **Prices:** one source on the `raw` basis (the notebook uses `alpaca_sip`). Companies are keyed
  `instrument_id` = 10-digit CIK; the benchmark is keyed by its ticker, `IVV`. Only `open` and
  `close` are used. The notebook loads only CIKs that were ever `buyable` in any strategy.
- **Security master:** when `security_master` is passed, company bars are resolved through
  `select_security_master_prices` (dated CIK intervals, including delisted and renamed tickers,
  excluding ambiguous symbol reuse) instead of today's primary-series filter. `portfolio_simulation.ipynb`
  loads `data/modelled/market_data/security_master.parquet`, passes it to `build_simulation_prices(...)`,
  tracks it in `manifest["input_files"]`, and records `"security_master_used": True` in `manifest.json`.
  `survivorship_controlled` remains `False`: full survivorship control still requires historical
  delisted CIK-to-ticker bridging.
- **Corporate actions:** `split_ratio` and `cash_dividend` joined from `total_return` on
  `(ticker, trade_date)`; nulls become 1.0 and 0.0. `unhandled_actions` (for example spin-offs)
  are carried as a list.
- **Delistings:** `listing_history` rows with `status = delisted`, matched on each instrument's last
  ticker and kept when `end_date` is on or after its last bar. `delisting_value` is null when
  `consideration_ambiguous`. `end_date` is required (the notebook passes 2021-12-31), so later
  delistings are excluded and their holdings stay valued at last close.
- **Strategy inputs** (`simulate_portfolio(strategy_state=, decisions=)`), read from
  `data/modelled/strategy_runs/<strategy_run_id>/<key>/`: `strategy_state` (`buyable`, `opportunity_active`,
  `score_percentile`, `raw_close`, `ticker`, `fcf_yield`, `fcf_yield_p80_3y`) and `decisions`
  (`exit_veto`, `exit_thesis_break`, with `reason`), both keyed by `as_of_date`.

## Policies

`PortfolioPolicy` is a frozen dataclass:

| Field | Default | Meaning |
|---|---|---|
| `new_money` | — | `new`, `add`, `wait`, `top` (strategy policies); `benchmark` (IVV control); `cash` (cash control) |
| `exits` | `hold` | `hold` acts on `exit_veto`; `thesis_break` also acts on `exit_thesis_break` |
| `monthly_contribution` | 1,000 | USD added on the first session of each calendar month |
| `order_fee` | 15 | USD per executed order |
| `max_holdings` | 20 | Cap on distinct holdings |
| `max_weight` | 0.10 | Buy limit as a share of portfolio value |
| `minimum_purchase` | 1,000 | Minimum buy budget |
| `trim_above_weight` | None | Off in the MVP. When set, positions above it are sold back to `max_weight`; must exceed `max_weight` |
| `benchmark_instrument` | `IVV` | Benchmark and contribution calendar |
| `top_n` | 3 | Orders per contribution session for `top` |

`MVP_POLICIES` are `new`, `add` and `wait` × `hold` and `thesis_break`, named `<new_money>_<exits>`.
`TOP3_POLICIES` are `top3_hold` and `top3_thesis_break`: `new_money="top"`, `top_n=3`,
`order_fee=1` and `minimum_purchase=300`. The USD 1 fee is the IBKR Pro Fixed minimum (USD 0.005 per
share, minimum USD 1.00 per order); the other policies keep USD 15 and USD 1,000.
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
that open, ranked by `score_percentile` descending, then `cik`. Buyable candidates with a missing
percentile remain eligible, sort last, and show `score percentile n/a` in `new`/`top` order reasons.
A budget is affordable when it is at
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
- **top** (contribution sessions only): up to `top_n` orders for the highest-ranked candidates
  with headroom, held or not. Each budget is `min(cash / top_n, headroom)`, where headroom is
  `L − value` for a held company and `L` for a new one while holdings stay below
  `max_holdings`. An unaffordable candidate is skipped for the next one, so a share price above
  the budget (about USD 333 from a USD 1,000 contribution) can skip a top-ranked name.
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

The notebook writes `data/modelled/backtest/runs/<experiment_id>/` (current: `all-strategies-2026-12`). Each
parquet file has a leading `strategy_key` column (`control` for the controls; otherwise
`quality_v1`, `qvm_v1`, `quality_v2`, `qvm_v2` or `growth_v1`).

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
The notebook reads strategy run `all-strategies-2026-12` and writes experiment
`all-strategies-2026-12` (all five strategies × `MVP_POLICIES + TOP3_POLICIES`, with the
`ivv_monthly`, `cash` and `ivv_monthly_fee_1` controls). The full rerun took about 5 minutes.

## Dashboard

`app/pages/5_Portfolio_simulation.py` only reads saved runs; it never runs a simulation. Its run
selector lists folders with a `summary.parquet`, latest first. The page shows a limitation banner
from the manifest flags, with the run period and "2022+ not yet evaluated". The overview charts
each strategy-version and policy by ending value minus `ivv_monthly` (ending value alone if the
benchmark is missing); the expandable comparison table also includes the controls. Hovering
a bar shows a short description of its strategy and its portfolio policy beside the ending value.
Clicking a bar selects that strategy-policy pair (outlined, others dimmed); clicking empty space
keeps the selection, and the first bar is selected by default. The deep dive opens with an expander
holding the full definitions, keeping the [Quality](../thesis/quality/README.md) and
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

## Comparable run all-strategies-2026-12 (2026-12-09)

The only saved run. All five frozen strategies (`quality_v1`, `qvm_v1`, `quality_v2`, `qvm_v2`,
`growth_v1`) × the 8 policies (MVP + `top3`), the same period (2017-04-01 to 2021-12-31), prices,
share-count fallbacks and controls (`ivv_monthly`, `cash`, `ivv_monthly_fee_1`), from the strategy
run of the same name. Code revision `6d18b60` with uncommitted changes (`tree_dirty: true`).
The earlier runs below (`mvp-2017-2021`, `share-count-coverage-2026-12`, `top3-ibkr-2026-12`,
`growth-v1-2026-12`) covered different strategy and policy subsets and were deleted; every
overlapping result of the three latest reproduced exactly (maximum difference 0.0).

| Strategy | Ending value (USD) | TWR annualized | Policies above `ivv_monthly` (of 8) |
|---|---|---|---|
| `quality_v1` | 78–87k | 9–14% | 0 |
| `quality_v2` | 91–104k | 13–22% | 6 |
| `qvm_v1` | 66–89k | −1–11% | 0 |
| `qvm_v2` | 84–94k | 7–13% | 3 |
| `growth_v1` | 91–126k | 10–22% | 6 |

`ivv_monthly` ends at 92,317 (TWR 16.3%) or 93,722 at USD 1; `cash` ends at 57,000. 15 of 40
strategy-policy combinations finish ahead of `ivv_monthly`; the best is `growth_v1` / `wait_hold`
(126,044). Still one start date and no 2022+ holdout.

### Historical run records

The sections below record the earlier runs as they were reported. Their folders no longer exist;
use the table above for current numbers.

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

## Share-count rerun share-count-coverage-2026-12 (2026-12-09)

Same period, policies and frozen strategy versions as `mvp-2017-2021`. The only change is
`common_shares_outstanding` with the `shares_source` fallbacks (see [basics](basics.md)). A
control rerun on the pre-fallback basics with the same prices reproduced `mvp-2017-2021`
exactly, so the differences below come from share coverage alone. Code revision `6d18b60`
with uncommitted changes (`tree_dirty: true`).

| Run | Ending value (USD) | TWR annualized | vs. MVP |
|---|---|---|---|
| `ivv_monthly` (control) | 92,317 | 16.3% | unchanged |
| `quality_v1` | 78–87k | 9–12% | −6k to −15k on every policy |
| `quality_v2` | 91–99k | 13–17% | −8k to −14k; 4 of 6 policies still above `ivv_monthly` |
| `qvm_v1` | 66–87k | −1–9% | mixed, −23k to +5k |
| `qvm_v2` | 84–94k | 7–13% | mostly lower, −16k to +4k |

Observations:

- Adding about 50 large companies to the scored universe lowered most results. MVP returns
  partly reflected a universe tilted toward companies that reported the instant share count,
  so the MVP numbers should not be used as the reference.
- `quality_v2` remains the best version; `add_thesis_break` ends USD 6.2k above `ivv_monthly`.
- The drop is mostly path noise, not a worse signal. The newly covered companies made money
  in every `quality_v2` policy. The loss came from winners the MVP happened to buy, such as
  IBP, POOL and ETSY. They stayed buyable with similar percentiles, but adding companies
  reshuffled the cross-sectional input ranks. Because each policy buys only the single top
  name each month, a small rank change replaces the pick (2017-05-01: CRUS instead of POOL).
  Signal-level returns barely moved. For `quality_v2`, equal-weighted monthly returns over
  2017-04 to 2021-12 compare as follows (IVV: 18.2%):

  | Basket | MVP | Rerun |
  |---|---|---|
  | All buyable names | 19.2% | 17.6% |
  | Top 10 by score | 17.5% | 18.6% |

- Do not restore the MVP universe to recover its result. Excluding companies without a tagged
  instant share count has no economic basis and would be tuning on returns. Treat the
  one-pick-per-month results as a single noisy path; evaluate against several start dates or
  a top-N basket before drawing conclusions.

## Top-3 policy run top3-ibkr-2026-12 (2026-12-09)

Same strategy run (`share-count-coverage-2026-12`), period and controls as the share-count
rerun, plus `TOP3_POLICIES`. The six existing policies and the controls reproduce
`share-count-coverage-2026-12` exactly. Uncommitted code (`tree_dirty: true`).

| Strategy | `top3_hold` | `top3_thesis_break` | Best `new`/`add` at USD 15 | Best `new`/`add` at USD 1 |
|---|---|---|---|---|
| `quality_v1` | 86,298 | 85,748 | 81,704 | 84,456 |
| `quality_v2` | 104,234 | 102,392 | 98,553 | 103,572 |
| `qvm_v1` | 85,797 | 89,186 | 87,292 | 89,497 |
| `qvm_v2` | 92,467 | 92,683 | 93,811 | 95,714 |

Ending values in USD; `ivv_monthly` ends at 92,317 (USD 15 fee, 855 in fees) or 93,722 at USD 1.
The USD 1 `new`/`add` and the USD 15 `top3` columns are scratch fee-matched reruns, not saved runs.

Observations:

- `top3` pays about USD 170–230 in fees over 171 orders, against USD 900–1,500 for one-pick
  policies at USD 15. With the same USD 1 fee, `top3` beats the best `new`/`add` policy for
  `quality_v1` and `quality_v2` only, and trails it for `qvm_v1` and `qvm_v2`. At USD 15
  per order, `top3` ends USD 3.4–4.9k lower than at USD 1.
- Most of `top3`'s lead over the USD 15 one-pick policies is the fee, not the split: at USD 15
  each, `top3` roughly matches the best one-pick policy for the quality versions and trails it
  for QVM.
- `quality_v2` `top3` is the only configuration where both exit rules end at least USD 8.6k
  above fee-matched `ivv_monthly`.
- Price skips are rare: 5 of 171 `quality_v2` top-3 picks were priced above USD 333 (UI, SPGI).
  Leftover cash raises later budgets; filled prices reach USD 656.
- Still one start date and no 2022+ holdout; no conclusion about a best policy.

## Growth run growth-v1-2026-12 (2026-12-09)

S10 `growth@v1` (see [Growth thesis](../thesis/growth/README.md)) and `quality@v2` for comparison,
both from strategy run `growth-v1-2026-12`, × the 8 policies (MVP + `top3`). Controls: `ivv_monthly`,
`cash`, and `ivv_monthly_fee_1` (IVV at the USD 1 `top3` fee). Same period, prices and share-count
fallbacks as the earlier reruns; `quality_v2` results equal `top3-ibkr-2026-12`. Code revision
`6d18b60` with uncommitted changes.

| Policy | `growth_v1` | TWR | Max drawdown | `quality_v2` |
|---|---|---|---|---|
| `new_hold` | 95,174 | 11.0% | −41.7% | 96,073 |
| `new_thesis_break` | 107,365 | 14.6% | −40.0% | 94,341 |
| `add_hold` | 90,937 | 10.2% | −41.6% | 95,871 |
| `add_thesis_break` | 90,958 | 11.2% | −39.6% | 98,553 |
| `wait_hold` | 126,044 | 22.0% | −35.6% | 90,889 |
| `wait_thesis_break` | 103,458 | 14.9% | −36.5% | 92,078 |
| `top3_hold` | 99,617 | 17.6% | −35.1% | 104,234 |
| `top3_thesis_break` | 95,482 | 15.7% | −40.8% | 102,392 |

Ending values in USD. `ivv_monthly` ends at 92,317 (TWR 16.3%, max drawdown −33.8%), or 93,722 at
USD 1. The `top3` rows compare with 93,722.

Signal-level check (diagnostic, not a saved run): equal-weighted baskets of the names `buyable` on
each month's first session, held to the next month's first session, adjusted Alpaca SIP closes,
57 months:

| Basket | Annualized | Volatility | 2017 | 2018 | 2019 | 2020 | 2021 |
|---|---|---|---|---|---|---|---|
| IVV | 18.2% | 17.8% | 16.0% | −5.2% | 32.4% | 15.7% | 31.3% |
| `quality_v2`, all buyable (~103 names) | 17.6% | 20.4% | 17.1% | −7.9% | 30.8% | 21.4% | 26.5% |
| `growth_v1`, all buyable (~93 names) | 23.1% | 24.5% | 25.6% | −3.0% | 20.5% | 48.2% | 23.4% |
| `growth_v1`, top 10 by score | 18.3% | 36.3% | 32.0% | −8.5% | 4.2% | 66.0% | 6.3% |

Observations:

- The broad `growth_v1` buyable set beat IVV by about 5 points a year, but almost all of it came
  from 2020; it trailed IVV in 2019 and 2021. This is one growth-friendly regime, not evidence of
  a persistent edge.
- Ranking within the buyable set did not help: the top 10 by score matched IVV with twice its
  volatility. One- to three-pick policies therefore depend on which names they happen to draw,
  which explains the 91k–126k spread across policies.
- Drawdowns are deeper than IVV and Quality (−35% to −42%), and TWR is below MWR for every
  `growth_v1` policy: early losses on a small portfolio, recovered in 2020–21.
- `wait_hold` is the best single path (126k), but `wait` buys on the FCF-yield opportunity rule,
  a value rule, and holds AMD, ETSY, HUBS and FLGT near the 10% cap at the end. Treat it as luck
  of the path, not a reason to prefer `wait`.
- The most-bought names were small and mid-cap growers (FLGT, MRNA, ZM, KLIC, STAA, TREE, DXCM),
  not mega-caps; AMD is the only 2017–2021 mega-cap winner among the largest buys.
- No conclusion: one start date, LIMITED data, and the 2022+ holdout, a growth drawdown, is unopened.
