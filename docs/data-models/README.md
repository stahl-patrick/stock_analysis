# Data models

The current, implemented data model. Both pipelines (bulk and per-submission) converge
on these two schemas.

The models form a **star schema**: the `companies` dimension holds descriptive attributes
(name, ticker, sector, SIC), and the fact tables key on `cik` (+ `period_end` for the
quarterly facts). Descriptions are **not** duplicated onto fact rows — join back to the
dimension on `cik`.

## Keys and relationships

Keys only; each model's doc lists its full attributes. `PK` columns together form the
grain. Solid lines are key joins; dashed lines are lookups on a nullable or partial key
(the `ticker` side has no SEC identity and tickers can be reused).

```mermaid
erDiagram
    companies ||--o{ basics : "cik"
    basics ||--o| quality_features : "cik, period_end"
    basics ||--o| red_flags : "cik, period_end"
    basics ||--o| lynch_categories : "cik, period_end"
    basics ||--o| market_features : "cik, period_end"
    companies ||--o| market_features_latest : "cik"
    companies ||--o{ watchlist : "cik"
    companies ||--o{ strategy_state : "cik"
    companies ||--o{ strategy_decisions : "cik"
    strategy_decisions |o..o{ simulation_orders : "strategy_key, cik, as_of_date = decision_date"
    strategy_state |o..o{ simulation_orders : "strategy_key, cik, as_of_date = decision_date"
    companies |o..o{ simulation_orders : "instrument_id = cik (IVV for controls)"
    companies |o..o{ simulation_positions : "instrument_id = cik (IVV for controls)"
    companies ||--o{ insider_transactions : "issuer_cik"
    companies ||--o{ beneficial_owners : "issuer_cik"
    companies ||--o{ filing_events : "issuer_cik"
    companies ||--o{ selected_company_prices : "cik"
    companies |o..o{ daily_prices : "cik (nullable mapping)"
    daily_prices ||..o| total_return : "ticker, trade_date, source (raw)"
    daily_prices }o..o{ corporate_actions : "ticker = symbol"
    listing_history |o..o{ daily_prices : "ticker"
    corporate_actions |o..o| listing_history : "action_id = end_action_id"

    companies {
        string cik PK
    }
    basics {
        string cik PK, FK
        date period_end PK
    }
    quality_features {
        string cik PK, FK
        date period_end PK
    }
    red_flags {
        string cik PK, FK
        date period_end PK
    }
    lynch_categories {
        string cik PK, FK
        date period_end PK
    }
    market_features {
        string cik PK, FK
        date period_end PK
    }
    market_features_latest {
        string cik PK, FK
    }
    watchlist {
        string strategy PK
        string cik PK, FK
    }
    strategy_state {
        string strategy_id PK
        string version PK
        string cik PK, FK
        date as_of_date PK
    }
    strategy_decisions {
        string strategy_id PK
        string version PK
        string cik PK, FK
        date as_of_date PK
        string decision PK
    }
    insider_transactions {
        string issuer_cik FK
        string accession_number "no unique key"
    }
    beneficial_owners {
        string issuer_cik FK
        string accession_number "no unique key"
    }
    filing_events {
        string issuer_cik FK
        string accession_number "no unique key"
    }
    selected_company_prices {
        string cik PK, FK
        date trade_date PK
    }
    daily_prices {
        string ticker PK
        date trade_date PK
        string source PK
        string adjustment PK
        string cik FK "nullable"
    }
    total_return {
        string ticker PK
        date trade_date PK
        string source PK
    }
    corporate_actions {
        string action_id PK
        string symbol
    }
    listing_history {
        string ticker PK
        string end_action_id FK
    }
    simulation_orders {
        string strategy_key
        string policy
        string instrument_id FK "cik or IVV"
        date decision_date
    }
    simulation_positions {
        string strategy_key PK
        string policy PK
        date date PK
        string instrument_id PK, FK "cik or IVV"
    }
    simulation_portfolio_values {
        string strategy_key PK
        string policy PK
        date date PK
    }
```

`market_features_latest` is `market_features/latest.parquet`. `selected_company_prices`
joins SIP raw bars with indicators from the SIP adjusted series and keeps earlier Stooq
history, so its rows are not a subset of `daily_prices` rows.

## Models

