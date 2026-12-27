# Dashboard (Streamlit app)

A read-only Streamlit app in [../app/](../app/) for exploring the modelled data. Pure logic lives
in [../src/stock_analysis/dashboard/](../src/stock_analysis/dashboard/) and is covered by
`tests/test_dashboard_*.py`; the page scripts only load data, call those functions and render.

```bash
.venv/bin/python -m pip install -e ".[app]"
.venv/bin/streamlit run app/Home.py
```

The app reads `data/modelled/` (override with `STOCK_ANALYSIS_DATA_DIR`). Tables are cached per
file modification time, so a refresh is picked up without restarting. Missing tables produce an
explanation instead of an error. All pages end with a research-only disclaimer.

## Pages

Pages are grouped by deployment status: **Published** pages are live in the promoted home-lab
dashboard container (`stock-analysis-app`, revision `60eb2cf`); **Local discovery** pages are
implemented in this repo for local Streamlit exploration (`streamlit run app/Home.py`) and are
not yet promoted to the home-lab app container.

| Page | Status | Reads | What it shows |
|---|---|---|---|
| Home | Published | `run_status.json`, `run_history.json`, table presence & mtimes | Links to the pages, the status of the last scheduled refresh, a table of the last 5 scheduled executions (timestamps, mode, status, duration, steps, error), and an expandable per-table latest sync times view. |
| Watchlist | Published | `watchlist`, `quality` (optional, for P/E & P/S) | For each strategy, a table of the picks (rows) and selection features (columns). Each cell shows the raw value, coloured by its sector percentile (grey = missing input, scored as a neutral 50th percentile). Hovering or focusing a cell shows the percentile, peer count, weight and contribution; headers explain the feature. A stacked bar chart splits each score into feature contributions, and a detail view explains one pick with its market/valuation context (including P/E TTM, P/S TTM, FCF yield, 12-1 momentum) above a full-width feature breakdown table. Tickers link to the company page. A warning appears when companies were ranked against fewer than 10 sector peers. |
| Learn: financial statements | Published | `basics`, `companies` | Income statement, balance sheet and cash-flow statement for any company in `basics`, laid out like the documents (quarterly or annual). Hovering or focusing a line shows a visual, plain-English glossary card (meaning, what can be inside & why it varies across companies, why it matters, and caveats); hovering a value shows the exact figure, a visual breakdown for calculated lines, and its period and filing source. Technical XBRL concept mappings live in the page's expandable details section. Key ratios and a balance-sheet identity check follow. |
| Company analysis | Published | `basics`, `quality`, `red_flags`, `market_quarterly`, `daily_prices`, `watchlist`, `companies` | Header with watchlist membership and active red flags, latest-vs-year-earlier KPIs, sector percentiles, and time-series charts for revenue and earnings, margins, growth, Rule of 40, quality, Piotroski F-score, cash versus earnings, balance sheet, risk scores (with flag thresholds) and market data — each paired with a plain-English "Why would I care?" note next to its definition. |
| Activist campaigns | Published | Curated `reference/activism/{campaigns,events,people}.csv`, filtered scans of `basics` and `daily_prices` | One page with a campaign selector, SEC-verified event timeline (with event and filing dates plus accession links), key people table, selected quarterly financial metric with a `filing_date < start_date` baseline, and dividend-adjusted target-vs-IVV return when overlapping data exist. Missing coverage is not imputed. See [activist campaign data model](data-models/activist-campaigns.md). |
| Portfolio simulation | Local discovery | Saved runs in `data/modelled/backtest/runs/<experiment_id>/` (`summary`, `portfolio_values`, `positions`, `orders`, `manifest.json`) | Run selector, optional `Timeframe` selector (for multi-timeframe runs), `Strategy / Policy` picker, and limitation banner, followed by a scrollable ranked bar chart of every strategy-policy combination's ending value above or below IVV monthly and an expandable table including controls. Clicking a bar or using the picker drives the deep dive: whole-run metrics, value vs. IVV vs. contributions chart with cash share on a second axis and buy/sell markers, synchronized date-range window, holdings-and-cash donut on the window's last date, and orders in the window with reasons. Clicking a donut slice filters both the orders and chart markers to that holding. Saved runs only. See [portfolio simulation data model](data-models/portfolio-simulation.md). |
| Market regimes | Local discovery | `market_regime_daily` | Current Layer A (slow macro & liquidity) and Layer B (fast trend × volatility) regime badges, plain-English overall picture, four-pillar summary table and charts with series legends, interpretation guides and model boundaries, stacked Layer A and B timelines and distribution counts sharing the charts' date-window preset, and hover/focus plain-English tooltips. The summary table always shows the latest session. See [market regimes data model](data-models/market-regimes.md). |

