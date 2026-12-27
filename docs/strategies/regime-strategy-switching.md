# Regime-driven strategy switching (empirical study)

> **Status:** `OPEN` — research findings from full-period (`2017-04-03` to `2026-12-10`) and
> split-period (`2017–2021` vs. `2022–2026`) simulations using
> [simulate_portfolio.py](../../src/stock_analysis/simulation/simulate_portfolio.py). Not yet
> promoted into a dedicated `src/` module or scheduled job.

Tests whether dynamically selecting the active equity strategy from the current market regime
— and holding that active strategy until a confirmed regime change — outperforms static
single-strategy portfolios and `IVV`.

---

## Protocol & guardrails

- **Period:** Full window `2017-04-03` to `2026-12-10` (~9.7 years), plus discovery split
  `2017-04-03` to `2021-12-31` and out-of-sample split `2022-01-01` to `2026-12-10`.
- **Zero look-ahead:** Every regime signal is strictly lagged by 1 trading session (`t - 1`
  observation governs session `t` decisions), with a causal confirmation / hysteresis filter
  (default **10 consecutive trading sessions** in the new state before switching).
- **Execution & costs:** `top3_thesis_break` policy ($1,000/month contributions, $1/order fee,
  next-session open fills, `security_master` delisting-inclusive prices, repaired
  `total_return.parquet` with clean stock-dividend ratios).
- **Two transition modes tested:**
  - **Soft switch:** Redirect new monthly buys to the newly active strategy; keep existing
    holdings until their own thesis-break or severe forensic veto triggers.
  - **Hard switch:** On a confirmed regime change, inject `exit_thesis_break` for held stocks
    that are not `buyable` under the new strategy (or all stocks when switching to `CASH`), and
    redeploy proceeds on the next contribution session.

---

## 1. Main comparison: Macro vs. Market Structure vs. `MA200` Trend

| Strategy / Switching Rule | Full 2017–2026 End Val | Full XIRR | Full TWR | MaxDD | Turnover | Switches | 2017–2021 XIRR | 2022–2026 XIRR |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`benchmark_above_ma200` soft (`qvm@v2` ↔ `quality@v2`)** | **$396,032** | **23.95%** | **20.27%** | -44.4% | **1.49** | 12 | **26.44%** | **20.05%** |
| `STATIC:qvm@v2` | $347,292 | 21.43% | 18.08% | -43.7% | 2.08 | 0 | 24.96% | 17.48% |
| `macro_regime` soft (`goldilocks→growth`, `reflation/tightening→qvm`, `crisis→quality`) | $342,308 | 21.15% | 18.73% | -40.8% | 1.77 | 17 | 26.49% | 16.42% |
| `STATIC:qvm_trend@v1` | $308,718 | 19.16% | 15.39% | -41.0% | 1.80 | 0 | 21.06% | 17.57% |
| `macro_regime` soft (`goldilocks→growth`, `reflation→qvm`, `tightening/crisis→quality`) | $272,511 | 16.75% | 14.26% | -38.3% | 1.67 | 24 | 21.94% | 17.37% |
| `STATIC:quality@v2` | $259,730 | 15.82% | 15.52% | -38.1% | 1.25 | 0 | 25.19% | 17.23% |
| `IVV` benchmark ($1 fee) | $232,801 | 13.70% | 13.63% | -33.8% | 0.00 | 0 | 21.13% | 13.94% |
| `macro_regime` **hard** switch | $198,476 | 10.59% | 10.52% | -42.3% | 10.74 | 24 | 20.92% | 11.49% |
| `macro_regime` **hard** (`crisis → CASH`) | $177,918 | 8.44% | 6.93% | -42.3% | 10.59 | 25 | 8.96% | 11.49% |
| `benchmark_above_ma200` **hard** (`below_ma200 → CASH`) | $144,529 | 4.30% | 2.87% | -49.8% | 6.90 | 12 | 4.06% | 2.30% |
| `market_structure_regime` **hard** switch | $140,137 | 3.68% | 6.82% | -38.3% | 15.83 | 33 | 17.68% | -1.62% |
| `STATIC:growth@v1` | $120,931 | 0.68% | 2.99% | -50.6% | 4.41 | 0 | 20.69% | 10.27% |

---

## 2. Robustness across trend & macro switching signals (`qvm@v2` ↔ `quality@v2`, soft switch)

