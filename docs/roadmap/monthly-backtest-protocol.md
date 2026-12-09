# Monthly USD portfolio backtest protocol

> **Status: retired — needs a re-spec on Alpaca SIP.** This protocol and its run inputs
> (`data/modelled/backtest/runs/20260913-exclude-affected-symbols/`) were built on Stooq
> prices (`stooq`/`unknown`, the 51-symbol exclusion run, development period through 2016).
> Alpaca SIP is now the price source and its history starts in 2016, so the user retired
> this version. It is not the current plan; do not implement it as written. The text below
> is kept as input for a new specification.
>
> **Superseded by [portfolio-simulation.md](portfolio-simulation.md).** Its ledger fixtures,
> accounting checks and output contract below remain the reference for TODO-14.

Status before retirement: design, not implemented or executed. Protocol version:
`usd-monthly-v1-draft`. This specification does not change the implemented quarterly
Quality/QVM definitions in [watchlist-backtest.md](../strategies/watchlist-backtest.md).
Strategy research and dependency verification must precede freezing the new strategy
definitions and running comparisons.

## Scope and inputs (as approved for the retired version)

- External contributions: USD 1,000 each month. All cash, trades and reporting are USD;
  no currency simulation, FX costs, FX returns or EUR reporting.
- Fixed commission: USD 15 for each executed buy or sell order, deducted from cash.
  No execution means no commission. No extra external contribution to fund fees.
- Base experiment is pre-tax and price-only. Tax-account comparisons are a separate
  researched extension, not silently approximated by zero-tax "after-tax" results.
- Use the five explicit input paths in
  `data/modelled/backtest/runs/20260913-exclude-affected-symbols/manifest.json`.
  All 51 approved ticker exclusions apply throughout history, including signals and trades.
  Do not reuse canonical-market snapshots, prior watchlists or old portfolio outputs.
- Select `source=stooq`, `adjustment=unknown`; keep current primary-series annotations.
  No provider splicing, secondary promotion or replacement of excluded data.
- Run the existing integrity gate on these exact inputs before scoring. Core errors stop
  execution. Store the report and input fingerprints with each experiment.
- The existing gate does not certify taxes, corporate actions or point-in-time history.
  Its `eur_after_tax` scenario is out of scope for this USD-only experiment; do not change
  that gate to pass merely because FX simulation has been removed.

## Ledger and execution contract

Zero initial cash and zero holdings are explicit baseline modelling assumptions, not a
user-supplied starting portfolio. No leverage, shorting, external fee funding, cash interest,
fractional shares or unpriced settlement borrowing. Start each comparison window afresh
with the same contribution schedule, while permitting earlier history for signal warm-up.

1. At the last observed IVV session of each month, form signals using only observations
   through that close and filings with `filing_date <= decision_date`. Rank once per month.
   A date-only filing receives no same-day execution: all trades occur on a later date.
2. On the first observed IVV session of the next month, credit USD 1,000 before orders.
   Retain unspent cash indefinitely. A month with no qualifying purchase still receives
   its contribution. The first contribution occurs at the first execution month in scope.
3. Execute scheduled orders at that session's observed opening price, never the previous
   close. A missing/nonpositive open or zero-volume bar cancels that order; record why.
   Do not fill at a later price without a separately specified future decision.
4. Sales execute before purchases. Reinvest only cash already settled under an explicit
   conservative two-observed-benchmark-session sale-settlement assumption. This is not
   a verified historical broker rule. Record unsettled proceeds separately; do not borrow.
5. Purchases use settled cash, reserve USD 15 for each planned order, and buy integer
   quantities affordable within their allocated budgets. No order for zero units; retain
   that budget and unused fee in cash, without redistributing it during the same batch.
6. Keep one net order per ticker per decision. Never sell and rebuy a ticker in that batch.
   Buy ties break by ascending ticker. Forced sales precede discretionary replacements.
7. Mark holdings with the current observed close. A missing close is missing valuation,
   not zero return, an invented liquidation, or a last-price execution. Retain positions
   and flag the gap. Withhold aggregate performance over unvalued spans and ending-wealth
   comparisons with unresolved terminal positions; report coverage instead of dropping them.

