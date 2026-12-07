# `lynch_categories`

Peter Lynch category labels used as a **research segment** for the backtest and,
later, the watchlist. A category is neither a Track A quality score nor a Track B red flag,
so it is persisted as its own fact table keyed on `(cik, period_end)` with `filing_date`.
Only **fast growers** and **stalwarts** are classified; everything else is `unclassified`.

[classify_lynch_category(basics)](../../src/stock_analysis/features/category_lynch.py) runs
as the last step of `add_all_features`, and
[lynch_category_table()](../../src/stock_analysis/features/__init__.py) selects the table.

| Output | Writer |
|---|---|
| `data/modelled/lynch_categories/features.parquet` | `feature_modelling.ipynb` (per submission) |
| `data/modelled/lynch_categories/bulk_features.parquet` | `refresh_bulk_company_facts.ipynb` (bulk) |

`backtest_watchlist.ipynb` reclassifies the bulk `basics` it already reads, so a backtest
never joins a stale categories file.

## Rules

Thresholds follow Lynch's published ranges and were fixed on 2026-12-07 **before**
evaluating any returns. Do not tune them on backtest results.

| Category | Rule |
|---|---|
| `fast_grower` | `eps_growth_3y >= 20%` and `revenue_growth_3y >= 15%` (the revenue test filters cyclical earnings rebounds). |
| `stalwart` | `8% <= eps_growth_3y < 20%`, net income positive in all 12 latest quarters, `roa_cv_12q <= 0.5`, and market cap `>= $10B` **at the rebalance date**. |
| `unclassified` | Everything else, including slow growers, cyclicals, turnarounds and asset plays. |

- Growth is **per share** so acquisitions and dilution do not count as growth.
- Both growth endpoints must be positive; otherwise growth is null (`nonpositive_earnings`).
  Missing inputs are never treated as zero.
- A classification needs 16 contiguous quarters (the earlier TTM window starts 15 quarters
  back); any period-end gap above 100 days in that window gives `insufficient_history`.
- Utilities (`is_utility`) stay `unclassified` until regulated leverage/capex is handled
  separately. Financials are classified but should be reported separately.
- The `roa_cv_12q <= 0.5` cut-off makes the "stable ROA" condition concrete. It is a
  judgement call, not a Lynch number.

## Columns

| Column | Calculation |
|---|---|
| `eps_ttm` | TTM `net_income` / period-end `common_shares_outstanding`. |
| `eps_growth_3y` | `(eps_ttm[t] / eps_ttm[t-12]) ** (1/3) - 1`; null unless both are positive. |
| `revenue_growth_3y` | Same annualized 3-year growth on TTM revenue. |
| `positive_net_income_quarters_12q` | Quarters with `net_income > 0` in the latest 12; null if any is missing. |
| `roa_cv_12q` | Std / mean of quarterly `net_income / total_assets` over 12 quarters. |
| `lynch_fundamental_category` | `fast_grower`, `stalwart` (fundamentals only, size not yet checked) or `unclassified`. |
| `lynch_fundamental_reason` | First failing rule, or the met category (see below). |

Reason codes, in evaluation order: `utility_excluded`, `insufficient_history`,
`missing_inputs`, `nonpositive_earnings`, `missing_revenue_growth`,
`revenue_growth_below_fast_grower`, `fast_grower`, `not_profitable_12q`, `unstable_roa`,
`stalwart_fundamentals`, `eps_growth_below_stalwart`.

## Rebalance-date category

When `features` carries `lynch_fundamental_category`,
[build_rebalance_panel()](../../src/stock_analysis/backtest/build_rebalance_panel.py) adds
`lynch_category` and `lynch_reason` from the latest filing known at the rebalance date and the
rebalance-date market cap (`stalwart_minimum_market_cap`, default `$10B`). Stalwart candidates
below that size become `unclassified` / `below_stalwart_market_cap`. The columns pass through
to `strategy_scores.parquet`; they do not change the frozen Quality/QVM scores.

## Limitations

- Same bias labels as the backtest: the bulk panel can contain later restatements, and
  period-end share counts can lag splits.
- Very high growth from a small earnings base still qualifies as `fast_grower` (for
  example a recovery from near-zero earnings). See the roadmap.
- Many companies are `missing_inputs` because the bulk basics lack a share count.

Tests: [tests/test_lynch_category.py](../../tests/test_lynch_category.py).
