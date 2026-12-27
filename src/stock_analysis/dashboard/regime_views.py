"""Pure data-shaping helpers and educational metadata for the Market Regimes page."""
from __future__ import annotations

import math
from datetime import date
from typing import Any

import polars as pl

from stock_analysis.dashboard.format_values import format_value

LAYER_A_ORDER = ("goldilocks", "reflation", "tightening", "crisis")
LAYER_B_ORDER = ("low_vol_bull", "high_vol_bull", "low_vol_bear", "high_vol_bear")

LAYER_A_DESCRIPTIONS: dict[str, dict[str, str]] = {
    "goldilocks": {
        "title": "Goldilocks",
        "summary": (
            "Economic growth is expanding while inflation is contained or cooling, interest rates "
            "are stable or easing, and credit spreads remain calm."
        ),
        "earnings_and_multiples": (
            "Supportive for both sides of the equation: corporate earnings grow steadily while "
            "benign discount rates allow valuation multiples to hold or expand."
        ),
        "tends_to_outperform": (
            "Quality compounders, secular growth leaders, and broad equity exposure."
        ),
        "tends_to_struggle": (
            "Defensive cash heavyweights, deep-crisis hedges, and short-volatility-insensitive "
            "safe havens relative to equities."
        ),
        "color": "#2ca02c",
    },
    "reflation": {
        "title": "Reflation",
        "summary": (
            "Economic activity is expanding alongside rising or sticky inflation and upward "
            "pressure on bond yields."
        ),
        "earnings_and_multiples": (
            "Nominal revenues and cyclical earnings tend to strengthen, but rising discount rates "
            "cap or compress valuation multiples on long-duration cash flows."
        ),
        "tends_to_outperform": (
            "Cash-flow value, Quality-Value-Momentum (QVM), cyclicals, and firms with pricing power."
        ),
        "tends_to_struggle": (
            "Expensive, unprofitable, or long-duration growth stocks whose valuations rely on "
            "distant future cash flows."
        ),
        "color": "#f58518",
    },
    "tightening": {
        "title": "Tightening / Slowdown",
        "summary": (
            "Growth momentum is slowing while policy, interest rates, sticky inflation, or "
            "contracting liquidity still act as a headwind."
        ),
        "earnings_and_multiples": (
            "Both earnings revisions and valuation multiples face friction as financing costs "
            "bite and demand cools."
        ),
        "tends_to_outperform": (
            "High-quality balance sheets, self-funding free cash flow, defensive earnings, and "
            "selective value with strict forensic risk filters."
        ),
        "tends_to_struggle": (
            "Leveraged businesses, speculative momentum, and low-margin cyclicals."
        ),
        "color": "#7570b3",
    },
    "crisis": {
        "title": "Crisis / Credit Stress",
        "summary": (
            "High-yield credit spreads have widened sharply (or credit stress coincides with deep "
            "economic contraction), signalling broad risk aversion and tighter funding."
        ),
        "earnings_and_multiples": (
            "Valuation multiples typically compress rapidly first as risk premia spike, followed "
            "by downward revisions to corporate earnings."
        ),
        "tends_to_outperform": (
            "Cash buffers, fortress balance sheets, defensive quality, and disciplined risk "
            "controls; forced selling can later create long-term value opportunities."
        ),
        "tends_to_struggle": (
            "High-beta equities, leveraged or refinancing-dependent firms, and unhedged momentum."
        ),
        "color": "#e45756",
    },
}

LAYER_B_DESCRIPTIONS: dict[str, dict[str, str]] = {
    "low_vol_bull": {
        "title": "Low-Vol Bull",
        "summary": (
            "Benchmark price is above its 200-day moving average and market volatility is at or "
            "below its trailing 1-year median."
        ),
        "posture": (
            "Calm uptrend. Trend-following, momentum, and steady compounding strategies have "
            "historically faced the lowest whipsaw risk in this state."
        ),
        "color": "#2ca02c",
    },
    "high_vol_bull": {
        "title": "High-Vol Bull",
        "summary": (
            "Benchmark price remains above its 200-day moving average, but volatility is elevated "
            "above its trailing 1-year median."
        ),
        "posture": (
            "Choppy uptrend or late-stage / transition environment. Swings are wider; position "
            "sizing, quality filters, and patience around sharp pullbacks matter more."
        ),
        "color": "#f58518",
    },
    "low_vol_bear": {
        "title": "Low-Vol Bear",
        "summary": (
            "Benchmark price is below its 200-day moving average while volatility remains relatively "
            "muted below its trailing 1-year median."
        ),
        "posture": (
            "Grinding downtrend or early stabilization. Momentum signals can lag or whipsaw; "
            "capital preservation and selective fundamental research take priority."
        ),
        "color": "#7570b3",
    },
    "high_vol_bear": {
        "title": "High-Vol Bear",
        "summary": (
            "Benchmark price is below its 200-day moving average and volatility is above its "
            "trailing 1-year median."
        ),
        "posture": (
            "Stressed risk-off market with wide daily swings and elevated correlation across "
            "stocks. Defensive posture and strict forensic/balance-sheet screening are critical."
        ),
        "color": "#e45756",
    },
}

