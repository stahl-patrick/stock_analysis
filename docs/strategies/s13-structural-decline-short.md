# S13 — Structural decline / deteriorating quality (short or bearish options)

Status: `OPEN` | Index: [strategies.md](strategies.md) | Forensic overlay: [s02-forensic-veto.md](s02-forensic-veto.md)

## Thesis

Companies experiencing deteriorating fundamentals—shrinking revenue, collapsing margins/FCF,
rising leverage, and accounting/distress red flags—earn persistently poor average returns.
However, directly shorting near-bankrupt micro-caps usually fails in practice due to extreme
borrow fees, short squeezes, buyout/restructuring spikes, and overpriced put implied volatility.

A more viable bearish expression targets **liquid mid- and large-cap companies in early
structural decline** ("melting ice cubes") *after* price confirms the breakdown, expressed via
defined-risk **bear put debit spreads** or **sector-neutral long/short pairs** rather than
naked shorts on hard-to-borrow distress names.

## KPIs and rules

*(Draft v0 — not yet frozen)*

- **Universe & liquidity (critical to avoid HTB/squeeze traps):**
  - Primary US equity series in `selected_company_prices.parquet`
    ([market-data.md](../data-models/market-data.md)).
  - Mid/large-cap focus (e.g. market cap ≥ USD 1B–2B), high daily dollar volume (≥ USD 20M),
    and liquid options chain / easy-to-borrow (ETB) shares.
- **Fundamental deterioration signals (from `basics`, `quality_features`, `red_flags`):**
  - Decelerating or negative TTM revenue growth.
  - Shrinking gross/operating margins and deteriorating ROIC / FCF margin.
  - Rising leverage / weakening interest coverage (and cash runway pressure).
  - Track B forensic/distress flags (`altman_z_score_flag`, `beneish_m_score_flag`,
    `cfo_ni_divergence_flag`, `sloan_accruals_flag`, `dso_trend_flag`,
    `inventory_revenue_divergence_flag`).
- **Trend confirmation (never fight a strong uptrend):**
  - Require `close < MA200` (and preferably `MA50 < MA200` or lower lows / relative
    underperformance vs. `IVV` and sector peers).
- **Execution vehicles (to evaluate separately):**
  - *Variant A — Bear put debit spread:* buy ATM/slightly OTM put, sell lower-strike put
    (-15% to -30%), 60–120 DTE. Strictly defined max loss; short leg offsets high put IV/skew
    and theta.
  - *Variant B — Sector-neutral pair:* Long a Track-A quality leader vs. Short a declining
    liquid peer in the same industry, hedging broad market and sector beta.
  - *Avoid:* naked shorts on hard-to-borrow stocks and short-dated far-OTM lottery puts.
- **Risk controls:** strict per-trade risk cap (defined by debit paid on spreads, or hard
  trend-reclaim stop above `MA50`/`MA200` on shorts); avoid holding unhedged positions into
  binary restructuring/buyout rumours or extreme short-interest crowding.

## Notes

- **Why avoidance (S2) remains the primary edge:** excluding declining/distressed names from
  long portfolios captures most of the academic edge with zero borrow cost, zero squeeze risk,
  and zero timing risk.
- **Key structural risks on the short side:**
  1. *Borrow fees & availability:* obvious distress names frequently carry 10–100%+ annual
     borrow fees or recalls.
  2. *Squeeze & asymmetry:* shorts have capped upside (100% before costs) and unlimited loss;
     distressed equities routinely stage +50–300% bear-market or refinancing rallies.
  3. *Zombie timing risk:* weak firms without an imminent debt maturity wall can survive for
     years, burning option theta and borrow fees.
  4. *Put IV / skew:* visually distressed stocks already price large drops into put premiums.
  5. *Buyout / out-of-court restructuring:* sudden acquisition or debt-extension announcements
     can gap prices sharply higher.
- **Missing data & tooling gaps in `stock_analysis`:**
  1. **Survivorship bias:** current `selected_company_prices.parquet` is today's universe and
     is not survivorship-free; historical bankruptcies/delistings are missing, which severely
     distorts any short/default backtest.
  2. **True default catalysts:** bulk XBRL does not include debt maturity schedules, credit
     covenants, or auditor going-concern language (these require 10-K/10-Q text/footnote
     extraction).
  3. **No borrow-fee or options-chain history:** realistic net-of-cost backtesting for shorts
     or put spreads requires external historical borrow rates and options IV/pricing data.
  4. **Simulator scope:** [portfolio-simulation.md](../data-models/portfolio-simulation.md) is
     currently long-only.
- **Needs testing (once data prerequisites are addressed):**
  1. Early structural decline (liquid mid/large caps) vs. severe distress (`altman_z` /
     `beneish_m`) hit rates and forward 6–12m returns.
  2. Value of adding `close < MA200` trend confirmation to avoid shorting early squeezes.
  3. Sector-neutral long/short spread stability vs. standalone shorting across bull and bear
     regimes.
  4. Impact of realistic borrow costs (or put-spread pricing/slippage) on net expectancy.

## Simulation results

Not yet simulated. Blocked on survivorship-free delisting history, short/options simulation
support, and historical borrow-fee / options-chain data.
