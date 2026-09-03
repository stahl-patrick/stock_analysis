# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Documentation — read first, keep current

Project documentation lives in [docs/](docs/). **Read the relevant doc before working on the
area it covers**, and treat [docs/data-models/](docs/data-models/) as the authoritative record
of what is implemented.

| Before you touch… | Read |
|---|---|
| The pipeline shape, notebooks, or data folders | [docs/architecture.md](docs/architecture.md) |
| The `basics` schema or extraction | [docs/data-models/basics.md](docs/data-models/basics.md) |
| Any feature / TTM / quality / red-flag metric | [docs/data-models/features.md](docs/data-models/features.md) |
| Quarter normalization or time intelligence | [docs/data-models/building-blocks.md](docs/data-models/building-blocks.md) |
| Strategy or metric rationale | [docs/strategies/](docs/strategies/) |
| What's planned vs. built | [docs/roadmap/](docs/roadmap/) |

**When you change the implementation, suggest updating the docs in the same change:**

- Changed a `basics`/`features` column, its source concept, or a calculation rule/threshold →
  update the matching table in `docs/data-models/`.
- Added or removed a pipeline step, notebook, or data-folder output → update
  `docs/architecture.md`.
- Shipped a roadmap item → move it out of `docs/roadmap/` into `docs/data-models/` (or
  `docs/strategies/`) and delete the roadmap entry.
- Deferred or dismissed something → record it in `docs/roadmap/` or the dismissed table in
  `docs/strategies/strategies.md`, with the reason.

Keep the current implementation and future/roadmap items **separate** — don't mix TODOs into the
data-model docs.

## Engineering conventions

Detailed engineering guidance (KISS rule, conda environment, edgartools API, extraction strategy,
storage/caching, coding conventions) lives in
[.github/copilot-instructions.md](.github/copilot-instructions.md). Follow it. Highlights:

- **KISS is a primary rule.** Prefer a few explicit, importable functions over hidden
  orchestration. Notebooks are the orchestration surface.
- Use the **`stock-analysis` conda environment** exclusively. No venv/virtualenv. Each shell
  starts fresh, so `conda activate` does not persist between commands — prefix each command with
  `conda run -n stock-analysis …` instead (e.g. `conda run -n stock-analysis python -m pytest`).
- Consult the edgartools source (`/home/jpps/code/github_repos/edgartools`) before assuming API
  behavior.
- `from __future__ import annotations` + full type hints in project modules. Outputs go under
  `data/`. CIK zero-padded to 10 digits.

## Git

- **Do not add a `Co-Authored-By` trailer** (or any "Generated with Claude" block) to commit
  messages in this repo. Keep commit messages to the change description only.
