# Strategy sessions, state and decisions

Daily scores, thesis/opportunity state and decision points for the frozen `quality` and `qvm`
versions `v1` and `v2` and the S10 `growth@v1`, the inputs to the [portfolio simulation](../roadmap/portfolio-simulation.md). Code:
[src/stock_analysis/strategies/](../../src/stock_analysis/strategies/). Independent of the
quarterly watchlist, which is unchanged.

**LIMITED retrospective research:** today's universe, restated fundamentals, not point-in-time,
survivorship not controlled, pre-tax.

## Versions

Versions are immutable. [strategy_definitions.py](../../src/stock_analysis/strategies/strategy_definitions.py)
freezes `QUALITY_V1`, `QVM_V1`, `QUALITY_V2`, `QVM_V2`, `GROWTH_V1` and `STRATEGY_DEFINITIONS`, keyed by
`StrategyDefinition.key` (for example `qvm@v2`). A change creates a new version; no frozen version
is edited. Rationale and failure modes: [Quality](../thesis/quality/README.md),
[QVM](../thesis/qvm/README.md), [Growth](../thesis/growth/README.md); v2 decision: [portfolio simulation](../roadmap/portfolio-simulation.md#mvp-scenario-set-and-frozen-values-approved-2026-12-08).

| Setting | `quality@v1` | `qvm@v1` | `quality@v2` | `qvm@v2` |
|---|---|---|---|---|
| Score | Quality composite | 50% quality composite, 25% FCF-yield percentile, 25% 12-1 momentum percentile | As v1 | As v1 |
| Eligible | ≥ 3 of 5 quality inputs | ≥ 3 of 5 quality inputs, plus non-null FCF yield and 12-1 momentum | As v1 | As v1 |
| Exit trigger | The company's own new filing | Any session | As v1 | As v1 |
| Exit confirmation | 1 filing | 21 consecutive sessions | As v1 | As v1 |
| Exit veto flags | All 7 red flags | All 7 red flags | Severe only: `beneish_m_score_flag`, `altman_z_score_flag`, `cfo_ni_divergence_flag` | Severe only (as quality) |

Quality composite weights: gross profitability 0.25, FCF margin 0.25, Piotroski F-score 0.20,
ROA TTM 0.20, revenue acceleration 0.10.

Shared values: enter at `score_percentile` ≥ 0.90; exit below 0.50; raw close ≥ USD 5; market cap
≥ USD 300M; 63-session median dollar volume ≥ USD 1M; filing at most 180 days old; no trend gate.

**v2** is identical to v1 except `exit_veto_flag_columns = SEVERE_RED_FLAG_COLUMNS`. All 7 red flags
still block buying; only the three severe flags force a sale. A minor flag on a held company neither
sells nor breaks the thesis; it only stops further purchases.

**`growth@v1`** (S10) uses its own score and gates:

| Setting | `growth@v1` |
|---|---|
| Score | TTM revenue growth 0.35, 12-1 momentum 0.30, gross profitability 0.15, revenue acceleration 0.10, FCF-margin trend 0.10 (`GROWTH_WEIGHTS`) |
| Eligible | Non-null 12-1 momentum and ≥ 3 of the 4 fundamental inputs |
| Entry gates (`entry_gate` and trend) | TTM revenue growth ≥ 10%, TTM operating cash flow > 0, and `above_moving_average_200d` |
| Exit trigger and confirmation | Any session; 21 consecutive sessions |
| Red flags | Only the 3 severe flags: they set `forensic_veto` (block buying) and `exit_veto` (force a sale). The 4 minor flags are not read. |

Other values are the shared ones above, except that the trend gate is on.

## Per-session scoring

`score_strategy_sessions()` scores each company's bars on their `as_of_date` (trade date), for the
selected source (Alpaca SIP).

- **Filings as of the session:** latest filing with `filing_date` on or before the session, at most 180 days old. A same-day filing feeds that day's close (no acceptance time).
- **Price basis:** floors, market cap (`raw close × common_shares_outstanding`), FCF yield and liquidity use the **raw** close; 12-1 momentum and the 200-day trend flag use the **adjusted** series.
- **Own FCF-yield history:** `fcf_yield_p80_3y` is the 80th percentile of the company's own `fcf_yield` over the trailing 756 bar sessions, ending on the current one; it needs ≥ 504 non-null observations (`fcf_yield_history_sessions` is the count). History uses all loaded bars, so it exists before the 2017 start and the universe filter.
- **Universe:** only sessions with a filing that pass the price, market cap and liquidity floors are scored.
- **Score:** each input is a percentile rank within sector and session, a missing input is 0.5, and `strategy_score` is the weighted sum.
- **`score_percentile`:** rank of `strategy_score` among `strategy_eligible` names that session (average ties) ÷ eligible count, so 0.90 is the top decile.
- **Veto:** `forensic_veto` is true when any of the 7 Track B flags on the as-of filing is true; `red_flags` lists them. `forensic_veto` blocks buying in every version. For `growth@v1` only the 3 severe flags are read.
- **Growth gates:** `growth` definitions also output `entry_gate` (revenue growth and OCF gates; null inputs fail), plus `revenue_trend_rolling_12_months` and `operating_cash_flow_ttm`.

## State rules

`add_strategy_state()` runs per company over its observed sessions. A session missing from the
scored set adds nothing and carries the previous state forward.

- `qualifies_enter`: `score_percentile` ≥ 0.90 and `forensic_veto` false (no red flag); also `entry_gate` when present, and `above_moving_average_200d` when the definition requires the trend gate (only `growth@v1`).
- `below_exit`: `score_percentile` < 0.50.
- `exit_confirmed`: a run of consecutive below-exit evaluated rows reaches `exit_confirmation`. Evaluated rows are sessions with a `score_percentile` for `session`, and the first scored session of each new `filing_date` for `own_filing`. A row at or above 0.50 ends the run; non-evaluated rows neither extend nor end it.
- `exit_veto`: v1 is `forensic_veto` (any red flag). v2 is true only when a severe flag
  (`SEVERE_RED_FLAG_COLUMNS`) is listed in `red_flags`; minor flags never set it.
- `thesis_active` (hysteresis): an `exit_veto` or exit-confirmed row turns it off, `qualifies_enter` turns it on, otherwise the previous state holds. Between 0.50 and 0.90, an inactive name stays off and an active one stays on. `exit_veto` and confirmed exit dominate a simultaneous entry.
- `ever_active`: `thesis_active` has been true on this session or an earlier one.
- `buyable`: `thesis_active` and `forensic_veto` false, and the same `entry_gate` and trend gate as entry. Equals `thesis_active` for v1, which turns off on any red flag. In v2 an active name with only minor flags stays active but is not buyable. In `growth@v1` an active name that fails a gate stays active but is not buyable; gates never force a sale.
- `opportunity_active`: `thesis_active`, `forensic_veto` false (no red flag), `fcf_ttm` > 0, `fcf_yield_p80_3y` known, and `fcf_yield` ≥ that threshold, and the same gates as `buyable`. The 200-day trend gate is off in the four Quality/QVM versions.

## Decision points

`build_strategy_decisions()` emits a row when a flag switches on compared with the same company's
previous observed row. One session can produce more than one decision, for example `enter` and
`opportunity`.

| `decision` | Fires when | Example reason (illustrative values) |
|---|---|---|
| `enter` | `thesis_active` turns on: previously off, and `forensic_veto` false | `score percentile 0.93 >= 0.90, no red flags` |
| `opportunity` | `opportunity_active` turns on | `FCF yield 6.1% >= own 3-year 80th percentile 5.4%, positive TTM FCF` |
| `exit_thesis_break` | `thesis_active` turns off, previously on, and `exit_veto` is false | quality: `score percentile 0.42 < 0.50 on filing 2024-05-02 (1 consecutive filing)`; qvm: `score percentile 0.41 < 0.50 for 21 consecutive sessions` |
| `exit_veto` | `exit_veto` turns on and the company was active on an earlier session | v1: `red flags: dso_trend_flag, sloan_accruals_flag`; v2: `red flags: beneish_m_score_flag` |

`exit_veto` fires even if the thesis had already broken, because a Hold policy may still own the
position. It fires once per onset. When a veto turns on while the thesis is active, `exit_veto` is
the only exit row. In v2 a minor flag emits no decision row; it only turns `buyable` off.

## Outputs

[strategy_decisions.ipynb](../../notebooks/strategy_decisions.ipynb) writes one folder per version
to `data/modelled/strategy_runs/<strategy_run_id>/<strategy>_<version>/` (`quality_v1/`,
`qvm_v1/`, `quality_v2/`, `qvm_v2/`, `growth_v1/`); its `definitions` parameter selects the versions:

| File | Grain | Key columns |
|---|---|---|
| `strategy_state.parquet` | `strategy_id` × `version` × `cik` × `as_of_date` | `ticker` (when present), `sector`, `filing_date`, `period_end`, `raw_close`, `market_cap`, `fcf_ttm`, `fcf_yield`, `fcf_yield_p80_3y`, `fcf_yield_history_sessions`, `momentum_12_1_price_return`, `strategy_score`, `strategy_eligible`, `score_percentile`, `quality_score`, `value_score`, `momentum_score`, `forensic_veto`, `red_flags`, `qualifies_enter`, `below_exit`, `exit_confirmed`, `exit_veto`, `thesis_active`, `ever_active`, `buyable`, `opportunity_active`; plus the `*_percentile` input ranks. `growth` adds `entry_gate`, `revenue_trend_rolling_12_months`, `operating_cash_flow_ttm` and has no `quality_score`/`value_score`/`momentum_score` |
| `decisions.parquet` | `strategy_id` × `version` × `cik` × `as_of_date` × `decision` | `decision`, `reason`, `score_percentile`, `fcf_yield`, `fcf_yield_p80_3y`, `fcf_ttm`, `red_flags`, `filing_date`, `period_end` and `raw_close` (when present), `ticker` (when present) |
| `manifest.json` | one per version | `definition` (frozen values from `StrategyDefinition.as_dict()`), `key`, `analysis_source`, date range, `code_revision`, `tree_dirty`, `input_files` (modification times), `row_counts`, bias flags, `pre_tax: true` |

The notebook's `strategy_run_id` parameter scopes outputs so a refreshed-fundamentals run does
not overwrite earlier strategy states. Each manifest reports company-session market-cap coverage
and the share of the 150 highest-revenue companies scored.

## Limitations

- **LIMITED:** today's universe, restated bulk fundamentals, not point-in-time, survivorship not controlled. The manifest sets `point_in_time_safe`, `survivorship_controlled` and `restatement_controlled` to `false`.
- Daily bars only, no filing acceptance time. Pre-tax, with no trading costs. Value uses raw market cap; momentum and trend use adjusted prices.
- Opportunities need 504 sessions of own FCF-yield history; Alpaca SIP starts in 2016, so none start before 2018.
- Local and on demand, against `data/` synced from the home-lab server. Not part of `scripts/run_schedule.py`. The MVP period ends 2021-12-31; no later prices are loaded.

## First run (2026-12-08)

The first local run over 2017-04-01 to 2021-12-31 scored 1,197 sessions and 1,201 companies. Average `thesis_active` names per session were 58.8 for
quality@v1 (7.7–8.5% of eligible names) and 74.0 for qvm@v1 (9.5–12.6%); v1 `buyable` equals
`thesis_active`. v2 was run on the same inputs, and v1 outputs were verified identical after the
change. Averages and decision counts:

| Version | Avg `thesis_active` / `buyable` | `enter` | `opportunity` | `exit_thesis_break` | `exit_veto` |
|---|---|---|---|---|---|
| `quality@v1` | 58.8 / 58.8 | 356 | 597 | 20 | 289 |
| `qvm@v1` | 74.0 / 74.0 | 477 | 775 | 74 | 407 |
| `quality@v2` | 97.0 / 64.1 | 268 | 661 | 68 | 46 |
| `qvm@v2` | 112.4 / 80.5 | 411 | 842 | 183 | 65 |

The red-flag veto (`forensic_veto`, which blocks buying in every version) applied to 57% (quality)
and 59% (qvm) of eligible company-sessions, driven mainly
by `dso_trend_flag`, `inventory_revenue_divergence_flag` and `sloan_accruals_flag`. Opportunities
start in 2018 because 504 sessions of history are needed. Opportunity events re-fire when FCF yield
oscillates around its threshold, so opportunity counts are events, not distinct names.

## Current strategy run all-strategies-2026-12 (2026-12-09)

All five frozen versions (`quality@v1`, `qvm@v1`, `quality@v2`, `qvm@v2`, `growth@v1`) scored in one
run over 2017-04-01 to 2021-12-31, the input of the only saved simulation. The earlier
`share-count-baseline-2026-12`, `share-count-coverage-2026-12` and `growth-v1-2026-12` runs were
deleted as obsolete; the sections below record them as reported.

## Share-count rerun (2026-12-09)

Run id `share-count-coverage-2026-12`, same period and frozen versions, with the
`shares_source` fallbacks in basics. A control run on the pre-fallback basics used the same prices.

| Measure | Pre-fallback | With fallbacks |
|---|---|---|
| Basics rows with `common_shares_outstanding` | 68.2% | 98.4% |
| Fresh-filing company-sessions with a market cap | 67.1% | 98.5% |
| Top-150 revenue companies scored | 92 / 150 | 143 / 150 |
| Companies scored | 1,201 | 1,570 |

Of the remaining 7 unscored companies, CHS has only preferred shares and Visa reports class
counts only per dimension (absent from bulk facts). TMO, CEG, DINO and FLEX have counts but only
4–6 in-window quarters, so other inputs are missing. TEVA has counts but no score for other reasons.
Of the basics rows, 2,189 have no share source. META falls back to weighted-average diluted
shares because its per-class cover-page counts are dimensional.

## Growth run growth-v1-2026-12 (2026-12-09)

`growth@v1` and, as a check, `quality@v2` on the share-count-fallback inputs over 2017-04-01 to
2021-12-31. `quality@v2` state and decisions are identical to `share-count-coverage-2026-12`, so
the `entry_gate` and trend-gate changes leave Quality/QVM unchanged.

| Version | Avg `thesis_active` / `buyable` | `enter` | `opportunity` | `exit_thesis_break` | `exit_veto` |
|---|---|---|---|---|---|
| `quality@v2` | 157.3 / 104.7 | 379 | 1,186 | 98 | 63 |
| `growth@v1` | 148.1 / 94.9 | 638 | 1,319 | 307 | 182 |

- 93.6% of scored company-sessions are eligible. Of these, the severe-flag veto applies to 22%,
  34% pass the revenue-growth and OCF `entry_gate`, and 65% are above their MA200.
- Of top-decile sessions, 23% fail `entry_gate`, 16% are below the MA200 and 30% carry a severe
  flag.
- Higher turnover than Quality: the momentum input and session exits give 3× the thesis breaks.

Capture of the 2017–2021 mega-cap winners, a diagnostic only (do not tune on it). Share of each
name's scored sessions that were `buyable`:

| Ticker | `growth@v1` | `quality@v2` | What limits `growth@v1` |
|---|---|---|---|
| AMZN | 54% | 0% | — (Quality's minor accruals flag no longer applies) |
| NVDA | 42% | 21% | Revenue growth < 10% in FY2019–20 (27% of sessions); severe flag 21% |
| AMD | 26% | 20% | Severe flags (Altman Z) 70% |
| TSLA | 24% | 0% | Severe flags 75%; negative OCF before 2019 |
| NOW, META | 17%, 16% | 0%, 51% | NOW: severe flags 75%; META: rank or MA200 |
| GOOGL | 9% | 19% | Rank (median percentile 0.62) or MA200 |
| ADBE | 87% | 100% | — |
| AAPL, MSFT, AVGO, CRM, NFLX | 0% | 26%, 62%, 0%, 0%, 0% | AAPL, AVGO: growth < 10%; MSFT, CRM: rank or MA200, never top decile while gates passed; NFLX: severe flag and negative OCF |

