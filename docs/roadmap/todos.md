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

## TODO-2 — Implement Lynch category buckets
- Start with **fast growers + stalwarts** — map to existing quality/growth signals
- **Cyclicals later**, with sector-normalized mid-cycle earnings
- **Skip turnarounds and asset plays** (see dismissed strategies)
- Apply separate leverage/capex handling for utilities using the `is_utility` flag on `basics`.

## TODO-3 — Define 2–4 coarse regime-conditioning indicators
Candidates:

| Indicator | Data source |
|---|---|
| Index vs MA200 trend | Alpaca SIP market data (company MA200 built; index regime definition remains) |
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
