# Strategy versions and portfolio simulation

> **Status: MVP and saved-runs page implemented; see [../data-models/portfolio-simulation.md](../data-models/portfolio-simulation.md).**
> Remaining steps: TODO-14 follow-ons.
> The plan below is unchanged. It supersedes the retired
> [monthly backtest protocol](monthly-backtest-protocol.md) as the plan for portfolio
> simulation. Its ledger fixtures, accounting checks and output contract remain the reference
> for the simulator.

## Goal

Simulate how a long-term investor following a strategy would fare with **USD 1,000 of new
money each month**. Compare:

- versions of the same strategy, such as different thresholds or filters;
- what to do with new money: open a new position, add to existing positions, or wait;
- whether selling to replace positions helps, or holding as long as possible is better.

Eventually, offer the simulation as a dashboard page. Results are research, not proof:
the hypothesis that holding positions as long as possible is best must be tested.

## Relationship to the watchlist

The watchlist is a separate product and is not changed by this plan. Strategies do not
write to it. Strategy scoring is currently implemented with the watchlist code; strategies
become independent of it. Watchlist work continues after the simulations, using what they
show about which strategies and policies are useful.

## Three separate layers

| Layer | Decides | Varied by |
|---|---|---|
| **Strategy version** | Decision points per company and date (enter, opportunity, exit), each with its reasons. | Weights, filters, thresholds, opportunity, exit and veto rules. |
| **Portfolio policy** | Which decision points to act on and how to fund them from available cash. | New-money handling, which exits to act on, limits. |
| **Simulator** | Applies a version's decision points under a policy and records the ledger. | Nothing strategy-specific. |

Keep the layers independent. Do not cross every strategy version with every policy.

## Strategy versions and thesis pages

- Each strategy, such as Quality or QVM, gets a **thesis page**: rationale, expected
  behaviour, risks/failure modes, and a list of its versions with what changed and why.
  [../thesis/robotic-automation/](../thesis/robotic-automation/) is the existing pattern.
- A **version** is an immutable, explicit definition: weights, required inputs and coverage
  rule, universe filters, entry threshold, exit rule, opportunity rule, and forensic veto
  rule. A change creates a new version (`quality@v3`); it never edits an existing one.
  Today the definitions are constants in
  [score_watchlist_strategies.py](../../src/stock_analysis/watchlist/score_watchlist_strategies.py).
- Scores are keyed by `(strategy_id, version, as_of_date, cik)` and can be computed for any
  session date. This matches the thesis-agnostic contract in TODO-9 with
  `thesis_id = strategy_id@version`.
- Freeze a version before reading its simulation results. Document versions created after
  looking at results as such.

### Decision points

Each version outputs its own **decision points**: one row when a company's state changes
for that strategy, not one row per day. Each row carries the rule that fired and the input
values behind it, so every action can be explained.

| Decision | Fires when | Example reason |
|---|---|---|
| `enter` | The company starts meeting the entry threshold. | Quality sector percentile 0.86 ≥ 0.80. |
| `opportunity` | An entered company also meets the opportunity rule. | FCF yield 7.1%, in the top 20% of its trailing three-year range. |
| `exit_thesis_break` | The company meets the version's exit rule. | Percentile 0.41 < 0.50 on the 10-Q filed 2024-05-02. |
| `exit_veto` | A red flag in the version's exit-veto set fires (v1: any; v2: severe only). | Beneish M-score −1.52 > −1.78. |

Key: `(strategy_id, version, as_of_date, cik, decision)`, with `reason` text and the input
values. The exit threshold is lower than the entry threshold, so daily price noise does not
make a company repeatedly enter and exit.

### Exit rule

When the thesis is broken is the **strategy version's** call, because it is a judgment about
the company. The portfolio policy only decides whether to act on `exit_thesis_break`; it
adds no confirmation delay of its own, so a delay is never applied twice. Each version
defines:

- **Exit threshold:** the score below which the thesis no longer holds.
- **Confirmation:** how many observations must confirm it, for example one filing, two
  consecutive filings, or N sessions. No value is evidence-based yet; choose it per version
  before running and compare alternatives as separate versions.
- **What can trigger it:** fundamentals only (new filings), or price as well. A
  fundamentals-only strategy such as Quality may ignore price moves; QVM's value and momentum
  depend on price, so a price-driven exit can be part of its thesis.

### Opportunity rule

A great company that becomes cheap, defined per version before running:

- **Quality:** the company meets the entry threshold.
- **Cheapness:** valuation is low relative to the company's **own** history (for example,
  FCF yield in the top part of its trailing three-year range), not only relative to its
  sector, which moves together in a market-wide selloff.
- **Trend:** decide whether a company below its 200-day average may be bought. Strategy S4
  says below-MA200 means wait, never buy; buying price dips contradicts that. Pick one rule
  per version before running. Do not choose it from the results.

