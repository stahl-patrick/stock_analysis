# S9 — Lynch category buckets

Status: `BUILT` (classification only) | Index: [strategies.md](strategies.md) | Data model: [lynch-categories.md](../data-models/lynch-categories.md)

## Thesis

Different types of companies (fast growers vs. stalwarts vs. cyclicals) behave differently
across market regimes and respond differently to valuation and quality metrics. Segmenting the
universe into Peter Lynch-style buckets clarifies where each strategy works or fails without
forcing a single rule set onto every company type.

## KPIs and rules

- **Inputs:** per-share earnings growth with fixed thresholds (see
  [lynch-categories.md](../data-models/lynch-categories.md)).
- **Buckets implemented:** fast growers and stalwarts (`data/modelled/lynch_categories/`).
- **Rule:** used strictly to segment research results — **not** a buy signal or score input.

## Notes

- Per-bucket evaluation, cyclicals classification, and PEG integration are tracked in
  [todos.md](../roadmap/todos.md) (TODO-2).
- Lynch "turnarounds" and "asset plays" remain dismissed (see
  [strategies.md](strategies.md#dismissed-strategies)).

## Simulation results

Classification layer only — not simulated as a standalone strategy. Per-bucket performance
breakdowns of active strategies are pending (TODO-2).
