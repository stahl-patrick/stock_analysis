# S12 — Swing trading (pullbacks in quality uptrends & repeating swings)

Status: `OPEN` | Index: [strategies.md](strategies.md) | Market data: [market-data.md](../data-models/market-data.md)

## Thesis

Institutional accumulation in fundamentally sound companies rarely moves in a straight line —
uptrends advance, pull back as short-term buyers take profits, and then resume. Timing
short-horizon (3 days to 4 weeks) entries on pullbacks or volatility compressions near support
inside a confirmed uptrend allows tight invalidation levels, making fixed +5% to +10%
(+2R to +3R) profit targets viable.

## KPIs and rules

*(Draft v0 — not yet frozen)*

- **Universe & liquidity:** primary US stock series, trailing 20-day median dollar volume ≥
  USD 20M (tight spreads are critical at short holding periods), raw close ≥ USD 5.
- **Quality & trend gates:** pass Track B forensic veto + Track A quality floor; primary
  uptrend required (`close > MA200` and `MA50 > MA200`); broad market filter (`IVV > MA50` or
  `MA200`).
- **Entry triggers (test separately):**
  - *Variant A — Pullback in uptrend:* 5–10% pullback from 20-day high (or `RSI(2) < 15` /
    `RSI(14)` 35–45) near `MA20` or `MA50` on declining volume, confirmed by a reversal close
    (above prior day's high or reclaiming `MA10`).
  - *Variant B — Volatility contraction breakout:* `ATR(10) < 0.6 × ATR(50)`, entry on close
    above 10–20 day high with volume ≥ 1.5× 20-day average.
- **Earnings blackout:** no new entries within 5 trading days before an earnings release.
- **Risk & sizing:** stop-loss below pullback swing low or `1.5 × ATR(14)` (~2.5–4% risk);
  volatility-based sizing risking 0.5–1.0% of portfolio equity per trade (capped at 15–20%
  max position weight).
- **Exits:** profit target at `+2R` to `+3R` (~+6% to +10%), or scale out half at `+2R` and
  trail the remainder with `EMA(10)` / prior-day low; time stop after 15–20 trading days.

## Notes

- **Repeating swings — what is realistic:**
  - Fixed-period price cycles (e.g. Fourier fits) are non-stationary and typically fail
    out-of-sample.
  - **Range-bound channel swings** (low `ADX(14) < 20`, Hurst < 0.5, Variance Ratio < 1,
    Bollinger/Keltner reversals on mature, stable-cash-flow stocks) can repeat, but carry sharp
    range-break risk; hard stops, quality vetoes, and earnings blackouts are mandatory.
  - **Uptrend pullbacks** (Variant A) and **sector peer pair spreads** (relative-value mean
    reversion between similar companies in the same industry) are generally more robust than
    fading single-stock ranges.
  - Cross-reference the dismissed *short-term reversal (1wk–1mo)* entry in
    [strategies.md](strategies.md#dismissed-strategies): pure short-term reversal is often
    untradeable after costs in illiquid names, so strict liquidity filters and realistic
    friction modelling are essential.
- **Needs testing:**
  1. Variant A (pullback) vs. Variant B (breakout) vs. range-bound channel screen (`ADX` /
     Bollinger bands).
  2. Stop width vs. normal noise (`1.5 × ATR(14)` vs. `2.0 × ATR(14)`).
  3. Realistic execution friction: next-day open fills, gap-through-stop losses, and 10–20 bps
     slippage per side at high trade frequency.
  4. Regime sensitivity across bull trends, sideways chop, and bear markets.

## Simulation results

Not yet simulated.
