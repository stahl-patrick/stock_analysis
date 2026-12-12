# S7 — SPY deletion candidates

Status: `OPEN` | Index: [strategies.md](strategies.md)

## Thesis

Index reconstitution forces passive funds to sell deleted stocks regardless of fundamental
value, creating a temporary forced-seller discount. Filtering deletion candidates through the
existing quality and forensic gates separates temporarily displaced solid businesses from
genuinely deteriorating ones.

## KPIs and rules

- **Event trigger:** announced/effective deletion from the S&P 500 (`SPY` / `IVV`).
- **Gates:** must pass Track A (Quality) and Track B (Forensic veto).
- **Entry/exit rules:** not yet specced (needs event-window definition around announcement and
  effective date).

## Notes

- Identified as the cleanest integration point for event-driven flow into the existing
  architecture.
- Literature: Petajisto; Chen, Noronha & Singal on index reconstitution effects.
- **Caveat:** the deletion effect has weakened materially since the early studies — verify
  current magnitude before sizing or building automation.

## Simulation results

Not yet simulated.
