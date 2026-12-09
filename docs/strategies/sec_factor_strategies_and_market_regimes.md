# SEC Factor Discovery, Investment Strategies & Market Regime Models

> **Purpose:** A structured research backlog of **30 testable investment strategies** and **6 market-regime modeling frameworks** designed for point-in-time backtesting on an `edgartools` + DuckDB/Postgres pipeline (US SEC EDGAR XBRL universe, ~2012–2026).

---

## Part 1: 30 Promising Investment Strategies & Theses to Test

Each strategy is designed to be tested cross-sectionally (sector-relative percentiles, quintile monotonicity, and Spearman Information Coefficient) before full portfolio simulation.

### A. Accounting Quality, Earnings Integrity & Forensics

1. **Low Accruals (Sloan Anomaly / Cash-Backed Earnings)**
   * **Thesis:** Companies whose net income is heavily driven by non-cash accounting accruals underperform those whose earnings are backed by operating cash flow.
   * **Primary Signals:** $( \text{Net Income} - \text{OCF} ) / \text{Total Assets}$ (lowest quintile) or $\text{OCF} / \text{Net Income} > 1.0$.
   * **Best Regime:** Tight liquidity, rising rates, late-cycle slowdowns.

2. **Gross Profitability Premium (Novy-Marx Quality)**
   * **Thesis:** Gross profit is the cleanest, hardest-to-manipulate measure of true economic profitability; high gross profit relative to assets predicts durable outperformance.
   * **Primary Signals:** $\text{Gross Profit} / \text{Total Assets}$ (sector-relative top quintile).
   * **Best Regime:** All-weather; particularly resilient in bear markets.

3. **ROIC Compounders with Reinvestment Runway**
   * **Thesis:** Businesses earning high returns on invested capital that can still redeploy capital into high-ROIC projects compound intrinsic value faster than the market prices in.
   * **Primary Signals:** $\text{ROIC} = \frac{\text{Operating Income} \times (1 - t)}{\text{Total Debt} + \text{Equity} - \text{Cash}} > 15\%$, paired with positive YoY invested capital growth.
   * **Best Regime:** Low-volatility bull markets and stable rate environments.

4. **Core Operating vs. GAAP Distortion Arbitrage**
   * **Thesis:** Markets and automated screeners misprice stocks when non-operating items (unrealized equity markups/markdowns, one-off impairments) distort headline GAAP P/E.
   * **Primary Signals:** Large divergence between GAAP Net Income and Core Operating Income; buy when Core Operating P/E and $\text{EV}/\text{OI}$ are cheap while GAAP P/E looks artificially expensive (and avoid the reverse).
   * **Best Regime:** High-volatility regimes and post-market-corrections.

5. **Operating Margin Stability (Low-Variance Quality)**
   * **Thesis:** Companies with predictable, low-variance operating margins command higher multiples during macro uncertainty and suffer smaller drawdowns.
   * **Primary Signals:** Lowest 8-quarter standard deviation of $\text{Operating Margin}$ within each sector, filtered for positive FCF.
   * **Best Regime:** High-volatility bear markets and widening credit spreads.

6. **Beneish M-Score / Forensic Red-Flag Exclusion (Short / Avoid Factor)**
   * **Thesis:** Avoiding (or shorting) companies with deteriorating receivables, shrinking gross margins, rising leverage, and audit shocks eliminates left-tail blowups.
   * **Primary Signals:** Exclude Form 8-K Item 4.01 (auditor change), Item 4.02 (restatement), Days Sales Outstanding (DSO) spikes, and Inventory-to-Sales spikes.
   * **Best Regime:** Credit tightening and recessionary regimes.

---

### B. Capital Allocation & Shareholder Yield

7. **Net Buyback Yield (Cannibal Stocks)**
   * **Thesis:** Companies consistently retiring a meaningful percentage of their diluted shares at reasonable valuations mechanically boost per-share FCF and EPS.
   * **Primary Signals:** YoY diluted share count change $< -3\%$, paired with $\text{FCF Yield} > 5\%$ and manageable leverage ($\text{Net Debt}/\text{OI} < 3.0\text{x}$).
   * **Best Regime:** Sideways markets and moderate-rate regimes.

