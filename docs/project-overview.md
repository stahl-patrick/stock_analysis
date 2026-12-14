# Project Overview (Agent Briefing)

A concise map of `stock_analysis` for agents and contributors: what the project is, its core
design principles, where data comes from, what tables/metrics/strategies exist, what pages the
dashboard exposes, and where to read deeper.

> **Authoritative detail:** [`data-models/`](data-models/) is the source of truth for implemented
> schemas and formulas. [`roadmap/`](roadmap/) holds unbuilt work. [`strategies/`](strategies/)
> holds analytical background (verify `BUILT` tags against code before trusting).

---

## 1. Purpose & Core Ideas

`stock_analysis` turns SEC EDGAR filings, market prices, corporate actions, ownership filings,
and macro series into local Parquet datasets for **stock research**, **financial-statement
education**, and **retrospective strategy/portfolio simulation**.

Load-bearing principles:

- **KISS & explicit functions:** Small, importable Polars functions under `src/stock_analysis/`
  (typically one public function per file). Notebooks (`notebooks/`) and CLI scripts (`scripts/`)
  orchestrate workflows; no hidden framework layer.
- **Star schema keyed on 10-digit SEC `cik`:** `companies.parquet` is the single descriptive
  dimension (name, tickers, exchanges, SIC, sector, gate flags). Quarterly fact tables key on
  `(cik, period_end)` and do not duplicate company descriptions.
- **Two-track scoring doctrine:** **Track A (Quality)** and **Track B (Forensic Integrity /
  Distress)** are computed together via `add_all_features()` and persisted separately via
  `split_feature_tables()`. They are **never blended** into one score — Track B is strictly a
  veto / exit layer.
- **Missing ≠ zero:** Divisions use `safe_ratio`; missing or undefined values stay `null` (and
  render as `—` in the UI), never zero. Sector-inapplicable forensic checks (e.g. Altman Z'' /
  Beneish on financials; inventory divergence on non-physical-goods) stay `null`.
- **Published vs. Local discovery:** Production jobs run on a home-lab Docker VM
  (`scripts/run_schedule.py`) and serve a LAN Streamlit app (`stock-analysis-app`) + Power BI
  Desktop model. Newer research capabilities (regimes, portfolio simulations, security master,
  bulk Form 3/4/5) run locally on demand and are not yet promoted to the scheduled container.

---

## 2. Architecture & Data Flow

```text
External Sources                 Ingestion & Modelling                    Modelled Parquet Store            Presentation
────────────────                 ─────────────────────                    ──────────────────────            ────────────
SEC EDGAR (edgartools) ────────► Bulk: refresh_fundamentals.py ─────────► companies/                        Streamlit App (app/)
  • companyfacts/submissions     Per-sub: extract_company_facts()         basics/                             • 5 Published pages
  • Form 4, 13D/13G, 8-K, NT     Ownership/events: refresh_watchlist.py   quality_features/ (Track A)         • 2 Local-discovery pages
  • Quarterly Form 3/4/5 bulk      & refresh_form345_bulk.py              red_flags/        (Track B)
                                                                          lynch_categories/                 Power BI (powerbi/)
Alpaca SIP (2016+) ────────────► refresh_watchlist.py --alpaca ─────────► market_data/                        • 5-table semantic model
  • daily OHLCV (raw + all)      refresh_corporate_actions.py               daily_prices, selected_company_prices
  • corporate actions            backfill_delisted_prices.py                corporate_actions, total_return,
                                                                            listing_history, security_master
Stooq (optional pre-2016) ─────► backfill_stooq_history.py ─────────────► market_features/ (bulk + latest)
                                                                          watchlist/
FRED / ALFRED (macro) ─────────► refresh_fred_data.py ──────────────────► market_data/market_regimes*
                                 refresh_market_regimes.py
                                                                          strategy_runs/  (local discovery)
Curated activism CSVs ─────────► reference/activism/*.csv ──────────────► backtest/runs/  (local discovery)
```

- **Two fundamental pipelines, one `basics` schema:** The **bulk** pipeline parses all SEC
  `CIK*.json` files in `~/data/edgar/companyfacts` (including delisted/unlisted 10-K/10-Q filers
  by default) via `edgar.ttm.TTMCalculator`. The **per-submission** pipeline parses individual
  `Filing` XBRL objects via `extract_company_facts()`. Both emit identical `basics` columns and
  feed the same `src/stock_analysis/features/` functions. Live screening and backtests consume
  the **bulk** tables.
- **Home-lab data sync:** Local research pulls snapshots read-only from the Proxmox host via
  `rsync` (`proxmox:/rpool/app-data/stock-analysis/data/modelled/` and `edgar/`).

