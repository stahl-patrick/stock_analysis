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
[../data-models/corporate-actions.md](../data-models/corporate-actions.md). A dated security
master (`security_master.parquet`, handling rename chains, delisting bounds, and symbol reuse)
and bounded Alpaca SIP raw-bar backfill for delisted/historical tickers (`scripts/backfill_delisted_prices.py`)
are implemented; see [../data-models/security-master.md](../data-models/security-master.md).
Remaining before research-grade backtesting:

- ~~run `scripts/backfill_delisted_prices.py --fetch` against Alpaca SIP and wire
  `select_security_master_prices` into the backtest/simulation price loaders~~ **Done**
  (backfill run and wired into `scripts/run_regime_simulations.py`, `notebooks/strategy_decisions.ipynb`,
  and `notebooks/portfolio_simulation.ipynb`); full survivorship-free delisted coverage still needs
  historical CIK-to-ticker/CUSIP bridging for delisted SEC filers;
- retain source/bar versions so later provider adjustments cannot rewrite history silently
  (lower priority: total returns are computed from raw closes and stored actions);
- value spin-offs and rights (now flagged as unhandled, with null returns);
- keep filing-triggered fast-track signals out of scope while prices are daily bars without
  filing-acceptance-time alignment.

## TODO-2 — Lynch category follow-ons
Built: fast-grower/stalwart classification and the rebalance-date `lynch_category` column
(see [../data-models/lynch-categories.md](../data-models/lynch-categories.md)), and share-count
fallbacks with `shares_source` (see [../data-models/basics.md](../data-models/basics.md); the
rerun is `share-count-coverage-2026-12`). Thresholds are frozen; do not tune them on returns.
Remaining, in order:

1. **Per-category evaluation.** Report Quality/QVM rank IC, top-N and veto effects within each
   `lynch_category` in `evaluate_strategies` (unchanged weights), with per-bucket row counts.
   Local dry runs gave only ~3–23 names per bucket per year, so use a smaller top-N or
   quintile spreads and label thin cells instead of reading them as evidence. Use the
   `share-count-coverage-2026-12` strategy run as input.
2. **Category stability.** Report how often a company changes category between rebalances;
   frequent flips mean the labels are noisy.
3. **Small-base growth.** Decide (before looking at returns) whether a fast grower needs a
   minimum earnings base or a growth cap, since recoveries from near-zero EPS qualify today.
4. **Watchlist/dashboard label**, only after steps 1–2 look reasonable.
5. **Cyclicals later**, with sector-normalized mid-cycle earnings; then **PEG**.
6. Apply separate leverage/capex handling for utilities using `is_utility` (now excluded).
7. **Share-count gaps left:** Visa and META class counts are dimensional and absent from bulk
   Company Facts (META uses weighted-average diluted shares; Visa has none). Fix only if a
   strategy needs them, e.g. from per-filing XBRL.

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

1. ~~**R1 + per-regime evaluation (no new data).**~~ **Done.** `build_market_regimes`,
   `attach_rebalance_regimes`, `scripts/refresh_market_regimes.py` (`market_regimes.parquet`),
   and per-regime slices (`regime:r1_on`/`regime:r1_off`) + paired veto effects +
   `horizons_overlap` in `evaluate_strategies` are implemented; see
   [../data-models/market-regimes.md](../data-models/market-regimes.md).
2. **Lynch × R1.** Report Lynch categories within each R1 regime once TODO-2 step 1 exists;
   expect very thin cells.
3. ~~**FRED loader for R2/R3 + Two-Layer Regime Model.**~~ **Done.**
   `fetch_fred_series.py` (FRED + ALFRED first-release vintages),
   `build_market_structure_regime.py` (Layer B `Trend × Volatility`),
   `build_macro_regime.py` (Layer A 4-pillar classifier using `BAA10Y` full history +
   `BAMLH0A0HYM2` live HY OAS), unified `refresh_market_regimes.py --fetch-fred`
   (`market_regimes.parquet` + `market_regime_daily.parquet`), independent Layer A/B slices
   in `evaluate_strategies`, and the Streamlit **Market Regimes** page
   (`app/pages/6_Market_regimes.py`) are implemented; see
   [../data-models/market-regimes.md](../data-models/market-regimes.md).
4. **Position sizing — specification only.** Document a portfolio brake (e.g. lower equity
   exposure when R1 is off, strategy S4). Do not test it until a portfolio simulator exists
   again on Alpaca data (the monthly protocol is retired).
5. ~~**Docs.** Add a `market_regimes` data-model page and update market-data/backtest docs as
   each step ships.~~ **Done** for R1 and Layer A/B ([../data-models/market-regimes.md](../data-models/market-regimes.md),
   [../dashboard.md](../dashboard.md), [../architecture.md](../architecture.md)). Update again if
   position sizing (step 4) or home-lab scheduling ships.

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