## Daily re-evaluation, not scheduled rebalancing

Strategies re-evaluate whenever new information exists: after **every session close**,
using that day's close and every filing dated that day or earlier. Decision points are
acted on at the **next session's open**. This catches a qualifying company that becomes
cheap on a price move, or a new filing, without waiting for a monthly run. The daily
refresh (Mon–Fri 07:30 EET, after the US close and SEC's nightly data; see
[../homelab-schedule.md](../homelab-schedule.md)) already provides new prices and filings
each weekday.

- Re-evaluation does not force trades; the portfolio policy decides whether to act.
- Contributions still arrive monthly, on the first session of each month.
- Daily bars are the finest honest resolution: there is no filing acceptance time or
  intraday price, so same-session or intraday reactions stay out of scope (TODO-1).
- Waiting for opportunities depends most on this, so test it: run the Wait policy once
  with monthly evaluation as a comparison. If daily evaluation adds nothing beyond more
  trades, prefer the simpler schedule.

The current quarterly diagnostic, which buys a fresh top 100 every quarter, is a separate
ranking check and not a portfolio model.

## Portfolio policies

| Choice | Options |
|---|---|
| **New money** | **New:** buy the highest-ranked `buyable` company (active `enter`, no red flag) that is not yet held, at the next session after the contribution.<br>**Add:** add to `buyable` holdings without an exit, smallest weight first.<br>**Wait:** keep cash until a `buyable` company has `opportunity_active`, then buy at the next session's open. |
| **Selling** | **Hold:** act only on `exit_veto`.<br>**Thesis break:** act on `exit_veto` and `exit_thesis_break`. |
| **Limits** | Maximum number of holdings and maximum weight per holding. Without a weight cap, holding and adding concentrates the portfolio. |

Dividends are credited as cash and follow the same new-money policy.

**Controls**, with the same contributions and fees: monthly IVV purchases, and cash only.

### MVP scenario set and frozen values (approved 2026-12-08)

The first draft covers both existing strategies, each as v1 and v2. The v1 values were frozen
before any simulation result was read; v2 was added after the first strategy run, as explained
below. Later changes become new versions or a new protocol.

