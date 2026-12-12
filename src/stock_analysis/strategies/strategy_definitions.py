"""Immutable, versioned strategy definitions for the portfolio simulation MVP.

Definitions are frozen before simulation results are read; a change creates a new version
or a new protocol rather than editing an existing one. See
docs/roadmap/portfolio-simulation.md ("MVP scenario set and frozen values").
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from types import MappingProxyType
from typing import Literal, Mapping

from stock_analysis.watchlist.score_watchlist_strategies import (
    QUALITY_WEIGHTS,
    QVM_BLOCK_WEIGHTS,
    RED_FLAG_COLUMNS,
)

ExitTrigger = Literal["own_filing", "session"]

# Flags severe enough to force a sale; the other red flags only block buying.
SEVERE_RED_FLAG_COLUMNS: tuple[str, ...] = (
    "beneish_m_score_flag",
    "altman_z_score_flag",
    "cfo_ni_divergence_flag",
)

# S10 growth@v1 score: sector/date percentile ranks with fixed weights. Every key except
# momentum is a fundamental input from quality_features.
GROWTH_WEIGHTS: Mapping[str, float] = MappingProxyType(
    {
        "revenue_trend_rolling_12_months": 0.35,
        "momentum_12_1_price_return": 0.30,
        "gross_profitability": 0.15,
        "revenue_acceleration": 0.10,
        "fcf_margin_trend": 0.10,
    }
)


@dataclass(frozen=True, kw_only=True)
class StrategyDefinition:
    """One frozen strategy version. A change creates a new version; never edit one."""

    # "quality" or "qvm" (the `strategy` column of add_strategy_scores), or "growth" (S10)
    strategy_id: str
    version: str
    quality_weights: Mapping[str, float]
    block_weights: Mapping[str, float] | None
    red_flag_columns: tuple[str, ...]
    exit_trigger: ExitTrigger
    exit_confirmation: int  # filings for "own_filing", consecutive sessions for "session"
    # Minimum non-null fundamental score inputs (the quality inputs, or growth's non-momentum ones).
    minimum_quality_inputs: int = 3
    minimum_price: float = 5.0
    minimum_market_cap: float = 300_000_000.0
    minimum_median_dollar_volume: float = 1_000_000.0
    maximum_filing_age_days: int = 180
    enter_percentile: float = 0.90
    exit_percentile: float = 0.50
    opportunity_lookback_sessions: int = 756
    opportunity_minimum_history_sessions: int = 504
    opportunity_fcf_yield_quantile: float = 0.80
    require_above_moving_average_200d: bool = False
    # None means every red flag forces a sale (v1); otherwise a subset of red_flag_columns.
    exit_veto_flag_columns: tuple[str, ...] | None = None
    # Growth only: score weights, and entry gates that block entering and buying (not exits).
    growth_weights: Mapping[str, float] | None = None
    minimum_revenue_growth: float | None = None
    require_positive_operating_cash_flow: bool = False
    # S11 (momentum), S12 (swing), and factor-strategy gates.
    require_market_regime_on: bool = False
    minimum_quality_percentile: float | None = None
    top_sector_count: int | None = None
    require_above_ma50: bool = False
    exit_on_below_ma50: bool = False
    max_extension_above_ma20: float | None = None
    swing_pullback_min: float | None = None
    swing_pullback_max: float | None = None
    require_relative_strength: bool = False
    require_volume_contraction: bool = False
    require_strict_reversal: bool = False
    max_atr_pct: float | None = None
    minimum_piotroski_f_score: int | None = None
    minimum_net_share_issuance: float | None = None

    def __post_init__(self) -> None:
        if (self.strategy_id == "growth") != bool(self.growth_weights):
            raise ValueError("growth_weights must be set for, and only for, strategy_id 'growth'")
        if self.exit_percentile >= self.enter_percentile:
            raise ValueError("exit_percentile must be below enter_percentile")
        if self.exit_confirmation < 1:
            raise ValueError("exit_confirmation must be at least 1")
        if self.opportunity_minimum_history_sessions > self.opportunity_lookback_sessions:
            raise ValueError(
                "opportunity_minimum_history_sessions cannot exceed opportunity_lookback_sessions"
            )
        if self.exit_trigger not in ("own_filing", "session"):
            raise ValueError(f"Unknown exit_trigger: {self.exit_trigger!r}")
        if self.exit_veto_flag_columns is not None:
            if not self.exit_veto_flag_columns:
                raise ValueError("exit_veto_flag_columns must not be empty when set")
            unknown = set(self.exit_veto_flag_columns) - set(self.red_flag_columns)
            if unknown:
                raise ValueError(
                    f"exit_veto_flag_columns must be a subset of red_flag_columns: {sorted(unknown)}"
                )
        if self.minimum_quality_percentile is not None and not (
            0.0 <= self.minimum_quality_percentile <= 1.0
        ):
            raise ValueError("minimum_quality_percentile must be in [0, 1]")
        if self.top_sector_count is not None and self.top_sector_count < 1:
            raise ValueError("top_sector_count must be at least 1")
        if self.max_atr_pct is not None and self.max_atr_pct <= 0:
            raise ValueError("max_atr_pct must be positive")

    @property
    def key(self) -> str:
        return f"{self.strategy_id}@{self.version}"

    def as_dict(self) -> dict[str, object]:
        """All fields as plain JSON-ready values: mappings become dicts, tuples lists."""
        values: dict[str, object] = {}
        for field in fields(self):
            value = getattr(self, field.name)
            if isinstance(value, Mapping):
                value = dict(value)
            elif isinstance(value, tuple):
                value = list(value)
            values[field.name] = value
        return values


QUALITY_V1 = StrategyDefinition(
    strategy_id="quality",
    version="v1",
    quality_weights=MappingProxyType(dict(QUALITY_WEIGHTS)),
    block_weights=None,
    red_flag_columns=tuple(RED_FLAG_COLUMNS),
    exit_trigger="own_filing",
    exit_confirmation=1,
)

QVM_V1 = StrategyDefinition(
    strategy_id="qvm",
    version="v1",
    quality_weights=MappingProxyType(dict(QUALITY_WEIGHTS)),
    block_weights=MappingProxyType(dict(QVM_BLOCK_WEIGHTS)),
    red_flag_columns=tuple(RED_FLAG_COLUMNS),
    exit_trigger="session",
    exit_confirmation=21,
)

# v2: every red flag still blocks buying, but only the severe ones force a sale.
QUALITY_V2 = replace(QUALITY_V1, version="v2", exit_veto_flag_columns=SEVERE_RED_FLAG_COLUMNS)
QVM_V2 = replace(QVM_V1, version="v2", exit_veto_flag_columns=SEVERE_RED_FLAG_COLUMNS)

# S10 growth@v1: growth and price momentum, gated to self-funding growers in an uptrend.
# Only the severe red flags block buying or force a sale; see docs/thesis/growth/README.md.
GROWTH_V1 = StrategyDefinition(
    strategy_id="growth",
    version="v1",
    quality_weights=MappingProxyType({}),
    block_weights=None,
    growth_weights=GROWTH_WEIGHTS,
    red_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_veto_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_trigger="session",
    exit_confirmation=21,
    require_above_moving_average_200d=True,
    minimum_revenue_growth=0.10,
    require_positive_operating_cash_flow=True,
)

# S11 momentum@v1: sector + volatility-adjusted 63d company momentum with hard quality/forensic
# veto and R1 market brake (IVV > MA200). See docs/strategies/strategies.md (S11).
MOMENTUM_V1 = StrategyDefinition(
    strategy_id="momentum",
    version="v1",
    quality_weights=MappingProxyType(dict(QUALITY_WEIGHTS)),
    block_weights=None,
    red_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_veto_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_trigger="session",
    exit_confirmation=5,
    minimum_median_dollar_volume=10_000_000.0,
    enter_percentile=0.90,
    exit_percentile=0.50,
    require_above_moving_average_200d=True,
    require_market_regime_on=True,
    minimum_quality_percentile=0.50,
    top_sector_count=3,
    require_above_ma50=True,
    exit_on_below_ma50=True,
    max_extension_above_ma20=0.20,
)

# S12 swing@v1 (Variant A): 5-10% pullbacks in confirmed quality uptrends with reversal close
# and R1 market filter. Evaluated both in portfolio simulation and with tactical ATR/R exits.
SWING_V1 = StrategyDefinition(
    strategy_id="swing",
    version="v1",
    quality_weights=MappingProxyType(dict(QUALITY_WEIGHTS)),
    block_weights=None,
    red_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_veto_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_trigger="session",
    exit_confirmation=1,
    minimum_median_dollar_volume=20_000_000.0,
    enter_percentile=0.50,
    exit_percentile=0.0,
    require_above_moving_average_200d=True,
    require_market_regime_on=True,
    minimum_quality_percentile=0.50,
    require_above_ma50=True,
    exit_on_below_ma50=True,
    swing_pullback_min=0.05,
    swing_pullback_max=0.10,
)

# S12 swing@v2: stricter quality/sector/relative-strength/volume-contraction/strict-reversal
# and ATR% cap filters on top of swing@v1.
SWING_V2 = StrategyDefinition(
    strategy_id="swing",
    version="v2",
    quality_weights=MappingProxyType(dict(QUALITY_WEIGHTS)),
    block_weights=None,
    red_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_veto_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_trigger="session",
    exit_confirmation=1,
    minimum_median_dollar_volume=20_000_000.0,
    enter_percentile=0.50,
    exit_percentile=0.0,
    require_above_moving_average_200d=True,
    require_market_regime_on=True,
    minimum_quality_percentile=0.70,
    top_sector_count=3,
    require_above_ma50=True,
    exit_on_below_ma50=True,
    swing_pullback_min=0.05,
    swing_pullback_max=0.10,
    require_relative_strength=True,
    require_volume_contraction=True,
    require_strict_reversal=True,
    max_atr_pct=0.04,
)

# S4 qvm_trend@v1: qvm@v2 with per-name MA200 entry gate and R1 market brake (IVV > MA200).
QVM_TREND_V1 = replace(
    QVM_V2,
    strategy_id="qvm_trend",
    version="v1",
    require_above_moving_average_200d=True,
    require_market_regime_on=True,
)

# Factor #15/#19 value_fscore@v1: Deep Value (FCF yield) + Piotroski F-Score >= 7 + severe veto.
VALUE_FSCORE_V1 = StrategyDefinition(
    strategy_id="value_fscore",
    version="v1",
    quality_weights=MappingProxyType({}),
    block_weights=None,
    red_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_veto_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_trigger="own_filing",
    exit_confirmation=1,
    minimum_piotroski_f_score=7,
)

# Factor #7 cannibal@v1: Net buybacks (net_share_issuance >= +3%, positive = buybacks) + FCF yield + severe veto.
CANNIBAL_V1 = StrategyDefinition(
    strategy_id="cannibal",
    version="v1",
    quality_weights=MappingProxyType({}),
    block_weights=None,
    red_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_veto_flag_columns=SEVERE_RED_FLAG_COLUMNS,
    exit_trigger="own_filing",
    exit_confirmation=1,
    minimum_net_share_issuance=0.03,
)

STRATEGY_DEFINITIONS: Mapping[str, StrategyDefinition] = MappingProxyType(
    {
        definition.key: definition
        for definition in (
            QUALITY_V1,
            QVM_V1,
            QUALITY_V2,
            QVM_V2,
            GROWTH_V1,
            QVM_TREND_V1,
            MOMENTUM_V1,
            SWING_V1,
            SWING_V2,
            VALUE_FSCORE_V1,
            CANNIBAL_V1,
        )
    }
)
