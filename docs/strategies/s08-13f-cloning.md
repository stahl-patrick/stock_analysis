# S8 — 13F cloning

Status: `SPECCED` | Index: [strategies.md](strategies.md) | Roadmap: [todos.md](../roadmap/todos.md) (TODO-4)

## Thesis

Concentrated, long-holding-period institutional managers hold high-conviction positions whose
economic rationale persists beyond the 45-day Form 13F reporting lag. Tracking new positions
and meaningful adds carrying a large *active weight for that manager* surfaces vetted ideas.

## KPIs and rules

- **Source:** SEC Form 13F filings from a curated whitelist of concentrated, long-horizon
  managers.
- **Signal:** new position or significant add that represents a large active weight within the
  manager's portfolio.
- **Gates:** run candidates through Track A (Quality) and Track B (Forensic veto).
- **Exit / risk flag:** high popularity across many funds is treated as a **crowding risk
  flag** (exit/caution side), not a buy signal.

## Notes

- **Inverted intuition:** broad consensus ownership across many 13F filers increases crowding
  and liquidation risk rather than confirming alpha.
- Must account for the up-to-45-day filing lag when evaluating historical returns.

## Simulation results

Not yet simulated.
