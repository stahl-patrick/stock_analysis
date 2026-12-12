# S2 — Forensic layer as veto, not alpha

Status: `BUILT` | Index: [strategies.md](strategies.md) | Metrics: [metrics-kpis.md](metrics-kpis.md)

## Thesis

The forensic track's value is loss avoidance, not return generation. Distressed equity longs are
a documented negative-alpha category, so removing flagged companies protects downside without
claiming that clean companies outperform on their own.

## KPIs and rules

- **Inputs (Track B red flags):** `sloan_accruals_flag`, `cfo_ni_divergence_flag`,
  `dso_trend_flag`, `beneish_m_score_flag`, `altman_z_score_flag`,
  `goodwill_impairment_flag_3y`, `inventory_revenue_divergence_flag` (see
  [features.md](../data-models/features.md)).
- **Rule:** Overlay on discretionary positions and on Track A output. A name failing the active
  integrity screen is removed regardless of quality rank.
- **Boundary:** Do not run the forensic screen as a standalone long book.

## Notes

- In `v1` simulations, applying all 7 flags as exit triggers blocked ~57–59% of eligible
  company-sessions and drove ~85% of exits, often firing on normal high-growth working-capital
  expansion (e.g. Sloan accruals / DSO / inventory).
- `v2` (Quality/QVM) and `growth@v1` split the veto: severe flags (`beneish_m_score_flag`,
  `altman_z_score_flag`, `cfo_ni_divergence_flag`) force a sale, while secondary flags are
  evaluated per strategy.

## Simulation results

Veto overlay — not simulated standalone. Impact of `v1` (all 7 flags) vs. `v2` (severe flags
for exits) is recorded in:
- [portfolio-simulation.md](../data-models/portfolio-simulation.md#comparable-run-all-strategies-2026-12-2026-12-09)
- [S3 — QVM & Quality](s03-qvm-integrated.md#simulation-results)
- [S10 — Emerging leaders (Growth)](s10-emerging-leaders-growth.md#simulation-results)
