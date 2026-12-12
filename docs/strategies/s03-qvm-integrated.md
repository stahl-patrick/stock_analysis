# S3 — Quality + Value + Momentum, integrated (not sleeved)

Status: `BUILT` | Index: [strategies.md](strategies.md) | Thesis pages: [Quality](../thesis/quality/README.md), [QVM](../thesis/qvm/README.md)

## Thesis

Rank every eligible company on one integrated score rather than running three separate
1/3-weighted sleeves:

- Integration filters out high-momentum-but-junk names that a standalone momentum sleeve would
  buy.
- Value and momentum are negatively correlated (Asness, Moskowitz & Pedersen, "Value and
  Momentum Everywhere"), making the pairing structurally diversifying.
- Quality is defensive at momentum turning points — the exact regime that detonates naive
  trend systems (QMJ — Asness, Frazzini & Pedersen).

## KPIs and rules

- **QVM weights (frozen `qvm@v1`, `qvm@v2`):** 50% Quality composite / 25% FCF yield / 25%
  12-1 price momentum, each percentile-ranked within sector and date.
- **Companion Quality strategy (`quality@v1`, `quality@v2`):** fixed weights across five
  fundamental signals (gross profitability 0.25, FCF margin 0.25, Piotroski F-score 0.20,
  ROA TTM 0.20, revenue acceleration 0.10).
- **Universe:** raw close ≥ USD 5; market cap ≥ USD 300M; 63-session median dollar volume ≥
  USD 1M; latest filing ≤ 180 days old.
- **Entry / exit:** enter at `score_percentile >= 0.90` with no red-flag veto; exit after 21
  consecutive sessions below `0.50` or on `exit_veto`.
- **Forensic veto (separate, S2):** all 7 Track B flags block buying; in `v1` all 7 trigger
  `exit_veto`, in `v2` only the 3 severe flags (`beneish_m_score_flag`, `altman_z_score_flag`,
  `cfo_ni_divergence_flag`) force a sale.
- **Full definitions:** [QVM thesis](../thesis/qvm/README.md),
  [Quality thesis](../thesis/quality/README.md), and
  [data-models/strategies.md](../data-models/strategies.md).

## Notes

- **Price of quality matters:** low price-of-quality predicts higher future QMJ returns. Do not
  buy quality when it is crowded and expensive.
- **Diminishing returns:** after quality + value + momentum + trend, adding further factors
  increases overfitting and turnover more than it adds edge.
- Neither `v1` nor `v2` includes a MA200 trend gate (deliberate, so `wait` policies can test
  buying dips); a trend-gated version belongs in a future version.

## Simulation results

**LIMITED retrospective research** (today's universe, restated fundamentals, not point-in-time,
survivorship not controlled, pre-tax, zero slippage):

- **Quarterly watchlist backtest:** [watchlist-backtest.md](watchlist-backtest.md)
- **Portfolio simulations (2017–2021):**
  - Comparable run (`all-strategies-2026-12`, 2026-12-09):
    [portfolio-simulation.md](../data-models/portfolio-simulation.md#comparable-run-all-strategies-2026-12-2026-12-09)
  - Initial MVP run (`mvp-2017-2021`, 2026-12-08):
    [portfolio-simulation.md](../data-models/portfolio-simulation.md#mvp-run-mvp-2017-2021-2026-12-08)
  - Share-count coverage rerun (`share-count-coverage-2026-12`, 2026-12-09):
    [portfolio-simulation.md](../data-models/portfolio-simulation.md#share-count-rerun-share-count-coverage-2026-12-2026-12-09)
  - Top-3 policy run (`top3-ibkr-2026-12`, 2026-12-09):
    [portfolio-simulation.md](../data-models/portfolio-simulation.md#top-3-policy-run-top3-ibkr-2026-12-2026-12-09)
- **2022+ holdout:** not yet opened.