PILLAR_EXPLANATIONS: dict[str, dict[str, str]] = {
    "liquidity": {
        "title": "1. Liquidity (Fed Net Liquidity)",
        "measures": (
            "Federal Reserve balance sheet assets (WALCL) minus the Treasury General Account "
            "(WTREGEN) and Overnight Reverse Repo usage (RRPONTSYD)."
        ),
        "transmission": "Valuation Multiple",
        "why_roc_matters": (
            "Markets react more to whether system liquidity is expanding or draining over the "
            "past 6 months than to its absolute dollar level. Expanding liquidity eases financial "
            "conditions and supports multiples; draining liquidity removes a tailwind."
        ),
    },
    "rates": {
        "title": "2. Cost of Capital (Interest Rates)",
        "measures": (
            "10-Year Treasury yield (DGS10), 10-Year real TIPS yield (DFII10), and the 10Y–2Y "
            "yield curve spread (T10Y2Y)."
        ),
        "transmission": "Valuation Multiple",
        "why_roc_matters": (
            "The 6-month direction of yields changes the discount rate applied to future cash "
            "flows. Rising real yields compress high-multiple stocks even when earnings are fine; "
            "falling yields relieve valuation pressure."
        ),
    },
    "economy": {
        "title": "3. Economy (Growth & Inflation)",
        "measures": (
            "Chicago Fed National Activity Index 3-month average (CFNAI), Industrial Production "
            "YoY (INDPRO), CPI inflation YoY (CPIAUCSL), and 10Y breakeven inflation (T10YIE)."
        ),
        "transmission": "Earnings & Margins",
        "why_roc_matters": (
            "Corporate profits follow the direction of real activity and cost inflation. "
            "Point-in-time first releases are used so historical regimes reflect only what was "
            "publicly known at the time, without revision look-ahead."
        ),
    },
    "credit": {
        "title": "4. Credit & Volatility Stress",
        "measures": (
            "Moody's Baa corporate spread (BAA10Y) and ICE BofA High-Yield OAS (BAMLH0A0HYM2) "
            "vs their 3-year trailing medians, paired with VIX (or realized volatility) vs its "
            "1-year trailing median."
        ),
        "transmission": "Real-Time Stress",
        "why_roc_matters": (
            "Credit spreads and equity volatility reprice daily, far faster than monthly macro "
            "releases. Comparing each series to its trailing median highlights when risk aversion "
            "is rising relative to recent norms."
        ),
    },
}

