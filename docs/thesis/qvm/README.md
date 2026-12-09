# QVM

Status: `qvm@v1` and `qvm@v2` frozen 2026-12-08 in the MVP scenario set. Not yet validated.
Implements the S3 strategy in [strategies.md](../../strategies/strategies.md). Definitions live in
[score_watchlist_strategies.py](../../../src/stock_analysis/watchlist/score_watchlist_strategies.py)
and [strategy_definitions.py](../../../src/stock_analysis/strategies/strategy_definitions.py).

## Thesis

QVM holds that quality, value and momentum work better as one ranking than as three sleeves.
Value (FCF yield) and 12-1 momentum are negatively correlated (Asness, Moskowitz & Pedersen),
so the pair is structurally diversifying. Quality is defensive at momentum turning points (QMJ).
Integration also filters out high-momentum names that fail the quality test, which a separate
momentum sleeve would buy.

## Expected behaviour and failure modes

- **Behaviour:** ranks each name on 50% quality composite, 25% FCF yield and 25% 12-1 momentum,
  each as a percentile. Enters the top decile and exits after 21 consecutive sessions below 0.50.
- **Momentum turning points:** the momentum block can reverse sharply. S3 expects quality to
  cushion this; the MVP does not measure how much.
- **No trend gate in v1 or v2:** a company below its 200-day average may be bought, which conflicts
  with S4. This is deliberate, so the Wait policy can test buying temporary price dips; a
  trend-gated version is a later version.
- **Value leg tied to price:** a high FCF yield can come from a falling price rather than
  better cash flow. The value rank then rewards a decline. The quality block is the only
  check on that.
- **Price of quality:** S3's warning applies. Do not buy quality when it is crowded and
  expensive. v1 checks price only through FCF yield, which is a rank, not a cap.
- **Price-driven exit:** unlike Quality, the exit can fire on prices alone, so a price drop can
  end a position with no fundamental change. This is part of the thesis.
- **Missing data:** missing quality inputs get a neutral 0.5 percentile. A name missing FCF
  yield or 12-1 momentum is ineligible; those two inputs are not neutral-filled.
- **Forensic veto (separate):** any of the 7 Track B red flags blocks entry and buying. In v1 any
  of them triggers `exit_veto`; in v2 only the three severe flags do. It is never blended into the
  score (S1, S2).

## Versions

| Version | Frozen | Change and reason |
|---|---|---|
| `v1` | 2026-12-08 | Initial MVP version; reproduces the existing watchlist/backtest score. |
| `v2` | 2026-12-08 | Only severe red flags force a sale; all 7 still block buying. Reason: v1's veto blocked ~57–59% of eligible names and drove ~85% of exits. |

### v1 definition

| Setting | Value |
|---|---|
| Score inputs and weights | Quality composite 0.50 (gross profitability 0.25, FCF margin 0.25, Piotroski F-score 0.20, ROA TTM 0.20, revenue acceleration 0.10), FCF yield 0.25, 12-1 momentum 0.25. Each is a percentile rank within sector and strategy date. |
| Required inputs | At least 3 of the 5 quality inputs, plus FCF yield and 12-1 momentum. |
| Universe | Raw close ≥ USD 5; market cap ≥ USD 300M; 63-session median dollar volume ≥ USD 1M; latest filing ≤ 180 days old. |
| Score rank | `score_percentile`: score ranked across all eligible companies that session. |
| `enter` | `score_percentile` ≥ 0.90 and no red-flag veto. |
| Exit threshold | `score_percentile` < 0.50. |
| Exit trigger and confirmation | Filings and prices; below the threshold for 21 consecutive sessions. |
| Opportunity rule | Active `enter`; positive TTM FCF; at least 2 years of history; daily FCF yield ≥ the company's own trailing 3-year 80th percentile. |
| Trend rule | None. A company below its 200-day average may be bought. |
| Veto | Any of `sloan_accruals_flag`, `cfo_ni_divergence_flag`, `dso_trend_flag`, `beneish_m_score_flag`, `altman_z_score_flag`, `goodwill_impairment_flag_3y`, `inventory_revenue_divergence_flag` on the latest filing. |

**v2 changes:** `exit_veto` fires only on `beneish_m_score_flag`, `altman_z_score_flag` or
`cfo_ni_divergence_flag`. All 7 flags still block entry and buying. Everything else is as in v1.

Feature definitions: [features.md](../../data-models/features.md).
Frozen values: [portfolio-simulation.md](../../roadmap/portfolio-simulation.md#mvp-scenario-set-and-frozen-values-approved-2026-12-08).

## Evidence status

Not yet validated. Evidence is to come from the portfolio simulation
([portfolio-simulation.md](../../roadmap/portfolio-simulation.md)), which is still a plan. The
quarterly watchlist backtest ([watchlist-backtest.md](../../strategies/watchlist-backtest.md))
is LIMITED research, not a performance claim. Simulation results will be labelled LIMITED: not
point-in-time, survivorship not controlled, pre-tax. A change to any weight, filter, threshold
or rule creates the next version (`qvm@v3`). `v1` and `v2` are never edited.