The **Stage** column distinguishes tables **Published** by the scheduled home-lab jobs from
tables in **Local discovery** (implemented and run locally on demand, not yet part of
`scripts/run_schedule.py`). See [../README.md](../README.md#published-vs-local-discovery).

| Doc | Model | Grain | Stage | One line |
|---|---|---|---|---|
| [companies.md](companies.md) | `companies` | `cik` (dimension) | Published | Descriptive attributes: name, tickers, sector, SIC, exchange. Single source of truth. |
| [basics.md](basics.md) | `basics` | `cik` × `period_end` | Published (`shares_source` local) | Raw/normalized SEC facts + period metadata + sector gate flags. No descriptions, no derived metrics. |
| [features.md](features.md) | `quality_features`, `red_flags` | `cik` × `period_end` | Published | Derived metrics split by two-track: Track A quality KPIs vs Track B red flags. |
| [lynch-categories.md](lynch-categories.md) | `lynch_categories` | `cik` × `period_end` | Published | Lynch fast-grower/stalwart research segment; the stalwart size rule is applied at each backtest rebalance. |
| [building-blocks.md](building-blocks.md) | — | — | Published | The quarter-normalization / time-intelligence / sector helpers, plus how the regression suite validates them. |
| [watchlist.md](watchlist.md) | `watchlist` | `strategy` × `cik` | Published | Companies screened for monitoring, with scores, sector percentiles, reason, and event date. |
| [ownership.md](ownership.md) | `insider_transactions`, `beneficial_owners` (+ `insider_transactions_harmonized`) | transaction / holding | Published (bulk Form 3/4/5 local) | Who owns/trades the watchlist names: Form 4 insiders and 13D/13G >5% holders; bulk Form 3/4/5 harmonized archive is local discovery. |
| [market-data.md](market-data.md) | `daily_prices`, `selected_company_prices`, `market_features` | `ticker` × `trade_date` / `cik` × `trade_date` / `cik` × `period_end` | Published | Alpaca SIP daily OHLCV (plus ad-hoc Stooq history) with rolling market signals and SEC mapping, the selected per-company prices, and fundamental alignment. |
| [corporate-actions.md](corporate-actions.md) | `corporate_actions`, `total_return`, `listing_history` | action / `ticker` × `trade_date` / `ticker` | Published | Alpaca dividends, splits and mergers; daily total returns from raw closes; delisting outcomes. |
| [activist-campaigns.md](activist-campaigns.md) | `reference/activism/` catalog | campaign / event / person | Published (app) | Curated SEC-verified activist campaign catalog, event timeline, and pre-campaign baseline. |
| [semantic-model.md](semantic-model.md) | Power BI semantic model | 5-table presentation layer | Published (Desktop) | Five-table Power BI surface (`Date`, `Company`, `Basic Metrics`, `Features`, `Stock Quotations`). |
| [security-master.md](security-master.md) | `security_master` | `cik` × `ticker` × validity span | Published (weekly) | Dated security master reconstructing rename chains, delisting bounds, and symbol-reuse flags for delisted raw-bar backfill. |
| [market-regimes.md](market-regimes.md) | `market_regimes`, `market_regime_daily` | `indicator` × `observation_date` / `observation_date` | Local discovery | Daily market-regime framework (benchmark vs. MA200, market structure trend × volatility, global regime breadth, FRED/ALFRED macro & liquidity) for backtest splits and dashboard context. |
| [strategies.md](strategies.md) | `strategy_state`, `strategy_decisions` | `strategy_id` × `version` × `cik` × `as_of_date` (decisions add `decision`) | Local discovery | Frozen strategy versions (`quality`, `qvm`, `growth`, trend/momentum/swing/factor) daily scores, thesis state, and decision points. LIMITED research. |
| [portfolio-simulation.md](portfolio-simulation.md) | `simulation_orders`, `simulation_positions`, `simulation_portfolio_values` (+ `cash_ledger`, `summary`) | `strategy_key` × `policy` × order / `date` × `instrument_id` / `date` | Local discovery | Monthly-contribution portfolio simulation: policies, buy and exit rules, ledger, and summary metrics. LIMITED research. |
| [backtest-validation.md](backtest-validation.md) | — | — | Local discovery | Bias controls, validation checks, and limitations for retrospective backtests. |

**Keep these in sync with the code.** Any change to a column, its source concept, or its
calculation rule belongs here in the same change; a key or relationship change also
updates the diagram above. Things that are *not yet built* live in
[../roadmap/](../roadmap/), not here.
