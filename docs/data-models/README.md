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

| Doc | Model | Grain | One line |
|---|---|---|---|
| [companies.md](companies.md) | `companies` | `cik` (dimension) | Descriptive attributes: name, tickers, sector, SIC, exchange. Single source of truth. |
| [basics.md](basics.md) | `basics` | `cik` × `period_end` | Raw/normalized SEC facts + period metadata + sector gate flags. No descriptions, no derived metrics. |
| [features.md](features.md) | `quality_features`, `red_flags` | `cik` × `period_end` | Derived metrics split by two-track: Track A quality KPIs vs Track B red flags. |
| [lynch-categories.md](lynch-categories.md) | `lynch_categories` | `cik` × `period_end` | Lynch fast-grower/stalwart research segment; the stalwart size rule is applied at each backtest rebalance. |
| [building-blocks.md](building-blocks.md) | — | — | The quarter-normalization / time-intelligence / sector helpers, plus how the regression suite validates them. |
| [watchlist.md](watchlist.md) | `watchlist` | `cik` | Companies screened for monitoring, with a (placeholder) score, reason, and event date. |
| [ownership.md](ownership.md) | `insider_transactions`, `beneficial_owners` | transaction / holding | Who owns/trades the watchlist names: Form 4 insiders and 13D/13G >5% holders. |
| [market-data.md](market-data.md) | `daily_prices`, `selected_company_prices`, `market_features` | `ticker` × `trade_date` / `cik` × `trade_date` / `cik` × `period_end` | Alpaca SIP daily OHLCV (plus ad-hoc Stooq history) with rolling market signals and SEC mapping, the selected per-company prices, and fundamental alignment. |
| [corporate-actions.md](corporate-actions.md) | `corporate_actions`, `total_return`, `listing_history` | action / `ticker` × `trade_date` / `ticker` | Alpaca dividends, splits and mergers; daily total returns from raw closes; delisting outcomes. |
| [strategies.md](strategies.md) | `strategy_state`, `strategy_decisions` | `strategy_id` × `version` × `cik` × `as_of_date` (decisions add `decision`) | Frozen `quality@v1` / `qvm@v1` daily scores, thesis state and decision points for the portfolio simulation. LIMITED research, local only. |
| [portfolio-simulation.md](portfolio-simulation.md) | `simulation_orders`, `simulation_positions`, `simulation_portfolio_values` (+ `cash_ledger`, `summary`) | `strategy_key` × `policy` × order / `date` × `instrument_id` / `date` | Monthly-contribution portfolio simulation: policies, buy and exit rules, ledger and summary metrics for the MVP runs. LIMITED research, local only. |

**Keep these in sync with the code.** Any change to a column, its source concept, or its
calculation rule belongs here in the same change; a key or relationship change also
updates the diagram above. Things that are *not yet built* live in
[../roadmap/](../roadmap/), not here.
