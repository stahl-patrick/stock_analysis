# Future features

Not implemented. Split into event-based signals that are consciously deferred, discussed-but-
unspecced forward items, and non-pipeline open questions.

## Deferred event/filing-based signals

These are named in the feature model as intentionally **not implemented** because they need a new
event/filing-based ingestion pipeline (not XBRL facts):

| Feature | Track | Needs |
|---|---|---|
| Insider Cluster Buys | A #7 | Form 4 (code-P open-market buy) filing data. See strategy S5. |
| NT Filing Flag | B #8 | NT 10-K / NT 10-Q late-filing notifications. |
| Auditor Change Flag | B #9 | 8-K Item 4.01 filings (and resignation-vs-dismissal severity). |

## Forward items (discussed, not specced)

Each needs a go/no-go before becoming a TODO.

| Item | What it is | What is needed to classify it |
|---|---|---|
| Post-Chapter-11 emergence equity | Narrow exception to the distressed-long dismissal. Fresh-start accounting resets the balance sheet | Evidence review — is there a documented effect, or is this survivorship storytelling? |
| Spin-off Form 10 tracking | Newly independent entities, forced selling by index funds, initial mispricing | Base rate check and sample size — how many per year survive the universe filters? |
| Form 4 opportunistic vs routine classification | Separates informative insider buys from scheduled 10b5-1 activity | Classification rule definition. Improves S5 precision |
| Buyback announcement drift | 8-K / 10-Q announcement, drift over following months | Decay check — this is a heavily published anomaly |
| Lazy Prices text-change analysis | YoY language drift in 10-K risk factors and MD&A predicts negative returns | Implementation cost estimate; needs full-text diffing infrastructure, not XBRL |
| Consolidate legacy reference files | `edgar_screening_signals.md`, `investing_reference.md`, `momentum_strategy_reference.md`, `short-selling-distress-notes.md` | ⚠️ `investing_reference.md` is popularizer heuristics; the other three are literature-grounded. Keep that separation explicit or the "ideal ranges" will leak into the pipeline as if they were evidence |
| Storage/sync backend decision | Project knowledge has no write-back. Candidates: git repo + connector, personal OneDrive | Pick one. Do **not** use the employer M365 tenant for personal portfolio material |

## Non-pipeline, unresolved

| Item | Status |
|---|---|
| Estonian holding company substance requirements (Vero.fi guidance) | Formal advance ruling or cross-border tax advisor engagement recommended before relying on the deferral benefit |
| Synthetic options tax treatment | Likely earned income rather than capital gains. Material. Requires formal advice |
