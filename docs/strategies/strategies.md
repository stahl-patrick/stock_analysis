# Strategies

A strategy is a decision rule about what to buy, sell, or veto. Metrics (see
[metrics-kpis.md](metrics-kpis.md)) are the inputs. See [README.md](README.md) for the
`BUILT`/`SPECCED`/`OPEN`/`DISMISSED` status legend.

## Active strategies

### S1 — Two-track scoring architecture `BUILT`
Two independent scores, never blended into a composite.

- **Track A — Quality rank:** profitability, ROIC, FCF, growth persistence.
- **Track B — Integrity/distress screen:** accruals, M-Score, Z-Score, DSO, coverage.

**Rationale:** a stock can be high-quality *and* a fraud risk simultaneously. Averaging the
two hides exactly the failure mode the screen exists to find, and obscures signal origin when
attributing performance.

**Status of Track B:** veto/exit tool only. Not a long signal generator.

### S2 — Forensic layer as veto, not alpha `BUILT`
The forensic track's value is avoidance, not return generation. Distressed equity longs are a
documented negative-alpha category.

**Use:** overlay on discretionary positions and on Track A output. A name failing the integrity
screen is removed regardless of quality rank.

**Do not:** run the forensic screen as a standalone long book.

### S3 — Quality + Value + Momentum, integrated (not sleeved) `BUILT`
Rank every name on a combined score, buy the top. Do not run three separate 1/3-weighted sleeves.

