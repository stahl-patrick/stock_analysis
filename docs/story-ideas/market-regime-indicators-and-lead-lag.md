# Blog Series: Market-Regime Indicators — Do They Actually Work?

## Series Thesis

> **Core question:** *What is the best technical indicator for identifying the market regime,
> does it actually add value to stock trading by selecting between different strategies based
> on the regime, and does that edge hold across different averages, market-cap segments, and
> global geographies?*

### Planned 4-Part Series

| Part | Working Title | Core Question | Status |
|---|---|---|---|
| **Part 1** | *Why Regime Soft-Switching Works (and Why Selling Everything to Cash Fails)* | Using a single S&P 500 ETF (`IVV`, 2008–2026), why does hoarding new monthly cash in downtrends beat plain DCA while selling everything to cash destroys ~$370k–$395k — and do macro indicators like inflation, credit spreads, and Fed liquidity lead regime turns? | Data complete (`2008–2026`) |
| **Part 2** | *SMA vs. EMA vs. Logarithmic Moving Averages: What Problem Does Each Solve — and Do They Actually Work?* | Comparing `SMA`, `EMA`, `LogMA`, dual-MA crossovers, and `TSMOM` across 50/100/150/200-day durations: what mathematical flaw is each designed to fix, how much bottom lag does each actually save, and does the formula matter more than the window length? | Data complete (`2008–2026`) |
| **Part 3** | *Beyond the S&P 500: Does Regime Timing Hold Across Nasdaq-100, Small Caps, US Sectors, EMEA, APAC, and BRICS?* | Testing whether the same regime assumptions hold across 23 ETFs covering US size (`QQQ`, `MDY`, `IWM`), all 9 US sectors (`XLK`–`XLB`), EMEA (`EFA`, `VGK`, `EZU`), APAC (`EWJ`, `EWY`, `EWT`), and EM/BRICS (`EEM`, `FXI`, `EWZ`, `INDA`) — plus global regime synchronization, contagion, and US-close spillover. | Data complete (`2008–2026`, 23 ETFs) |
| **Part 4** | *Can You Actually Time T-Bills? Composite Regime Health & Separating Downturn Exits From Bottom Re-Entries* | Building a zero-fitted-weight 0–4 Composite Regime Health Score (US Trend + Global Breadth + Credit + Inflation) and testing asymmetric Exit vs. Re-Entry rules across Lump-Sum and Monthly DCA (`2008–2026`, 10 bps slippage). | Data complete (`2008–2026`) |

### Short answer (from Parts 1 & 2)
1. **Best technical indicator:** The **200-trading-day trend family** (`IVV > SMA_200`,
   `LogMA_200`, `EMA_200`, or `SMA_50 > SMA_200`) with a short confirmation filter (5–10
   sessions) is the strongest low-whipsaw regime boundary across **19 years (2008–2026)**.
   Window length (50 vs. 200) matters far more than the averaging formula (SMA vs. EMA vs.
   LogMA).
2. **Does regime-based strategy selection add value?** **Yes — via soft switching, NOT via
   hard liquidation to cash.** Even on plain `IVV` alone (`$1,000/mo` DCA, `2008–2026`),
   hoarding new cash when `below_ma200` and deploying when `above_ma200` beat plain DCA
   (`$956,789` vs. `$942,704`), whereas selling all holdings to cash on `below_ma200` fell to
   `$547,619–$572,981`. (In private multi-strategy simulations, redirecting new cash between
   two complementary equity styles — momentum/value in uptrends, defensive quality in
   downtrends — amplified that advantage further; see
   [../strategies/regime-strategy-switching.md](../strategies/regime-strategy-switching.md).)
3. **Other high-value ways to use regime shifts:**
   - **Macro-guided opportunistic deployment:** Accelerating CPI (`r = -0.38` to `-0.40` across
     *both* decades) warns of 6-month headwinds, while peaking/compressing Baa credit spreads
     (`-10` to `-15 bps` median before recoveries) and falling 10Y yields (`-17 bps` median at
     `t - 21d`) signal early bottoming.
   - **Risk-budget / volatility targeting:** On `IVV` lump-sum over 2008–2026, `MA200` cut max
     drawdown from `-53.0%` to `-34.0%` and raised Return/Vol from `0.53` to `0.65`.

---

## Study scope & provenance

- **Full benchmark + macro horizon:** **2008-01-02 to 2026-12-10** (4,765 post-warmup trading
  sessions, ~19 years), splicing `IVV` from `stooq` (`2007-01-03..2015-12-31`, ratio-aligned
  to `alpaca_sip` `all` dividend base at the `2015-12-31 → 2016-01-04` boundary, scale factor
  `0.945240`) with `alpaca_sip` `all` (`2016-01-04..2026-12-10`), joined to cached
  point-in-time FRED/ALFRED series in `data/raw/fred/` (`WALCL`, `WTREGEN`, `RRPONTSYD`,
  `DGS10`, `DFII10`, `T10Y2Y`, `BAA10Y`, `VIXCLS`, `CFNAI`, `INDPRO`, `CPIAUCSL`).
- **Causality:** Every indicator and predictor is strictly backward-looking (`available_date <=
  observation_date`), and all portfolio decisions use strictly lagged `t - 1` regime states.

---

## Post 1 — Why Regime Soft-Switching Works (and Why Selling Everything to Cash Fails)

### Public-ETF analog experiment (`$1,000/month` DCA on `IVV`, `2008-01-02` → `2026-12-10`, `$228,000` invested)

Uses a single S&P 500 ETF (`IVV`) so the post stays 100% transparent without exposing any
proprietary stock-picking strategies (`t - 1` `SMA_200`, 10-day confirmation):

