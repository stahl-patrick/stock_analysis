# TODOs

Actionable, specced items. Ordered by dependency, not priority. When an item ships, move its
description into [../data-models/](../data-models/) (or [../strategies/](../strategies/) if it's a
strategy) and delete it here.

## TODO-1 — Make market data point-in-time and total-return capable

Alpaca SIP daily OHLCV (from 2016, for the primary ticker of every company with
fundamentals), market cap, FCF yield, MA200, price momentum, and price/liquidity universe
filters are implemented; see [../data-models/market-data.md](../data-models/market-data.md).
Alpaca corporate actions, daily total returns from raw closes, and market-wide
delisting/merger outcomes are implemented for the priced universe; see
[../data-models/corporate-actions.md](../data-models/corporate-actions.md). Remaining before
research-grade backtesting:

- retain source/bar versions so later provider adjustments cannot rewrite history silently
  (lower priority: total returns are computed from raw closes and stored actions);
- price a survivorship-free universe: raw bars for delisted securities and a dated
  security master (CUSIP/symbol reuse) so historical membership can be reconstructed;
- value spin-offs and rights (now flagged as unhandled, with null returns);
- keep filing-triggered fast-track signals out of scope while prices are daily bars without
  filing-acceptance-time alignment.

## TODO-2 — Lynch category follow-ons
Built: fast-grower/stalwart classification and the rebalance-date `lynch_category` column
(see [../data-models/lynch-categories.md](../data-models/lynch-categories.md)). Thresholds are
frozen; do not tune them on returns. Remaining, in order:

1. **Per-category evaluation.** Report Quality/QVM rank IC, top-N and veto effects within each
   `lynch_category` in `evaluate_strategies` (unchanged weights), with per-bucket row counts.
   Local dry runs gave only ~3–23 names per bucket per year, so use a smaller top-N or
   quintile spreads and label thin cells instead of reading them as evidence.
2. **Category stability.** Report how often a company changes category between rebalances;
   frequent flips mean the labels are noisy.
3. **Small-base growth.** Decide (before looking at returns) whether a fast grower needs a
   minimum earnings base or a growth cap, since recoveries from near-zero EPS qualify today.
4. **Share-count coverage.** Many companies are `missing_inputs` because bulk basics lack
   `common_shares_outstanding`; consider a dei/weighted-average share fallback.
5. **Watchlist/dashboard label**, only after steps 1–2 look reasonable.
6. **Cyclicals later**, with sector-normalized mid-cycle earnings; then **PEG**.
7. Apply separate leverage/capex handling for utilities using `is_utility` (now excluded).

**Skip turnarounds and asset plays** (see dismissed strategies).

## TODO-3 — Market-regime indicators for backtest splits and position sizing
**Use as backtest splits and position-sizing inputs. Not as forecasts.** At most three
binary indicators, each evaluated on its own: combining them gives up to eight cells over only
~39 quarterly rebalances (Alpaca SIP history starts 2016, backtest from 2017-03-31). Fix every
rule before reading results, and confirm the 2022-onward holdout first.

| # | Indicator | "On" when | Data |
|---|---|---|---|
| R1 | Market trend | IVV close > its MA200 on the last session strictly before the rebalance | Already in `daily_prices` (`moving_average_200d` is computed per ticker) |
| R2 | Credit stress | HY OAS above its own trailing 3-year median (trailing only — a full-history median leaks the future) | FRED `BAMLH0A0HYM2` |
| R3 | Rate direction | 10-year Treasury yield higher than 6 months earlier | FRED `DGS10` |

M&A deal volume is dropped: there is no reliable free dated source.

1. **R1 + per-regime evaluation (no new data).** Build `market_regimes.parquet` (one row per
   session: indicator value, binary state, observation date, source/basis). Join to rebalance
   dates with the latest observation strictly before each date. Extend `evaluate_strategies`
   to report IC, top-N returns and veto effects by regime next to the fixed subperiods, with
   rebalance counts per regime. Flag that 6/12-month horizons overlap between quarters.
