# `watchlist`

The monitoring set: companies screened out of the bulk feature panel for "live" follow-up.
One row per selected company, each with a **reason** and the **event date** that put it there.
Built from the `quality_features` (Track A) + `red_flags` (Track B) bulk fact tables joined to
the [companies dimension](companies.md). Produced by
[build_watchlist()](../../src/stock_analysis/watchlist/build_watchlist.py) →
[notebooks/build_watchlist.ipynb](../../notebooks/build_watchlist.ipynb) →
`data/modelled/watchlist/watchlist.parquet`.

It sits between the bulk research surface and the per-name pipelines: the bulk screen flags
the top companies here, and this list drives the ownership seeding
([refresh_ownership.ipynb](../../notebooks/refresh_ownership.ipynb)) and the dashboard's
monitoring layer.

## Scoring — placeholder

Selection ranks the **latest quarter per company** by `watchlist_score`, currently a
**placeholder**: the mean of cross-sectional percentile ranks of the Track A quality signals
(`gross_profitability`, `fcf_margin`, `piotroski_f_score`, `roa_ttm`, `revenue_acceleration`),
top `top_n` (default 100) kept. Two-track doctrine is preserved — only quality signals feed
the score; Track B red flags are surfaced alongside, never blended in.

When the latest market snapshot is supplied, the company must also pass the implemented universe floors:
close at least `$5`, market cap at least `$300M`, and trailing 63-session median dollar volume at
least `$1M`. These are screening gates only; MA200 and momentum are carried as separate signals
and are not blended into the placeholder quality score.

> This score is **not validated signal**. Defining and backtesting real scorings from the
> feature set is tracked in [../roadmap/todos.md](../roadmap/todos.md) (TODO — watchlist
> scorings). Treat `reason` as a placeholder until then.

## Schema

| Attribute | Description |
|---|---|
| `cik`, `company_ticker`, `company_name` | Company identity. |
| `sector` | SIC-division sector (from `add_company_sector`). |
| `watchlist_score` | Placeholder composite quality score in (0, 1]; higher is better. |
| `score_rank` | 1-based rank by `watchlist_score` (1 = best). |
| `reason` | Why the company is on the list. Currently a placeholder string; becomes a real, per-signal rationale once scorings are defined. |
| `red_flags` | Comma-separated active Track B `*_flag` columns at `asof_period_end` (empty if none) — lets the dashboard raise red flags on a monitored name. |
| `red_flag_count` | Number of active red flags. |
| `gross_profitability`, `fcf_margin`, `piotroski_f_score`, `roa_ttm`, `revenue_acceleration` | The quality inputs behind the score, carried for at-a-glance inspection. |
| `trade_date`, `close`, `market_cap`, `fcf_yield` | Filing-date-aligned market value inputs. |
| `median_dollar_volume_63d` | Liquidity filter input. |
| `moving_average_200d`, `above_moving_average_200d`, `momentum_12_1_price_return` | Market trend/momentum signals; not included in the placeholder score. |
| `asof_period_end` | Fiscal period of the latest quarter used. |
| `event_date` | Filing date of that quarter — the "date of the event" that triggered/refreshed the entry. |
| `flagged_at` | Date this watchlist was produced (stamped by the notebook, not the pure function). |

The dashboard uses the star schema: the `quality_features` + `red_flags` bulk fact tables (all
~2,600 traded companies, every indicator — the view/filter base) joined to the
[companies dimension](companies.md), plus this `watchlist` (the selected names with reasons and
red flags on top). Join back on `cik` + `period_end` for full detail.