8. **Total Shareholder Yield (Dividends + Net Buybacks + Debt Paydown)**
   * **Thesis:** Measuring total cash returned to capital providers captures value better than dividend yield alone.
   * **Primary Signals:** $(\text{Dividends} + \text{Net Share Repurchases} + \text{Net Debt Reduction}) / \text{Market Cap}$.
   * **Best Regime:** Rising-rate and value-favored regimes.

9. **Anti-Dilution / Low SBC Screen**
   * **Thesis:** High Stock-Based Compensation (SBC) quietly transfers equity value from public shareholders to employees; penalizing high-SBC firms improves FCF-based strategies.
   * **Primary Signals:** $\text{Adjusted FCF} = \text{FCF} - \text{SBC}$; screen for YoY share dilution $< 1\%$ and $\text{SBC} / \text{Revenue} < 3\%$.
   * **Best Regime:** Rising rates and liquidity contraction (when tech/growth multiples compress).

10. **Asset Growth Anomaly (Conservative Capital Allocation)**
    * **Thesis:** Companies that aggressively expand total assets (via M&A or empire-building CapEx) historically underperform disciplined, asset-light growers.
    * **Primary Signals:** Low YoY Total Asset growth paired with positive Revenue and FCF growth.
    * **Best Regime:** Late-cycle and rising-rate regimes.

11. **De-Leveraging Inflection**
    * **Thesis:** Over-leveraged companies that successfully shift to paying down debt experience a double tailwind: lower interest expense and equity multiple re-rating as bankruptcy risk fades.
    * **Primary Signals:** $\text{Net Debt}/\text{OI}$ declining by $> 0.5\text{x}$ YoY while Interest Coverage improves above $3.0\text{x}$.
    * **Best Regime:** Early-cycle recovery and falling interest rates.

---

### C. Fundamental Inflection & Operating Leverage

12. **Operating Leverage Inflection**
    * **Thesis:** Companies hitting a scale tipping point where incremental revenue flows disproportionately to the bottom line experience rapid earnings revisions.
    * **Primary Signals:** YoY Revenue Growth $> 10\%$ AND YoY Operating Margin expansion $> +150\text{ bps}$ (filtering out "bought growth").
    * **Best Regime:** Early-to-mid cycle bull markets.

13. **FCF Margin Acceleration**
    * **Thesis:** Improving cash conversion often precedes headline GAAP earnings surprises.
    * **Primary Signals:** TTM FCF Margin expanding by $> +200\text{ bps}$ YoY, with positive TTM FCF.
    * **Best Regime:** All-weather; strong in post-downturn recoveries.

14. **Gross Margin Expansion (Pricing Power Signal)**
    * **Thesis:** Rising gross margins are the earliest XBRL indicator of pricing power, favorable product mix shift, or easing input costs.
    * **Primary Signals:** 2+ consecutive quarters of YoY Gross Margin expansion within the top sector quartile.
    * **Best Regime:** Inflationary regimes (identifies companies able to pass on costs).

15. **Piotroski F-Score Turnaround (Deep Value + Improving Fundamentals)**
    * **Thesis:** Cheap stocks are often value traps, but cheap stocks showing simultaneous improvements in profitability, leverage, liquidity, and efficiency outperform strongly.
    * **Primary Signals:** Bottom-quintile valuation ($\text{EV}/\text{OI}$ or $\text{P}/\text{B}$) combined with F-Score $\ge 7$ (out of 9).
    * **Best Regime:** Post-recession recoveries and value rotations.

16. **Working Capital Efficiency Inflection (Cash Conversion Cycle)**
    * **Thesis:** Companies shrinking their Cash Conversion Cycle (faster inventory turns, faster receivables collection) unlock hidden cash flow before it appears in net income.
    * **Primary Signals:** YoY reduction in $\text{CCC} = \text{DIO} + \text{DSO} - \text{DPO}$ alongside stable/growing revenue.
    * **Best Regime:** High-rate environments where working capital financing is expensive.

17. **CapEx-to-Harvest Transition**
    * **Thesis:** Companies finishing a heavy multi-year CapEx investment cycle often see FCF surge as CapEx normalizes while new capacity generates revenue.
    * **Primary Signals:** $\text{CapEx} / \text{Revenue}$ peaking and declining YoY while $\text{OCF}$ and $\text{Revenue}$ continue growing.
    * **Best Regime:** Mid-cycle and rate-stabilization regimes.

---

### D. Valuation & Cash-Flow Multiples