REGIME_CONCEPTS: dict[str, dict[str, str]] = {
    "net_liquidity": {
        "title": "US Fed Net Liquidity",
        "formula": "Fed Assets (WALCL) − Treasury Cash (TGA) − Overnight Reverse Repo (ON RRP)",
        "summary": (
            "Estimates the bank reserves actually circulating in financial markets rather than "
            "parked at the Treasury or locked in Fed reverse-repo facilities."
        ),
        "market_effect": (
            "Rising net liquidity eases financial conditions and lifts equity valuation multiples; "
            "draining liquidity forces broad de-risking."
        ),
    },
    "dgs10": {
        "title": "10Y Nominal Treasury Yield (DGS10)",
        "summary": (
            "The market yield on 10-year US government bonds — the global benchmark risk-free "
            "interest rate."
        ),
        "market_effect": (
            "Sets the baseline discount rate for future corporate cash flows and borrowing costs. "
            "Rapidly rising 10Y yields compress equity multiples."
        ),
    },
    "dfii10": {
        "title": "10Y Real TIPS Yield (DFII10)",
        "summary": (
            "The inflation-adjusted yield on 10-year Treasury Inflation-Protected Securities — "
            "essentially the true real cost of capital."
        ),
        "market_effect": (
            "The cleanest macro driver of valuation multiples. Rising real yields hit long-duration "
            "growth stocks hardest; falling real yields act as a valuation tailwind."
        ),
    },
    "t10y2y": {
        "title": "10Y–2Y Yield Curve (T10Y2Y)",
        "formula": "10-Year Treasury Yield − 2-Year Treasury Yield",
        "summary": (
            "Measures the slope of the Treasury yield curve. Below 0% (inverted) means short-term "
            "policy rates sit above long-term growth expectations."
        ),
        "market_effect": (
            "Prolonged inversion signals tight monetary policy and slows bank credit creation; "
            "re-steepening from inversion often accompanies late-cycle slowdowns or rate cuts."
        ),
    },
    "cpi_yoy": {
        "title": "CPI YoY Inflation (CPIAUCSL)",
        "summary": (
            "Year-over-year percentage change in the US Consumer Price Index, aligned to its "
            "point-in-time ALFRED first-release date (no hindsight revisions)."
        ),
        "market_effect": (
            "Rising or sticky inflation (>3%) squeezes profit margins for companies without pricing "
            "power and keeps central banks restrictive."
        ),
    },
    "cfnai_indpro": {
        "title": "Growth Activity (CFNAI / INDPRO)",
        "summary": (
            "Chicago Fed National Activity Index (3-month average of 85 US economic indicators: "
            "0 = trend growth, < −0.7 = recessionary stress) and Industrial Production YoY, both "
            "using point-in-time ALFRED first releases."
        ),
        "market_effect": (
            "Tracks the real-economy cycle driving corporate revenue growth, operating leverage, "
            "and cyclical earnings revisions."
        ),
    },
    "credit_spread": {
        "title": "Corporate Credit Spreads (Baa Spread / HY OAS)",
        "summary": (
            "Extra yield corporate borrowers must pay above US Treasuries to compensate for "
            "default risk. Uses Moody's Baa spread (BAA10Y, full history since 2000) and ICE BofA "
            "High-Yield OAS (BAMLH0A0HYM2, rolling 3-year window)."
        ),
        "market_effect": (
            "Widening spreads above their trailing 3-year median signal institutional credit stress "
            "and refinancing risk — often warning of equity drawdowns before monthly economic data."
        ),
    },
    "vix": {
        "title": "VIX Volatility Index (VIXCLS)",
        "summary": (
            "CBOE index of 30-day implied S&P 500 volatility derived from index options prices, "
            "compared here against its strictly trailing 1-year (252-session) median."
        ),
        "market_effect": (
            "High volatility clusters during nervous or panic-driven markets where correlations "
            "across stocks jump toward 1.0 and balance-sheet safety matters most."
        ),
    },
    "ma200": {
        "title": "200-Day Moving Average (MA200)",
        "summary": (
            "Rolling 200-session average closing price of the IVV benchmark ETF — a simple "
            "long-term trend filter (R1)."
        ),
        "market_effect": (
            "Separates broad bull trends (price above MA200) from bear/corrective regimes "
            "(price below MA200), helping avoid deep left-tail drawdowns."
        ),
    },
    "layer_a": {
        "title": "Layer A — Slow Macro & Liquidity",
        "summary": (
            "Four-bucket economic and policy backdrop (Goldilocks, Reflation, Tightening, Crisis) "
            "derived from liquidity, rates, growth/inflation, and credit spreads."
        ),
        "market_effect": (
            "Explains which equity styles (growth, cash-flow value, quality, cash) face macro "
            "tailwinds vs headwinds over multi-quarter cycles."
        ),
    },
    "layer_b": {
        "title": "Layer B — Fast Market Structure",
        "summary": (
            "Daily 4-state grid combining Trend (IVV vs MA200) and Volatility (VIX vs trailing "
            "1-year median)."
        ),
        "market_effect": (
            "Updates every trading session with zero reporting lag to catch sudden risk-on / "
            "risk-off transitions weeks before monthly economic reports arrive."
        ),
    },
}

