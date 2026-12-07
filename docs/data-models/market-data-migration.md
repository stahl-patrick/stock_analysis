# Local Market Data Migration

`migrate_daily_prices(project_root, source=..., adjustment=...)` is an explicit offline
migration. It modifies only the named canonical daily file, quarterly/latest market
outputs, and obsolete daily tables. It never opens or deletes the raw Stooq ZIP.

It was a one-off conversion of the Stooq-era files (September 2026) and is not part of the
regular Alpaca SIP refresh. Its quarterly/latest outputs use one selected source/basis; run
`scripts/refresh_watchlist.py --refresh-market` afterwards to rebuild them from SIP as
described in [market-data.md](market-data.md).

The migration inventories Parquet footers and disk space, copies all inputs under
`data/raw/market_data_migration/<UTC timestamp>/originals/`, checks SHA-256 copies,
then scans the source tables lazily with Polars. Duplicate keys (even identical duplicates),
unproven legacy provenance, changed mappings and price/coverage conflicts stop the run.
The manifest records the failure; active inputs are not changed before validation.

Missing mapping statuses may be enriched only on still-unassigned rows: both CIK and
matched ticker must remain null, and the new status must be `unmatched`, `ambiguous`, or
`excluded_non_stock`. All company identities and existing statuses must match exactly.
The permitted enrichment is applied to the expected legacy table before reconciliation;
the manifest counts enriched rows separately.

Legacy `.US` symbol/ticker evidence permits the existing Stooq normalizer to assign
`source=stooq`, `adjustment=unknown`, and null `is_adjusted`. Known source/basis rows
retain their provenance. No price adjustment, gap fill or deduplication is performed.

Primary annotations use `build_daily_prices` across the last 252 observations of every
ticker/source/basis. This is sufficient for its existing trailing-252-row global
liquidity ranking. Conflicting per-ticker classification is rejected. All history,
including ETF, unmapped and secondary stock rows, is retained. Existing daily rolling
features are joined onto the target by the full observation key; otherwise
`add_daily_market_features` computes them with lazy expressions over each complete series.
Both eager and lazy calls use the same rolling formulas.
Legacy company rows must exactly match the rebuilt primary projection, including values,
mapping and primary-selection reason.

One canonical table is written with `LazyFrame.sink_parquet`, without Python batch writers
or physical ticker partitions. The persisted table is scanned again. Key uniqueness,
row counts, and bidirectional null-safe anti-joins over compared columns check for missing,
unexpected, or changed observations, features, identities, and primary-company rows.
No mismatched rows are tolerated except the status enrichment described above.

Quarterly and latest outputs use the explicitly selected source/basis. A lazy as-of join
selects the filing-matched market rows before calling the existing calculation functions;
a grouped latest-row selection supplies the snapshot. Unmapped fundamentals remain present.
All original input hashes are rechecked immediately before publication. Each output is
replaced atomically; multiple outputs are not a single filesystem transaction. A manifest
and original copies support recovery after interruption. Only after successful validation
and publication are obsolete daily files moved to `retired/` outside active table folders.
An unchanged completed run is a hash-verified no-op, including reference and derived inputs.

Run from the repository root, without installing the repository:

```bash
POLARS_MAX_THREADS=4 TMPDIR="$PWD/temp" PYTHONPATH=src conda run --no-capture-output -n stock-analysis python -m stock_analysis.market_data.migrate_daily_prices "$PWD" --source stooq --adjustment unknown
```

The legacy `partitions` argument and CLI option are accepted for compatibility but no
longer split the data. Staged output and temporary manifests use workspace
`temp/market_data_migration/<run-id>/`, on the target filesystem. Original
backups and manifests remain under `data/raw/market_data_migration/`; successful scratch
directories are removed. On failure or interruption, scratch files remain for diagnosis.
Progress is printed at backup, scan, annotation, write, reconciliation, derived-output,
and publication boundaries. Polars manages execution within each stage; streaming does
not guarantee constant memory for every join, sort, or window operation.
Restore the specific paths listed in the manifest from `originals/` when
rolling back; do not union backups with active table directories.

## Run Evidence

Preflight observed 27,972,817 rows in both legacy daily prices and daily features,
18,708,142 company-price rows, approximately 16 GB available RAM and 1.14 TB free disk.
The 2026-09-13 mapping comparison found zero CIK or matched-ticker changes. Differences
were 6,334 missing status labels affecting 8,599,806 daily rows. The migration regression
suite passed all 13 tests; the input-validator suite passed all 77 tests.

The table-oriented replacement passed the same 13 migration tests in 16.62 seconds.
This verifies the fixtures, not completion or performance on the full local dataset.

Run `20260913T145944.298114Z` was interrupted during initial partitioning. Its manifest
remained `backed_up`, with no published outputs or retired files recorded. This is not
a completed migration. Before restarting an interrupted run, compare active input hashes
against its manifest; do not publish partially staged output or assume it is complete.

The subsequent partitioned run `20260913T150828.365422Z` was stopped with Ctrl+C during
company-price partitioning, before staging or publication. Its recovery files are retained.

The table-oriented run `20260913T152830.408405Z` completed successfully. All 27,972,817
daily observations passed persisted key/value, legacy feature/identity, and primary-company
projection comparisons. It enriched 8,599,806 missing unassigned status labels and rebuilt
91,396 quarterly rows and 2,538 latest rows. The three outputs were published, both redundant
daily tables were retired into the run's recovery directory, and successful scratch was
removed. The durable manifest records output hashes and recovery paths. The final focused
migration and adjacent market-data suite passed all 59 tests in 19.99 seconds.