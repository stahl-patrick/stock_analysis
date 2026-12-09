# Quality

Status: `quality@v1` and `quality@v2` frozen 2026-12-08 in the MVP scenario set. Not yet validated.
Companion to S3 in [strategies.md](../../strategies/strategies.md). Definitions live in
[score_watchlist_strategies.py](../../../src/stock_analysis/watchlist/score_watchlist_strategies.py)
and [strategy_definitions.py](../../../src/stock_analysis/strategies/strategy_definitions.py).

## Thesis

Quality holds that companies with durable profitability and strong cash generation are the
ones to own. The v1 score measures this with gross profitability (Novy-Marx), FCF margin,
Piotroski's F-score, ROA and revenue acceleration, using fixed weights. S3 treats quality as
a return-predicting factor (QMJ, Asness, Frazzini & Pedersen). The score has no price input,
so it changes when new filings arrive, not when prices move.

## Expected behaviour and failure modes

- **Behaviour:** enters names in the top decile of the score and exits only when its own new
  filing drops the score below 0.50. Price moves alone never trigger an exit.
- **Price of quality:** S3 notes that low price-of-quality predicts higher future QMJ returns,
  so buying quality when it is crowded and expensive is the main risk. The v1 score has no
  valuation input, so an expensive quality name can enter and stay in.
- **Multiple compression:** a company can keep a top-decile score while its price falls.
  With no price-driven exit, the rule holds through that decline.
- **Trailing quality decay:** inputs are trailing (TTM) and update only on filings. A
  deteriorating company keeps its last-filing rank until the next filing. The 180-day filing
  limit caps staleness but does not remove the lag.
- **Missing inputs:** a name needs at least 3 of 5 inputs. Each missing input gets a neutral
  0.5 percentile, so gaps pull the score toward the middle.
- **Forensic veto (separate):** any of the 7 Track B red flags blocks entry and buying. In v1 any
  of them triggers `exit_veto`; in v2 only the three severe flags do. It is never blended into the
  quality score (S1, S2).

## Versions

| Version | Frozen | Change and reason |
|---|---|---|
| `v1` | 2026-12-08 | Initial MVP version; reproduces the existing watchlist/backtest score. |
| `v2` | 2026-12-08 | Only severe red flags force a sale; all 7 still block buying. Reason: v1's veto blocked ~57–59% of eligible names and drove ~85% of exits. |

### v1 definition

| Setting | Value |
|---|---|
| Score inputs and weights | Gross profitability 0.25, FCF margin 0.25, Piotroski F-score 0.20, ROA TTM 0.20, revenue acceleration 0.10. Each is a percentile rank within sector and strategy date. |
| Required inputs | At least 3 of the 5 inputs. Missing inputs on an eligible name get 0.5. |
| Universe | Raw close ≥ USD 5; market cap ≥ USD 300M; 63-session median dollar volume ≥ USD 1M; latest filing ≤ 180 days old. |
| Score rank | `score_percentile`: score ranked across all eligible companies that session. |
| `enter` | `score_percentile` ≥ 0.90 and no red-flag veto. |
| Exit threshold | `score_percentile` < 0.50. |
| Exit trigger and confirmation | The company's own new filing; 1 filing. Evaluated only on its filing dates. |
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
or rule creates the next version (`quality@v3`). `v1` and `v2` are never edited.
