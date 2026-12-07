# Metrics & KPIs

Metric specifications: computation source, EDGAR filing that carries the data, and literature
reference. `Non-EDGAR` flags an external dependency.

> These are *specifications*. For what is actually implemented and its exact column names and
> flag thresholds, see [../data-models/features.md](../data-models/features.md).

## Track A — quality signals

| Metric | Description | Computation | Source | Reference |
|---|---|---|---|---|
| Gross Profitability | GP / Total Assets. Strongest single quality signal in the literature | `GrossProfit` ÷ avg `Assets`; fallback `Revenues` − `CostOfRevenue` | 10-K, 10-Q (XBRL) | Novy-Marx (2013) |
| FCF / Assets | FCF yield substitute; true FCF yield needs market cap, absent from EDGAR | (`NetCashProvidedByUsedInOperatingActivities` − `PaymentsToAcquirePropertyPlantAndEquipment`) ÷ avg `Assets` | 10-K, 10-Q | — |
| FCF Margin | Un-gameable alternative to non-GAAP Rule of 40 | FCF ÷ `Revenues` | 10-K, 10-Q | Replaces Rule of 40 (Feld, ~2015) — see constraints |
| FCF Persistence | Count of trailing quarters with positive FCF | Derived, TTM series | 10-K, 10-Q | — |
| Piotroski F-Score | 9 binary fundamental tests, 0–9 | Composite of profitability, leverage, efficiency deltas | 10-K, 10-Q | Piotroski (2000) |
| ROA | Net income over average assets | `NetIncomeLoss` ÷ avg `Assets` | 10-K, 10-Q | — |
| ROIC | Return on invested capital. WACC comparison requires external cost-of-capital data | NOPAT ÷ invested capital | 10-K, 10-Q (+ Non-EDGAR for WACC) | — |
| Revenue Acceleration | Second derivative of revenue growth | YoY growth delta on TTM series | 10-K, 10-Q | — |
| Net Share Issuance | Dilution/buyback signal. Negative issuance is the green flag | Δ `dei:EntityCommonStockSharesOutstanding` or weighted average shares | 10-K, 10-Q cover page | — |

## Track B — forensic / distress signals

| Metric | Description | Computation | Source | Reference |
|---|---|---|---|---|
| Sloan Accruals | Accrual component of earnings; high accruals predict reversal | (`NetIncomeLoss` − CFO) ÷ avg `Assets` | 10-K, 10-Q | Sloan (1996) |
| CFO / NI Divergence | Persistent CFO below net income = earnings not converting to cash | Ratio, trailing 4–8 quarters | 10-K, 10-Q | — |
| DSO Trend | Rising days sales outstanding suggests channel stuffing or collection issues | (`AccountsReceivableNetCurrent` ÷ `Revenues`) × days, trend | 10-K, 10-Q | Beneish (DSRI component) |
| Beneish M-Score | 8-ratio earnings manipulation probability model | Composite: DSRI, GMI, AQI, SGI, DEPI, SGAI, LVGI, TATA | 10-K, 10-Q | Beneish (1999) |
| Altman Z-Score | Bankruptcy probability. Use Z″ variant — original needs market value of equity | Z″ (4-variable, no MVE/TL term) | 10-K, 10-Q | Altman (1968) |
| Goodwill Concentration | Impairment exposure from acquisition-driven balance sheets | `Goodwill` ÷ `Assets` | 10-K, 10-Q | — |
| Inventory Divergence | Inventory growing faster than revenue = demand deterioration or stuffing | Δ `InventoryNet` vs Δ `Revenues` | 10-K, 10-Q | — |
| NT Filing Flag | Late-filing notification is a high-signal distress marker | Presence of filing | NT 10-K, NT 10-Q | — |
| Auditor Change Flag | Auditor resignation/dismissal | Item 4.01 disclosure | 8-K | — |
| Restatement Flag | Amended filings indicate prior-period error | Presence of filing | 10-K/A, 10-Q/A | — |

⚠️ **Highest-yield forensic combination:** accruals + CFO/NI divergence + DSO trend + M-Score,
applied to non-financial operating companies over trailing 4–8 quarters.

⚠️ Forensic flags have high false-positive rates by design. Output is a ranked shortlist for
human inspection, not a trade signal.

## Event / flow signals

