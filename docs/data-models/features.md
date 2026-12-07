# `quality_features` + `red_flags`

Derived/rolling metrics, computed from `basics` and served as **two track-aligned fact
tables** keyed on `(cik, period_end)`:

- **`quality_features`** (Track A) — TTM/trend/rule_of_40 + the quality KPIs. Also carries
  `filing_date` (the event timestamp the watchlist uses).
- **`red_flags`** (Track B) — the integrity/distress metrics and their `*_flag` columns.

They are **computed together** but **persisted separately**: `add_all_features` builds the
wide panel, then [split_feature_tables()](../../src/stock_analysis/features/__init__.py)
splits it. This makes the two-track doctrine ("never blend quality and integrity") explicit
at the schema level. Join the two on `(cik, period_end)`, to `basics` on `(cik, period_end)`
for raw facts, and to the [companies dimension](companies.md) on `cik` for names/sector.

[add_all_features(basics)](../../src/stock_analysis/features/__init__.py) is the single
compute entry point both `feature_modelling.ipynb` and `refresh_bulk_company_facts.ipynb`
call: `basics` in, TTM/trend/rule_of_40 + every Track A/B feature below out, in one call.
It also adds the Lynch category columns, which `lynch_category_table()` persists as a
third, separate table (see [lynch-categories.md](lynch-categories.md)).

**Design rules:**

- Each function's signature is `basics: DataFrame -> DataFrame`; it recomputes any TTM
  values it needs internally from `basics` rather than depending on another feature function
  having run first. So each is independently importable, troubleshootable, and testable.
- `basics` stays the harmonized source of truth; features are always **additive** on top of
  it. Features are **not** used to drop rows — only `REQUIRED_TTM_COLUMNS`, the original
  TTM/trend/rule_of_40 completeness check, drops rows (those without a full trailing-twelve-
  month history). A company missing e.g. `sga_expense` simply has a `null` `beneish_m_score`,
  not a dropped row.
- Each feature file is named `quality_<name>.py` (Track A) or `red_flag_<name>.py` (Track B),
  one function per file. Research segments that are neither use `category_<name>.py`
  (currently only the Lynch categories).
