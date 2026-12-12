# S6 — Activist 13D confirmation flag

Status: `SPECCED` | Index: [strategies.md](strategies.md) | Data model: [activist-campaigns.md](../data-models/activist-campaigns.md)

## Thesis

A Schedule 13D filing by a credible activist investor introduces a governance or strategic
catalyst (often concentrated in small/mid caps). Roughly a 25% M&A resolution rate drives most
of the documented excess return.

## KPIs and rules

- **Source:** SEC Schedule 13D filings filtered to a curated CIK whitelist of activist filers.
- **Role:** confirmation flag on an already-qualifying name (must pass Track A + Track B
  gates).
- **Boundary:** not a standalone buy signal.

## Notes

- Check post-filing entry lag: much of the initial announcement pop occurs on the filing day;
  evaluate returns starting at the next session open after the 13D filing date.

## Simulation results

Not yet simulated.