---

## 3. Data Sources & Inventory

| Source | Raw / External Location | Modelled Parquet Table(s) | Grain | Stage |
|---|---|---|---|---|
| **SEC EDGAR** (`edgartools` bulk submissions + reference) | `~/data/edgar/submissions/`, `reference/` | `companies/companies.parquet` | `cik` | Published |
| **SEC EDGAR** (`companyfacts.zip` + per-filing XBRL) | `~/data/edgar/companyfacts/`, `data/parsed_submissions/` | `basics/{bulk_company_basics,basics}.parquet`<br>`quality_features/{bulk_features,features}.parquet`<br>`red_flags/{bulk_features,features}.parquet`<br>`lynch_categories/{bulk_features,features}.parquet` | `cik × period_end` | Published (`shares_source` & delisted extraction local) |
| **SEC EDGAR** (Form 4, Schedule 13D/13G, 8-K, NT 10-K/Q) | Live SEC via `edgartools` (watchlist-scoped) | `insider_transactions/insider_transactions.parquet`<br>`beneficial_owners/beneficial_owners.parquet`<br>`filing_events/filing_events.parquet` | transaction / holding / event | Published |
| **SEC EDGAR** (Quarterly Form 3/4/5 bulk ZIPs) | `data/raw/sec_form345/` | `insider_transactions/insider_transactions_harmonized.parquet` | deduplicated transaction | Local discovery |
| **Alpaca SIP** (daily bars, 2016–present; `raw` + `all` adjusted) & optional **Stooq** (pre-2016) | `data/raw/stooq/d_us_txt.zip` (optional) | `market_data/daily_prices.parquet`<br>`market_data/selected_company_prices.parquet`<br>`market_features/{bulk_features,latest}.parquet` | `ticker × trade_date × source × adjustment` / `cik × trade_date` / `cik × period_end` | Published |
| **Alpaca Corporate Actions** (dividends, splits, mergers, name changes, removals) | Alpaca API | `market_data/corporate_actions.parquet`<br>`market_data/total_return.parquet`<br>`market_data/listing_history.parquet` | action / `ticker × trade_date` / `ticker` | Published |
| **SEC Companies + Alpaca Actions** | Derived | `market_data/security_master.parquet` (dated `cik ↔ ticker` rename/delisting intervals) | `cik × ticker × validity span` | Local discovery |
| **FRED & ALFRED** (first-release macro vintages) | `data/raw/fred/<series_id>.parquet` | `market_data/market_regimes.parquet`<br>`market_data/market_regime_daily.parquet` | `indicator × date` / `date` | Local discovery |
| **Curated Activist Catalog** | `reference/activism/{campaigns,events,people}.csv` | Joined on demand to `basics` + `daily_prices` | campaign / event / person | Published (app) |
| **Derived Screening & Simulation Outputs** | — | `watchlist/watchlist.parquet`<br>`strategy_runs/<run_id>/<key>/{strategy_state,decisions}.parquet`<br>`backtest/runs/<experiment_id>/{orders,cash_ledger,positions,portfolio_values,summary}.parquet` | `strategy × cik` / daily session / policy × date | Watchlist: Published; Strategy/Backtest runs: Local discovery |

---

## 4. Metrics & Features

- **Normalized `basics`** ([basics.md](data-models/basics.md)): Discrete-quarter flow metrics
  (`revenue`, `net_income`, `operating_income`, `operating_cash_flow`, plus best-effort
  `cost_of_revenue`, `sga_expense`, `depreciation_and_amortization`, `capex`,
  `goodwill_impairment`), balance-sheet stock metrics, `common_shares_outstanding` (with DEI /
  carry-forward / diluted fallbacks tracked in `shares_source`), derived fiscal/calendar
  coordinates, and sector gate flags (`is_financial`, `is_utility`, `is_physical_goods`).
- **Core rolling metrics** ([features.md](data-models/features.md)): 4-quarter TTM sums,
  `revenue_trend_rolling_12_months` (YoY TTM revenue growth), and `rule_of_40`.
- **Track A — Quality KPIs** (`quality_features`):
  - `gross_profitability` (Novy-Marx: TTM gross profit / 4Q avg assets)
  - `fcf`, `fcf_ttm`, `fcf_margin`, `fcf_margin_trend` (plus `fcf_yield` after market alignment)
  - `piotroski_f_score` (0–9 quarterly TTM adaptation)
  - `net_share_issuance` (buybacks positive, dilution negative)
  - `roa_ttm`, `roa_volatility_12q`
  - `revenue_acceleration`, `revenue_acceleration_gated`
