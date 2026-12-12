# Strategies

A strategy is a decision rule about what to buy, sell, or veto. Metrics (see
[metrics-kpis.md](metrics-kpis.md)) are the inputs. See [README.md](README.md) for the
`BUILT`/`SPECCED`/`OPEN`/`DISMISSED` status legend.

Each active strategy lives in its own file with four standard sections: **Thesis**,
**KPIs and rules**, **Notes**, and **Simulation results**.

## Active strategies

| ID | Strategy | Status | Summary |
|---|---|---|---|
| S1 | [Two-track scoring architecture](s01-two-track-scoring.md) | `BUILT` | Keep Track A (quality) and Track B (forensic integrity) strictly separate; never blend. |
| S2 | [Forensic layer as veto, not alpha](s02-forensic-veto.md) | `BUILT` | Use Track B red flags only to block or exit distressed/manipulated names, never as a standalone long book. |
| S3 | [Quality + Value + Momentum, integrated](s03-qvm-integrated.md) | `BUILT` | Integrated Quality/FCF-yield/12-1 momentum ranking (`qvm@v1`/`v2`, companion `quality@v1`/`v2`) with separate forensic veto. |
| S4 | [Trend / MA200 as entry gate and portfolio brake](s04-trend-ma200.md) | `SPECCED` | Per-name MA200 entry confirmation plus `IVV` MA200 portfolio crash brake. |
| S5 | [Insider cluster buying](s05-insider-cluster-buying.md) | `SPECCED` | Form 4 open-market purchase clusters (`P`), gated through Track A + Track B. |
| S6 | [Activist 13D confirmation flag](s06-activist-13d.md) | `SPECCED` | Whitelisted activist Schedule 13D filings as a confirmation flag on qualifying names. |
| S7 | [SPY deletion candidates](s07-spy-deletions.md) | `OPEN` | Forced-seller discounts at S&P 500 reconstitution, filtered through Track A + Track B. |
| S8 | [13F cloning](s08-13f-cloning.md) | `SPECCED` | High-active-weight new/added positions from whitelisted concentrated managers; crowding as exit risk. |
| S9 | [Lynch category buckets](s09-lynch-categories.md) | `BUILT` | Fast-grower / stalwart classification for segmenting research results (not a buy signal). |
| S10 | [Emerging leaders: growth, reinvestment and trend](s10-emerging-leaders-growth.md) | `BUILT` (`v1`) | Separate satellite growth track (`growth@v1`) for fast-reinvesting growers with MA200 and severe-flag gates. |
| S11 | [Sector + company momentum with quality veto](s11-sector-company-momentum.md) | `OPEN` | Top-down leading-sector and volatility-adjusted company momentum gated by Track A/B. |
| S12 | [Swing trading (pullbacks & repeating swings)](s12-swing-trading.md) | `OPEN` | Short-horizon (3d–4w) pullbacks/compressions inside quality uptrends, plus range-bound swing research. |
| S13 | [Structural decline / deteriorating quality (short / options)](s13-structural-decline-short.md) | `OPEN` | Bearish bets on liquid mid/large caps in early fundamental + trend decline (put spreads or sector pairs). |

## Dismissed strategies

Do not revisit without new evidence. Reasons recorded so the analysis is not repeated.

| Strategy | Reason for dismissal |
|---|---|
| Politician trading ETFs (NANC / KRUZ) | Disclosure lag destroys the signal; residual performance explained by factor tilt |
| Distressed equity longs | Documented negative alpha as a category |
| Options ladder on PEAD | Structurally negative expected value in most configurations |
| Short-term reversal (1wk–1mo) | Real effect, but untradeable after costs; it is a liquidity-provision premium concentrated in illiquid names |
| Long-term reversal (3–5yr) as separate factor | Largely redundant with the value factor (HML) |
| Lynch "turnarounds" | Skipped per Lynch framework — low base rate, high diligence cost |
| Lynch "asset plays" | Skipped — requires off-filing information the pipeline cannot see |
| Naive short-the-report on activist short-seller publications | Fails for retail; borrow, timing, and crowding |
| Standalone mega-cap PEAD | Drift too weak; works only as timing/confirmation on quality-ranked names |
