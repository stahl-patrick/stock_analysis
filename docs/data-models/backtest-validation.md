# Backtest Input Validation

`validate_backtest_inputs()` is a reusable, read-only preflight for local backtest inputs.
It returns a JSON-safe dictionary, never downloads or repairs data, and never runs a
strategy. Notebook integration and a production-data validation pass are separate actions.

## API

```python
from datetime import date
from pathlib import Path

from stock_analysis.backtest.validate_backtest_inputs import validate_backtest_inputs

project_root = Path("/mnt/c/code/playground/stock_analysis")
modelled = project_root / "data" / "modelled"
paths = {
    "companies": modelled / "companies" / "companies.parquet",
    "basics": modelled / "basics" / "bulk_company_basics.parquet",
    "quality": modelled / "quality_features" / "bulk_features.parquet",
    "red_flags": modelled / "red_flags" / "bulk_features.parquet",
    "prices": modelled / "market_data" / "daily_prices.parquet",
}
report = validate_backtest_inputs(
    paths=paths,
    as_of_date=date(2026, 9, 13),
    benchmark_ticker="IVV",
    selected_source="stooq",
    selected_adjustment="unknown",
    requested_start=None,
    requested_end=None,
)
```

Dates must be native `datetime.date` values. The effective end defaults to `as_of_date`;
explicit bounds must satisfy `requested_start <= requested_end <= as_of_date`.
The function returns the report; its caller owns persistence and enforcement of
`report["core_blocked"]`. There is no separate public write helper or automatic simulation.

For the approved run-only exclusions, load the frozen input paths instead:

```python
import json

run = modelled / "backtest/runs/20260913-exclude-affected-symbols"
manifest = json.loads((run / "manifest.json").read_text())
paths = {name: Path(path) for name, path in manifest["input_paths"].items()}
report = validate_backtest_inputs(paths=paths, as_of_date=date(2026, 9, 13))
assert not report["core_blocked"], report["checks"]
```

This run omits the 49 source-anomaly symbols and the separately approved orphaned
secondary tickers DDT/TWOD. Its report is `validation.json` in the run directory;
the original canonical report is preserved. See [market-data.md](market-data.md)
for the frozen universe and selection-bias caveat. Core integrity does not certify
economic, tax, total-return, or point-in-time scenarios. Subsequent analysis must use
these same inputs and must not reuse market/watchlist outputs built from canonical prices.

The CLI uses exactly the five named files above, not directory globs or a union with
per-submission outputs. From the project root, with local `src` on the import path:

```bash
PYTHONPATH="$PWD/src" conda run --no-capture-output -n stock-analysis \
  python -m stock_analysis.backtest.validate_backtest_inputs \
  --project-root "$PWD" --as-of-date 2026-09-13 \
  --output-dir "$PWD/data/modelled/backtest/validation"
```

`--output-dir` defaults to `data/modelled/backtest/validation` under the supplied root.
Optional flags are `--benchmark-ticker`, `--selected-source`, `--selected-adjustment`,
`--requested-start`, and `--requested-end`. The CLI writes only `report.json` and
`summary.md` in the output directory, replacing prior reports there. JSON is written
with `json.dumps(..., indent=2, ensure_ascii=False, allow_nan=False)`.
Exit status is **1 for a core blocker, 0 for LIMITED retrospective input readiness**.
Missing economic dependencies do not turn an otherwise valid price-only gate into a
nonzero CLI exit. Invalid CLI/configuration arguments or I/O failures are nonzero too.

## Contract And Checks

Contracts follow [companies](companies.md), [basics](basics.md),
[features](features.md), [market data](market-data.md), and their current builders.