- **Track B — Forensic / Distress Red Flags** (`red_flags`):
  - **Severe (3):** `beneish_m_score` (> −1.78), `altman_z_double_prime_score` (< 1.1, null for financials), `cfo_ni_divergence_count_8q` (≥ 6/8 quarters).
  - **Other (4):** `sloan_accruals` (|x| > 0.10), `dso_trend` (rising DSO with ≤ 5% revenue growth), `goodwill_impairment_flag_3y` (+ `goodwill_concentration`), `inventory_revenue_divergence` (> 10 pp, physical-goods sectors only).
- **Market & Return Signals** ([market-data.md](data-models/market-data.md), [corporate-actions.md](data-models/corporate-actions.md)):
  `market_cap`, `fcf_yield`, `median_dollar_volume_63d` (from `raw` close); `moving_average_200d`,
  `above_moving_average_200d`, `momentum_12_1_price_return` (from `all`-adjusted close); daily
  `total_return` from raw closes + corporate actions; delisting outcomes in `listing_history`.
- **Lynch Categories** ([lynch-categories.md](data-models/lynch-categories.md)): Fundamental
  `fast_grower` / `stalwart` research segmentation (`lynch_categories`).
- **Two-Layer Market Regimes** ([market-regimes.md](data-models/market-regimes.md)):
  - **Layer A (slow macro & liquidity):** 4 FRED/ALFRED pillars — Liquidity, Cost of Capital,
    Economy, Credit Stress (`BAA10Y` / `BAMLH0A0HYM2`).
  - **Layer B (fast market structure):** `IVV` trend × realized volatility (`R1` = `IVV` > MA200).

---

## 5. Strategies & Portfolio Simulation

### Live Watchlist (`watchlist.parquet`)
Published daily/weekly for monitoring: ranks liquid, non-OTC companies passing market floors
within each sector for **Quality** and **QVM**, with Track B red-flag vetoes and explainable
per-feature percentile contributions ([watchlist.md](data-models/watchlist.md)).

### Frozen Strategy Versions (`src/stock_analysis/strategies/strategy_definitions.py`)
Immutable `StrategyDefinition` configs scored daily per session (`score_strategy_sessions` →
`add_strategy_state` → `build_strategy_decisions`), emitting `enter`, `opportunity`,
`exit_thesis_break`, and `exit_veto` events ([strategies.md](data-models/strategies.md)):

- **Core quality & QVM:** `quality@v1`, `qvm@v1` (all 7 red flags exit); `quality@v2`, `qvm@v2`
  (all 7 block buying, only the 3 severe flags force an exit); `qvm_trend@v1` (adds MA200 gate).
- **Satellite / factor & tactical research:** `growth@v1` (S10 emerging leaders: revenue growth,
  momentum, gross profitability, acceleration, FCF-margin trend + MA200 & positive OCF gates),
  `momentum@v1`, `swing@v1`, `swing@v2`, `value_fscore@v1`, `cannibal@v1`.

Shared baseline universe floors: `raw_close ≥ $5`, `market_cap ≥ $300M`, 63-day median dollar
volume `≥ $1M`, filing age `≤ 180 days`, entry at `score_percentile ≥ 0.90`, hysteresis exit
below `0.50`.

### Portfolio Simulation (`src/stock_analysis/simulation/`)
Monthly-contribution simulator ($1,000/month on first session of each month, pre-tax, zero
slippage, configurable order fee) run via [portfolio_simulation.ipynb](../notebooks/portfolio_simulation.ipynb),
[run_regime_simulations.py](../scripts/run_regime_simulations.py), or
[run_opportunistic_backtest.py](../scripts/run_opportunistic_backtest.py)
([portfolio-simulation.md](data-models/portfolio-simulation.md)):

- **Policies:** `new`, `add`, `wait` ($15 fee, $1,000 min buy) and `top3` (IBKR $1 fee, $300 min
  buy) × `hold` (veto exits only) or `thesis_break` (veto + thesis-break exits).
- **Controls:** `ivv_monthly`, `ivv_monthly_fee_1`, and `cash`.
- **Outputs:** `orders`, `cash_ledger`, `positions`, `portfolio_values`, `summary` (XIRR,
  annualized TWR, max drawdown, turnover, cash share, fees, dividends, unresolved/stale counts),
  and `manifest.json` (with code revision, input mtimes, and explicit bias flags).

### Analytical Strategy Backlog (`docs/strategies/`)
Tracks active concepts `S1`–`S13` (built: `S1` two-track, `S2` forensic veto, `S3` QVM, `S9`
Lynch buckets, `S10` growth; specced/open: `S4` trend/brake, `S5` insider clusters, `S6` activist
13D, `S7` SPY deletions, `S8` 13F cloning, `S11` sector+company momentum, `S12` swing trading,
`S13` structural-decline short) plus a **Dismissed** table so rejected ideas are not re-litigated.

