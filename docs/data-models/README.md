# Data models

The current, implemented data model. Both pipelines (bulk and per-submission) converge
on these two schemas.

The models form a **star schema**: the `companies` dimension holds descriptive attributes
(name, ticker, sector, SIC), and the fact tables key on `cik` (+ `period_end` for the
quarterly facts). Descriptions are **not** duplicated onto fact rows — join back to the
dimension on `cik`.

| Doc | Model | Grain | One line |
|---|---|---|---|
| [companies.md](companies.md) | `companies` | `cik` (dimension) | Descriptive attributes: name, tickers, sector, SIC, exchange. Single source of truth. |
| [basics.md](basics.md) | `basics` | `cik` × `period_end` | Raw/normalized SEC facts + period metadata + sector gate flags. No descriptions, no derived metrics. |
| [features.md](features.md) | `quality_features`, `red_flags` | `cik` × `period_end` | Derived metrics split by two-track: Track A quality KPIs vs Track B red flags. |
| [building-blocks.md](building-blocks.md) | — | — | The quarter-normalization / time-intelligence / sector helpers, plus how the regression suite validates them. |
| [watchlist.md](watchlist.md) | `watchlist` | `cik` | Companies screened for monitoring, with a (placeholder) score, reason, and event date. |
| [ownership.md](ownership.md) | `insider_transactions`, `beneficial_owners` | transaction / holding | Who owns/trades the watchlist names: Form 4 insiders and 13D/13G >5% holders. |
| [market-data.md](market-data.md) | `daily_prices`, `daily_market_features`, `market_features` | `ticker` × `trade_date` / `cik` × `period_end` | Single unified daily OHLCV table (`daily_prices`), rolling market signals, SEC mapping, and fundamental alignment. |
| [corporate-actions.md](corporate-actions.md) | `corporate_actions`, `total_return`, `listing_history` | action / `ticker` × `trade_date` / `ticker` | Alpaca dividends, splits and mergers; daily total returns from raw closes; delisting outcomes. |

**Keep these in sync with the code.** Any change to a column, its source concept, or its
calculation rule belongs here in the same change. Things that are *not yet built* live in
[../roadmap/](../roadmap/), not here.