18. **Acquirer's Multiple ($\text{EV} / \text{OI}$)**
    * **Thesis:** Enterprise Value to Operating Income accounts for debt and cash while stripping out tax and non-operating noise, outperforming headline P/E over long horizons.
    * **Primary Signals:** Sector-relative lowest quintile of $\text{EV} / \text{OI}$ (TTM), gated by Stage 1 red-flag exclusions.
    * **Best Regime:** Rising rates, inflationary, and value-led markets.

19. **Free Cash Flow Yield ($\text{FCF} / \text{Market Cap}$)**
    * **Thesis:** High FCF Yield measures true owner earnings and avoids division-by-zero instability in cross-sectional backtests.
    * **Primary Signals:** Top quintile of $\text{FCF Yield}$ (or $\text{FCF} / \text{EV}$), paired with $\text{Interest Coverage} > 3.0\text{x}$.
    * **Best Regime:** High-rate, tight-liquidity regimes.

20. **Operating Cash Flow Valuation for High-CapEx Growers ($\text{P} / \text{OCF}$)**
    * **Thesis:** High-growth businesses reinvesting heavily in growth CapEx look expensive on P/FCF; valuing them on $\text{P}/\text{OCF}$ captures undervalued cash engines.
    * **Primary Signals:** Bottom quartile of $\text{P}/\text{OCF}$ within high-revenue-growth cohorts.
    * **Best Regime:** Low-to-moderate rate bull markets.

21. **GARP (Quality + Growth at a Reasonable Price)**
    * **Thesis:** Combining durable ROIC, double-digit operating income growth, and reasonable $\text{EV}/\text{OI}$ avoids both speculative bubbles and stagnant value traps.
    * **Primary Signals:** Composite rank of $\text{ROIC}$ (top 40%), 3-year $\text{OI}$ CAGR ($> 10\%$), and $\text{EV}/\text{OI}$ (below sector median).
    * **Best Regime:** All-weather core equity strategy.

---

### E. SEC Event-Driven & Corporate Catalysts

22. **Schedule 13D Activist Entry + Value Filter**
    * **Thesis:** Activist investors (filing Schedule 13D in structured XML) catalyze operational turnarounds, asset sales, or board overhauls at undervalued companies.
    * **Primary Signals:** Fresh Schedule 13D filing paired with compressed $\text{EV}/\text{OI}$ and positive $\text{OCF}$.
    * **Best Regime:** Sideways markets and mid-cycle regimes.

23. **Form 8-K Item 5.02 Leadership Pivot ("Change of Course")**
    * **Thesis:** A new external CEO or CFO hired after a period of margin compression often triggers a "kitchen-sink" reset followed by multi-quarter margin recovery.
    * **Primary Signals:** 8-K Item 5.02 (new CEO/CFO) + subsequent 1–2 quarters showing stabilizing gross margins or cost restructuring (Item 2.05).
    * **Best Regime:** Post-drawdown recoveries and idiosyncratic turnarounds.

24. **Form 4 Cluster Insider Buying**
    * **Thesis:** While insiders sell for many reasons, multiple executives/directors buying shares on the open market simultaneously signals strong internal conviction.
    * **Primary Signals:** $\ge 3$ distinct insiders making open-market purchases (Form 4 code `P`) within a 30-day window, filtered for clean balance sheets.
    * **Best Regime:** Market corrections and high-volatility bottoms.

25. **10-K / 10-Q Textual "Signal Diff" (Risk Factor & MD&A Delta)**
    * **Thesis:** Sharp increases in negative/litigation/liquidity language or major structural rewrites in Item 1A (Risk Factors) and Item 7 (MD&A) predict underperformance ("Lazy Prices" effect).
    * **Primary Signals:** Low cosine similarity / high semantic risk delta between consecutive 10-K/10-Q filings (avoid/short high-change negative diffs; long "boring/stable" diffs).
    * **Best Regime:** All-weather alpha source (low correlation to market beta).

26. **Spin-Off & Restructuring Forced-Selling Arbitrage**
    * **Thesis:** Newly spun-off companies (Form 10 / 8-K Item 2.01) face indiscriminate institutional selling in their first 30–90 days because they don't fit the parent's index or mandate.
    * **Primary Signals:** Track post-spin-off equities 30–60 days post-distribution that pass cash-flow quality and leverage gates.
    * **Best Regime:** Bull and sideways markets.

---

### F. Market Structure, Forced Flows & Hybrid Factors