---

## 6. Presentation Surfaces (Dashboard & Power BI)

### Streamlit App (`app/`, logic in `src/stock_analysis/dashboard/`)
Read-only explorer over `data/modelled/` (override with `STOCK_ANALYSIS_DATA_DIR`), cached by
file mtime ([dashboard.md](dashboard.md)):

| Page | File | Status | Purpose |
|---|---|---|---|
| **Home** | `app/Home.py` | Published | Navigation, last scheduled run status, last 5 runs history, per-table sync timestamps. |
| **Watchlist** | `app/pages/1_Watchlist.py` | Published | Ranked picks per strategy with sector-percentile heat cells, hover attribution, stacked contribution bars, and valuation context (P/E, P/S, FCF yield, momentum). |
| **Learn: financial statements** | `app/pages/2_Learn_financial_statements.py` | Published | Quarterly/annual income, balance-sheet, and cash-flow views with plain-English glossary cards, calculation breakdowns, filing provenance, and XBRL concept mapping. |
| **Company analysis** | `app/pages/3_Company_analysis.py` | Published | Single-company deep dive: watchlist/red-flag header, YoY KPIs, sector percentiles, and multi-year fundamental/forensic/market charts with educational notes. |
| **Activist campaigns** | `app/pages/4_Activist_campaigns.py` | Published | Curated SEC-verified activist timeline, key people, pre-campaign (`filing_date < start_date`) financial baseline, and dividend-adjusted target vs. `IVV` return. |
| **Portfolio simulation** | `app/pages/5_Portfolio_simulation.py` | Local discovery | Saved simulation viewer: strategy/policy bar chart vs. `IVV`, interactive value/cash/order-marker timeline, synchronized date-range brush, holdings donut, and order log. |
| **Market regimes** | `app/pages/6_Market_regimes.py` | Local discovery | Current Layer A & Layer B badges, 4-pillar macro summary, regime timelines, distribution counts, and plain-English tooltips. |

### Power BI Desktop (`powerbi/`)
Five-table star-schema semantic model (`Date`, `Company`, `Basic Metrics`, `Features`,
`Stock Quotations`) reading the published Parquet tables ([semantic-model.md](data-models/semantic-model.md)).

---

## 7. Known Limitations & Working Conventions for Agents

### Analytical / Data Limitations
- **Restated fundamentals (not point-in-time):** Bulk `companyfacts` keeps the latest reported
  value for each period while stamping `filing_date` with the earliest filing that completed the
  period. Later restatements alter historical values.
- **Partial delisted / survivorship coverage:** Bulk fundamentals now include delisted SEC
  10-K/10-Q filers, and `security_master.parquet` + `backfill_delisted_prices.py` cover renamed
  tickers and delisted companies still present in SEC's current `companies.parquet`. Full
  survivorship-free backtesting still requires a historical `CIK ↔ ticker/CUSIP` bridge for
  earlier delisted issuers (whose current `companies.parquet` ticker is null) and verification of
  pre-2020 delisted price coverage (Alpaca SIP starts `2016-01-01`).
- **Execution assumptions:** Daily bars only (no filing acceptance timestamp), pre-tax, zero
  slippage, no settlement delay; ambiguous stock mergers and spin-offs remain unresolved /
  unhandled rather than imputed.

### Engineering Conventions
- **Environment & offline tests:** Always use the repo `.venv`:
  ```bash
  .venv/bin/python -m pytest --ignore=tests/test_extraction_integration.py --ignore=tests/test_bulk_company_basics.py
  ```
- **Docs stay in sync with code:** Update `docs/data-models/` for schema/calculation changes,
  `docs/architecture.md` for pipeline/folder changes, and move shipped items out of `docs/roadmap/`.
- **Operational safety:** Never commit `.env` or secrets. SEC requests require `SEC_IDENTITY` and
  must respect rate limits. Home-lab container builds/promotions use only
  `scripts/release_homelab.py` (see `container/README.md`).

---

## 8. Where to Read Next

- [architecture.md](architecture.md) — Detailed pipeline steps, notebook run order, and full data folder inventory.
- [data-models/README.md](data-models/README.md) — ER diagram and links to every table specification.
- [dashboard.md](dashboard.md) — Streamlit page details and pure logic modules.
- [homelab-schedule.md](homelab-schedule.md) — Scheduled refresh jobs and container setup.
- [strategies/README.md](strategies/README.md) — Strategy theses (`S1`–`S13`), KPI specs, and standing principles.
- [roadmap/todos.md](roadmap/todos.md) — Active backlog and open engineering items.