| Strategy | Ending Value (0% Cash) | Ending Value (2Y Treasury Yield on Cash) | Max Drawdown | Avg Cash % |
|---|---:|---:|---:|---:|
| **1. Plain Monthly DCA (Buy & Hold `IVV`)** | `$942,704` | `$942,704` | `-33.7%` | `0.0%` |
| **2. Hoard Cash when `below_ma200`, Buy `IVV` when `above_ma200` *(never sell)*** | **`$954,790`** | **`$956,789`** | `-33.7%` | `6.5%` |
| **3. Hoard Cash when `below_ma200`, Deploy Early on Credit-Spread Compression or `above_ma200`** | `$951,914` | `$952,296` | `-33.7%` | `1.8%` |
| **4. Contrarian 80/20 Reserve (deploy on bear dip / credit turn)** | `$932,420` | `$934,024` | `-33.5%` | `1.5%` |
| **5. Classic Hard Switch (Sell all `IVV` to cash when `below_ma200`, buy back when `above_ma200`)** | `$547,619` | `$572,981` | `-32.2%` | `21.6%` |

### Post 1 narrative beats
1. **Why "Sell to Cash" fails regular investors (#5 vs. #1):** Liquidating existing shares on
   `below_ma200` lost `~$370k–$395k` over 19 years for almost no DCA drawdown relief (`-32.2%`
   vs. `-33.7%`). Because `MA200` lags bottoms by ~2 months (`+39%` off 2009, `+34.5%` off
   2020), you repeatedly sell *after* the drop and buy back *after* the V-shaped rebound.
2. **Why "Hoard & Deploy" soft switching works (#2 vs. #1):** Leaving existing shares alone
   preserves compounding; redirecting only *new* monthly cash pauses buying into falling knives
   (like 2008 and 2022) and deploys the war chest once the uptrend confirms (`+$12k–$14k` over
   plain DCA).
3. **The two-sleeve takeaway:** If merely parking new cash during `below_ma200` beats plain
   DCA, redirecting new cash into a *defensive* asset/style (instead of idle cash) keeps 100%
   of capital compounding.
4. **Macro lead-lag context:** Include the two-decade macro table below to show what actually
   leads regime turns (accelerating CPI, credit-spread compression, falling 10Y yields) vs.
   what was mostly a 2020 QE artifact (short-term 63d Fed Net Liquidity).

---

## Post 2 — SMA vs. EMA vs. Logarithmic Moving Averages: What Problem Does Each Solve?

### What each function is designed to fix
- **Simple Moving Average (`SMA_50 / 100 / 150 / 200`):** Equal weight on every day in the
  window. Easy to interpret, but suffers from *drop-off lag* (an old crash bar from 200 days
  ago has the same weight as yesterday) and reacts slowly to V-shaped turns.
- **Exponential Moving Average (`EMA_50 / 100 / 200`):** Exponentially decays older prices so
  recent sessions dominate. Designed to cut bottom/top lag without shortening the nominal
  window — *did* cut 2020 COVID lag by 18 trading days (`26d` vs. `44d`), at the cost of more
  raw crossings (`138` vs. `98`).
- **Logarithmic / Geometric Moving Average (`LogMA_50 / 100 / 200`):** `exp(mean(ln(close)))`.
  Designed to fix arithmetic asymmetry (`+50%` and `-33%` are equal in log space) so high
  price levels don't disproportionately pull the average upward. In practice, it closely
  tracked `SMA_200` while trimming confirmed switches (`19` vs. `21`) and slightly reducing lag.
- **Dual-MA Crossovers (`SMA_50 > SMA_200`, `EMA_50 > EMA_200`):** Designed to eliminate
  single-bar whipsaws by smoothing price first. Achieved the fewest switches of all (`17` in
  19 years, `<1/yr`) and the widest ON-vs-OFF forward-return spread (`+3.30%` vs. `+2.18%`),
  at the cost of `~72–76d` lag at bottoms.
- **Time-Series Momentum (`TSMOM_126d / 252d`):** Compares today's close directly to `N` days
  ago (`close / close[t-N] - 1 > 0`), avoiding an average entirely — simple, but sensitive to
  where the market stood exactly `N` days earlier ("base effect").

### 19-year trend indicator comparison (`2008-01-02` to `2026-12-10`)

Across all four major market bottoms since 2008 (**2009 GFC**, **2011 Euro/debt-ceiling**,
**2020 COVID**, **2022 bear**), actual bottom lag averaged **~39 trading days (~2 months)**
for `SMA_200`:

| Indicator (`IVV`) | ON % | Raw Sw | Confirmed (`c10`) | Fwd 63d ON | Fwd 63d OFF | 2009 GFC Bottom (`2009-03-09`) | 2011 Bottom (`2011-10-03`) | 2020 COVID Bottom (`2020-03-23`) | 2022 Bottom (`2022-10-12`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `EMA_50` | 72.2% | 344 | 50 | `+2.89%` | `+3.43%` | 7d (`+17.3%`) | 5d (`+8.8%`) | 15d (`+27.5%`) | 9d (`+8.0%`) |
| `SMA_50` | 69.9% | 330 | 58 | `+2.76%` | `+3.70%` | 10d (`+21.8%`) | 5d (`+8.8%`) | 18d (`+28.8%`) | 12d (`+9.1%`) |
| `EMA_100` | 76.7% | 198 | 38 | `+3.05%` | `+2.98%` | 23d (`+26.1%`) | 9d (`+11.5%`) | 26d (`+31.7%`) | 21d (`+10.7%`) |
| `SMA_100` | 75.3% | 180 | 36 | `+3.04%` | `+3.03%` | 18d (`+22.6%`) | 14d (`+12.8%`) | 41d (`+33.4%`) | 12d (`+9.1%`) |
| `EMA_200` | 79.9% | 138 | 21 | `+3.05%` | `+3.01%` | 58d (`+39.4%`) | 14d (`+12.8%`) | 26d (`+31.7%`) | 29d (`+12.2%`) |
| **`LogMA_200`** | 78.5% | 102 | **19** | **`+3.17%`** | `+2.54%` | 57d (`+36.1%`) | 18d (`+17.1%`) | 41d (`+33.4%`) | 30d (`+12.9%`) |
| **`SMA_200`** | 78.2% | 98 | 21 | **`+3.15%`** | `+2.65%` | 58d (`+39.4%`) | 18d (`+17.1%`) | 44d (`+34.5%`) | 34d (`+14.3%`) |
| **`SMA_50 > SMA_200`** | 77.1% | **17** | **17** | **`+3.30%`** | `+2.18%` | 74d (`+31.5%`) | 76d (`+20.5%`) | 0d *(never crossed)* | 72d (`+14.1%`) |
| `EMA_50 > EMA_200` | 80.3% | 22 | 20 | `+3.13%` | `+2.66%` | 108d (`+46.7%`) | 59d (`+15.8%`) | 54d (`+44.2%`) | 82d (`+14.8%`) |
| `TSMOM_126d` | 75.9% | 122 | 22 | `+3.06%` | `+2.98%` | 36d (`+28.5%`) | 70d (`+18.6%`) | 50d (`+40.3%`) | 21d (`+10.7%`) |
| `TSMOM_252d` | 82.1% | 70 | 10 | `+3.19%` | `+2.35%` | 148d (`+55.6%`) | 1d (`+2.1%`) | 18d (`+28.8%`) | 135d (`+16.7%`) |

### Key takeaways on moving-average variants
- **2008 changes the forward-return picture:** In 2017–2026 alone (no grinding 18-month credit
  bear market), forward 63-day returns were higher when `OFF` (`+6.0%`) than `ON` (`+3.3%`).
  Over the full 19 years including 2008, **`SMA_200`, `LogMA_200`, and `SMA_50 > SMA_200` all
  deliver higher forward 63-day returns when `ON` (`+3.15%` to `+3.30%`) than when `OFF`
  (`+2.18%` to `+2.65%`)**.
- **Risk-reduction vs. CAGR trade-off on `IVV` alone (`2008–2026`, 1-day lag, 0% cash yield):**
  - `BuyHold_IVV`: `10.37%` CAGR, `19.57%` vol, **`-53.0%` MaxDD**, `0.53` Return/Vol.
  - `SMA_200_c10` (to 0% cash): `8.69%` CAGR, `13.44%` vol, **`-34.0%` MaxDD**, **`0.65`** Return/Vol.
  - `SMA_50_c10` (to 0% cash): `8.27%` CAGR, `12.04%` vol, **`-31.6%` MaxDD**, **`0.69`** Return/Vol.
  - Going to cash protects against 2008-style crashes at the cost of ~1.7% CAGR; **soft-switching
    between `qvm@v2` and `quality@v2`** preserves full equity compounding while still tilting
    defensive during downturns.
- **`LogMA_200`** (geometric mean) matched `SMA_200` to the dollar in portfolio simulations
  while cutting switches from 21 to 19 over 19 years. **`EMA_200`** reacted faster in 2011,
  2020, and 2022 (`14d`, `26d`, `29d`), while **`SMA_50 > SMA_200`** had the fewest switches
  of all (`17` in 19 years, <1/year) and the widest ON-vs-OFF forward-return spread.

---

## 2. Do macro and liquidity indicators lead regime changes? (Two-decade check)

Splitting the 19-year sample into **Decade 1 (`2008–2016`)** and **Decade 2 (`2017–2026`)**
separates durable relationships from 2020–2022 QE/COVID artifacts:

| Predictor (at time `t`) | Full 19y `r(Ret +63d)` | Full 19y `r(Ret +126d)` | Full 19y `r(ΔMA200 +63d)` | `2008–2016` `r(Ret +126d)` | `2017–2026` `r(Ret +126d)` |
|---|---:|---:|---:|---:|---:|
| **CPI YoY 6m change (inflation)** | **`-0.287`** | **`-0.377`** | **`-0.394`** | **`-0.383`** | **`-0.400`** |
| **VIX level (`vix_close`)** | `+0.124` | `+0.194` | **`+0.435`** | `+0.132` | `+0.360` |
| **Baa Credit Spread vs. 3y median** | `-0.052` | `+0.019` | **`+0.365`** | `-0.042` | `+0.430` |
| **Fed Net Liquidity 126d % change** | `-0.006` | `+0.151` | **`+0.219`** | `+0.124` | `+0.353` |
| Fed Net Liquidity 63d % change | `-0.138` | `-0.004` | `+0.025` | `-0.098` | `+0.333` |
| 10Y Treasury Yield 63d change | `-0.075` | `-0.122` | `-0.160` | `-0.081` | `-0.227` |
| CFNAI 3m avg (growth) | `-0.091` | `-0.184` | `-0.118` | `-0.359` | `-0.182` |
| Yield Curve 10Y–2Y (`t10y2y`) | `-0.052` | `-0.098` | `-0.036` | `+0.058` | `-0.060` |

### 19-year event study around confirmed `SMA_200` transitions (`c10`)

Across **21 confirmed transitions** in `2008–2026` (**11 Bear → Bull recoveries**: `2009-06-12`,
`2010-09-24`, `2012-01-06`, `2015-11-04`, `2016-03-24`, `2019-02-26`, `2020-06-08`,
`2022-03-31`, `2023-02-02`, `2025-05-23`, `2026-04-21`; **10 Bull → Bear breakdowns**:
`2010-06-11`, `2011-08-15`, `2015-09-02`, `2016-01-14`, `2018-11-05`, `2020-03-18`,
`2022-03-03`, `2022-04-25`, `2025-03-21`, `2026-04-02`):

**Before Bear → Bull recoveries (`n = 11`, mean / median):**

| Indicator | `t - 63d` | `t - 21d` (1 month before) | `t - 5d` | `t = 0` |
|---|---:|---:|---:|---:|
| Fed Net Liquidity 63d % change | `-1.25 / +0.28` | `+5.21 / -0.47` | `+5.81 / +1.15` | `+4.97 / +0.52` |
| Fed Net Liquidity 126d % change | `+9.60 / -0.27` | `+4.02 / -0.58` | `+4.87 / +0.46` | `+3.76 / -0.70` |
| **Baa Credit Spread 21d change** | `+0.17 / +0.06` | `-0.01 / +0.11` | **`-0.18 / -0.10`** | **`-0.25 / -0.15`** |
| Baa Credit Spread vs. 3y median | `+0.45 / +0.08` | `+0.54 / +0.14` | `+0.32 / +0.08` | `+0.26 / +0.07` |
| **VIX** | `26.8 / 20.8` | `25.9 / 26.7` | **`20.2 / 18.7`** | `20.3 / 20.6` |
| **10Y Treasury Yield 63d change** | `-0.07 / +0.05` | **`-0.18 / -0.17`** | **`-0.07 / -0.18`** | `+0.02 / 0.00` |

**Before Bull → Bear breakdowns (`n = 10`, mean / median):**

| Indicator | `t - 63d` | `t - 21d` (1 month before) | `t - 5d` | `t = 0` |
|---|---:|---:|---:|---:|
| Fed Net Liquidity 63d % change | `+1.15 / +0.36` | `+0.25 / +0.21` | `+0.95 / +1.94` | `+1.23 / +2.10` |
| **Baa Credit Spread 21d change** | `0.00 / 0.00` | `+0.04 / +0.04` | **`+0.25 / +0.19`** | **`+0.37 / +0.25`** |
| Baa Credit Spread vs. 3y median | `-0.19 / -0.36` | `-0.10 / -0.18` | `+0.14 / -0.01` | `+0.28 / +0.05` |
| **VIX** | `18.4 / 16.7` | `19.1 / 20.3` | **`31.9 / 28.9`** | `30.8 / 26.6` |
| 10Y Treasury Yield 63d change | `+0.07 / +0.08` | `+0.05 / +0.02` | `-0.03 / +0.08` | `-0.03 / 0.00` |

### Story angles (what survived the 19-year stress test)
1. **Accelerating inflation is the single most consistent 6-month macro headwind:** `CPI YoY 6m
   change` correlated `-0.383` in `2008–2016` and `-0.400` in `2017–2026` with forward 6-month
   `IVV` returns (`-0.377` full 19y).
2. **Credit spread compression + falling yields consistently precede recoveries:** Across all
   11 recoveries, *both* mean and median Baa spreads rolled over (`-10` to `-15 bps`) and 10Y
   yields fell (`-17 bps` median at `t - 21d`) before `IVV` reclaimed `MA200`.
3. **Fed Net Liquidity is real at 6-month horizons (`+0.124` in 2008–2016, `+0.353` in
   2017–2026), but the short-term 63d signal was dominated by QE extremes:** In 2008–2009, the
   Fed expanded its balance sheet *while* equities were still falling, so short-horizon 63d
   liquidity had a negative correlation in Decade 1 (`-0.098`) and a near-zero median (`-0.47%`)
   at `t - 21d` across all 11 recoveries. Checking medians and two decades prevents overfitting
   to the 2020 COVID QE surge.

---

## Post 3 — Beyond the S&P 500: Size, US Sectors, and Global Geographies (`2008–2026`)

Tested **23 ETFs** across 5 buckets by splicing Stooq (`2007–2015`, from `data/raw/d_us_txt.zip`)
onto `alpaca_sip` `all`-adjusted daily bars (`2016-01-04` to `2026-12-10`) using exact
overlap-date ratio scaling (`INDA` starts in 2013 after its 2012 launch; all other 22 ETFs
span `2008-01-02` to `2026-12-10`). All DCA runs invest `$1,000/month`, earn the FRED 2Y
Treasury yield (`DGS10 - T10Y2Y`) on idle cash, and use strictly lagged `t - 1` signals with
10-day confirmation (`5d` for `SMA_50 > SMA_200`).

### 3A. Monthly `$1,000` DCA comparison & cross-market `IVV > MA200` test

| Group | ETF | Name | Plain DCA | Soft DCA (Own `SMA_200`) | Soft % (Own) | **Soft % (`IVV` `MA200`)** | Hard DCA (Own `SMA_200`) | Hard % | Plain MaxDD | Hard MaxDD | Own Sw |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| US Size | `IVV` | S&P 500 | `$942,725` | `$956,810` | `+1.5%` | **`+1.9%`** | `$572,956` | `-39.2%` | `-33.7%` | `-32.2%` | 22 |
| US Size | `QQQ` | Nasdaq-100 | `$1,588,878` | `$1,558,392` | `-1.9%` | **`+0.4%`** | `$1,018,988` | `-35.9%` | `-34.1%` | `-28.3%` | 25 |
| US Size | `MDY` | S&P 400 Mid-Cap | `$675,782` | `$663,753` | `-1.8%` | **`+1.1%`** | `$467,064` | `-30.9%` | `-42.0%` | `-22.2%` | 25 |
| US Size | `IWM` | Russell 2000 Small | `$614,968` | `$601,035` | `-2.3%` | **`+1.1%`** | `$367,034` | `-40.3%` | `-40.8%` | `-34.6%` | 33 |
| EMEA/Dev | `EFA` | Developed ex-US | `$472,032` | `$470,157` | `-0.4%` | **`+0.8%`** | `$424,854` | `-10.0%` | `-33.3%` | `-18.1%` | 25 |
| EMEA/Dev | `VGK` | Europe | `$486,119` | `$485,339` | `-0.2%` | **`+1.3%`** | `$405,234` | `-16.6%` | `-36.5%` | `-19.7%` | 31 |
| EMEA/Dev | `EZU` | Eurozone | `$473,446` | `$470,152` | `-0.7%` | **`+0.9%`** | `$406,550` | `-14.1%` | `-38.0%` | `-24.4%` | 33 |
| APAC | `EWJ` | Japan | `$470,715` | `$469,372` | `-0.3%` | **`+0.7%`** | `$359,020` | `-23.7%` | `-29.5%` | `-16.2%` | 39 |
| APAC | `EWY` | South Korea | `$659,066` | `$652,250` | `-1.0%` | `0.0%` | `$537,197` | `-18.5%` | `-46.5%` | `-39.5%` | 29 |
| APAC | `EWT` | Taiwan | `$913,836` | `$891,811` | `-2.4%` | **`+1.0%`** | `$712,367` | `-22.0%` | `-37.4%` | `-36.6%` | 37 |
| EM/BRICS | `EEM` | Emerging Markets | `$385,552` | `$378,760` | `-1.8%` | `-0.5%` | `$288,844` | `-25.1%` | `-44.2%` | `-35.3%` | 37 |
| EM/BRICS | `FXI` | China Large-Cap | `$236,940` | `$235,743` | `-0.5%` | `-1.3%` | **`$252,999`** | **`+6.8%`** | `-56.4%` | `-38.9%` | 37 |
| EM/BRICS | `EWZ` | Brazil | `$274,569` | `$266,299` | `-3.0%` | `-1.3%` | `$249,708` | `-9.1%` | `-56.5%` | `-34.4%` | 33 |
| EM/BRICS | `INDA` | India *(2013–2026)* | `$262,752` | `$257,115` | `-2.1%` | `0.0%` | `$217,381` | `-17.3%` | `-41.5%` | `-17.4%` | 26 |
| US Sector | `XLK` | Technology | `$1,783,472` | `$1,788,637` | `+0.3%` | **`+0.5%`** | `$1,021,838` | `-42.7%` | `-32.7%` | `-30.9%` | 23 |
| US Sector | `XLF` | Financials | `$674,539` | `$679,481` | `+0.7%` | **`+2.6%`** | `$375,031` | `-44.4%` | `-47.5%` | `-31.9%` | 28 |
| US Sector | `XLE` | Energy | `$595,750` | `$584,352` | `-1.9%` | **`+0.4%`** | `$514,069` | `-13.7%` | `-62.6%` | `-32.0%` | 32 |
| US Sector | `XLV` | Health Care | `$826,827` | `$835,854` | `+1.1%` | **`+2.3%`** | `$447,387` | `-45.9%` | `-28.0%` | `-27.9%` | 26 |
| US Sector | `XLI` | Industrials | `$837,737` | `$850,044` | `+1.5%` | **`+2.4%`** | `$518,176` | `-38.1%` | `-42.1%` | `-22.5%` | 29 |
| US Sector | `XLY` | Consumer Disc. | `$904,329` | `$908,911` | `+0.5%` | **`+1.2%`** | `$546,094` | `-39.6%` | `-38.3%` | `-27.6%` | 26 |
| US Sector | `XLP` | Consumer Staples | `$605,251` | `$599,065` | `-1.0%` | **`+1.4%`** | `$315,070` | `-47.9%` | `-24.2%` | `-24.2%` | 34 |
| US Sector | `XLU` | Utilities | `$593,303` | `$589,431` | `-0.7%` | **`+2.3%`** | `$420,890` | `-29.1%` | `-35.9%` | `-35.8%` | 25 |
| US Sector | `XLB` | Materials | `$570,309` | `$556,895` | `-2.4%` | **`+0.8%`** | `$393,803` | `-30.9%` | `-37.7%` | `-23.0%` | 30 |

### 3B. Lump-sum `MA200` protection vs. Buy & Hold (where hard trend-following *does* win)

| Group | ETF | Buy & Hold CAGR / MaxDD | `SMA_200` Hard CAGR / MaxDD | Return/Vol (`BH → MA200`) | Best Own-MA Formula (Soft DCA) |
|---|---|---:|---:|---:|---|
| US Size | `IVV` | `10.4%` / `-53.0%` | `9.1%` / `-34.0%` | `0.53 → 0.68` | `50>200` (`+1.6%`) |
| US Size | `QQQ` | `15.2%` / `-49.4%` | `12.4%` / `-28.6%` | `0.68 → 0.72` | `SMA_50` (`-0.2%`) |
| EMEA/Dev | `EFA` | `3.7%` / `-59.6%` | **`5.0%`** / **`-25.5%`** | `0.17 → 0.38` | `SMA_50` (`+0.2%`) |
| EMEA/Dev | `VGK` | `3.4%` / `-64.2%` | **`3.9%`** / **`-32.6%`** | `0.14 → 0.27` | `SMA_50` (`+1.1%`) |
| EMEA/Dev | `EZU` | `2.5%` / `-65.9%` | **`3.4%`** / **`-37.2%`** | `0.10 → 0.22` | `50>200` (`+0.5%`) |
| APAC | `EWY` | `5.9%` / `-70.0%` | **`6.2%`** / **`-45.1%`** | `0.18 → 0.28` | `SMA_50` (`+0.3%`) |
| EM/BRICS | `FXI` | `-1.2%` / `-67.2%` | **`-0.3%`** / **`-51.6%`** | `-0.04 → -0.02` | `LogMA_200` (`-0.2%`) |
| EM/BRICS | `EWZ` | `-1.7%` / `-80.0%` | **`+1.4%`** / **`-49.4%`** | `-0.04 → +0.06` | `SMA_50` (`-2.1%`) |
| US Sector | `XLK` | `15.1%` / `-49.6%` | `12.3%` / `-31.1%` | `0.63 → 0.67` | `LogMA_200` (`+2.1%`) |
| US Sector | `XLF` | `5.3%` / `-79.2%` | **`6.1%`** / **`-35.9%`** | `0.17 → 0.38` | `50>200` (`+1.8%`) |
| US Sector | `XLE` | `5.2%` / `-71.5%` | `4.8%` / **`-39.3%`** | `0.17 → 0.25` | `50>200` (`-0.8%`) |
| US Sector | `XLI` | `9.5%` / `-61.3%` | `7.6%` / **`-28.1%`** | `0.44 → 0.53` | `50>200` (`+4.2%`) |
| US Sector | `XLY` | `12.0%` / `-52.2%` | `10.2%` / **`-25.1%`** | `0.53 → 0.67` | `LogMA_200` (`+2.3%`) |

### 3C. Do US macro indicators lead non-US & sector regimes? (`2008–2026`)

| Group | ETF | `CPI 6m → Fwd 126d` | `Fed Liq 126d → Fwd 126d` | `Baa vs Med → ΔMA63` | `VIX → ΔMA63` | `10Y 63d → Fwd 126d` |
|---|---|---:|---:|---:|---:|---:|
| US Size | `IVV` | `-0.377` | `+0.151` | `+0.365` | `+0.435` | `-0.122` |
| US Size | `QQQ` | `-0.394` | `+0.277` | `+0.361` | `+0.417` | `-0.198` |
| US Size | `IWM` | `-0.326` | `+0.226` | `+0.333` | `+0.393` | `-0.167` |
| EMEA/Dev | `EFA` / `VGK` / `EZU` | **`-0.405` / `-0.389` / `-0.405`** | `+0.214` / `+0.192` / `+0.175` | `+0.386` / `+0.354` / `+0.355` | `+0.445` / `+0.406` / `+0.418` | `-0.039` / `+0.003` / `+0.016` |
| APAC | `EWJ` / `EWY` / `EWT` | `-0.380` / `-0.279` / `-0.289` | `+0.157` / `+0.269` / **`+0.306`** | `+0.327` / `+0.376` / `+0.368` | `+0.381` / `+0.417` / `+0.398` | `-0.130` / `-0.126` / `-0.184` |
| EM/BRICS | `EEM` / `FXI` / `EWZ` / `INDA` | `-0.345` / `-0.281` / `-0.243` / `-0.122` | **`+0.401` / `+0.395` / `+0.328` / `+0.523`** | `+0.414` / `+0.328` / `+0.319` / `+0.369` | `+0.447` / `+0.344` / `+0.345` / `+0.332` | `-0.185` / `-0.227` / `-0.141` / `-0.005` |
| US Sectors (cyclical) | `XLF` / `XLY` / `XLK` / `XLI` / `XLB` | **`-0.398` / `-0.390` / `-0.340` / `-0.329` / `-0.290`** | `+0.197` / `+0.277` / `+0.207` / `+0.128` / **`+0.297`** | `+0.342`–`+0.377` | `+0.323`–`+0.431` | `-0.058` to `-0.206` |
| US Sectors (inflation-immune) | **`XLE` (Energy) / `XLU` (Utilities)** | **`-0.001` / `-0.025`** | `+0.062` / `-0.022` | `+0.240` / `+0.178` | `+0.314` / `+0.238` | `-0.041` / `+0.042` |

### Five Post 3 headline discoveries
1. **Use the *broad market* (`IVV > MA200`), not each ETF's noisy own `MA200`:** Timing each
   ETF with its own `SMA_200` beat Plain DCA on only **6 of 23 ETFs** (because small caps,
   sectors, and foreign ETFs trigger 28–39 whipsaws vs. `IVV`'s 22). Timing those *exact same*
   ETFs with **`IVV > MA200`** beat Plain DCA on **18 of 23 ETFs — including ALL 9 US sectors
   (`XLF +2.6%`, `XLI +2.4%`, `XLV +2.3%`, `XLU +2.3%`, `XLP +1.4%`, `XLY +1.2%`), `QQQ`,
   `MDY`, `IWM`, Europe (`VGK +1.3%`), and APAC (`EWT +1.0%`)!** Only EM/BRICS (`EEM`, `FXI`,
   `EWZ`) stayed negative.
2. **Hard trend-following *does* beat Buy & Hold — in chronic sideways/crash markets:** On
   secular US winners (`IVV`, `QQQ`, `XLK`), hard-switching to cash destroyed DCA wealth
   (`-36%` to `-46%`). On multi-year bear/sideways markets, `MA200` hard switching **raised
   lump-sum CAGR *and* slashed MaxDD by 30–43 percentage points**: Europe (`EFA`: `3.7% →
   5.0%`, DD `-59.6% → -25.5%`; `VGK`: `3.4% → 3.9%`; `EZU`: `2.5% → 3.4%`), Brazil (`EWZ`:
   `-1.7% → +1.4%`, DD `-80% → -49%`), China (`FXI`: DCA **`+6.8%`** — the *only* ETF where
   hard DCA beat Plain DCA!), and US Financials (`XLF`: `5.3% → 6.1%`, DD `-79.2% → -35.9%`).
3. **US Fed Net Liquidity leads Emerging Markets & BRICS *more* strongly than the S&P 500:**
   Over 19 years, 6-month US Fed Net Liquidity correlated **`+0.401` (`EEM`), `+0.395`
   (`FXI`), `+0.328` (`EWZ`), and `+0.523` (`INDA`)** with forward 6-month returns — 2.5–3×
   stronger than on `IVV` (`+0.151`) — reflecting the global USD liquidity cycle.
4. **US inflation (`CPI 6m`) is a global equity headwind — except for Energy and Utilities:**
   Accelerating US CPI correlated `-0.33` to `-0.41` across US growth/cyclicals, Europe
   (`EFA`/`EZU` `-0.405`), Japan (`-0.380`), and EM (`-0.345`), while **Energy (`XLE`:
   `-0.001`) and Utilities (`XLU`: `-0.025`)** were completely immune.
5. **Logarithmic `MA200` shines on high-growth compounders:** `LogMA_200` beat `SMA_200` on
   `XLK` (`+2.1%` vs. `+0.3%`) and `XLY` (`+2.3%` vs. `+0.5%`), where multi-fold compounding
   makes arithmetic averages over-weight high price levels.

### 3D. Global regime synchronization, asymmetric contagion & "canary in the coal mine" (`2008–2026`, `4,765` sessions)

- **Test setup:** Aligned 11 ETFs (`IVV`, `QQQ`, `IWM`, `EFA`, `VGK`, `EWJ`, `EWY`, `EWT`,
  `EEM`, `FXI`, `EWZ`) from `2008-01-02` to `2026-12-10` using confirmed `SMA_200` (`c10`) for
  contagion probabilities and raw `SMA_200` crossings within `[-90d, +90d]` around each of the
  10 confirmed US breakdowns and 11 US recoveries.

| Market (`ETF`) | Sync w/ `IVV` | **P(Market Bear \| US Bear)** | **P(US Bear \| Market Bear)** | Asymmetry | Breakdown Lead vs. `IVV` | Recovery Lead vs. `IVV` |
|---|---:|---:|---:|---:|---:|---:|
| Japan (`EWJ`) | `81.0%` | **`93.9%`** | `53.5%` | `+40.4 pp` | `-11.0d` (`67%` led) | `+0.5d` |
| Europe (`VGK`) | `81.7%` | **`90.4%`** | `54.7%` | `+35.7 pp` | `-4.5d` (`70%` led) | `-2.0d` (`64%` led) |
| South Korea (`EWY`) | `75.7%` | **`90.3%`** | `46.9%` | `+43.4 pp` | `+2.0d` | `-1.0d` |
| US Small Caps (`IWM`) | `87.4%` | **`90.3%`** | `65.1%` | `+25.2 pp` | `-4.0d` (`70%` led) | `0.0d` |
| Dev ex-US (`EFA`) | `85.2%` | **`89.9%`** | `60.6%` | `+29.3 pp` | `-8.0d` (`78%` led) | `-4.5d` |
| China (`FXI`) | `67.6%` | **`88.4%`** | `39.0%` | `+49.3 pp` | **`-20.0d`** (`71%` led) | `-4.5d` |
| Emerging Markets (`EEM`) | `76.3%` | **`83.1%`** | `47.2%` | `+35.9 pp` | `0.0d` | **`-9.0d`** (`67%` led) |

- **Global Regime Breadth (`%` of 7 non-US regions `VGK, EWJ, EWY, EWT, EEM, FXI, EWZ` above
  `MA200`) while `IVV` is STILL `above_ma200`:**
  - `> 70%` (Synchronized Global Bull, `n = 2,519`): `P(US Bear in 2m) = 3.5%`, Fwd 63d `IVV` = **`+3.79%`**
  - `30%–70%` (Mixed, `n = 544`): `P(US Bear in 2m) = 7.2%`, Fwd 63d `IVV` = `+2.28%`
  - `<= 30%` (World in Bear while US still Bull, `n = 608`): `P(US Bear in 2m)` = **`36.5%` (>10× higher)**, Fwd 63d `IVV` = **`+1.40%`**

### 3E. Rejected side-hypothesis: Overnight US Close → Next-Exchange Open spillover (leveraged gap-chasing)

- **Test setup:** Tested Stooq 5-minute world indices (`5_world_txt.zip`, 14 APAC/EMEA indices,
  `105` sessions `2026-07-27..2026-12-24`) plus the **19-year daily Tokyo archive** (`d_jp_txt.zip`:
  `1306.JP` TOPIX ETF, `N = 4,957`, `2007–2026`; `1321.JP` Nikkei 225 ETF, `N = 4,820`),
  splitting next-session return into **Overnight Opening Gap** (`open[t+1] / close[t] - 1`) vs.
  **Tradable Intraday Follow-Through** (`close[t+1] / open[t+1] - 1`).
- **Result:** US momentum transfers strongly into the **opening gap** (`r = +0.666` to `+0.679`
  in Tokyo; `+0.30` to `+0.42` in Europe), **but the opening auction already prices in >100% of
  the move.** Over 19 years in Tokyo, buying the open after `IVV >= +1%` (`n = 687`) yielded
  **`-0.120%` Open → Close (`41.5%` win rate)** on TOPIX and **`-0.101%` (`42.7%` win rate)**
  on Nikkei — making leveraged open-chasing a **negative-EV trade** even before spreads. Europe
  (`DAX`, `CAC`, `OMX Helsinki`, `OMX Stockholm`, `IBEX`) also showed zero or negative intraday
  follow-through.

---

## Post 4 — Composite Regime Health Score & Asymmetric Exit vs. Re-Entry (`2008–2026`)

### Reproducible test setup (0–4 Composite Regime Health Score)
Four equal-weighted, zero-fitted-weight binary pillars (1 point each, strictly causal `t - 1`):
1. **US Trend:** `IVV close > SMA_200`
2. **Global Regime Breadth:** `> 30%` of 7 non-US ETFs (`VGK`, `EWJ`, `EWY`, `EWT`, `EEM`, `FXI`, `EWZ`) above their own `SMA_200`
3. **Credit Health:** `BAA10Y <= 756d trailing median` **or** `BAA10Y 21d change < 0` (actively compressing)
4. **Inflation Benign:** `CPIAUCSL YoY 6m change <= +0.50` percentage points

Cash / T-bill sleeve earns FRED 2-year Treasury yield (`max(0, DGS10 - T10Y2Y) / 252` daily).
Slippage sensitivity tested at `0 bps` and `10 bps` per rebalance trade.

### 4A. Monotonic risk separation & early warning (`2008-01-02` to `2026-12-10`)

| Health Score | Days (`n`) | Fwd 63d `IVV` | Fwd 126d `IVV` | Fwd 63d Vol | P(US Bear in 2m) | `2008–2016` 126d | `2017–2026` 126d |
|---|---:|---:|---:|---:|---:|---:|---:|
| `0/4` (Crisis) | `299` | `-2.64%` | `-1.66%` | `34.0%` | `81.9%` | `-5.25%` | `+8.88%` |
| `1/4` (Stressed) | `401` | `+3.77%` | `+7.90%` | `22.5%` | `58.6%` | `+8.01%` | `+7.76%` |
| `2/4` (Caution) | `653` | `+1.93%` | `+3.22%` | `19.4%` | `42.0%` | `+3.25%` | `+3.20%` |
| `3/4` (Constructive) | `1,440` | `+2.97%` | `+6.33%` | `15.0%` | `13.5%` | `+4.09%` | `+8.52%` |
| `4/4` (Full Risk-On) | `1,972` | **`+4.15%`** | **`+8.05%`** | **`13.3%`** | **`3.0%`** | **`+7.59%`** | **`+8.41%`** |

- **Early warning while `IVV` is STILL `above_ma200`:** When `3/3` non-US/macro pillars are
  healthy (`n = 1,972`), `P(US Bear in 2m) = 3.0%` and Fwd 63d `IVV = +4.15%`. When `2` of the
  `3` crack (`1/3` healthy, `n = 403`), `P(US Bear in 2m)` jumps **11× to `34.3%`** and Fwd 63d
  / 126d `IVV` flattens to **`-0.11%` / `+0.16%`**.

### 4B. Symmetric vs. Asymmetric Exit/Re-Entry Portfolio Test (`2008–2026`, `10 bps` slippage, 2Y T-bill yield)

Testing separate downturn-exit rules (slow, broad confirmation) vs. bottom-re-entry rules
(fast `EMA_50`, `VIX` rollover = `21d max >= 28` & `VIX < 21d MA`, or credit compression =
`BAA10Y 21d chg <= -0.10`):

| Strategy (Exit → Re-Entry) | **Lump-Sum CAGR** | **Lump MaxDD** | **Return / Vol** | **Hard DCA (`$1k/mo`)** | **DCA MaxDD** | Soft DCA (`0 bps`) | Time In Mkt | Sw |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **1. Buy & Hold `IVV` *(never sell)*** | `10.37%` | `-53.0%` | `0.53` | **`$941,782`** | `-33.7%` | `$942,725` | `100.0%` | `0` |
| **2. Symmetric `IVV > SMA_200` (`c10/c10`)** | `8.73%` | `-34.1%` | `0.65` | `$564,095` | `-32.3%` | **`$956,810`** | `78.6%` | `22` |
| **3. Symmetric `Composite >= 3/4` (`c5/c5`)** | `9.70%` | **`-18.8%`** | **`0.82`** | `$649,227` | **`-18.5%`** | `$940,723` | `72.2%` | `43` |
| **4. `Composite Continuous` (`100/75/25/0%`)** *(0 bps lump / 10 bps DCA)* | `9.93%` | `-21.7%` | `0.78` | `$650,907` | `-20.1%` | `$951,249` | `84.0%` | `271` |
| **5. Asym A: Exit `SMA_200` (`10d`) / Re-enter `EMA_50` (`5d`)** | **`10.51%`** | `-31.3%` | `0.73` | `$693,946` | `-30.6%` | — | `85.0%` | `44` |
| **6. Asym B: Exit `SMA_200` (`10d`) / Re-enter `EMA_50` \| `VIX` Roll \| Credit Comp (`3d`)** | `10.01%` | `-37.6%` | `0.62` | `$871,871` | `-30.6%` | — | `91.0%` | `104` |
| **7. Asym C: Exit `Composite <= 2/4` (`5d`) / Re-enter `EMA_50` \| Credit Comp (`5d`)** | `9.78%` | `-25.1%` | `0.77` | `$773,047` | **`-18.5%`** | — | `78.5%` | `125` |

### 4C. Final verdict: when T-bills make sense vs. when soft-switching wins
1. **Separating Exit & Re-Entry works:** `Exit SMA_200 (10d) / Re-enter EMA_50 (5d)` beat Buy &
   Hold Lump-Sum CAGR (`10.51%` vs. `10.37%`) *after* 10 bps slippage while cutting MaxDD from
   `-53.0%` to `-31.3%` (`44` switches). `Composite <= 2/4` exit + `EMA_50 | Credit` re-entry
   kept the `-18.5%` Hard DCA drawdown while adding `+$124k` over symmetric `Composite >= 3/4`.
2. **T-bills ARE a strong option** for: (a) **large lump-sum / capital-preservation portfolios**
   in tax-advantaged accounts (`Composite >= 3/4` cuts `-53.0%` DD to `-18.8%` with `0.82`
   Return/Vol); (b) **chronic sideways / multi-year bear markets** (`EFA`, `VGK`, `EZU`, `EWZ`,
   `FXI`, `XLF`); and (c) **high short-rate regimes** (`4–5%` T-bills).
3. **Never sell your core US equity stake to T-bills during monthly DCA accumulation** (especially
   in taxable accounts): Plain DCA (`$942k`) and Soft DCA (`$957k`) — or soft-switching new
   money between two equity styles (`qvm@v2` ↔ `quality@v2`) — beat every full-portfolio T-bill
   switcher (`$564k–$872k`).

---

## Caveats & limitations

- **Splice boundary:** `stooq` (`2007–2015`, `adjustment = "unknown"`) was ratio-scaled to
  `alpaca_sip` (`2016–2026`, `adjustment = "all"`) at `2015-12-31 → 2016-01-04`. This is
  accurate for `IVV` benchmark trend/return studies (zero survivorship bias), but Stooq equity
  rows should not be used for survivorship-controlled single-stock simulations.
- **Overlapping horizons:** Daily correlations with `+63d` and `+126d` forward returns overlap
  across consecutive sessions; treat them as descriptive diagnostics rather than independent
  observations.
- **Event count:** 21 confirmed transitions over 19 years (~3–4 macro cycles) is far more
  reliable than 12 over 10 years, but still modest for multi-parameter optimization.