_SNAPSHOT_COLUMNS: tuple[str, ...] = (
    "observation_date",
    "benchmark_ticker",
    "benchmark_close",
    "benchmark_ma200",
    "trend_is_bull",
    "benchmark_above_ma200",
    "realized_vol_21d",
    "vix_close",
    "vix_available_date",
    "volatility_value",
    "volatility_median_252d",
    "volatility_source",
    "is_high_vol",
    "volatility_vs_1y_median",
    "market_structure_regime",
    "walcl",
    "wtregen",
    "rrpontsyd",
    "net_liquidity",
    "net_liquidity_change_126d_pct",
    "liquidity_expanding",
    "fed_net_liquidity_direction",
    "dgs10",
    "dgs10_change_126d",
    "dfii10",
    "dfii10_change_126d",
    "t10y2y",
    "rates_rising",
    "rate_direction_10y",
    "cpi_yoy",
    "cpi_yoy_change_6m",
    "cpi_available_date",
    "t10yie",
    "t10yie_change_126d",
    "cfnai",
    "cfnai_ma3",
    "cfnai_available_date",
    "indpro_yoy",
    "indpro_yoy_change_6m",
    "indpro_available_date",
    "growth_expanding",
    "growth_crisis",
    "inflation_rising_or_sticky",
    "hy_oas",
    "hy_oas_median_756d",
    "hy_oas_stress",
    "credit_spread_stress",
    "macro_regime",
)


