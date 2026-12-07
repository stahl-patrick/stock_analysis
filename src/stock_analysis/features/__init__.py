from __future__ import annotations

import polars as pl

from stock_analysis.features.add_trailing_twelve_months import add_trailing_twelve_months
from stock_analysis.features.add_revenue_trend_rolling_12_months import (
    add_revenue_trend_rolling_12_months,
)
from stock_analysis.features.add_rule_of_40 import add_rule_of_40
from stock_analysis.features.quality_gross_profitability import add_gross_profitability
from stock_analysis.features.quality_fcf import add_fcf
from stock_analysis.features.quality_piotroski_f_score import add_piotroski_f_score
from stock_analysis.features.quality_net_share_issuance import add_net_share_issuance
from stock_analysis.features.quality_roa_stability import add_roa_stability
from stock_analysis.features.quality_revenue_acceleration import add_revenue_acceleration
from stock_analysis.features.red_flag_sloan_accruals import add_sloan_accruals
from stock_analysis.features.red_flag_cfo_ni_divergence import add_cfo_ni_divergence_trend
from stock_analysis.features.red_flag_dso_trend import add_dso_trend
from stock_analysis.features.red_flag_beneish_m_score import add_beneish_m_score
from stock_analysis.features.red_flag_altman_z_score import add_altman_z_score
from stock_analysis.features.red_flag_goodwill_concentration import add_goodwill_concentration
from stock_analysis.features.red_flag_inventory_revenue_divergence import (
    add_inventory_revenue_divergence,
)
from stock_analysis.features.category_lynch import classify_lynch_category

FLOW_METRICS = ["revenue", "net_income", "operating_income", "operating_cash_flow"]

# Track A: positive quality signals.
QUALITY_FEATURE_FUNCTIONS = [
    add_gross_profitability,
    add_fcf,
    add_piotroski_f_score,
    add_net_share_issuance,
    add_roa_stability,
    add_revenue_acceleration,
]

# Track B: integrity / distress red flags.
RED_FLAG_FEATURE_FUNCTIONS = [
    add_sloan_accruals,
    add_cfo_ni_divergence_trend,
    add_dso_trend,
    add_beneish_m_score,
    add_altman_z_score,
    add_goodwill_concentration,
    add_inventory_revenue_divergence,
]

# The minimum columns every row needs for the core TTM/trend/rule_of_40 features
# to be defined; quality/red-flag columns are additive and may be null per row
# (e.g. a company that doesn't tag `sga_expense`) without being dropped.
REQUIRED_TTM_COLUMNS = [f"{metric}_ttm" for metric in FLOW_METRICS] + [
    "revenue_trend_rolling_12_months",
    "rule_of_40",
]

# --- Star-schema serving split ------------------------------------------------
# The wide feature frame is computed together, but persisted as two track-aligned
# fact tables keyed on (cik, period_end): Track A quality and Track B red flags.
# This keeps the two-track separation explicit and prevents accidental blending.
FACT_KEYS = ["cik", "period_end"]

QUALITY_TABLE_COLUMNS = [
    f"{metric}_ttm" for metric in FLOW_METRICS
] + [
    "revenue_trend_rolling_12_months",
    "rule_of_40",
    "gross_profitability",
    "fcf",
    "fcf_ttm",
    "fcf_margin",
    "fcf_margin_trend",
    "piotroski_f_score",
    "net_share_issuance",
    "roa_ttm",
    "roa_volatility_12q",
    "revenue_acceleration",
    "revenue_acceleration_gated",
]

RED_FLAG_TABLE_COLUMNS = [
    "sloan_accruals",
    "sloan_accruals_flag",
    "cfo_ni_divergence_count_8q",
    "cfo_ni_divergence_flag",
    "dso",
    "dso_trend",
    "dso_trend_flag",
    "beneish_m_score",
    "beneish_m_score_flag",
    "altman_z_double_prime_score",
    "altman_z_score_flag",
    "goodwill_concentration",
    "goodwill_impairment_trailing_3y",
    "goodwill_impairment_flag_3y",
    "inventory_revenue_divergence",
    "inventory_revenue_divergence_flag",
]


# Lynch categories group companies for research; they are neither a quality score
# nor a red flag, so they are persisted as their own fact table.
LYNCH_TABLE_COLUMNS = [
    "eps_ttm",
    "eps_growth_3y",
    "revenue_growth_3y",
    "positive_net_income_quarters_12q",
    "roa_cv_12q",
    "lynch_fundamental_category",
    "lynch_fundamental_reason",
]


def lynch_category_table(features: pl.DataFrame) -> pl.DataFrame:
    """Select the `lynch_categories` fact table, keyed on `(cik, period_end)` with
    `filing_date`."""
    keys = [k for k in (*FACT_KEYS, "filing_date") if k in features.columns]
    return features.select(*keys, *LYNCH_TABLE_COLUMNS)


def split_feature_tables(features: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Split a computed wide feature frame into (quality_features, red_flags) fact
    tables, each keyed on `(cik, period_end)`. Track A vs Track B stay separate.

    `quality_features` additionally carries `filing_date` (the event timestamp used
    downstream, e.g. by the watchlist); `red_flags` stays minimal."""
    quality_keys = [*FACT_KEYS, "filing_date"]
    quality = features.select(
        *[k for k in quality_keys if k in features.columns],
        *[c for c in QUALITY_TABLE_COLUMNS if c in features.columns],
    )
    red_flags = features.select(
        *FACT_KEYS, *[c for c in RED_FLAG_TABLE_COLUMNS if c in features.columns]
    )
    return quality, red_flags


def add_all_features(basics: pl.DataFrame) -> pl.DataFrame:
    """Add every derived feature on top of `basics`: TTM/trend/rule_of_40, then
    Track A quality signals, Track B red-flag signals, and Lynch categories.

    This is the single entry point notebooks call: `basics` in, the full feature
    panel out. `basics` stays the harmonized source of truth; new features are
    always additive on top of it. Rows are not dropped here — quality/red-flag
    columns are allowed to be null per company/period (e.g. missing `sga_expense`
    nulls `beneish_m_score`). Callers that need complete rolling history should
    drop nulls on `REQUIRED_TTM_COLUMNS` themselves, same as before.
    """
    features = add_trailing_twelve_months(basics, FLOW_METRICS)
    features = add_revenue_trend_rolling_12_months(features)
    features = add_rule_of_40(features)

    for add_feature in (*QUALITY_FEATURE_FUNCTIONS, *RED_FLAG_FEATURE_FUNCTIONS):
        features = add_feature(features)

    return classify_lynch_category(features)
