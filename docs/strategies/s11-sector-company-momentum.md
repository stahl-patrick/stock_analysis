# S11 — Sector + company momentum with quality veto

Status: `OPEN` | Index: [strategies.md](strategies.md) | Market data: [market-data.md](../data-models/market-data.md)

## Thesis

A large share of individual stock momentum is driven by persistent institutional flows into
leading sectors and industries (Moskowitz & Grinblatt 1999). Ranking top sectors first and then
selecting the strongest trend leaders within them captures early-to-medium-term leadership,
while hard Track B forensic and Track A quality gates (S1/S2) filter out speculative junk and
distress rallies without diluting the momentum signal.

## KPIs and rules

*(Draft v0 — not yet frozen)*

- **Universe & liquidity:** primary US stock series in `selected_company_prices.parquet`,
  trailing 63-day median dollar volume ≥ USD 10M, raw close ≥ USD 5.
- **Quality & forensic veto (hard pass/fail):** pass Track B (`exit_veto == False`) plus a
  moderate Track A floor (e.g. quality rank ≥ 40th–50th percentile, or positive TTM FCF /
  minimum ROIC) so fast-moving leaders are not excluded.
- **Sector momentum filter:** rank sectors/industry groups by equal-weighted 63-day return and
  breadth (% of constituents above `MA50`); restrict buys to the top 2–3 sectors whose
  aggregate index is above `MA200` (or outperforming `IVV`).
- **Company ranking:** volatility-adjusted momentum (`ret_63d / realized_vol_63d`), requiring
  `close > MA50 > MA200` and excluding names > 20% extended above `MA20`.
- **Portfolio construction:** hold Top 5–10 names, equal-weight or inverse-volatility weighted,
  capped at max 2–3 names per sector.
- **Market brake (S4):** pause new entries or halve target exposure when `IVV < MA200`.
- **Exits:**
  - Immediate exit on Track B `exit_veto`.
  - Trailing stop: close below `MA50`, or `2.5–3.0 × ATR(20)` below post-entry high.
  - Rank buffer: drops out of Top 20, or its sector falls out of the top half.

## Notes

- **Fixed profit targets (+5% / +8% / +10%):** momentum returns are right-skewed; capping
  winners at +5–10% truncates the right tail and raises turnover/tax drag. Test fixed targets
  explicitly against trailing stops and rank-buffer rebalancing before adopting.
- **Options alternatives:** elevated implied volatility (IV) on momentum stocks penalizes
  short-dated OTM call buying. Call debit spreads (45–90 DTE, short strike at +8–10%) match a
  fixed-target view; deep ITM calls (0.70–0.85 delta, 90–180+ DTE) match trailing-stop stock
  replacement. Practical only on liquid large caps or sector ETFs, avoiding earnings.
  `stock_analysis` has no historical options chains/IV data for backtesting.
- **Needs testing:**
  1. Lookback horizon: `63d` (early) vs. `126-21d` (6-1) vs. `252-21d` (12-1) vs. acceleration
     (annualized 3m return minus 12m return).
  2. Sector granularity: coarse SIC `sector` ([companies.md](../data-models/companies.md)) vs.
     2-digit SIC industry groups vs. liquid sector ETFs.
  3. Concentration: Top 5 vs. Top 10 vs. Top 15 (single-name earnings-gap risk).
  4. Quality floor tightness: Track B only vs. Track B + Track A ≥ 40% / 50% / 70%.
  5. Exit rules head-to-head: fixed +5%/+8%/+10% vs. `MA50`/`ATR` trailing stop vs. monthly
     rank buffer, net of slippage, fees, and short-term tax drag.
  6. Earnings blackout: whether skipping entries 5–10 trading days before earnings improves
     risk-adjusted returns.
  7. Bias guardrails: use out-of-sample splits and parameter-neighborhood checks given
     non-point-in-time / non-survivorship-free price history.

## Simulation results

Not yet simulated.