- Altman Z, Sloan accruals, CFO/NI divergence, DSO trend, and Beneish return null
  metrics and flags for financial companies. Inventory divergence is limited to
  physical-goods companies. These features require the `is_financial` or `is_physical_goods` columns from
  [add_company_sector()](../../src/stock_analysis/basics/add_company_sector.py). Both
  pipelines run that enrichment as the last basics-assembly step, so `basics` carries the
  columns before `add_all_features` is called (see [basics.md](basics.md#sector-gate-flags)).

## Core derived metrics

All financial divisions use `safe_ratio`: missing/nonfinite operands, zero denominators,
and nonfinite quotients produce `null`. Finite signed ratios are retained; negative profits
are not treated as invalid. Guards apply before shifts, rolling statistics, composite scores,
and threshold comparisons, so undefined observations cannot propagate infinity/NaN or earn
Piotroski points. Rolling windows still require their full count of valid observations.
Existing flag conventions remain: missing evidence is `False`/not met, while sector-excluded
flags remain null. A false flag is not proof of adequate data coverage.

This rule applies to TTM revenue growth, rule of 40, gross profitability, FCF margins,
share issuance, ROA, revenue acceleration, Piotroski ratios, Sloan accruals, DSO, every
Beneish component, Altman ratios, goodwill concentration, and inventory growth. Undefined
metrics remain visible as missing inputs, not zero-valued neutral signals.

| Column(s) | Calculation | Added by |
|---|---|---|
| `revenue_ttm`, `net_income_ttm`, `operating_income_ttm`, `operating_cash_flow_ttm` | Trailing 4-quarter rolling sum per company. `null` for a company's first 3 quarters. | [add_trailing_twelve_months()](../../src/stock_analysis/features/add_trailing_twelve_months.py) |
| `revenue_trend_rolling_12_months` | YoY growth of TTM revenue: `TTM_rev[t] / TTM_rev[t-4] - 1`. | [add_revenue_trend_rolling_12_months()](../../src/stock_analysis/features/add_revenue_trend_rolling_12_months.py) |
| `rule_of_40` | TTM revenue growth % + TTM operating margin %; ≥ 40 signals a healthy company. | [add_rule_of_40()](../../src/stock_analysis/features/add_rule_of_40.py) |

## Track A — quality (positive signals)

| File | Columns added | Calculation |
|---|---|---|
| [quality_gross_profitability.py](../../src/stock_analysis/features/quality_gross_profitability.py) | `gross_profitability` | Novy-Marx (2013): TTM (revenue − cost_of_revenue) / avg4(total_assets). |
| [quality_fcf.py](../../src/stock_analysis/features/quality_fcf.py) + [market-data alignment](../../src/stock_analysis/market_data/align_market_features_to_fundamentals.py) | `fcf`, `fcf_ttm`, `fcf_margin`, `fcf_margin_trend`, `fcf_yield` | Free cash flow (operating cash flow − capex), its TTM margin and YoY trend, then `fcf_ttm / market_cap` after filing-date market alignment. |
| [quality_piotroski_f_score.py](../../src/stock_analysis/features/quality_piotroski_f_score.py) | `piotroski_f_score` (0-9) | TTM-based, quarterly-updated adaptation of the 9 binary Piotroski components (profitability, leverage/liquidity/funding, operating efficiency). Missing inputs count as "not met" rather than nulling the score. |
| [quality_net_share_issuance.py](../../src/stock_analysis/features/quality_net_share_issuance.py) | `net_share_issuance` | Negative of YoY `common_shares_outstanding` growth; buybacks positive, dilution negative. |
| [quality_roa_stability.py](../../src/stock_analysis/features/quality_roa_stability.py) | `roa_ttm`, `roa_volatility_12q` | TTM ROA level plus rolling 12-quarter std of quarterly ROA (stability). |
| [quality_revenue_acceleration.py](../../src/stock_analysis/features/quality_revenue_acceleration.py) | `revenue_acceleration`, `revenue_acceleration_gated` | Change in TTM YoY revenue growth vs. the prior quarter; the gated column is only non-null when TTM gross margin is stable or rising. |

Insider Cluster Buys (Track A #7) is intentionally **not implemented** — see
[../roadmap/future-features.md](../roadmap/future-features.md).

## Track B — integrity / distress (red flags)

| File | Columns added | Calculation |
|---|---|---|
| [red_flag_sloan_accruals.py](../../src/stock_analysis/features/red_flag_sloan_accruals.py) | `sloan_accruals`, `sloan_accruals_flag` | Sloan (1996): (TTM net_income − TTM operating_cash_flow) / avg4(total_assets); flagged when \|value\| > 0.10. |
| [red_flag_cfo_ni_divergence.py](../../src/stock_analysis/features/red_flag_cfo_ni_divergence.py) | `cfo_ni_divergence_count_8q`, `cfo_ni_divergence_flag` | Count of the trailing 8 quarters where net_income > operating_cash_flow; flagged at ≥ 6 of 8. |
| [red_flag_dso_trend.py](../../src/stock_analysis/features/red_flag_dso_trend.py) | `dso`, `dso_trend`, `dso_trend_flag` | Days Sales Outstanding vs. TTM revenue and its YoY trend; flagged when DSO is rising while revenue growth is flat/decelerating (≤ 5% YoY). |
| [red_flag_beneish_m_score.py](../../src/stock_analysis/features/red_flag_beneish_m_score.py) | `beneish_m_score`, `beneish_m_score_flag` | Beneish (1999) 8-variable earnings-manipulation model on TTM/YoY inputs; flagged above -1.78. AQI is approximated (current assets + PP&E only, no short-term-investments column); nulls whenever `sga_expense` is missing for that filer. |
| [red_flag_altman_z_score.py](../../src/stock_analysis/features/red_flag_altman_z_score.py) | `altman_z_double_prime_score`, `altman_z_score_flag` | Altman Z'' (book-value variant, no market cap needed); flagged in the distress zone (< 1.1). **Sector-gated:** null for financials (`is_financial`, SIC 6000–6999), whose balance-sheet structure breaks the model. Still uses Z'' for manufacturers rather than the classic market-cap Z (no price source yet) — see roadmap. |
| [red_flag_goodwill_concentration.py](../../src/stock_analysis/features/red_flag_goodwill_concentration.py) | `goodwill_concentration`, `goodwill_impairment_trailing_3y`, `goodwill_impairment_flag_3y` | Goodwill / total_assets, plus whether any impairment occurred in the trailing 12 quarters. |
| [red_flag_inventory_revenue_divergence.py](../../src/stock_analysis/features/red_flag_inventory_revenue_divergence.py) | `inventory_revenue_divergence`, `inventory_revenue_divergence_flag` | YoY inventory growth minus YoY revenue growth; flagged above 10 percentage points. **Sector-gated:** computed only for physical-goods companies (`is_physical_goods`, SIC 2000–3999 or 5000–5999); null elsewhere. Replaces the earlier null-inventory proxy. |

NT Filing Flag and Auditor Change Flag (Track B #8-9) are intentionally **not implemented** —
see [../roadmap/future-features.md](../roadmap/future-features.md).

## Per-submission vs bulk outputs

Both pipelines write the same split schema, one file per pipeline:

| Table | Per-submission | Bulk |
|---|---|---|
| `quality_features` | `data/modelled/quality_features/features.parquet` | `.../quality_features/bulk_features.parquet` |
| `red_flags` | `data/modelled/red_flags/features.parquet` | `.../red_flags/bulk_features.parquet` |

The bulk `basics` (`data/modelled/basics/bulk_company_basics.parquet`) has the same slim schema
as per-submission `basics` (one row per company/quarter instead of per submission), and feeds
the same `add_all_features` → `split_feature_tables`.

The market-model refresh writes `close`, `market_cap`, `fcf_yield`, liquidity, MA200, and
momentum to the separate `market_features` fact described in [market-data.md](market-data.md).
Join it to `quality_features` on `(cik, period_end)`. These values are retrospective: prices
come from today's company universe, and adjusted history is replaced when the provider
rebases it.

## Tests

### Local repair evidence

On 2026-09-13 both bulk feature tables were recomputed from unchanged basics using
null-safe ratios and published after persisted comparisons. Each retained its existing
91,396 company/period keys, schema, and filing provenance. No rows were dropped during
this repair, including rows whose previously nonfinite core metrics became null.
TTM aggregates and FCF amounts remained exactly unchanged, so the existing market-cap
and FCF-yield outputs did not require recalculation.

The rebuilt tables contain zero nonfinite numeric values. Quality changed on 1,455 rows
and red flags on 417 rows. Corrections include 92 Piotroski scores losing an unsupported
point and 42 gated acceleration values becoming null because their margin gate was
undefined. Finite ROA-volatility differences were at most 3.5e-12 from floating-point
rounding. Original tables and the comparison manifest are retained under
`data/raw/feature_repair/20260913-finite-ratios/`; detailed row differences are under
workspace `temp/finite-feature-rebuild/`. Future notebook completeness filtering remains
controlled by `REQUIRED_TTM_COLUMNS`; this repair does not change that policy.

All 32 feature, time-intelligence, and sector regression tests passed after the change.
This does not certify the independent market-price inputs for backtesting.

[tests/test_quality_and_red_flag_features.py](../../tests/test_quality_and_red_flag_features.py)
covers all 13 Track A/B functions against an independently-computed (plain-Python, not polars)
synthetic 12-quarter fixture;
[tests/test_company_sector.py](../../tests/test_company_sector.py) covers the sector mapping
and the two sector gates. See [building-blocks.md](building-blocks.md) for the TTM/trend/
rule_of_40 regression suite.