- Integration filters out high-momentum-but-junk names; mixing buys them in the momentum sleeve.
- Value and momentum are negatively correlated (Asness, Moskowitz & Pedersen, "Value and
  Momentum Everywhere") — the pairing is structurally diversifying.
- Quality is defensive precisely at momentum turning points, which is the scenario that
  detonates naive trend systems (QMJ — Asness, Frazzini & Pedersen).
- ⚠️ **Price of quality matters.** Low price-of-quality predicts high future QMJ returns. Do not
  buy quality when it is crowded and expensive.

**Diminishing returns warning:** after quality + value + momentum + trend, added factors increase
overfitting and turnover more than they add edge.

The implemented QVM watchlist uses a frozen 50% Quality / 25% FCF yield / 25% 12-1 momentum
definition. The companion Quality strategy uses fixed weights across five fundamental signals.
Both use sector/date percentile ranks and a separate forensic veto. See
[watchlist-backtest.md](watchlist-backtest.md). Thesis pages and versions: [Quality](../thesis/quality/README.md), [QVM](../thesis/qvm/README.md).

### S4 — Trend / MA200 as entry gate and portfolio brake `SPECCED`
Two separate applications:

1. **Per-name entry rule:** all-green fundamentals **plus** price *reclaiming* trend.
   Below-MA200 triggers a watchlist entry, never a buy.
2. **Portfolio-level overlay:** de-risk aggregate equity exposure when the broad index breaks
   its 200-day MA. Second independent crash brake, separate from the quality filter.

MA200 timing (Faber 2007) works as a crash filter, not a return enhancer, and is materially less
reliable on individual stocks than on indices.

### S5 — Insider cluster buying `SPECCED`
Form 4 open-market purchases, transaction code `P`. Cluster buying by multiple distinct insiders
weighted above a single large purchase. Gate through Track A + Track B before acting.

### S6 — Activist 13D confirmation flag `SPECCED`
Curated CIK whitelist of activist filers. Concentrated in small/mid caps. Roughly 25% M&A
resolution rate drives most of the documented return.

**Role:** confirmation flag on an already-qualifying name. Not a standalone signal.

### S7 — SPY deletion candidates `OPEN`
Forced-seller discount at index reconstitution, filtered through the existing quality and forensic
gates. Identified as the cleanest integration point for event-driven flow into the existing
architecture.

Literature: Petajisto; Chen, Noronha & Singal on index reconstitution effects. Note the deletion
effect has weakened materially since the early studies — verify current magnitude before sizing.

### S8 — 13F cloning `SPECCED` (see [../roadmap/todos.md](../roadmap/todos.md), TODO-4)
Whitelist of concentrated, long-holding-period managers. Signal = new positions or significant adds
carrying a large *active weight for that manager*.

⚠️ **Inverted intuition:** popularity across many funds is a **crowding risk flag** (exit side),
not a buy signal.

### S9 — Lynch category buckets `BUILT` (classification only)
Fast growers and stalwarts, classified from per-share earnings growth with fixed thresholds
(see [../data-models/lynch-categories.md](../data-models/lynch-categories.md)). Used to segment
research results, not as a buy signal or score input. Per-bucket evaluation, cyclicals and
PEG are tracked in [../roadmap/todos.md](../roadmap/todos.md), TODO-2.

### S10 — Emerging leaders: growth, reinvestment and trend confirmation `BUILT` (v1)
A separate growth track for companies that Quality and QVM miss on purpose: fast growers that
reinvest heavily, whose profits and FCF are still below their potential. It runs alongside
Quality and is never blended into it (S1). It is a satellite next to a Quality or IVV core,
not a replacement for either.

**Built as `growth@v1`** (frozen 2026-12-09): a stock picker only; portfolio planning (the
satellite share) is out of scope for now. Definition, gates and failure modes:
[../thesis/growth/README.md](../thesis/growth/README.md); implementation:
[../data-models/strategies.md](../data-models/strategies.md#growth-run-growth-v1-2026-12-2026-12-09);
first simulation: [../data-models/portfolio-simulation.md](../data-models/portfolio-simulation.md).
v1 uses only the existing inputs below; the 52-week high, industry momentum, valuation, R&D,
segments and themes are not in v1.

**Why (findings from `mvp-2017-2021`, LIMITED):** of the 2017–2021 mega-cap winners, only
ADBE, ANET, AMD and GOOGL were bought, in some runs only. The reasons were structural:

| Cause | Evidence |
|---|---|
| Share-count gap removes companies from the universe | META never scored; NVDA and CRM scored on ~23% of sessions; 58 of the 150 largest companies by revenue missing. Fixed by the `shares_source` fallbacks (143 of 150 now scored; see [../data-models/strategies.md](../data-models/strategies.md#share-count-rerun-2026-12-09)), not part of this strategy. |
| Forensic veto fires on normal growth | Veto on 57–59% of eligible company-sessions. Accruals, DSO and inventory flags rise with investment and revenue growth: AMZN had the Sloan accruals flag on 91% of sessions, AAPL had the inventory or DSO flag on 74%. |
| Quality score favours mature profitability | Revenue acceleration weighs 0.10; the other inputs reward current margins and returns. TSLA and NFLX had median quality scores of 0.28, UBER 0.12. |
| Top-decile ranking among quality names | MSFT was buyable in 44 of 57 months but ranked a median 20th of ~67 buyable names, so the one-buy-per-month policies never reached it. |

**Thesis:** long-run stock returns are highly concentrated; a small share of stocks creates
nearly all net wealth (Bessembinder 2018). Predicting which ones is not realistic. The aim is to
own a broad set of credible candidates early, while growth is visible in the filings and
confirmed by price, and let the winners run (see the Bessembinder framing in
[principles.md](principles.md)).

**Candidate signals.** Each input is ranked within sector and date, as Track A is. Fix the
signals, weights and thresholds before any result is read.

- **Growth (from current basics/features):** TTM revenue growth and its persistence (e.g.
  3-year CAGR), `revenue_acceleration`, gross margin level and expansion
  ([#14](sec_factor_strategies_and_market_regimes.md)), operating leverage inflection (#12), FCF
  margin trend (#13).
- **Growth (needs new data):** R&D expense (a new basics column), segment revenue (per-filing
  XBRL, not in bulk company facts), cash for enterprise value.
- **Price confirmation:** 12-1 momentum, distance from the 52-week high (George & Hwang 2004),
  and industry momentum grouped by sector or SIC (Moskowitz & Grinblatt 1999). An entry needs
  price above, or reclaiming, its MA200 (S4); below-MA200 is a watchlist state only.
- **Valuation sanity, not value:** EV/gross profit relative to growth, or P/OCF within the
  high-growth cohort (#20). FCF yield penalises reinvestment and is not used here.
- **Themes (research only):** industry-level revenue acceleration, fast-growing segments and new
  terms in 10-K/10-Q text. No documented evidence yet; do not score them until tested on their own.

**Gates:**

- **Unprofitable growth:** require a gross margin floor and a balance-sheet survival check. Small,
  unprofitable, expensive growth stocks are historically the worst-returning part of the market.
- **Forensic veto adapted to growth, kept as a veto (S2):** the severe flags
  (`beneish_m_score_flag`, `altman_z_score_flag`, `cfo_ni_divergence_flag`) block buying.
  Judge DSO and inventory flags against revenue growth and sector before using them.
- **Accruals stay in view:** high accruals and asset growth predict lower returns on average
  (Sloan; asset-growth anomaly, #10). Relaxing the Sloan flag for growers is a hypothesis to
  test, not a fix.

**Portfolio role:** a fixed satellite share next to the core, with more and smaller positions
than Quality. No trimming on price appreciation. Exit on a broken trend (e.g. a confirmed
MA200 break) or a broken growth thesis (e.g. revenue deceleration over consecutive filings),
and on a severe red flag. Fix the share, position count and exit rules before testing.

**Failure modes:**

- **Momentum crashes at turning points** (Daniel & Moskowitz 2016); 2022 is the test case.
- **Multiple compression** on expensive growth when rates rise.
- **Crowding:** popularity is a risk flag, not a confirmation.
- **Hindsight bias:** "hot stocks" are labelled after the fact. In 2017, TSLA was loss-making
  and NVDA was mainly a gaming-chip company.

**Validation:**

1. Prerequisite met: share-count fallbacks put mega-caps in the universe (run
   `share-count-coverage-2026-12`).
2. ~~Spec a frozen `v1` with a thesis page before any results.~~ Done: `growth@v1`.
3. ~~Simulate 2017–2021 against `ivv_monthly` and Quality alone.~~ Done: `growth-v1-2026-12`.
   A core plus satellite comes later, with portfolio planning.
4. Open the 2022+ holdout once (TODO-14 step 6); it must include the 2022 drawdown.
5. Never tune on whether known winners (Mag7, NVDA) were caught. Report their capture only as a
   diagnostic.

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