27. **Index Deletion Mean Reversion (Forced-Selling Contrarian)**
    * **Thesis:** Passive ETFs must sell 100% of a stock dropped from the S&P 500 or Russell 1000 regardless of valuation, creating temporary oversold discounts.
    * **Primary Signals:** Index deletion announcement/effective date + Stage 1 & 2 fundamental quality pass (eliminating genuinely broken businesses).
    * **Best Regime:** Non-recessionary markets with normal liquidity.

28. **Post-Earnings Announcement Drift (PEAD) + Cash-Flow Confirmation**
    * **Thesis:** Stocks that beat expectations and gap up tend to drift higher over the next 60–90 days, especially when the beat is backed by real cash flow rather than accounting adjustments.
    * **Primary Signals:** Positive earnings/revenue surprise + positive 3-day post-filing return + $\text{OCF}/\text{Net Income} > 0.8$.
    * **Best Regime:** Trending bull markets.

29. **Value + 12–1 Price Momentum Hybrid**
    * **Thesis:** Pure value buys falling knives; pure momentum buys bubbles. Combining cheap $\text{EV}/\text{OI}$ or $\text{FCF Yield}$ with a filter excluding the bottom 20% of 12–1 month price performers dramatically improves Sharpe ratio.
    * **Primary Signals:** Top quintile composite of $\text{FCF Yield}$ + 12-month return (excluding the most recent 1 month).
    * **Best Regime:** All-weather; reduces value-trap drawdowns.

30. **Quality-Filtered Macro Dip Buying**
    * **Thesis:** During broad index/sector pullbacks (e.g., Fed rate scares), high-quality cash generators get sold alongside weak peers due to ETF correlation.
    * **Primary Signals:** Broad index drawdown $> 5\%$ or sector RSI oversold + top-quartile $\text{ROIC}$, clean 8-K feed, and compressed $\text{EV}/\text{OI}$ vs. 8-quarter median.
    * **Best Regime:** High-volatility pullbacks within structural bull markets.

---

## Part 2: Alternative Ways to Model Market Regimes

To avoid overfitting on a ~14–15 year XBRL dataset (2012–2026), keep regime states **strictly point-in-time** (using publication dates for macro data, e.g., FRED ALFRED) and **coarse** (2 to 4 states per dimension) so every bucket has sufficient sample size.

### 1. Interest Rate & Yield Curve Regimes
Interest rates directly dictate the discount rate applied to future cash flows (duration risk).
* **Rate Direction (Momentum):** 6-month or 12-month change in the **10-Year US Treasury Yield** (`DGS10` rising vs. falling).
  * *Why it matters:* Rising rates punish long-duration growth/high-SBC stocks and favor near-term cash flow ($\text{FCF Yield}$, $\text{EV}/\text{OI}$).
* **Yield Curve Slope:** **10Y minus 2Y Treasury Spread** (`T10Y2Y` positive/steepening vs. inverted).
  * *Why it matters:* Inversions signal tight monetary policy and impending credit stress; steepening from inversion often marks early-cycle recovery.
* **Real Interest Rates:** **10-Year TIPS Yield** (`DFII10` positive/rising vs. negative/falling).
  * *Why it matters:* Real rates measure the true hurdle rate for capital; negative real rates fuel speculative multiples, while high positive real rates reward ROIC and balance-sheet strength.

### 2. Market Liquidity & "Available Cash" Regimes
Asset prices are heavily influenced by the supply of money and deployable cash in the financial system.
* **Central Bank Net Liquidity:**
  $$\text{Net Liquidity} = \text{Fed Balance Sheet (WALCL)} - \text{Treasury General Account (WTREGEN)} - \text{Reverse Repo (RRPONTSYD)}$$
  * *Usage:* Classify into **Expanding Liquidity** (6-month change $> 0$) vs. **Contracting Liquidity** ($< 0$).
* **Broad Money Supply (M2 YoY Growth):** Tracks credit creation and cash sloshing through the economy (`M2SL` YoY % acceleration vs. deceleration).
* **Cash on the Sidelines (Money Market Fund Assets):** Total Money Market Fund assets (`MMMFFAQ027S`) relative to total equity market cap, or YoY inflow velocity. Extremely high cash balances combined with stabilizing rates often act as fuel for equity rallies.
* **Financial Conditions Index (FCI):** **Chicago Fed NFCI** (`NFCI`) or Goldman Sachs FCI. Values $< 0$ indicate looser-than-average financial conditions; values $> 0$ (or rising sharply) indicate tightening liquidity.

