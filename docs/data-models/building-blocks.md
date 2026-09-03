# Shared building blocks

`src/stock_analysis/basics/` holds the quarter-normalization logic used by the
per-submission pipeline, extracted out of `basics_modelling.ipynb` so it's independently
importable and testable.

| Function | Responsibility |
|---|---|
| [normalize_discrete_quarters()](../../src/stock_analysis/basics/normalize_discrete_quarters.py) | Derive a discrete Q4 from a 10-K's full-year total (`FY − (Q1+Q2+Q3)`), and classify each fiscal year's cumulative-prone metrics (e.g. cash flow) as YTD vs. already-discrete before deriving. |
| [add_time_intelligence()](../../src/stock_analysis/basics/add_time_intelligence.py) | Add `calendar_quarter`, `fiscal_period`, `calendar_period` from `period_end`/`fiscal_year`/`fiscal_quarter`. |
| [add_sector_classification()](../../src/stock_analysis/basics/add_company_sector.py) | Derive `sector` + the `is_financial`/`is_utility`/`is_physical_goods` gate flags from `sic`. Applied to the **[companies dimension](companies.md)** (the source of truth) in `full_company_info.ipynb`. SIC-division → sector mapping lives here. |
| [add_company_sector()](../../src/stock_analysis/basics/add_company_sector.py) | Left-join the companies dimension on `cik` to attach **only the gate flags** to `basics` (for feature gating) — descriptions stay on the dimension. Additive; unmatched CIKs → flags `False`. Used by **both** pipelines. See [basics.md](basics.md#sector-gate-flags). |

## Quarterization rules

**Flow metrics must be reduced to a single discrete quarter** before TTM/rolling features
can be computed:

- **10-K annual total → discrete Q4:** `Q4 = FY − (Q1 + Q2 + Q3)`.
- **Cumulative YTD 10-Q (e.g. cash flow) → discrete quarter:** `Q_n = YTD_n − YTD_(n−1)`.
- Cumulative-prone metrics are classified as YTD vs. already-discrete per fiscal year before
  differencing, so metrics that are already discrete are not double-differenced.

> Note: the **bulk** pipeline does not use `normalize_discrete_quarters()`. It quarterizes via
> `edgar.ttm.TTMCalculator`, which classifies periods by actual duration in days. Both
> approaches are validated against the same MSFT figures and agree, but they are separate code
> paths. See [../architecture.md](../architecture.md#bulk).

## Regression tests

[tests/test_time_intelligence_regression.py](../../tests/test_time_intelligence_regression.py)
is the regression suite for the normalization/time-intelligence logic plus the
TTM/trend/rule_of_40 feature functions. Its expected values are **independently sourced**
(stockanalysis.com quarterly MSFT figures, cross-checked against the raw SEC bulk Company
Facts XBRL data and against the manually-verified fixture in
[tests/test_extraction_integration.py](../../tests/test_extraction_integration.py)), not
derived from this project's own extraction output — so it catches real regressions rather than
re-asserting whatever the code currently produces.