| Switching Signal | Full 2017–2026 End Val | Full XIRR | Full TWR | MaxDD | Switches | 2017–2021 XIRR | 2022–2026 XIRR |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`SMA_200` (`c10`)** | **$396,032** | **23.95%** | **20.27%** | -44.4% | 12 | 26.44% | 20.05% |
| **`LogMA_200` (`c10`)** | **$396,032** | **23.95%** | **20.27%** | -44.4% | **10** | 26.44% | 20.05% |
| **`SMA_50 > SMA_200` (`c5`)** | $390,490 | 23.68% | 20.07% | -44.5% | **8** | 26.45% | **23.18%** |
| **`EMA_200` (`c10`)** | $383,920 | 23.36% | 19.73% | -44.8% | **10** | 26.18% | 20.88% |
| `SMA_50` (`c10`) | $382,081 | 23.26% | 20.27% | -43.1% | 31 | **28.54%** | 20.31% |
| `SMA_100` (`c10`) | $376,653 | 22.99% | 19.91% | -44.3% | 19 | 27.49% | 20.53% |
| `TSMOM_126d` (`c10`) | $362,768 | 22.27% | 18.62% | -44.7% | 13 | 23.44% | 20.52% |
| `EMA_200` or (Liq 63d > +3% & Baa tightening) (`c5`) | $354,687 | 21.83% | 18.83% | -44.1% | 19 | 27.18% | 20.19% |
| `EMA_50` (`c10`) | $353,185 | 21.75% | 18.74% | -44.5% | 23 | 23.83% | 21.13% |
| `Macro: Liq 63d > 0 or credit_calm` (`c10`) | $265,236 | 16.23% | 14.41% | -43.6% | 16 | 22.02% | 20.28% |

---

## 3. Core conclusions

1. **Soft switching beat hard switching in every single configuration.** Hard liquidation on
   regime flips cut ending wealth by 30–65% due to selling after drawdowns, 7–16× turnover, and
   15–35% idle cash drag between transitions.
2. **Going to `CASH` in bear/crisis regimes destroyed returns.** Because trend and macro
   signals lag turning points and forward 63-day equity returns are highest during `below_ma200`
   rebounds (`+6.0%` vs. `+3.3%` when `above_ma200`), rotating new contributions into defensive
   `quality@v2` beat going to cash by nearly **+20% XIRR/yr** (`23.95%` vs. `4.30%`).
3. **Only switch between strategies with positive standalone edge.** Routing bull/liquidity
   regimes into `growth@v1` boosted 2017–2021 (`28.16%` XIRR) but underperformed badly in
   2022–2026 (`8.77%` XIRR) because `growth@v1` had weak full-cycle expectancy (`0.68%` XIRR).
   Pairing strictly **`qvm@v2` (above MA200) ↔ `quality@v2` (below MA200)** beat every static
   strategy and `IVV` in **both** 2017–2021 and 2022–2026.
4. **The 200-day trend signal is robust, not magic.** `SMA_200`, `LogMA_200`, `EMA_200`, and
   `SMA_50 > SMA_200` all cluster within `23.36%–23.95%` XIRR with only `8–12` switches in ~10
   years.
5. **Best role for leading macro indicators (liquidity & credit spreads):** Rather than
   replacing the low-whipsaw trend selector (which adds mid-cycle false switches), Fed Net
   Liquidity surges (`+7%` average 1 month before recoveries) and compressing Baa credit
   spreads are best suited as **capital-deployment accelerators** for opportunistic cash /
   T-bill reserves (see
   [../story-ideas/market-regime-indicators-and-lead-lag.md](../story-ideas/market-regime-indicators-and-lead-lag.md)).

---

## 4. Limitations & next steps

- **Sample size:** 9.7 years (~1.5 macro cycles, 8–12 confirmed regime switches) is too short
  to treat the `+2.5%` XIRR spread over static `qvm@v2` as statistically guaranteed.
- **Unmodeled real-world frictions:** `simulate_portfolio` models $1 order fees and next-open
  execution, but not bid-ask slippage on smaller caps, capital-gains taxes (which further favor
  low-turnover soft switching), or T-bill yield on idle cash (FRED `DTB3` / `DGS3MO`).
- **Candidate next steps:**
  - Add risk-free T-bill yield (`DTB3`) to idle cash in `simulate_portfolio`.
  - Implement a reusable `simulate_regime_switching` helper with frozen mapping + hysteresis
    configuration if we promote `qvm@v2` ↔ `quality@v2` soft switching to a tracked strategy.
  - Test combining the `qvm@v2` ↔ `quality@v2` soft-switch core with a 10–15% T-bill reserve
    deployed on `IVV` drawdowns or liquidity-surge + credit-compression triggers.