Use the benchmark observations as a session proxy, not a validated exchange calendar.
The broad input thresholds remain visible defaults: filing age <=180 calendar days,
signal-price age <=7 days, price >=USD 5, market cap >=USD 300 million and 63-observation
median dollar volume >=USD 1 million. Execution still requires a same-session bar.
Sector/date cross-sectional ranks use only that decision's eligible company observations.
Missing mandatory strategy signals prevent purchases; never convert missingness to quality.

### Adjustment limitation

Stooq adjustment semantics are unverified. Whole units at historical supplied prices may
not represent historically purchasable shares. A preliminary price-only ledger must label
them **quote units**, not verified actual shares, and set `share_unit_verified=false`,
`total_return=false`, `point_in_time_safe=false`, and `survivorship_controlled=false`.
Do not apply additional splits or dividends to this series without verifying its basis.
Fixed-dollar affordability, fees and any 5x/10x measurements inherit this limitation.
Actual-share, dividend and tax ledgers require compatible verified action/price inputs.

## Four strategy research slots

Exactly four distinct definitions will be documented and frozen before evaluating returns:

| ID | Research question | Required discipline |
|---|---|---|
| C1 | Can durable profitable compounders reward patient ownership? | Profitability, cash generation and stability; avoid paying any price for quality. |
| C2 | Can financially sound reinvesting growers produce sustained growth? | Growth persistence/acceleration, margins and dilution; distinguish reinvestment from distress. |
| C3 | Can inexpensive cash-generating quality improve entry valuations? | Explicit valuation ranking constrained by profitability and the forensic veto. |
| C4 | Can quality with price confirmation reduce premature entries? | Quality plus momentum/trend; control turnover and trend-reversal exposure. |

These are hypotheses, not evidence-backed performance claims or "multibagger" predictions.
Research must resolve exact columns, mandatory observations, sector exclusions, formulas,
weights, thresholds, ranking ties and exits. Preserve existing Quality/QVM as references;
do not silently refit their weights. Insider/activist and sector-ETF features are excluded
unless dated coverage and historical availability are independently established.

## Bounded experiment matrix

Use scenario IDs `<strategy>__n<N>__<timing>__<allocation>__<exit>`.
`N` is a maximum number of distinct buy orders per month, not a target number of holdings;
sales have a separate recorded count and are not hidden inside the purchase limit.
The baseline allows at most 20 holdings, with no leverage or automatic forced rebalancing.
Select eligible existing or new names by score; at the holding limit only additions to
existing holdings or explicitly permitted replacement-funded new holdings are possible.
Report concentration and repeat-entry frequency rather than implying diversification.

| Dimension | Baseline | Single-factor comparison |
|---|---|---|
| Purchase cap | N=1,2,3,4,5 | N=0 is a cash-only control. |
| Timing | Scheduled: best eligible names each month | Wait: require sector/date strategy percentile >=0.80, positive 12-1 momentum and close > MA200; otherwise keep cash. |
| Allocation | Equal cash budgets among the selected names | Rank tilt: weights proportional to N,N-1,...,1 over the actual selected count; reserve fees first. |
| Exit | Hold unless a documented forensic veto fires | Replace: also exit holdings below strategy percentile 0.50 at two consecutive monthly decisions, or ineligible for two consecutive decisions. |

Missing information alone is not a forensic veto. The replacement variant may exit after
two consecutive ineligible decisions, but still needs a valid execution price. No automatic
sale based on future delisting or membership knowledge. All exits have the USD 15 fee.
Replacement proceeds obey the same settlement/cash rules and purchase cap as other cash.

The core matrix is 20 scheduled/equal/hold cases (four strategies times five purchase caps),
plus 12 one-factor cases at N=2 (wait, rank tilt, replacement for each strategy): **32 cases**.
Do not add every interaction or optimize thresholds on outcomes. Report all cases, including
cash-heavy and unsuccessful cases. Any subsequent interaction study is a new protocol version.

## Controls, windows and reporting

- Controls: cash with identical deposits and zero interest; monthly IVV purchases with
  identical deposits, USD 15 commission and the same execution/quote-unit conventions;
  unchanged Quality/QVM signal baselines. IVV is a pre-tax economic comparator, not an
  assertion that an ETF is eligible for an OST account.
