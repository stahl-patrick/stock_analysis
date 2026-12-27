# Strategies & analytical background

Reference material for the EDGAR screening pipeline: the strategies it serves, the metric
specifications behind the features, the methodology rules, and the standing principles that
govern how new ideas get evaluated.

| Doc | What's here |
|---|---|
| [strategies.md](strategies.md) | Strategy index (active `S1`–`S13` + dismissed table). Individual strategy files (`s01-*.md`–`s13-*.md`) hold each strategy's thesis, KPIs and rules, notes, and simulation results. |
| [metrics-kpis.md](metrics-kpis.md) | Per-metric specifications (computation, EDGAR source, reference), data constraints, methodology rules, benchmarks. |
| [regime-strategy-switching.md](regime-strategy-switching.md) | Empirical study of dynamic regime-driven strategy switching (soft vs. hard switching, `qvm@v2` ↔ `quality@v2`, trend-indicator robustness). |
| [principles.md](principles.md) | Standing principles carried forward from prior analysis. |

## Status legend

Used throughout these docs:

| Tag | Meaning |
|---|---|
| `BUILT` | Implemented and running in the pipeline. See [../data-models/](../data-models/) for the implementation. |
| `SPECCED` | Design decided, not yet implemented. See [../roadmap/](../roadmap/). |
| `OPEN` | Discussed, not yet specced. |
| `DISMISSED` | Evaluated and rejected — do not revisit without new evidence. |

> **Provenance warning:** much of this material was reconstructed from conversation history and
> memory, not from the codebase. Anything marked `BUILT` should be verified against actual code
> before being trusted (see [../roadmap/todos.md](../roadmap/todos.md), TODO-5). Only
> [../data-models/](../data-models/) is authoritative for what is actually implemented.
