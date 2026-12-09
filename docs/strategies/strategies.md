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