- Development period: through 2016-12-31. Locked comparison period: 2017 onward, subject
  to verified available coverage. Previously inspected data cannot be called an untouched
  holdout; disclose prior inspection and freeze parameters before reading new results.
- Report full usable history and fixed 1/3/5/10-year windows starting on January execution
  sessions where complete coverage permits. Use identical start/end dates across compared
  variants; do not select dates that favor one strategy or condition entry on future survival.
  Missing terminal holdings make a result unresolved, not grounds for selecting survivors.
- Also report fixed calendar bands 2010-2014, 2015-2019, 2020-2021 and 2022 through the
  supported end. These are descriptive periods, not forward-known bull/bear labels.
- A causal regime diagnostic uses the previous decision's IVV close relative to its MA200.
  Separate this from ex-post crisis labels. Do not call this sentiment or infer historical
  sector leadership from present-day classifications.
- Report contributions, settled/unsettled cash, ending equity, money-weighted return
  (dated external flows and terminal equity), contribution-adjusted time-weighted return,
  maximum drawdown/time underwater, executed/rejected orders, total fees, turnover,
  average cash exposure, concentration and valuation coverage. Undefined/non-unique XIRR
  is reported explicitly. Do not apply CAGR directly to a contributed portfolio's wealth.
- Report observed price-only 5x/10x entry multiples, time to threshold, observation lengths
  and right-censored positions separately; do not count incomplete histories as proven
  failures or call price multiples net investor returns. Defer if adjustment checks fail.
- Baseline slippage is zero and explicitly optimistic. A separately labelled 10-basis-point
  adverse-price sensitivity is a modelling stress test, not a measured execution estimate.
- Do not report tax savings, account superiority, total returns or investability from the
  preliminary pre-tax price-only matrix. These need their own validated dependencies.

## Output and acceptance contract

Planned run outputs: `decisions.parquet`, `orders.parquet`, `positions.parquet`,
`cash_ledger.parquet`, `portfolio_values.parquet`, `summary.parquet`, and `manifest.json`
under a distinct `data/modelled/backtest/runs/<experiment-id>/`. These do not yet exist.
Do not overwrite the validated input run or quarterly diagnostic outputs.
Each row carries scenario/date identifiers; transactions carry ticker, decision/execution
dates, quantity, observed/fill price, gross consideration, fee, cash effect and reason.
The manifest freezes strategy/protocol/config hashes, code revision and dirty state,
input hashes, exclusion list, coverage, validation result and modelling limitation flags.

Before a full run, require deterministic fixtures for:

- At USD 100 per unit with USD 1,000 cash, one purchase buys 9 units, costs USD 915 and
  leaves USD 85. Five equally budgeted purchases buy one unit each, cost USD 575 including
  USD 75 fees, and leave USD 425. Integer-unit and commission effects are both visible.
- Zero orders leave the full contribution in cash; two idle months accumulate USD 2,000.
  Gross budgets plus reserved fees never exceed settled cash; no hidden fee contributions.
- A sale of 9 units at USD 110 produces USD 975 after fees, unavailable for purchases
  until the declared settlement date. Rejected sales do not credit proceeds or charge fees.
- Signals/filings dated after a decision never affect its selection, ranks or execution;
  test this by perturbing future rows and requiring unchanged prior decisions.
- Excluded tickers cannot enter signals or holdings, including via secondary-series joins.
  Adding an excluded ticker to inputs must fail the run-input contract, not change returns.
- Missing executions/valuations and unresolved terminal positions produce explicit reasons
  and missing performance, not invented closes, zero losses or survivor-only summaries.
- Cash plus positions plus unsettled proceeds reconcile after every event; constant prices
  with zero fees produce zero investment return despite growing contributions.
- A small frozen fixture reproduces exact orders, balances, fees and output fingerprints
  across reruns. Supported full-data runs follow only after this smoke test passes.

Prefer Polars scans/joins/ranks for market and signal preparation. Only sequential portfolio
state transitions justify a small chronological loop over monthly decisions; do not loop over
the full daily observation table or build a generic orchestration framework. Notebooks own
runtime paths and orchestration. Move this specification into implemented documentation only
after the corresponding simulator behavior is verified.