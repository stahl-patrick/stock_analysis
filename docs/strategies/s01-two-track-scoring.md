# S1 — Two-track scoring architecture

Status: `BUILT` | Index: [strategies.md](strategies.md) | Metrics: [metrics-kpis.md](metrics-kpis.md)

## Thesis

Quality and accounting/distress integrity measure different risks and must remain two
independent scores, never blended into a single composite. A company can look high-quality on
profitability and growth while simultaneously carrying severe fraud or distress risk. Averaging
the two hides the exact failure mode the forensic screen exists to catch and obscures signal
origin when attributing performance.

## KPIs and rules

- **Track A — Quality rank:** profitability, ROIC, FCF, and growth persistence (ranked within
  sector and date).
- **Track B — Integrity/distress screen:** accruals, Beneish M-Score, Altman Z-Score, DSO,
  interest coverage, and related red flags.
- **Combination rule:** Track B acts strictly as a veto/exit tool, never as a long signal
  generator and never averaged with Track A.
- **Implementation:** `data/modelled/quality_features/` (Track A) and
  `data/modelled/red_flags/` (Track B); see [features.md](../data-models/features.md).

## Notes

- Standing architectural rule applied across downstream stock-picking strategies (S3, S10, S11,
  S12).
- Never blend separate strategy tracks (e.g. Quality and Growth) into one score.

## Simulation results

Architectural foundation — not simulated standalone. Evaluated indirectly through downstream
strategies:
- [S3 — QVM & Quality](s03-qvm-integrated.md#simulation-results)
- [S10 — Emerging leaders (Growth)](s10-emerging-leaders-growth.md#simulation-results)
