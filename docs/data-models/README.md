# Data models

The current, implemented data model. Both pipelines (bulk and per-submission) converge
on these two schemas.

| Doc | Model | One line |
|---|---|---|
| [basics.md](basics.md) | `basics` | Raw/normalized SEC facts + submission and period metadata. No derived metrics. |
| [features.md](features.md) | `features` | `basics` plus every derived/rolling metric: TTM, trend, rule of 40, Track A quality, Track B red flags. |
| [building-blocks.md](building-blocks.md) | — | The quarter-normalization and time-intelligence helpers `basics` is built from, plus how the regression suite validates them. |
| [watchlist.md](watchlist.md) | `watchlist` | Companies screened out of the bulk panel for monitoring, with a (placeholder) score, reason, and event date. |
| [ownership.md](ownership.md) | `insider_transactions`, `beneficial_owners` | Who owns/trades the watchlist names: Form 4 insider transactions and 13D/13G >5% holders (two native-grain tables). |

**Keep these in sync with the code.** Any change to a column, its source concept, or its
calculation rule belongs here in the same change. Things that are *not yet built* live in
[../roadmap/](../roadmap/), not here.