### 3. Credit & Risk Appetite Regimes
Credit markets often price fundamental distress before equity markets do.
* **High-Yield Credit Spreads (HY OAS):** ICE BofA US High Yield Option-Adjusted Spread (`BAMLH0A0HYM2`).
  * *States:* **Tight/Tightening** (risk-on, refinancing is easy) vs. **Wide/Widening** (above historical median or 3-month widening $> +75\text{ bps}$ — distress risk spikes, making leverage and interest-coverage screens critical).

### 4. Macro Growth vs. Inflation Quadrants (All-Weather Model)
A classic institutional framework using 2×2 states based on YoY rate-of-change in **Growth** (ISM PMI / Industrial Production / GDP Nowcast) and **Inflation** (CPI / Core PCE):
1. **Goldilocks (Growth Rising, Inflation Falling):** Favors Growth, Operating Leverage, and Momentum.
2. **Reflation (Growth Rising, Inflation Rising):** Favors Value ($\text{EV}/\text{OI}$), Cyclicals, and Gross Margin Pricing Power.
3. **Stagflation (Growth Falling, Inflation Rising):** Favors Cash-Flow Quality, Low Accruals, Energy/Hard Assets, and Low-Variance Margins.
4. **Deflation / Recession (Growth Falling, Inflation Falling):** Favors Balance Sheet Fortresses (Net Cash), High ROIC, and Defensive Quality.

### 5. Market Structure & Technical Regimes
* **4-State Trend × Volatility Grid:**
  * **Trend:** S&P 500 above vs. below its 200-day moving average.
  * **Volatility:** VIX (or 60-day realized volatility) above vs. below its rolling historical median (~18–20).
  * *States:* *Low-Vol Bull*, *High-Vol Bull*, *Low-Vol Bear/Sideways*, *High-Vol Bear*.
* **Market Breadth:** Percentage of S&P 500 stocks trading above their 200-day MA (or Equal-Weight `RSP` vs. Cap-Weight `SPY` relative strength). Narrow breadth favors mega-cap momentum; broadening breadth favors equal-weighted fundamental factor screens.

### 6. Regime-to-Strategy Mapping Matrix

| Market Regime | Strategies That Typically Outperform | Strategies to Avoid / Gate Strictly |
| :--- | :--- | :--- |
| **Rising Rates / Tight Liquidity** | FCF Yield (#19), Acquirer's Multiple (#18), Low Accruals (#1), Anti-SBC (#9), Net Buybacks (#7) | High-SBC Growth, Leveraged Turnarounds, High-CapEx negative-FCF stories |
| **Falling Rates / Expanding Liquidity** | Operating Leverage (#12), P/OCF Growers (#20), De-Leveraging (#11), PEAD (#28) | Deep defensive cash-hoarders (tend to lag beta) |
| **Widening Credit Spreads / High-Vol Bear** | Gross Profitability (#2), Margin Stability (#5), Forensic Exclusions (#6), Insider Clusters (#24) | High-leverage Value Traps, Index Deletions without quality gates |
| **Post-Correction / Early Recovery** | Piotroski F-Score (#15), Leadership Pivots (#23), Macro Dip Quality (#30), Activist 13D (#22) | Pure 12–1 Momentum (suffers "momentum crashes" at turning points) |

---

## Part 3: Backtesting Guardrails for Your Pipeline

To ensure any discovered alpha is real and not a data artifact:
1. **Strict Point-in-Time (`ASOF JOIN`):** Join XBRL facts by `filed_date` / `accepted_datetime` (never `period_end_date`) and macro series by FRED release date.
2. **Survivorship-Bias Free:** Key issuers by **SEC CIK** (including delisted/bankrupt companies) paired with delisted-inclusive EOD prices.
3. **Out-of-Sample Discipline:** Discover and tune factor weights on **2012–2020**; validate untouched on **2021–2026** (which naturally stress-tests across the 2021 boom, 2022 rate-hike bear, and 2023–2026 cycles).
4. **Transaction & Tax Friction:** Model realistic slippage and EOD execution (e.g., trading at the close of `filed_date + 1 trading day`) and prefer quarterly/semi-annual rebalancing to keep turnover and tax drag low.