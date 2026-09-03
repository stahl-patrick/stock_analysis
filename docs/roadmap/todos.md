# TODOs

Actionable, specced items. Ordered by dependency, not priority. When an item ships, move its
description into [../data-models/](../data-models/) (or [../strategies/](../strategies/) if it's a
strategy) and delete it here.

## TODO-1 — Integrate historical + current price/volume data
**Blocks:** market cap, FCF yield, valuation-vs-own-history, MA200 filter, momentum, universe
liquidity filters, S4, S7.

- NYSE/Nasdaq daily, currently ~1 week lag
- Requires split and dividend adjustment
- Requires point-in-time storage — no forward-looking adjusted series
- Accept: fast-track filing-triggered signals stay out of scope until lag closes

*This is the highest-leverage item. Several other TODOs and strategies are blocked on it.*

## TODO-2 — Implement Lynch category buckets
- Start with **fast growers + stalwarts** — map to existing quality/growth signals
- **Cyclicals later**, with sector-normalized mid-cycle earnings
- **Skip turnarounds and asset plays** (see dismissed strategies)
- Sector classification now exists (`add_company_sector`, `is_financial`/`is_utility`
  flags on `basics`): financials are already excluded from the Altman Z-score, and
  utilities are flagged. Remaining: extend the financial-sector exclusion to the other
  accrual/distress models (Sloan, Beneish, DSO, CFO/NI) and apply separate
  leverage/capex handling for utilities.

## TODO-3 — Define 2–4 coarse regime-conditioning indicators
Candidates:

| Indicator | Data source |
|---|---|
| Index vs MA200 trend | Non-EDGAR (price data — blocked on TODO-1) |
| Credit spreads (HY OAS) | Non-EDGAR (FRED) |
| Rate direction | Non-EDGAR (FRED) |
| M&A deal volume | Non-EDGAR |

**Use as backtest splits and position-sizing inputs. Not as forecasts.** Keep the count low —
more regimes means thinner samples and worse multiple-testing exposure against only ~2009-onward
history.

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

## TODO-7 — Define & backtest watchlist scorings
The [watchlist](../data-models/watchlist.md) currently ranks on a **placeholder** composite
(mean of Track A quality percentile ranks). Define real scoring scheme(s) from the feature set
and backtest them (which quality signals, weights, red-flag veto rules, sector normalization),
then replace the placeholder `watchlist_score`/`reason`. Keep the two-track separation — rank on
quality, veto on integrity, never blend.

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

## Data-model TODOs (blocked on external data)

Carried from the feature implementation. All need data the current `basics`/`features` pipelines
don't have:

- **Market cap / stock price data source** (blocked on TODO-1). Once one exists: add real FCF Yield
  (`fcf_ttm / market_cap`) to `quality_fcf.py`, and consider the classic market-cap-based Altman
  Z-score (manufacturers) alongside the current book-value-only Z''.
- ~~**Industry/SIC-based gating.**~~ **Done.** Sector + gate flags are derived on the
  [companies dimension](../data-models/companies.md) (`add_sector_classification`), and
  `add_company_sector` attaches the `is_financial`/`is_utility`/`is_physical_goods` flags to
  `basics` for gating. `red_flag_altman_z_score.py` now excludes financials;
  `red_flag_inventory_revenue_divergence.py` now gates on `is_physical_goods` instead of the
  null-inventory proxy. Remaining sector work (broader accrual/distress exclusion,
  manufacturer-specific classic Z, sector+quarter cross-sectional normalization) is tracked
  under TODO-2 and the price-data item above.
