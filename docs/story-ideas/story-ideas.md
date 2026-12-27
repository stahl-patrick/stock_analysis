# Story ideas

Editorial backlog for fact-backed company and factor deep dives. Every story should be
grounded in reproducible SEC/market datasets from this repository, keep source and period
provenance explicit, and state survivorship/point-in-time caveats alongside the findings.

## Story template

For each story, aim to answer:
- **Core question / thesis:** What specific claim or company archetype are we testing?
- **Data & metrics:** Which tables and columns back the analysis?
- **Comparisons:** Benchmark (`IVV`), sector peers, and regime splits (e.g. `benchmark_above_ma200`,
  rising vs. falling rates).
- **Failure modes & caveats:** What could make the pattern misleading (debt-funded buybacks,
  SBC dilution, survivorship bias, thin sample sizes)?

---

## 1. Cannibal companies: how aggressive share-count reducers perform over time

- **Status:** Idea
- **Core question:** Do companies that steadily shrink their share count ("cannibals", e.g.
  `net_share_issuance >= 3%` YoY funded by free cash flow) outperform the broader market and
  serial diluters over 1–5 year horizons — and *which* kind of cannibal wins?
- **Angles to test with facts:**
  - **Net buybacks vs. gross buybacks:** Compare companies that truly retire shares
    (`net_share_issuance > 0` in `quality_features`) against companies that spend heavily on
    buybacks (`PaymentsForRepurchaseOfCommonStock`) only to offset stock-based compensation
    (the "SBC treadmill").
  - **Cash-funded vs. debt-funded buybacks:** Split cannibals by leverage trajectory
    (`long_term_debt`, `fcf_ttm` coverage) and forensic vetoes (`SEVERE_RED_FLAG_COLUMNS`) to
    show where financial engineering backfires in downturns.
  - **Valuation discipline:** Do cannibals that buy back shares at high `fcf_yield` beat
    pro-cyclical buyers that repurchase mostly near peak multiples?
  - **Regime behavior:** Compare `cannibal@v1` vs. `quality`, `growth`, and `IVV` across
    rising-rate / tight-liquidity periods vs. zero-rate growth booms.
- **Data:** `basics`, `quality_features` (`net_share_issuance`, `fcf_margin`, `roa_ttm`),
  `red_flags`, `selected_company_prices` / `total_return`, `market_regimes`, plus optional
  cash-flow `PaymentsForRepurchaseOfCommonStock` once added to `basics`.
- **Caveats:** Note negative book equity distortion from large buybacks (e.g. ROE / book-value
  ratios turning negative even for healthy compounders) and Alpaca SIP survivorship limits.

## 2. The SBC treadmill: gross buybacks that never shrink the share count

- **Status:** Idea
- **Core question:** Which sectors and companies report headline billion-dollar repurchase
  programs while `common_shares_outstanding` stays flat or grows?
- **Angles:** Contrast cash spent on repurchases against actual YoY share-count change and
  per-share FCF growth (`fcf_ttm / common_shares_outstanding`).

## 3. Insider cluster buying: conviction signal or falling-knife trap?

- **Status:** Idea
- **Core question:** When ≥ 3 distinct insiders make open-market Form 4 purchases (code `P`)
  within 30 days, how often does it mark a genuine mispricing vs. an overconfident management
  team buying into a deteriorating business?
- **Angles:** Split cluster buys by Track A quality tier and Track B forensic veto status,
  and by market regime (credit stress / drawdown vs. bull market).
- **Data:** Harmonized `insider_transactions` (bulk SEC Form 3/4/5 history + watchlist Form 4
  hot track), `quality_features`, `red_flags`, `total_return`, `market_regimes`.

## 4. Quality vs. valuation convergence: when does "great company" become a great stock?

- **Status:** Idea (linked to [TODO-9](../roadmap/todos.md#todo-9--thesis-to-price-alignment-and-valuation-convergence))
- **Core question:** For high-quality companies trading at cheap vs. expensive within-sector
  multiples, how much of 1–3 year return comes from fundamental per-share growth vs. valuation
  multiple expansion or compression?

## 5. Activist campaign playbooks: what actually changes in the numbers?

- **Status:** Idea (linked to [activist-campaigns.md](../data-models/activist-campaigns.md))
- **Core question:** Across contested proxy and 13D campaigns, which operational metrics
  (margins, capex, buybacks, leverage) actually move in the 4–12 quarters after T0, and how
  do targets perform vs. sector peers rather than just `IVV`?

## 6. Blog Series: Market-regime indicators — soft-switching, MA variants, global/sector indexes, and composite/asymmetric T-bill rules

- **Status:** 4-part series data complete (`2008–2026`, 23 ETFs + global contagion + 0–4 Composite & asymmetric Exit/Re-Entry tests) ([market-regime-indicators-and-lead-lag.md](market-regime-indicators-and-lead-lag.md))
- **Core question:** Using a transparent public-ETF analog (`IVV` DCA: hoard cash in downtrends, deploy on recovery), why does soft-switching work while hard-switching fails; do `EMA`, `LogMA`, crossovers, or shorter windows beat `SMA_200`; do the same assumptions hold across Nasdaq-100 (`QQQ`), small caps (`IWM`), all 9 US sectors, EMEA, APAC, and BRICS; and can a 0–4 Composite Health Score + asymmetric Exit/Re-Entry rules make T-bill switching viable?