The company picker is shared: the selected company is kept in the session and the `?cik=` query
parameter, so links can preselect a company.

## Logic modules

| Module | Purpose |
|---|---|
| [explain_watchlist.py](../src/stock_analysis/dashboard/explain_watchlist.py) | Feature metadata, `explain_watchlist()` (per-feature contribution = effective weight × sector percentile, summing exactly to `watchlist_score`; requires the percentile columns published by `build_watchlist()`, see [data-models/watchlist.md](data-models/watchlist.md)), and `add_valuation_context()` (attaches TTM P/E and P/S matched to each pick's `asof_period_end`, null when inputs are missing or non-positive). |
| [build_financial_statements.py](../src/stock_analysis/dashboard/build_financial_statements.py) | `build_financial_statements()`: the three statements, key ratios and identity check as tidy line × period tables with provenance. Annual flows are the sum of four discrete fiscal quarters only when all four exist; balance-sheet lines use fiscal Q4. Calculated lines are null when any input is null. |
| [financial_glossary.py](../src/stock_analysis/dashboard/financial_glossary.py) | Glossary for every statement line and ratio, including the EdgarTools synonym-group XBRL concepts behind each `basics` column. |
| [build_company_timeseries.py](../src/stock_analysis/dashboard/build_company_timeseries.py) | `build_company_timeseries()`: one row per period joining `basics`, quality, red-flag and market facts, plus TTM margins, leverage and date-matched year-over-year changes. |
| [company_sector_percentiles.py](../src/stock_analysis/dashboard/company_sector_percentiles.py) | A company's latest percentile within its sector for key metrics; missing stays missing. |
| [format_values.py](../src/stock_analysis/dashboard/format_values.py) | Display formatting; missing values render as "—", never as zero. |
| [run_history.py](../src/stock_analysis/dashboard/run_history.py) | Formats recent scheduled executions (`run_history.json` with fallback to `run_status.json`) and per-table sync timestamps for the Home page. |
| [regime_views.py](../src/stock_analysis/dashboard/regime_views.py) | Pure data-shaping helpers (`latest_regime_snapshot`, `build_pillar_summary_table`, `build_overall_picture`, `regime_distribution`, `regime_spans`) and plain-English educational metadata for the local-discovery Market Regimes page. |

Hover overlays are pure CSS (`:hover`/`:focus`, keyboard-focusable) rendered with `st.html`,
which does not run JavaScript. All data-derived text is HTML-escaped.

## Limitations shown in the app

- Statements are the project's standardized subset of SEC Company Facts, not the as-filed
  documents. `basics` filing provenance is the filing that first made the period available;
  values are the latest reported, possibly restated, figures (see
  [bulk filing provenance](data-models/basics.md#bulk-filing-provenance)).
- Quarters reported before the company tagged XBRL or went public carry the date of a later
  report. Historical market cap / FCF yield are aligned to the filing date, so the company page
  plots only quarters filed within 120 days of period end.
- Watchlist percentiles are computed among companies that passed the market filters. Prices are
  Alpaca SIP daily bars for the primary ticker of every company with fundamentals; OTC-only
  companies have none and are not ranked. The page warns when a sector has fewer than 10 peers.
- The company page charts the split/dividend-adjusted (`all`) close of the primary series from a
  single source; SIP history begins in 2016.
- The activist page uses filtered `pl.scan_parquet` queries (one company/ticker pair at a
  time) rather than loading whole tables. Its pre-campaign baseline requires
  `filing_date < start_date` to avoid look-ahead, and warns when the baseline is stale. Its
  total-return comparison starts at the first common observed target/IVV date. Exxon Mobil
  (`0000034088`) currently lacks bulk fundamentals and prices due to a ticker-CIK
  reassignment (`0002115436`).
- Financial companies have several red-flag checks disabled by design; the company page lists
  them rather than implying "no flags".