## TODO-9 — Thesis-to-price alignment and valuation convergence
Test whether Quality—and future investment theses (e.g. Lynch categories, thematic baskets)—are
aligned with stock prices, and whether mispriced quality converges to better valuations over
time once broad market trends are stripped out. Treat the assumption ("quality stocks
eventually get a good valuation") as a hypothesis to test, explicitly checking its two main
failure modes: quality already priced in (multiple compression) and trailing quality decay.

### Thesis-agnostic input contract
Keep the interface small: a dated table keyed on `(thesis_id, as_of_date, cik)` with
`thesis_score`, `thesis_pct`, `thesis_tier`, and separate `forensic_veto` (never blended).
Quantitative screens (`strategy_scores.parquet`, `watchlist.parquet`) already fit this shape;
future qualitative/thematic theses (e.g. [../thesis/robotic-automation/](../thesis/robotic-automation/))
only need explicit entry/review dates to avoid look-ahead bias.

### Four analytical lenses
1. **Cross-sectional snapshot alignment.** Compare `thesis_pct` against within-sector
   valuation percentiles (`fcf_yield`, inverted TTM P/E and P/S) and trend context
   (`above_moving_average_200d`, `momentum_12_1_price_return`). Compute Spearman rank
   correlation (is quality already priced higher?) and classify into frozen 2×2 quadrants
   (High/Low Thesis × Cheap/Expensive within sector).
2. **Market- and sector-adjusted excess returns.** Measure forward returns minus `IVV` and
   minus sector equal-weight, preferring `total_return.parquet` where available. Extend
   [add_forward_returns.py](../../src/stock_analysis/backtest/add_forward_returns.py) horizons
   beyond `(3, 6, 12)` months to include `24` and `36` months (flagging heavy quarterly overlap).
3. **Return decomposition and persistence.** Over 12m/24m/36m horizons, decompose log price
   return into fundamental growth (FCF/sh or EPS/sh) plus valuation multiple change
   ($\Delta$P/FCF or $\Delta$P/E) for positive-denominator observations (report non-positive
   counts separately; never drop silently or substitute zero). Also track valuation-percentile
   convergence for High-Thesis/Cheap stocks and thesis-tier persistence over 1–3 years.
4. **Regime conditioning.** Condition snapshot correlations, excess returns, and multiple
   re-rating on TODO-3's R1 (`IVV > MA200`) and individual stock trend (`close > MA200`).

### Phased delivery
1. **Freeze protocol & holdout.** Confirm the 2017–2021 dev / 2022+ holdout split in
   [../strategies/watchlist-backtest.md](../strategies/watchlist-backtest.md) and freeze
   valuation metrics, quadrant cutoffs, and horizons before inspecting holdout outcomes.
2. **Live alignment view (Watchlist dashboard).** Add a Thesis-vs-Valuation scatter/quadrant
   view to the Streamlit Watchlist page via
   [explain_watchlist.py](../../src/stock_analysis/dashboard/explain_watchlist.py)
   (`quality_score` vs. valuation percentile / `fcf_yield`, colored by `above_moving_average_200d`).
3. **Historical convergence diagnostics.** Add a pure-Polars evaluation module under
   `src/stock_analysis/backtest/` consuming the generic thesis table, `daily_prices` /
   `total_return`, and `basics`, run via a notebook on `quality` and `qvm`.
4. **Second thesis check.** Run a second thesis (e.g. `lynch_fast_grower` or a dated
   `robotic_automation` basket) through the same function to verify the interface is
   thesis-agnostic.

### Limitations to carry on every output
- Current Alpaca SIP history starts in 2016 and is not survivorship-free or point-in-time
  (`point_in_time_safe=false`, `survivorship_controlled=false`, `restatement_controlled=false`);
  missing delisted companies bias historical convergence upward.
- 24–36 month horizons cover only ~3 non-overlapping periods since 2017; treat results as
  directional research evidence, not statistical proof.

## TODO-10 — Activist campaign case studies follow-ons
Built: single selector-driven Streamlit page (`app/pages/4_Activist_campaigns.py`), curated
SEC-verified catalog of 5 pilot campaigns / 28 events / 22 key people (`reference/activism/`),
filtered-scan `basics` (`filing_date < start_date` baseline) and `daily_prices` target-vs-IVV
total-return comparison (see [../data-models/activist-campaigns.md](../data-models/activist-campaigns.md)
and the full staged plan in [activist-campaigns.md](activist-campaigns.md)). Remaining:

1. **Stage 3 — Reusable SEC event extraction:**
   - Maintain a curated activist fund CIK list (shared with strategy S6 / TODO-4 13F).
   - Extend 13D extraction to retain Item 4 purpose text, Item 5(c) recent trades, and EX-99
     letters (plus legacy HTML/text parsing for pre-Dec 2024 `SC 13D` filings).
   - Add `extract_activism_events(cik)` combining 13D/13D-A, `edgar.proxy` contested proxy
     filings (`PREC14A`/`DEFC14A`/`DFAN14A`/`DEFA14A`/`PX14A6G`), expanded `8-K` items
     (`1.01`, `2.01`, `2.05`, `5.02`, `5.03`, `5.07`, `8.01`), and Section 16 Forms 3/4/5
     (strictly where the filer is a Section 16 reporting person — never as a general
     sub-10% trading feed).
   - Publish a reviewable candidate/event dataset with human review status.
2. **Stage 4 — Campaign-relative financials & peer comparison:**
   - Build a campaign-relative quarterly panel (T−4 to T+12 quarters around T0) covering
     revenue growth, operating/gross margins, FCF, ROA, leverage, capex, share count, and
     buybacks/dividends with period-end and filing-date provenance.
   - Add event-window excess returns (e.g. ±20 trading days around launch/13D) and matched
     sector/size peer benchmarks before making attribution claims.
   - Resolve historical CIK/ticker reassignment gaps (e.g. Exxon Mobil `0000034088` vs
     `0002115436` missing from bulk `basics` and `daily_prices`).
3. **Tier 2 — Additional external sources (after Tier 1 Stages 3–4):**
   - Historical news via Alpaca News API (Benzinga) and/or GDELT for press attention/headlines.
   - Quarterly 13F positions (`edgar.thirteenf`, coordinated with TODO-4 / TODO-8) for
     sub-10% stakes and institutional holder shifts.
   - Campaign websites via Wayback Machine (CDX API), FINRA short interest, and ISS/Glass
     Lewis mentions extracted from proxy filings.
   - Scheduled EDGAR index scanning for known activists into a human review queue.
4. **Tier 3 — Paywalled / unavailable gaps (document explicitly, do not impute):**
   - Commercial activism databases (FactSet SharkRepellent, Diligent/Activist Insight),
     paywalled analyst estimates/transcripts, X/Twitter, and private engagements or sub-10%
     inter-filing trades.

**MVP order:** ~~TODO-11~~ (done) → ~~TODO-13~~ (done) → ~~TODO-14 step 3~~ (done) → ~~TODO-15~~ (done), per
[portfolio-simulation.md](portfolio-simulation.md#mvp-scenario-set-and-frozen-values-approved-2026-12-08).
TODO-12 is not needed for the MVP.

## TODO-12 — Diagnostic backtest decision rules and holdout discipline
Make the quarterly Quality/QVM diagnostic usable for decisions, before comparing versions:

1. Run the development period only and confirm the 2017–2021 / 2022+ split before any
   holdout results are produced.
2. Commit a short decision record: question, primary metric (e.g. vetoed top-N 3-month
   excess return over the eligible universe), minimum coverage, decision threshold.
3. Use `delisting_return` for missing exits where available; report the remaining missing
   exits with conservative loss assumptions.
4. Use only the non-overlapping 3-month series for t-statistics; show 6/12-month results
   as descriptive.
5. Use filings dated strictly before the rebalance date (or enter on the next session).

## TODO-14 — Portfolio simulator follow-ons
The MVP is shipped: the simulator, both controls and the 26-run `mvp-2017-2021` experiment. See
[../data-models/portfolio-simulation.md](../data-models/portfolio-simulation.md) for what is
implemented, and [portfolio-simulation.md](portfolio-simulation.md) for the plan. Remaining, in order:

1. **Multiple monthly start dates** over 2017–2021, with a fixed horizon, comparing result distributions.
2. **Wait + Hold with monthly evaluation**, to test whether daily evaluation adds anything beyond more trades.
3. **Trimming comparison:** `trim_above_weight` (for example, back to 10% above 15%) against letting runners run, on the chosen policy.
4. **Redeploying sale proceeds:** more than one order per month, or a sale-proceeds rule. Decide the rule before reading more results.
5. **Summary `max_weight` excluding the initial months**, since the first purchase is the whole portfolio.
6. **Open the 2022+ period once**, after the policies and versions to carry forward are chosen.
7. **On-demand runs from the dashboard**, only after the simulator is validated. The saved-runs page is read-only.

## TODO-16 — Growth (S10) follow-ons
`growth@v1` is built and simulated (`growth-v1-2026-12`; see
[../thesis/growth/README.md](../thesis/growth/README.md) and
[../data-models/portfolio-simulation.md](../data-models/portfolio-simulation.md#growth-run-growth-v1-2026-12-2026-12-09)).
Its excess over IVV came almost entirely from 2020, and ranking within the buyable set added
nothing. Remaining, in order; decide each rule before reading results, and make any change
`growth@v2`:

1. **Regime check before anything else:** report the buyable-basket return by year and by the
   TODO-3 regimes, and include `growth_v1` in the 2022+ holdout (TODO-14 step 6).
2. **Breadth over rank:** compare top-N baskets (10, 20, 50, all buyable) to decide whether the
   picker should hold more names than the 20-holding portfolio cap allows.
3. **New inputs** (each needs new data): distance from the 52-week high, industry momentum,
   EV-based valuation (needs cash), R&D intensity. Test each on its own before adding it.
4. **Growth-aware minor flags:** judge DSO and inventory flags against revenue growth and sector
   rather than ignoring them, and test whether the Sloan accruals flag predicts losers among
   growers.
5. **Trend exit:** a confirmed MA200 break as a separate exit rule, against the score-only exit.
6. **Portfolio planning** (satellite share next to a core), deferred until the picker is validated.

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