| Area | Implemented checks |
|---|---|
| Inventory | Each required named path exists and is readable as Parquet; nonempty; SHA-256 of full file bytes, size and nanosecond mtime. Every supplied extra path is also inventoried. |
| Full scan | Lazy Polars streaming reduction over every column and row, including per-column content hash reductions to force decoding, null counts, all numeric nonfinite counts, and native-date ranges. Not a footer-only check or sample. |
| Schema | CIK/string keys, native Date fields, numeric financial/OHLCV/features, boolean flags and integer fiscal coordinates. Nullable feature and mapping columns can be entirely Null-typed; they are cast only in the lazy validation projection. No coercion of numeric strings or date strings. |
| Required fields | Companies: CIK, sector, tickers and three sector gates. Basics: CIK/period/filing, fiscal year/quarter, documented financial fields and gates. Quality/red flags: all current split-table feature columns plus documented keys/filing date. Prices: observation keys, OHLCV, mapping/basis metadata and all published rolling features. Descriptive/provenance extras not needed by the gate are scanned but not required. |
| Keys | Companies unique at CIK; facts at CIK/period; prices at ticker/date/source/adjustment. Group-by counts give duplicate groups, affected rows and excess rows. Null keys and malformed non-null CIKs block. |
| Analytical projection | Exact source/adjustment must exist; selected ticker/date and selected primary STOCK CIK/date must be unique. Raw/adjusted/provider variants can coexist in the full input. No provider splicing or deduplication occurs. |
| Prices | Finite positive OHLC, `low <= open/close <= high`, finite nonnegative volume, future dates, empty/malformed ticker/source, adjustment enum and nullable `is_adjusted` agreement. Zero volume is a warning. |
| Mapping | Allowed instrument types and mapping outcomes; matched CIK/company ticker agreement; normalized mapped ticker agreement and ownership against the dimension's pipe-delimited tickers; non-stock exclusion; primary eligibility/reasons; one primary ticker per mapped company in the selected basis; conflicting ticker annotations across observations. |
| Financial values | Every numeric NaN or infinity blocks, including non-core/extra numeric columns. Negative profits and cash flow are legitimate. Missing ratios/flags are counted individually and by year, not converted to neutral observations. Nonpositive shares/assets are diagnostics. |
| Flags | Threshold agreement for Sloan, CFO/NI, Beneish, Altman, goodwill impairment and inventory divergence when the underlying metric exists; non-null basics/company sector-gate agreement; excluded sectors must have null Altman/inventory metrics and flags. Missing underlying metrics remain separately visible even if a builder emitted `False`. |
| Causality | Missing filing dates, period after filing, periods/filings/prices after as-of, quality/basic filing-provenance mismatch. Fiscal quarter progression gaps are warnings. |
| Cross-table joins | Unmatched fact-company keys, quality/red-flag keys without basics, quality/red-flag alignment, mapped price CIKs without companies. Missing basics-to-feature keys can reflect warm-up/filtering and are warnings. Duplicate grains explicitly identify fanout risk without materializing expanded joins. |
| Coverage | Company counts and bounded company date-span examples; per-year row/company/finite-feature counts; source/basis/type groups; companies without selected prices and vice versa. Stale latest filing/company or price/ticker diagnostics use 180/7 calendar days. Momentum warm-up uses 253 observations before/at requested start (or effective end). |
| Feature readiness | Count overlapping quality/basic/red-flag/market inputs, at least three finite Quality-weight inputs, positive shares and a filing by the effective end and the company's latest selected price; QVM additionally requires FCF, momentum and liquidity availability. No usable quality overlap blocks the core gate. |

Whole-file integrity checks include observations **outside** the requested date window.
The window restricts price coverage/benchmark and necessary input-availability checks,
not the inventory or integrity scan. Missing or structurally invalid datasets do not
prevent independent datasets from being scanned; checks requiring those datasets cannot run.
Late I/O or Polars failures in cross-table, price/coverage, or scenario-availability checks
also produce blocking `scan_failed` findings, with the failed phase and exception recorded.
Completed inventory, findings and coverage are retained; independent phases and report
finalization continue. Remaining checks within the failed phase are not certified, and all
scenarios are blocked. A successful inventory `readable` flag describes the initial full
scan, not a guarantee that every later read succeeded. Invalid caller arguments still raise.

All observations are scanned using `pl.scan_parquet`; collections are scalar reductions,
small coverage tables, or bounded examples. High-cardinality key checks use streaming
group-by, not an eager 20-million-row dataframe or a ticker-by-session Cartesian product.
Null-key row totals and duplicate-group/affected/excess totals share one grouped reduction;
compatible predicate counts share a projected scan. Group counts and bounded coverage
examples are reduced together. Duplicate observations are never silently removed.

The validator collects and reuses selected per-ticker date/warm-up summaries, unique
benchmark proxy dates, per-ticker benchmark-gap summaries, and per-company selected-window
market availability. Later checks query these compact results instead of repeatedly scanning
daily history and rebuilding the same joins. Quality and QVM availability counts share one
reduction while preserving company, period and requested-window matching. No complete daily
price table or company-by-date table is collected or cached. These summaries scale with
tickers, companies and benchmark dates, not the number of daily observations.

