# Shared building blocks

`src/stock_analysis/basics/` holds the quarter-normalization logic used by the
per-submission pipeline, extracted out of `basics_modelling.ipynb` so it's independently
importable and testable.

| Function | Responsibility |
|---|---|
| [derive_fiscal_coordinates()](../../src/stock_analysis/basics/fiscal_coordinates.py) | The single definition of `(fiscal_year, fiscal_quarter)` for a `period_end` + fiscal year-end month. Used by **both** pipelines — the bulk extractor calls it per row, the per-submission notebook applies the equivalent Polars expressions via `add_fiscal_coordinates()`. |
| [add_fiscal_coordinates()](../../src/stock_analysis/basics/fiscal_coordinates.py) | Add/replace `fiscal_year`/`fiscal_quarter` on a frame, taking each company's fiscal year-end month as the most common anchored month of its 10-K period ends (December when it has no 10-K). |
| [normalize_discrete_quarters()](../../src/stock_analysis/basics/normalize_discrete_quarters.py) | Derive a discrete Q4 from a 10-K's full-year total (`FY − (Q1+Q2+Q3)`), and classify each fiscal year's cumulative-prone metrics (e.g. cash flow) as YTD vs. already-discrete before deriving. |
| [add_time_intelligence()](../../src/stock_analysis/basics/add_time_intelligence.py) | Add `calendar_quarter`, `fiscal_period`, `calendar_period` from `period_end`/`fiscal_year`/`fiscal_quarter`. |
| [add_sector_classification()](../../src/stock_analysis/basics/add_company_sector.py) | Derive `sector` + the `is_financial`/`is_utility`/`is_physical_goods` gate flags from `sic`. Applied to the **[companies dimension](companies.md)** (the source of truth) in `full_company_info.ipynb`. SIC-division → sector mapping lives here. |
| [add_company_sector()](../../src/stock_analysis/basics/add_company_sector.py) | Left-join the companies dimension on `cik` to attach **only the gate flags** to `basics` (for feature gating) — descriptions stay on the dimension. Additive; unmatched CIKs → flags `False`. Used by **both** pipelines. See [basics.md](basics.md#sector-gate-flags). |

## Fiscal coordinates

`fiscal_year`/`fiscal_quarter` are **always derived from `period_end`**, never taken from the
filer's own XBRL fiscal tags, which are missing or wrong on many older filings. This matters
because `normalize_discrete_quarters()` groups on `(cik, fiscal_year)` — a null fiscal year
would collapse several years into one group and corrupt the discrete-Q4 subtraction.

Both the period end and the fiscal year-end month are **anchored 15 days back**, so 52/53-week
filers whose periods close a few days either side of a month boundary line up with
calendar-month filers. Given the anchored month:

```text
months_after_year_end = (anchor_month − fiscal_year_end_month) mod 12,  0 → 12
fiscal_quarter        = (months_after_year_end − 1) // 3 + 1
fiscal_year           = anchor_year + 1 if the year end is not December and the
                        anchored month is past it, else anchor_year
```

So MSFT (June year end) reports the quarter ending 2025-09-30 as fiscal 2026 Q1, and NVDA
(late-January year end) reports 2024-04-28 as fiscal 2025 Q1.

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

Financial feature ratios use the shared Polars expression
[`safe_ratio`](../../src/stock_analysis/features/safe_ratio.py): zero or nonfinite
denominators and undefined quotients yield null before downstream windows/comparisons.
See [features](features.md#core-derived-metrics) for the applied metrics and flag semantics.

[tests/test_fiscal_coordinates.py](../../tests/test_fiscal_coordinates.py) pins the fiscal
coordinates of real filers with four different fiscal year ends and asserts the Polars
expressions agree with the plain-Python definition.

[tests/test_time_intelligence_regression.py](../../tests/test_time_intelligence_regression.py)
is the regression suite for the normalization/time-intelligence logic plus the
TTM/trend/rule_of_40 feature functions. Its expected values are **independently sourced**
(stockanalysis.com quarterly MSFT figures, cross-checked against the raw SEC bulk Company
Facts XBRL data and against the manually-verified fixture in
[tests/test_extraction_integration.py](../../tests/test_extraction_integration.py)), not
derived from this project's own extraction output — so it catches real regressions rather than
re-asserting whatever the code currently produces.
