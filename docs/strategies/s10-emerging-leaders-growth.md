# S10 — Emerging leaders: growth, reinvestment and trend confirmation

Status: `BUILT` (`growth@v1`, frozen 2026-12-09) | Index: [strategies.md](strategies.md) | Thesis page: [growth/README.md](../thesis/growth/README.md)

## Thesis

Long-run stock returns are highly concentrated; a small share of companies creates nearly all
net wealth (Bessembinder 2018). Predicting which ones in advance is unrealistic. This strategy
provides a separate satellite growth track for fast growers that reinvest heavily — companies
whose current profits and FCF are below mature potential and which Quality/QVM miss on purpose.
The aim is to own a broad set of credible, self-funding growers early while growth is visible
in SEC filings and confirmed by price trend, and let winners run.

Runs alongside Quality or an `IVV` core and is never blended into Quality (S1).

## KPIs and rules

- **Frozen `growth@v1` score inputs (sector/date percentile ranks):**
  - TTM revenue growth (`revenue_trend_rolling_12_months`): `0.35`
  - 12-1 price momentum: `0.30`
  - Gross profitability: `0.15`
  - Revenue acceleration: `0.10`
  - FCF-margin trend: `0.10`
- **Universe:** raw close ≥ USD 5; market cap ≥ USD 300M; 63-session median dollar volume ≥
  USD 1M; latest filing ≤ 180 days old; non-null momentum and ≥ 3 of 4 fundamental inputs.
- **Entry gates (block buying, never force a sale):** TTM revenue growth ≥ 10%, TTM operating
  cash flow > 0, price above MA200 (S4).
- **Entry / exit:** enter at `score_percentile >= 0.90` with gates passing and no severe red
  flag; exit after 21 consecutive sessions below `0.50` or on severe red flag.
- **Forensic veto (adapted, S2):** only severe flags (`beneish_m_score_flag`,
  `altman_z_score_flag`, `cfo_ni_divergence_flag`) block buying and force a sale. Secondary
  working-capital flags (accruals, DSO, inventory, goodwill) are ignored in `v1`.
- **Full definition & implementation:** [growth/README.md](../thesis/growth/README.md) and
  [data-models/strategies.md](../data-models/strategies.md#growth-run-growth-v1-2026-12-2026-12-09).

## Notes

- **Why created (findings from `mvp-2017-2021`, LIMITED):** Quality/QVM missed most 2017–2021
  mega-cap winners due to (1) share-count gaps (since fixed by `shares_source` fallbacks),
  (2) forensic veto firing on normal growth working capital (e.g. Sloan accruals on AMZN,
  inventory/DSO on AAPL), (3) quality score favouring mature profitability, and (4) top-decile
  bottleneck in one-buy-per-month policies.
- **Not in `v1` (candidate future inputs):** distance from 52-week high (George & Hwang 2004),
  industry momentum (Moskowitz & Grinblatt 1999), EV/gross profit or P/OCF valuation sanity,
  R&D expense, segment revenue, and 10-K/10-Q theme extraction (research only).
- **Failure modes:** momentum crashes at regime turning points (Daniel & Moskowitz 2016; 2022
  is the key test), multiple compression when rates rise, crowding risk, and hindsight bias.
- **Validation discipline:** never tune on whether known winners (Mag7, NVDA) were caught; report
  capture only as a diagnostic. Open the 2022+ holdout once (TODO-14 step 6).

## Simulation results

**LIMITED retrospective research** (today's universe, restated fundamentals, not point-in-time,
survivorship not controlled, pre-tax, zero slippage):

- **Growth `v1` run (`growth-v1-2026-12`, 2026-12-09):**
  [portfolio-simulation.md](../data-models/portfolio-simulation.md#growth-run-growth-v1-2026-12-2026-12-09)
- **Comparable run across strategies (`all-strategies-2026-12`, 2026-12-09):**
  [portfolio-simulation.md](../data-models/portfolio-simulation.md#comparable-run-all-strategies-2026-12-2026-12-09)
- **2022+ holdout:** not yet opened.
