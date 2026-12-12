# Documentation

Project documentation for the SEC filing analysis pipeline.

## Map

| Area | What's here |
|---|---|
| [architecture.md](architecture.md) | Pipeline overview, data-flow diagram, notebooks, data folders. |
| [dashboard.md](dashboard.md) | Streamlit app: watchlist explanations, financial-statement learning page, single-company analysis, and activist campaigns. |
| [homelab-schedule.md](homelab-schedule.md) | Unattended refresh scripts, scheduling, and the container image. |
| [data-models/](data-models/) | **Current implementation.** The `basics` and `features` schemas, every column, and its calculation rule. |
| [data-models/semantic-model.md](data-models/semantic-model.md) | Five-table Power BI surface, calendar periods, exchange filters, filing-price comparisons, and company KPI views. |
| [data-models/activist-campaigns.md](data-models/activist-campaigns.md) | Current campaign catalog prototype, event links, financial baseline, and limitations. |
| [strategies/](strategies/) | Stock strategies, metric/KPI specifications, methodology rules, standing principles — the analytical background the pipeline serves. |
| [story-ideas.md](story-ideas.md) | Editorial backlog for fact-backed company and factor deep dives (e.g. cannibal companies, SBC treadmills, insider clusters). |
| [roadmap/](roadmap/) | TODOs and future/unbuilt features. Kept out of the implementation docs on purpose. |

## Conventions

- **`data-models/` describes what is built.** If code changes the `basics`/`features` schema or a calculation rule, update the relevant file here in the same change.
- **`roadmap/` describes what is not built yet.** When a roadmap item ships, move it into `data-models/` (or `strategies/` if it's a strategy) and delete it from the roadmap.
- **`strategies/` is analytical background,** partly reconstructed from discussion. Items there tagged `SPECCED`/`OPEN`/`DISMISSED` are not implemented; only `BUILT` maps to code (verify before trusting — see [roadmap/todos.md](roadmap/todos.md) TODO-5).
