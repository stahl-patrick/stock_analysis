# Documentation

Project documentation for the SEC filing analysis pipeline.

## Map

| Area | What's here |
|---|---|
| [project-overview.md](project-overview.md) | **Start here (agent briefing).** High-level summary of core ideas, architecture, data sources, metrics, strategies, dashboard pages, and limitations. |
| [architecture.md](architecture.md) | Pipeline overview, data-flow diagram, notebooks, data folders. |
| [dashboard.md](dashboard.md) | Streamlit app: published pages (watchlist, financial-statement learning, company analysis, activist campaigns) and local-discovery pages (portfolio simulation, market regimes). |
| [homelab-schedule.md](homelab-schedule.md) | Unattended refresh scripts, scheduling, and the container image. |
| [data-models/](data-models/) | **Current implementation.** The `basics` and `features` schemas, every column, and its calculation rule. |
| [data-models/semantic-model.md](data-models/semantic-model.md) | Five-table Power BI surface, calendar periods, exchange filters, filing-price comparisons, and company KPI views. |
| [data-models/activist-campaigns.md](data-models/activist-campaigns.md) | Current campaign catalog prototype, event links, financial baseline, and limitations. |
| [strategies/](strategies/) | Stock strategies, metric/KPI specifications, methodology rules, standing principles — the analytical background the pipeline serves. |
| [story-ideas/](story-ideas/) | Editorial backlog and blog post stubs for fact-backed company and factor deep dives (e.g. cannibal companies, SBC treadmills, insider clusters, market-regime indicators). |
| [roadmap/](roadmap/) | TODOs and future/unbuilt features. Kept out of the implementation docs on purpose. |

## Published vs. local discovery

Code in this repository spans two lifecycle stages. Check the sibling `home-lab` repository's
`stock-analysis.md` for the exact container revisions currently live on the server.

| Stage | What's included | Where it runs |
|---|---|---|
| **Published (home-lab)** | Scheduled `scripts/run_schedule.py` pipeline (`companies`, `basics`, `quality_features`, `red_flags`, `lynch_categories`, Alpaca SIP `daily_prices`, `selected_company_prices`, `market_features`, `watchlist`, watchlist-scoped `insider_transactions`, `beneficial_owners`, `filing_events`, `corporate_actions`, `total_return`, `listing_history`, `run_status.json`, `run_history.json`; jobs image `11f84ef`). Streamlit dashboard pages **Home**, **Watchlist**, **Learn: financial statements**, **Company analysis**, and **Activist campaigns** (app image `60eb2cf`). Power BI Desktop semantic model (`powerbi/`) over the published Parquet tables. | Docker VM on the home lab (`stock-analysis:scheduled` Mon–Fri & Sun 07:30 EET; `stock-analysis-app` on LAN port `8501`). |
| **Local discovery (in progress)** | Implemented and tested in this repo, run on demand locally against synced/local data, **not yet scheduled in `run_schedule.py` or promoted to the home-lab images**: two-layer **Market regimes** + FRED/ALFRED macro loader (`refresh_fred_data.py`, `refresh_market_regimes.py`, `market_regimes.parquet`, `market_regime_daily.parquet`, `app/pages/6_Market_regimes.py`); **Portfolio simulation** & versioned strategy runs (`strategy_decisions.ipynb`, `portfolio_simulation.ipynb`, `run_regime_simulations.py`, `run_opportunistic_backtest.py`, `app/pages/5_Portfolio_simulation.py`); **Security master & delisted raw-bar backfill** (`backfill_delisted_prices.py`, `security_master.parquet`); **Bulk Form 3/4/5 insider pipeline & S5 cluster detector** (`refresh_form345_bulk.py`, `insider_transactions_harmonized.parquet`); and **`basics` share-count fallbacks (`shares_source`)** (landed after jobs image `11f84ef`). | Local workstation `.venv` (notebooks, CLI scripts, and local `streamlit run app/Home.py`). |

## Conventions

- **`data-models/` describes what is built.** If code changes the `basics`/`features` schema or a calculation rule, update the relevant file here in the same change.
- **`roadmap/` describes what is not built yet.** When a roadmap item ships, move it into `data-models/` (or `strategies/` if it's a strategy) and delete it from the roadmap.
- **`strategies/` is analytical background,** partly reconstructed from discussion. Items there tagged `SPECCED`/`OPEN`/`DISMISSED` are not implemented; only `BUILT` maps to code (verify before trusting — see [roadmap/todos.md](roadmap/todos.md) TODO-5).