def _clean_scalar(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _fmt_pct_points(value: float | None, *, signed: bool = False, decimals: int = 2) -> str:
    if value is None or not math.isfinite(value):
        return "—"
    prefix = "+" if signed and value > 0 else ""
    return f"{prefix}{value:.{decimals}f}%"


def _fmt_pp(value: float | None, *, decimals: int = 2) -> str:
    if value is None or not math.isfinite(value):
        return "—"
    prefix = "+" if value > 0 else ""
    return f"{prefix}{value:.{decimals}f} pp"


def _fmt_num(value: float | None, *, signed: bool = False, decimals: int = 2) -> str:
    if value is None or not math.isfinite(value):
        return "—"
    prefix = "+" if signed and value > 0 else ""
    return f"{prefix}{value:.{decimals}f}"


def latest_regime_snapshot(daily: pl.DataFrame) -> dict[str, Any]:
    """Extract the latest non-null observation row with regimes, pillars, and provenance dates."""
    snapshot: dict[str, Any] = {col: None for col in _SNAPSHOT_COLUMNS}
    snapshot["benchmark_vs_ma200_pct"] = None

    if daily.is_empty() or "observation_date" not in daily.columns:
        return snapshot

    valid = daily.filter(pl.col("observation_date").is_not_null())
    if valid.is_empty():
        return snapshot

    latest_row = valid.sort("observation_date").row(-1, named=True)
    for col in _SNAPSHOT_COLUMNS:
        if col in latest_row:
            snapshot[col] = _clean_scalar(latest_row[col])

    # Derive benchmark_above_ma200 from trend_is_bull when not explicitly present in the wide table.
    if snapshot["benchmark_above_ma200"] is None and snapshot["trend_is_bull"] is not None:
        snapshot["benchmark_above_ma200"] = (
            "above_ma200" if snapshot["trend_is_bull"] else "below_ma200"
        )

    close = snapshot["benchmark_close"]
    ma200 = snapshot["benchmark_ma200"]
    if (
        isinstance(close, (int, float))
        and isinstance(ma200, (int, float))
        and ma200 > 0
    ):
        snapshot["benchmark_vs_ma200_pct"] = (float(close) / float(ma200) - 1.0) * 100.0

    return snapshot


def build_pillar_summary_table(snapshot: dict[str, Any]) -> pl.DataFrame:
    """Build a 4-row summary table of the macro/market pillars for display."""
    # Pillar 1: Liquidity (net_liquidity is stored in Millions USD)
    net_liq_millions = _clean_scalar(snapshot.get("net_liquidity"))
    net_liq_usd = (
        float(net_liq_millions) * 1e6
        if isinstance(net_liq_millions, (int, float))
        else None
    )
    liq_roc = _clean_scalar(snapshot.get("net_liquidity_change_126d_pct"))
    liq_expanding = snapshot.get("liquidity_expanding")
    if liq_expanding is True:
        liq_signal = "Expanding"
        liq_effect = "Supportive for valuation multiples"
    elif liq_expanding is False:
        liq_signal = "Contracting"
        liq_effect = "Headwind for valuation multiples"
    else:
        liq_signal = "—"
        liq_effect = "Valuation Multiple"

    # Pillar 2: Cost of Capital (Rates)
    dgs10 = _clean_scalar(snapshot.get("dgs10"))
    dfii10 = _clean_scalar(snapshot.get("dfii10"))
    t10y2y = _clean_scalar(snapshot.get("t10y2y"))
    dgs10_chg = _clean_scalar(snapshot.get("dgs10_change_126d"))
    rates_level_parts = []
    if dgs10 is not None:
        rates_level_parts.append(f"10Y {_fmt_pct_points(dgs10)}")
    if dfii10 is not None:
        rates_level_parts.append(f"Real {_fmt_pct_points(dfii10)}")
    if t10y2y is not None:
        rates_level_parts.append(f"10Y–2Y {_fmt_pp(t10y2y)}")
    rates_level = " | ".join(rates_level_parts) if rates_level_parts else "—"
    rates_roc = f"{_fmt_pp(dgs10_chg)} (6m)" if dgs10_chg is not None else "—"
    rates_rising = snapshot.get("rates_rising")
    if rates_rising is True:
        rates_signal = "Rising"
        rates_effect = "Pressures valuation multiples"
    elif rates_rising is False:
        rates_signal = "Falling"
        rates_effect = "Relieves discount-rate pressure"
    else:
        rates_signal = "—"
        rates_effect = "Valuation Multiple"

    # Pillar 3: Economy (Growth & Inflation)
    cpi_yoy = _clean_scalar(snapshot.get("cpi_yoy"))
    cpi_chg = _clean_scalar(snapshot.get("cpi_yoy_change_6m"))
    cfnai_ma3 = _clean_scalar(snapshot.get("cfnai_ma3"))
    indpro_yoy = _clean_scalar(snapshot.get("indpro_yoy"))
    econ_level_parts = []
    if cpi_yoy is not None:
        econ_level_parts.append(f"CPI {_fmt_pct_points(cpi_yoy, decimals=1)}")
    if cfnai_ma3 is not None:
        econ_level_parts.append(f"CFNAI-3m {_fmt_num(cfnai_ma3, signed=True)}")
    elif indpro_yoy is not None:
        econ_level_parts.append(f"INDPRO {_fmt_pct_points(indpro_yoy, signed=True, decimals=1)}")
    econ_level = " | ".join(econ_level_parts) if econ_level_parts else "—"

    growth_exp = snapshot.get("growth_expanding")
    growth_crisis = snapshot.get("growth_crisis")
    infl_sticky = snapshot.get("inflation_rising_or_sticky")

    econ_roc_parts = []
    if cpi_chg is not None:
        econ_roc_parts.append(f"CPI {_fmt_pp(cpi_chg, decimals=1)} (6m)")
    if growth_exp is True:
        econ_roc_parts.append("Activity ≥ trend")
    elif growth_exp is False:
        econ_roc_parts.append("Activity < trend")
    econ_roc = " | ".join(econ_roc_parts) if econ_roc_parts else "—"

    if growth_crisis is True:
        econ_signal = "Deep contraction"
        econ_effect = "Earnings & margin contraction risk"
    elif growth_exp is True and infl_sticky is False:
        econ_signal = "Expanding, calm inflation"
        econ_effect = "Constructive for earnings & margins"
    elif growth_exp is True and infl_sticky is True:
        econ_signal = "Expanding, sticky/rising inflation"
        econ_effect = "Nominal earnings up; policy/cost watch"
    elif growth_exp is False and infl_sticky is True:
        econ_signal = "Slowing, sticky inflation"
        econ_effect = "Squeezes margins & earnings revisions"
    elif growth_exp is False and infl_sticky is False:
        econ_signal = "Slowing, cooling inflation"
        econ_effect = "Softer earnings; room for rate relief"
    else:
        econ_signal = "—"
        econ_effect = "Earnings & Margins"

    # Pillar 4: Credit & Volatility Stress
    hy_oas = _clean_scalar(snapshot.get("hy_oas"))
    hy_med = _clean_scalar(snapshot.get("hy_oas_median_756d"))
    vol_val = _clean_scalar(snapshot.get("volatility_value"))
    vol_med = _clean_scalar(snapshot.get("volatility_median_252d"))
    vol_label = "VIX" if snapshot.get("volatility_source") == "vix_fred" else "Vol"

    credit_level_parts = []
    if hy_oas is not None:
        credit_level_parts.append(f"HY OAS {_fmt_pct_points(hy_oas)}")
    if vol_val is not None:
        credit_level_parts.append(f"{vol_label} {_fmt_num(vol_val, decimals=1)}")
    credit_level = " | ".join(credit_level_parts) if credit_level_parts else "—"

    credit_roc_parts = []
    if hy_oas is not None and hy_med is not None:
        credit_roc_parts.append(f"OAS {_fmt_pp(hy_oas - hy_med)} vs 3y med")
    if vol_val is not None and vol_med is not None:
        credit_roc_parts.append(f"{vol_label} {_fmt_num(vol_val - vol_med, signed=True, decimals=1)} vs 1y med")
    credit_roc = " | ".join(credit_roc_parts) if credit_roc_parts else "—"

    hy_stress = snapshot.get("hy_oas_stress")
    high_vol = snapshot.get("is_high_vol")
    if hy_stress is True and high_vol is True:
        credit_signal = "Credit & vol stress"
        credit_effect = "Risk-off; risk premia widening"
    elif hy_stress is True:
        credit_signal = "Credit stress"
        credit_effect = "Tighter funding; watch risk appetite"
    elif high_vol is True:
        credit_signal = "Elevated volatility"
        credit_effect = "Wider swings; calmer credit backdrop"
    elif hy_stress is False and high_vol is False:
        credit_signal = "Calm"
        credit_effect = "Low real-time stress"
    elif hy_stress is False:
        credit_signal = "Calm credit"
        credit_effect = "Benign credit conditions"
    elif high_vol is False:
        credit_signal = "Calm volatility"
        credit_effect = "Low equity volatility"
    else:
        credit_signal = "—"
        credit_effect = "Real-Time Stress"

    rows = [
        {
            "Pillar": "Liquidity",
            "Key Indicator": "Fed Net Liquidity",
            "Current Level": format_value(net_liq_usd, "money"),
            "Trend / Rate of Change": (
                f"{_fmt_pct_points(liq_roc, signed=True, decimals=1)} (6m)"
                if liq_roc is not None
                else "—"
            ),
            "Signal": liq_signal,
            "Market Effect": liq_effect,
        },
        {
            "Pillar": "Rates",
            "Key Indicator": "10Y Treasury / Real TIPS / Curve",
            "Current Level": rates_level,
            "Trend / Rate of Change": rates_roc,
            "Signal": rates_signal,
            "Market Effect": rates_effect,
        },
        {
            "Pillar": "Economy",
            "Key Indicator": "CPI YoY & CFNAI (3m avg)",
            "Current Level": econ_level,
            "Trend / Rate of Change": econ_roc,
            "Signal": econ_signal,
            "Market Effect": econ_effect,
        },
        {
            "Pillar": "Credit & Volatility",
            "Key Indicator": "HY OAS & VIX",
            "Current Level": credit_level,
            "Trend / Rate of Change": credit_roc,
            "Signal": credit_signal,
            "Market Effect": credit_effect,
        },
    ]
    return pl.DataFrame(rows)


def build_overall_picture(snapshot: dict[str, Any]) -> str:
    """Synthesize Layer A + Layer B + provenance dates into a plain-English summary."""
    obs_date = snapshot.get("observation_date")
    date_text = obs_date.isoformat() if isinstance(obs_date, date) else "the latest available session"

    layer_a = snapshot.get("macro_regime")
    layer_b = snapshot.get("market_structure_regime")

    a_info = LAYER_A_DESCRIPTIONS.get(layer_a) if isinstance(layer_a, str) else None
    b_info = LAYER_B_DESCRIPTIONS.get(layer_b) if isinstance(layer_b, str) else None

    parts: list[str] = []
    if a_info and b_info:
        parts.append(
            f"As of **{date_text}**, the slow macro backdrop sits in **{a_info['title']}** "
            f"while fast market structure is in **{b_info['title']}**."
        )
    elif a_info:
        parts.append(
            f"As of **{date_text}**, the slow macro backdrop sits in **{a_info['title']}** "
            "(market structure classification is unavailable)."
        )
    elif b_info:
        parts.append(
            f"As of **{date_text}**, fast market structure is in **{b_info['title']}** "
            "(macro regime classification is unavailable)."
        )
    else:
        return (
            f"As of **{date_text}**, neither Layer A nor Layer B regime labels are populated yet "
            "(indicators may still be in their warm-up window or missing FRED data)."
        )

    if a_info:
        parts.append(a_info["earnings_and_multiples"])
    if b_info:
        parts.append(b_info["posture"])

    prov: list[str] = []
    for label, key in (
        ("CPI", "cpi_available_date"),
        ("CFNAI", "cfnai_available_date"),
        ("INDPRO", "indpro_available_date"),
        ("VIX", "vix_available_date"),
    ):
        val = snapshot.get(key)
        if isinstance(val, date):
            prov.append(f"{label} {val.isoformat()}")
    if prov:
        parts.append(f"Latest point-in-time inputs: {', '.join(prov)}.")

    return " ".join(parts)


def regime_distribution(
    daily: pl.DataFrame,
    column: str,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    thin_threshold: int = 60,
) -> pl.DataFrame:
    """Count trading sessions and share of time in each non-null regime bucket."""
    empty_schema = {
        "regime": pl.String,
        "sessions": pl.Int64,
        "share_pct": pl.Float64,
        "sample_note": pl.String,
    }
    if daily.is_empty() or column not in daily.columns:
        return pl.DataFrame(schema=empty_schema)

    frame = daily
    if "observation_date" in frame.columns:
        if start_date is not None:
            frame = frame.filter(pl.col("observation_date").cast(pl.Date) >= start_date)
        if end_date is not None:
            frame = frame.filter(pl.col("observation_date").cast(pl.Date) <= end_date)

    classified = frame.filter(pl.col(column).is_not_null())
    if classified.is_empty():
        return pl.DataFrame(schema=empty_schema)

    counts = (
        classified.group_by(pl.col(column).cast(pl.String).alias("regime"))
        .agg(pl.len().cast(pl.Int64).alias("sessions"))
    )
    total = int(counts["sessions"].sum())

    if column == "macro_regime":
        order_map = {name: idx for idx, name in enumerate(LAYER_A_ORDER)}
    elif column == "market_structure_regime":
        order_map = {name: idx for idx, name in enumerate(LAYER_B_ORDER)}
    else:
        order_map = {}

    result = counts.with_columns(
        (pl.col("sessions") / float(total) * 100.0).round(1).alias("share_pct"),
        pl.when(pl.col("sessions") < thin_threshold)
        .then(pl.lit(f"Thin sample (<{thin_threshold} sessions)"))
        .otherwise(pl.lit(""))
        .alias("sample_note"),
    )

    if order_map:
        result = (
            result.with_columns(
                pl.col("regime")
                .replace_strict(order_map, default=999, return_dtype=pl.Int64)
                .alias("_order")
            )
            .sort(["_order", "sessions"], descending=[False, True])
            .drop("_order")
        )
    else:
        result = result.sort(["sessions", "regime"], descending=[True, False])

    return result.select("regime", "sessions", "share_pct", "sample_note")


def regime_spans(daily: pl.DataFrame, column: str) -> pl.DataFrame:
    """Collapse consecutive identical regime rows into `(regime, start_date, end_date, sessions)`."""
    empty_schema = {
        "regime": pl.String,
        "start_date": pl.Date,
        "end_date": pl.Date,
        "sessions": pl.Int64,
    }
    if (
        daily.is_empty()
        or "observation_date" not in daily.columns
        or column not in daily.columns
    ):
        return pl.DataFrame(schema=empty_schema)

    ordered = (
        daily.select(
            pl.col("observation_date").cast(pl.Date).alias("observation_date"),
            pl.col(column).cast(pl.String).alias("regime"),
        )
        .filter(pl.col("observation_date").is_not_null())
        .sort("observation_date")
    )
    if ordered.is_empty():
        return pl.DataFrame(schema=empty_schema)

    # rle_id treats null as its own run, so identical regimes separated by nulls stay split.
    with_runs = ordered.with_columns(pl.col("regime").rle_id().alias("_run_id"))
    non_null = with_runs.filter(pl.col("regime").is_not_null())
    if non_null.is_empty():
        return pl.DataFrame(schema=empty_schema)

    return (
        non_null.group_by("_run_id", maintain_order=True)
        .agg(
            pl.col("regime").first().alias("regime"),
            pl.col("observation_date").min().alias("start_date"),
            pl.col("observation_date").max().alias("end_date"),
            pl.len().cast(pl.Int64).alias("sessions"),
        )
        .select("regime", "start_date", "end_date", "sessions")
        .sort("start_date")
    )