2. **Lynch × R1.** Report Lynch categories within each R1 regime once TODO-2 step 1 exists;
   expect very thin cells.
3. **FRED loader for R2/R3.** One module writing raw series under `data/raw/fred/` with series
   ID and retrieval date. Keep any API key in configuration/keyring, never in git. First check
   FRED terms and available history for the ICE BofA series (history may be restricted).
   Use values published by the previous day; revisions are uncontrolled unless ALFRED
   vintages are used.
4. **Position sizing — specification only.** Document a portfolio brake (e.g. lower equity
   exposure when R1 is off, strategy S4). Do not test it until a portfolio simulator exists
   again on Alpaca data (the monthly protocol is retired).
5. **Docs.** Add a `market_regimes` data-model page and update market-data/backtest docs as
   each step ships.

## TODO-4 — Add 13F cloning signal
- Whitelist of concentrated, long-holding-period managers
- Signal = new positions or significant adds with large active weight *for that manager*
- Popularity across many funds = crowding risk flag (exit side), not buy signal
- Gate through Track A + Track B
- Overlaps the activist 13D CIK whitelist — decide whether to merge or keep separate whitelists

## TODO-5 — Verify strategy docs against the codebase
Items tagged `BUILT` in [../strategies/](../strategies/) were reconstructed from conversation
history, not read from source. Confirm against actual code before relying on them.
[../data-models/](../data-models/) is the authoritative record of what is implemented.

## TODO-8 — Ownership follow-ons
Built: Form 4 insider transactions + 13D/13G beneficial owners (see
[../data-models/ownership.md](../data-models/ownership.md)). Deferred:

- **13F institutional/activist "cloning" overlay** (S8 / manager-centric, needs a curated
  manager whitelist) — postponed; different lens from the company-context funnel.
- **Harmonized `ownership_activity` view** unifying insiders + holders for the dashboard — kept
  as two native-grain tables for now (KISS).
- **Insider cluster-buy detection** — aggregate code-`P` buys (≥ N distinct insiders in a
  window), gated through Track A/B (S5). A modelling step on `insider_transactions`.

## TODO-6 — Storage/reconciliation evolutions (deferred by design)
Rationale and recommended approaches are captured in
[../architecture.md](../architecture.md#design-decisions-captured-for-the-future). Not
urgent; revisit when scale or a bulk refresh forces them:

- **Partition `basics` by company** for incremental rebuilds, once the curated universe
  makes the current full rebuild slow. Today the monolithic `basics.parquet` rebuilds in
  well under a second, so this is deliberately not built.
- **Bulk ↔ per-submission reconciliation policy.** The two pipelines write separate frames
  today; decide whether to union them (recommended: precedence to per-submission on
  overlapping `(cik, period_end)`, with a divergence flag) or keep them separate by role,
  before a bulk refresh makes their overlap live.

## Data-model TODOs

Carried from the feature implementation:

- **Classic Altman Z for manufacturers.** Market cap and FCF yield now exist through the market
  data integration; decide whether to add the classic market-value Altman model alongside the current
  book-value-only Z''.
- ~~**Industry/SIC-based gating.**~~ **Done.** Sector + gate flags are derived on the
  [companies dimension](../data-models/companies.md) (`add_sector_classification`), and
  `add_company_sector` attaches the `is_financial`/`is_utility`/`is_physical_goods` flags to
  `basics` for gating. Altman Z, Sloan, Beneish, DSO, and CFO/NI exclude financials;
  `red_flag_inventory_revenue_divergence.py` now gates on `is_physical_goods` instead of the
  null-inventory proxy. Remaining sector work (manufacturer-specific classic Z and
  sector+quarter cross-sectional normalization) is tracked
  under TODO-2 and the Altman item above.