| Signal | Description | Source | Notes |
|---|---|---|---|
| Insider open-market purchase | Transaction code `P`; cluster > single large buy | Form 4 | See S5 |
| Activist stake | Curated CIK whitelist of activist filers | Schedule 13D | See S6 |
| Institutional position change | New positions / significant adds by whitelisted managers | Form 13F-HR | See S8. 45-day lag |
| Buyback announcement | Announcement drift | 8-K, 10-Q | `OPEN` |
| Spin-off | Registration of spun-off entity | Form 10 | `OPEN` |
| Post-Ch.11 emergence equity | Narrow exception to the distressed-long dismissal | 8-K, Form 25 / re-registration | `OPEN` |
| 10-K text change | Year-over-year language drift in risk factors and MD&A | 10-K | "Lazy Prices" — Cohen, Malloy & Nguyen. `OPEN` |
| Earnings release | PEAD input, timing/confirmation only | 8-K Item 2.02 | See dismissed list |
| Index deletion | Forced-seller discount | Non-EDGAR (S&P announcements) | See S7 |

## Universe filters & exclusions

| Filter | Threshold | Rationale |
|---|---|---|
| Market cap floor | $300–500M | Microcap contamination from full EDGAR universe |
| Median daily dollar volume | > $1–2M, trailing 3 months | Tradeability after costs |
| Price floor | > $5 | Excludes sub-penny noise, avoids listing-standard churn |
| Excluded share classes | ADRs, SPACs, dual-class shells | Non-comparable fundamentals |
| Financials | Exclude SIC 6000–6999 from accrual/distress models | Balance sheet structure breaks accrual and Z-Score assumptions |
| Utilities | Treat separately for leverage/capex ratios | Regulated capital structure distorts cross-sectional ranks |
| IPOs | Exclude recent listings | Documented long-run underperformance (Ritter, Loughran) |

## Known data constraints

| Constraint | Impact |
|---|---|
| **Non-GAAP margin is not in XBRL** | Lives as unstructured text in 8-K press-release exhibits. Any XBRL Rule of 40 will diverge from headline figures. FCF margin used instead |
| **Market data covers today's universe from 2016** | Alpaca SIP prices for current companies with fundamentals; market cap and FCF Yield are available, but history is not point-in-time safe, adjusted history is rewritten by the provider, and pre-2016 Stooq history is ad hoc with unknown adjustment |
| **Daily end-of-day prices** | Sufficient for current MA200 and 12-1 price momentum. No intraday or filing-acceptance-time alignment, so filing-triggered fast-track signals (EAR, PEAD) are not measured |
| **Incomplete delisted coverage** | The price universe is today's companies, not survivorship-free; distress backtests remain invalid until delisted securities and historical universe membership are priced |
| **XBRL history starts 2009** | Single-and-a-bit regime cycle. Constrains regime-conditioned backtesting and amplifies multiple-testing risk |
| **13F reporting lag** | 45 days. Long-holding-period managers only; excludes anything with faster turnover |

## Methodology rules (non-negotiable)

| Rule | Detail |
|---|---|
| Point-in-time discipline | Key off original **filing dates**, not report dates. Silently picking up 10-Q/A amendments contaminates backtests — companies restate exactly the quarters the screen is hunting |
| TTM via YTD-differencing | Flow variables: Q_n = YTD_n − YTD_(n−1); Q4 = FY − 9M YTD. Denominator = averaged total assets |
| Cross-sectional normalization | Percentile rank or z-score within **sector + quarter**. Absolute thresholds break across sectors and drift over time |
| Persistence gating | Require N-of-last-M quarters (e.g. 3 of 4) before any flag fires |
| Regime conditioning | Evaluate each signal within regime splits, never pooled. Red flags are near-inert in bull markets and suddenly predictive at the turn |
| Delisting bias | Distress backtests must include delisting returns (Shumway 1997) or results are meaningless |
| Multiple-testing discipline | Apply a raised t-stat hurdle (Harvey, Liu & Zhu) given limited history and signal count |
| Signal decay | Assume post-publication decay (~50%, McLean & Pontiff 2016). The accruals anomaly specifically has weakened (Green, Hand & Soliman) |

## Benchmarks

| Benchmark | Used for |
|---|---|
| QUAL, SPHQ | Quality rank component |
| QVAL | Distressed-value scan |
| IVV | Baseline |

**Hurdle:** the pipeline must beat these **net of transaction costs**. Beating a paper backtest is
not the bar; beating a cheap factor ETF is.

Context (as of the Aug 2026 discussion — reverify): QVAL underperformed IVV by roughly 3.4pp
annually over ten years but was sharply outperforming YTD 2026. QUAL/SPHQ roughly matched but did
not beat the S&P 500 over the Mag7 decade, with meaningful downside protection in 2022. Note QMJ is
an AQR long-short factor, not an ETF.