**Strategy versions `quality@v1`, `qvm@v1`, `quality@v2` and `qvm@v2`** (v2 is identical to v1
except `exit_veto`; weights, required inputs and the 7 red-flag columns are today's definitions):

| Setting | Value |
|---|---|
| Universe | Raw close ≥ USD 5, market cap ≥ USD 300M, 63-session median dollar volume ≥ USD 1M, latest filing ≤ 180 days old. |
| Score rank | `score_percentile`: each company's strategy score ranked across all eligible companies that session (the score is already sector-relative). |
| `enter` | `score_percentile ≥ 0.90` and no red-flag veto. |
| Exit threshold | `score_percentile < 0.50`. |
| `exit_veto` | v1: any of the current 7 red flags on the latest filing. v2: only `beneish_m_score_flag`, `altman_z_score_flag` or `cfo_ni_divergence_flag`; the other flags block buying but do not sell. |
| `buyable` | Active `enter` and no red flag on the latest filing (all 7 flags, in v1 and v2). Every purchase uses only `buyable` companies. |
| `opportunity` | Active `enter`, positive TTM FCF, at least two years of history, and daily FCF yield at or above the company's own trailing three-year 80th percentile. |
| Trend rule | None in v1 or v2: a company below its 200-day average may be bought. A trend-gated version is a later version. |

| Version | Thesis-break trigger | Confirmation |
|---|---|---|
| `quality@v1` | The company's own new filing; evaluated only on its filing dates, since peer ranks also move when other companies file. | 1 filing. |
| `quality@v1` | The company's own new filing; evaluated only on its filing dates, since peer ranks also move when other companies file. | 1 filing. |
| `qvm@v1` | Filings and prices. | Below the exit threshold for 21 consecutive sessions. |
| `quality@v2` | As `quality@v1`. | As `quality@v1`. |
| `qvm@v2` | As `qvm@v1`. | As `qvm@v1`. |

**v2 decision (2026-12-08).** The first strategy run showed that v1's veto, which sells on any
of the 7 red flags, blocked 57–59% of eligible company-sessions and caused about 85% of exits,
mostly from `dso_trend_flag`, `inventory_revenue_divergence_flag` and `sloan_accruals_flag`.
v2 was created after reading those v1 results, so it is documented as such; v1 stays frozen as
the baseline. v2 keeps all 7 flags as a buying block but forces a sale only on the three severe
flags. A minor flag on a held company neither sells nor breaks the thesis; it only stops further
purchases.

**Portfolio settings:**

| Setting | Value |
|---|---|
| Contributions | USD 1,000 on the first session of each month, from April 2017. |
| Costs and units | USD 15 per executed order from portfolio cash; whole shares; dividends credited as cash; splits applied to the share ledger. |
| Delistings | Delisting value when available; otherwise the position is marked unresolved. |
| Limits | At most 20 holdings; a purchase cannot take a holding above 10% of portfolio value (`PortfolioPolicy.max_weight`; each purchase is limited to the larger of 10% of portfolio value or USD 1,000, and every buy order is at least USD 1,000 so the fee stays ≤ 1.5%). No sales to trim weights: runners are left to run. |
| **New** | One order per month: the highest-ranked `buyable` company not yet held; switches to Add at 20 holdings. |
| **Add** | One order per month to the smallest `buyable` holding below 10%; a new position when none is. |
| **Wait** | Buy `buyable` companies with `opportunity_active` (the opportunity rule holds on that session) when cash is available; each purchase uses up to the larger of 10% of portfolio value or USD 1,000, limited by cash. Opportunity events can re-fire as FCF yield oscillates around its threshold, so the state, not each event, drives buying; the 10% cap prevents repeated adding. No maximum waiting period; cash share is reported. |
| **Hold** / **Thesis break** | As in the policy table; sale proceeds follow the same new-money rule. |

**Runs:** {`quality@v1`, `qvm@v1`, `quality@v2`, `qvm@v2`} × {New, Add, Wait} × {Hold, Thesis break}
= 24 runs, plus both controls (IVV monthly purchases and cash only), from a single start in April 2017.

**Period:** April 2017 to December 2021 only. 2022 onward stays unseen until the policy and
versions to carry forward are chosen, then it is opened once.

**Deferred after the MVP:** multiple start dates, the monthly-evaluation comparison, letting
runners run vs. trimming them (`PortfolioPolicy.trim_above_weight`, e.g. sell back to 10%
above 15%) on the chosen policy, new versions, and on-demand runs.

## Data and accounting

- **Price basis:** price floors, market cap and FCF yield use raw closes; returns and
  momentum use adjusted series. The quarterly diagnostic backtest follows this since TODO-11.
- **Shares and dividends:** keep a share ledger on raw prices with the stored splits and
  cash dividends from [corporate-actions.md](../data-models/corporate-actions.md), instead
  of the retired protocol's "quote units". Value delisted holdings with `delisting_return`
  where available; report unresolved positions rather than dropping them.
- **Execution:** act after each session close; execute on the next session's open; skip
  orders without a valid bar and record why.
- **Outputs:** strategy decision points are written per version, independent of any
  simulation. Simulation runs reuse the retired protocol's fixtures (fees, whole shares,
  idle-cash accumulation, no look-ahead, reconciliation) and run outputs (`orders`,
  `positions`, `cash_ledger`, `portfolio_values`, `summary`, `manifest.json`) under
  `data/modelled/backtest/runs/<experiment-id>/`. Each order references the decision point
  that triggered it and the policy rule that funded it.
- Prepare daily scores and decision points with Polars: an as-of join of the latest filed
  features onto each session, then sector/date ranks and state changes. Only the portfolio
  state uses a loop, over sessions (dates), never over the rows of the daily price table.

### Where simulations run

Strategy decision points and simulations run on demand from a notebook on the local
workstation, which is far more powerful than the home-lab server; they are not part of
`scripts/run_schedule.py`. The home lab keeps refreshing the data, and the local `data/`
folder is synced from the server before running, so backtests use current data. Each run's
manifest records the input files' modification times.

## Biases that affect the main question

| Bias | Effect on "hold as long as possible" |
|---|---|
| Universe is today's companies; failures are missing. | Makes holding look **better**: every held company survived. |
| Pre-tax simulation. | Makes holding look **worse**: selling realizes taxable gains, holding defers them. |
| One price history, 2017–2026. | One path can favor any policy by chance. |
| Daily evaluation trades more often. | More fees and whipsaw; report trade counts and fees for every scenario. |

Mitigation: run each scenario from many monthly start dates (for example, every month in
2017–2021 with a fixed horizon) and compare result distributions. Label every output
`point_in_time_safe=false`, `survivorship_controlled=false`, and pre-tax. Treat results as
indicating differences between policies, not proving a best policy. Taxes and a
survivorship-free universe (TODO-1) are later extensions.

## Reporting

Per scenario: ending value vs. contributions, money-weighted return, maximum drawdown and
time under water, average cash share, fees, turnover, number of holdings, largest weight,
and valuation coverage. Compare against both controls on identical dates.

## Dashboard page

Start with **saved runs**: choose a strategy version and policy, then show portfolio value
vs. contributions and the IVV control, cash share over time, current holdings, the trade log
with the decision point and reason behind each trade, the key metrics, and the limitation
labels. Also show each strategy version's decision points and reasons on their own. Run
simulations on demand only once the simulator is fast and validated.
