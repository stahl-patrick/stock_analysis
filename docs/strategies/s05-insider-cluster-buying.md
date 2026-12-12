# S5 — Insider cluster buying

Status: `SPECCED` | Index: [strategies.md](strategies.md) | Data model: [ownership.md](../data-models/ownership.md)

## Thesis

Open-market purchases by multiple distinct corporate insiders signal informed conviction that the
company's fundamentals or valuation are mispriced by the market. Cluster buying carries much
stronger information content than an isolated single-insider purchase.

## KPIs and rules

- **Source:** SEC Form 4 open-market purchases, transaction code `P` (exclude option exercises,
  grants, and automatic sales).
- **Signal:** cluster buying by multiple distinct insiders within a lookback window, weighted
  above a single large purchase.
- **Gates:** must pass Track A (Quality) and Track B (Forensic veto) before acting.

## Notes

- Acts as a confirmation/conviction overlay rather than bypassing fundamental quality checks.
- Needs explicit cluster definition (minimum distinct insiders, lookback window, minimum dollar
  value or share of salary/holdings) before backtesting.

## Simulation results

Not yet simulated.