Multiple projected scans remain, including bounded examples for failed predicates. Polars
still needs working memory for grouping/sorting and may spill; this is not a fixed RAM guarantee.
Company/basis examples and check examples are limited to 5; yearly coverage to 100 groups,
with the total group count retained. Full-file SHA-256 uses 1 MiB read chunks.

## Benchmark Calendar Proxy

There is **no validated exchange calendar**. The selected benchmark's observed dates are
ranked, and each ticker's observed benchmark-date count is compared with the rank span.
This yields internal missing proxy dates without generating an enormous Cartesian grid.
Leading/trailing shortfalls and dates outside the benchmark proxy are reported separately.
Requested benchmark endpoints allow 7 calendar days; this is a heuristic, not session validation.

Zero observed gaps **does not establish gapless history**: a date missing for both the
benchmark and a stock is invisible to this proxy. Listing lifetimes, holidays, IPOs,
delistings and halts are not resolved. Sparse history and unavailable calendars are warnings.
The benchmark itself must exist in the selected basis and requested window or the core gate blocks.

## Report And Readiness

Top-level fields include `validation_version`, `run`, `config`, `inventory`, `coverage`,
`checks`, `dependencies`, `scenario_readiness`, `status`, and `core_blocked`.
Checks carry `check_id`, `dataset`, `severity`, `status`, counts, bounded examples and details.
Core ERROR failures yield BLOCKED; warnings/unavailable dependencies yield LIMITED otherwise.

| Scenario | Gate |
|---|---|
| `retrospective_price_only` | LIMITED only when the core checks pass; otherwise BLOCKED. |
| `retrospective_qvm_price_only` | Same, plus necessary FCF/momentum/liquidity overlap. |
| `eur_after_tax` | BLOCKED without validated FX, tax/account rules, dividends and corporate actions. |
| `total_return` | BLOCKED without validated dividends and corporate actions. |
| `survivorship_controlled_point_in_time` | BLOCKED without historical membership, PIT fundamentals and corporate-action evidence. |

Dependencies `fx`, `dividends`, `corporate_actions`, `historical_membership`,
`point_in_time_fundamentals`, and `tax_rules` are named explicitly. Absent paths are ABSENT;
supplied extra paths remain UNVALIDATED even when readable. A filename alone does not
certify FX orientation/coverage, adjustment economics, withholding, or tax assumptions.
None of these scenarios can be promoted to READY by this validator.

`config_fingerprint`, `inventory_fingerprint` and `findings_fingerprint` are SHA-256 digests.
The run timestamp is isolated under `run` and excluded from findings identity. Input paths,
bytes, size and mtime contribute to inventory identity; moved or rewritten inputs can change
it even when logical rows agree. End-of-run size/mtime rechecks detect ordinary concurrent
input changes, not adversarial changes preserving metadata. Keep inputs immutable during
validation and rerun after migration or before reusing a report for simulation.

The gate establishes necessary input integrity/availability, not actual performance or
complete causal execution readiness. It does not recompute every feature, prove source
adjustment semantics, establish PIT restatement history, validate each strategy-date
join/forward horizon, or implement EUR cash flows, dividends, costs or taxation.

## Fixture Verification

```bash
conda run --no-capture-output -n stock-analysis python -m pytest tests/test_backtest_validation.py -q
```

For tiny fixtures on high-core hosts, prefix the command with `POLARS_MAX_THREADS=4` to
avoid thread-pool oversubscription. This setting is not imposed on production validation.

Tests use temporary Parquet files, including CLI runs in temporary project roots. They
cover missing/corrupt files, schema/types, duplicate/fanout keys, raw-adjusted coexistence,
OHLCV/nonfinite values, mappings, feature null coverage, filing causality, unmatched keys,
benchmark gaps/absence, FX dependencies, repeatable findings, read-only API behavior and
CLI output/exit codes. Regressions also cover late I/O/Polars failures preserving a blocked
report, null duplicate counts, partial/window-specific QVM availability, bounded coverage,
and reuse of reduced price summaries. The 10-price-row fixture uses 64 explicit `_collect`
calls, 19 with price-backed plans (previous audit: 82 and 38); the regression budgets are
65 and 20 respectively. These counts describe explicit collection plans, not physical disk
reads or a measured 28-million-row speedup. These fixtures do not constitute a
production-data validation pass.