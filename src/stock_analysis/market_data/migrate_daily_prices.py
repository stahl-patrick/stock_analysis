from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import polars as pl
import pyarrow.parquet as pq

from stock_analysis.market_data.add_daily_market_features import add_daily_market_features
from stock_analysis.market_data.align_market_features_to_fundamentals import align_market_features_to_fundamentals
from stock_analysis.market_data.build_daily_prices import build_daily_prices
from stock_analysis.market_data.build_latest_market_snapshot import build_latest_market_snapshot


_KEY = ["ticker", "trade_date", "source", "adjustment"]
_MAPPING = ["cik", "company_ticker", "mapping_status"]
_ANNOTATIONS = [*_MAPPING, "is_primary_series", "primary_selection_reason"]
_FEATURES = ["dollar_volume", "median_dollar_volume_63d", "moving_average_200d",
             "momentum_12_1_price_return", "above_moving_average_200d"]
_MARKET = ["cik", "trade_date", "close", "market_cap", "market_cap_shares_date",
           "fcf_yield", *_FEATURES[1:], "market_data_point_in_time_safe",
           "ticker", "source", "adjustment"]


def _fingerprint(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"bytes": path.stat().st_size, "sha256": digest}


def _scan(path: Path) -> pl.LazyFrame:
    frame = pl.scan_parquet(path)
    schema = frame.collect_schema()
    if schema["trade_date"] != pl.Date:
        raise ValueError("trade_date must already be a native Date; no lossy conversion")
    if "source" not in schema and "adjustment" not in schema:
        if "stooq_symbol" not in schema or frame.select((
            pl.col("stooq_symbol").is_null()
            | ~pl.col("stooq_symbol").str.ends_with(".US")
            | pl.col("ticker").is_null()
            | (pl.col("stooq_symbol").str.strip_suffix(".US") != pl.col("ticker").str.to_uppercase())
        ).any()).collect(engine="streaming").item():
            raise ValueError("legacy rows are not proven Stooq .US observations")
        frame = frame.with_columns(
            pl.lit("stooq").alias("source"), pl.lit("unknown").alias("adjustment"),
            pl.col("open", "high", "low", "close", "volume").cast(pl.Float64),
        )
    elif not {"source", "adjustment"}.issubset(schema):
        raise ValueError("incomplete source/adjustment provenance")
    frame = frame.with_columns(
        pl.col("ticker").str.to_uppercase(),
        pl.when(pl.col("adjustment") == "unknown").then(pl.lit(None, dtype=pl.Boolean))
        .otherwise(pl.col("adjustment") != "raw").alias("is_adjusted"),
    )
    checks = frame.select(
        pl.any_horizontal(pl.col(_KEY).is_null()).any().alias("null_key"),
        (pl.len() != pl.struct(_KEY).n_unique()).alias("duplicate"),
        (~pl.col("adjustment").is_in(["raw", "all", "unknown", "split", "dividend", "spin-off"])).any().alias("invalid_basis"),
    ).collect(engine="streaming").row(0, named=True)
    if checks["null_key"]:
        raise ValueError(f"null daily observation key: {path}")
    if checks["duplicate"]:
        raise ValueError(f"duplicate observation keys (including exact duplicates): {path}")
    if checks["invalid_basis"]:
        raise ValueError(f"unsupported adjustment basis: {path}")
    return frame


def _equal(
    expected: pl.DataFrame | pl.LazyFrame, actual: pl.DataFrame | pl.LazyFrame,
    columns: list[str], label: str,
) -> None:
    expected = expected.lazy().select(columns)
    actual = actual.lazy().select(columns)
    missing = expected.join(actual, on=columns, how="anti", nulls_equal=True)
    unexpected = actual.join(expected, on=columns, how="anti", nulls_equal=True)
    counts = pl.concat([
        expected.select(pl.len().alias("rows")), actual.select(pl.len().alias("rows")),
        missing.select(pl.len().alias("rows")), unexpected.select(pl.len().alias("rows")),
    ]).collect(engine="streaming")["rows"].to_list()
    if counts[0] != counts[1] or counts[2] or counts[3]:
        raise ValueError(
            f"{label}: exact row/key/value reconciliation failed "
            f"({counts[0]} vs {counts[1]} rows; {counts[2]} missing/changed, "
            f"{counts[3]} unexpected/changed)"
        )


def _enrich_unassigned_statuses(
    legacy: pl.LazyFrame, annotations: pl.DataFrame,
) -> tuple[pl.LazyFrame, int]:
    compared = legacy.join(
        annotations.lazy().select("ticker", pl.col("mapping_status").alias("_rebuilt_status")),
        on="ticker", how="left", validate="m:1",
    )
    enrichable = (
        pl.col("mapping_status").is_null()
        & pl.col("cik").is_null()
        & pl.col("company_ticker").is_null()
        & pl.col("_rebuilt_status").is_in(["unmatched", "ambiguous", "excluded_non_stock"])
    )
    enriched_rows = compared.select(enrichable.sum()).collect(engine="streaming").item()
    reconciled = compared.with_columns(
        pl.when(enrichable).then(pl.col("_rebuilt_status"))
        .otherwise(pl.col("mapping_status")).alias("mapping_status")
    ).drop("_rebuilt_status")
    return reconciled, enriched_rows


def migrate_daily_prices(
    project_root: Path, *, source: str, adjustment: str, partitions: int = 32,
    rebuild_derived: bool = True,
) -> dict[str, Any]:
    """Migrate local prices without network access; retain recoverable inputs and a manifest.

    Stage one table with Polars, then reconcile persisted observations with lazy joins.
    The legacy partitions argument is accepted but no longer partitions the data.
    Duplicate keys, changed mappings, or coverage/value conflicts abort publication.
    """
    if partitions < 1:
        raise ValueError("partitions must be positive")
    root = Path(project_root).resolve()
    modelled = root / "data/modelled"
    target = modelled / "market_data/daily_prices.parquet"
    legacy = [modelled / f"market_data/{name}.parquet" for name in ("daily_market_features", "company_daily_prices")]
    backup_root = root / "data/raw/market_data_migration"
    inputs = [target, *[path for path in legacy if path.exists()], modelled / "companies/companies.parquet"]
    derived = [modelled / f"market_features/{name}.parquet" for name in ("bulk_features", "latest")]
    if rebuild_derived:
        inputs += [modelled / "basics/bulk_company_basics.parquet", modelled / "quality_features/bulk_features.parquet"]
        inputs += [path for path in derived if path.exists()]
    for path in inputs:
        if not path.is_file():
            raise ValueError(f"missing migration input: {path}")
    configuration = {"source": source, "adjustment": adjustment, "rebuild_derived": rebuild_derived}
    if not any(path.exists() for path in legacy):
        for manifest in sorted(backup_root.glob("*/manifest.json"), reverse=True):
            previous = json.loads(manifest.read_text())
            if previous.get("status") == "complete" and previous.get("configuration") == configuration:
                fingerprints = previous["outputs"] | previous["reference_inputs"]
                if all((root / name).exists() and _fingerprint(root / name) == value for name, value in fingerprints.items()):
                    return {**previous, "status": "already_migrated", "manifest": str(manifest)}
                break
    run = backup_root / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    run.mkdir(parents=True)
    scratch = root / "temp/market_data_migration" / run.name
    scratch.mkdir(parents=True)
    manifest = run / "manifest.json"
    report: dict[str, Any] = {
        "status": "preflight", "configuration": configuration, "manifest": str(manifest),
        "scratch_directory": str(scratch),
        "inputs": {}, "outputs": {}, "reference_inputs": {}, "retired": [],
        "method": "Polars lazy table staging and null-safe bidirectional reconciliation joins",
        "limitations": ["Stooq adjustment unknown", "retrospective primary selection", "not point-in-time or total-return data"],
    }

    def save_report() -> None:
        temporary = scratch / "manifest.tmp"
        temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str) + "\n")
        temporary.replace(manifest)

    try:
        total_bytes = sum(path.stat().st_size for path in inputs)
        report["free_disk_bytes"] = shutil.disk_usage(root).free
        if report["free_disk_bytes"] < total_bytes * 5:
            raise ValueError("insufficient free disk for backups and staged output")
        if target.stat().st_dev != scratch.stat().st_dev:
            raise ValueError("staging and canonical target must be on the same filesystem")
        for path in inputs:
            print(f"Backing up {path.relative_to(root)}", flush=True)
            relative = str(path.relative_to(root))
            footer = pq.ParquetFile(path)
            original = _fingerprint(path)
            backup = run / "originals" / relative
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, backup)
            if _fingerprint(backup) != original:
                raise ValueError(f"backup fingerprint mismatch: {path}")
            report["inputs"][relative] = {**original, "rows": footer.metadata.num_rows,
                "schema": str(footer.schema_arrow), "backup": str(backup)}
            if path not in [target, *legacy, *derived]:
                report["reference_inputs"][relative] = original
        report["status"] = "backed_up"
        save_report()
        print("Scanning source keys and provenance with Polars", flush=True)
        prices = _scan(run / "originals" / target.relative_to(root))
        companies = pl.read_parquet(run / "originals" / "data/modelled/companies/companies.parquet")
        if companies["cik"].null_count() or companies["cik"].is_duplicated().any():
            raise ValueError("companies contains null or duplicate CIKs")
        metadata = prices.select("ticker", "exchange", "instrument_type").unique().collect(engine="streaming")
        if metadata["ticker"].is_duplicated().any():
            raise ValueError("conflicting exchange/instrument metadata within ticker")
        print("Computing global primary annotations with build_daily_prices", flush=True)
        tails = prices.select(*_KEY, "open", "high", "low", "close", "volume", "exchange", "instrument_type").sort("trade_date").group_by(
            "ticker", "source", "adjustment"
        ).tail(252).collect(engine="streaming")
        if tails.is_empty():
            raise ValueError("empty daily history")
        annotated_tails = build_daily_prices(tails, companies)
        annotations = annotated_tails.select("ticker", *_ANNOTATIONS).unique()
        if annotations["ticker"].is_duplicated().any():
            raise ValueError("builder produced conflicting ticker annotations")
        selected_primary = annotations.filter(pl.col("is_primary_series"))
        if selected_primary["cik"].is_duplicated().any():
            raise ValueError("builder selected multiple primary tickers for a CIK")
        del tails, annotated_tails, companies
        staged = scratch / "staged"
        staged.mkdir()
        canonical = staged / "daily_prices.parquet"
        base_columns = [column for column in prices.collect_schema().names() if column not in _ANNOTATIONS + _FEATURES]
        output = prices.select(base_columns).join(annotations.lazy(), on="ticker", how="left", validate="m:1")
        features = None
        if legacy[0].exists():
            features = _scan(run / "originals" / legacy[0].relative_to(root))
            features, report["mapping_status_enriched_rows"] = _enrich_unassigned_statuses(features, annotations)
            output = output.join(features.select(*_KEY, *_FEATURES), on=_KEY, how="left", validate="1:1")
        else:
            output = add_daily_market_features(output)
        print("Writing canonical table with Polars sink_parquet", flush=True)
        output.sink_parquet(canonical, compression="zstd", row_group_size=131072, engine="streaming")
        report["status"] = "staged"
        save_report()
        print("Validating persisted canonical keys, prices and metadata", flush=True)
        persisted = _scan(canonical)
        _equal(prices, persisted, base_columns, "persisted canonical prices")
        if features is not None:
            print("Validating persisted legacy features and company identities", flush=True)
            _equal(features, persisted, features.collect_schema().names(), "persisted canonical legacy features/mapping")
        selected = persisted.filter((pl.col("source") == source) & (pl.col("adjustment") == adjustment))
        if not selected.select(pl.len()).collect(engine="streaming").item():
            raise ValueError(f"selected source/basis unavailable: {source}/{adjustment}")
        company = selected.filter(
            (pl.col("instrument_type") == "STOCK") & pl.col("is_primary_series") & pl.col("cik").is_not_null()
        )
        if company.select(pl.len() != pl.struct("cik", "trade_date").n_unique()).collect(engine="streaming").item():
            raise ValueError("company daily prices contain duplicate CIK/date keys")
        if legacy[1].exists():
            print("Validating legacy primary-company projection", flush=True)
            old_company = _scan(run / "originals" / legacy[1].relative_to(root))
            _equal(old_company, company, old_company.collect_schema().names(), "legacy company primary/price/features")
        publish = [(canonical, target)]
        fundamentals = None
        if rebuild_derived:
            print("Building quarterly and latest outputs with table joins", flush=True)
            basics = pl.read_parquet(run / "originals" / "data/modelled/basics/bulk_company_basics.parquet").select("cik", "period_end", "common_shares_outstanding")
            quality = pl.read_parquet(run / "originals" / "data/modelled/quality_features/bulk_features.parquet")
            fundamentals = quality.join(basics, on=["cik", "period_end"], how="left", validate="1:1")
            market_columns = ["cik", *_KEY, "close", *_FEATURES[1:]]
            market = company.select(market_columns).sort("cik", "trade_date")
            matched = fundamentals.lazy().select("cik", "filing_date").sort("cik", "filing_date").join_asof(
                market, left_on="filing_date", right_on="trade_date", by="cik",
                strategy="backward", check_sortedness=False,
            ).filter(pl.col("trade_date").is_not_null()).select(market_columns).unique().collect(engine="streaming")
            aligned = align_market_features_to_fundamentals(fundamentals, matched).select("period_end", *_MARKET).sort("cik", "period_end")
            if aligned.height != fundamentals.height or aligned.select(pl.struct("cik", "period_end").is_duplicated().any()).item():
                raise ValueError("derived quarterly key coverage failed")
            latest_prices = market.group_by("cik").tail(1).collect(engine="streaming")
            latest = build_latest_market_snapshot(fundamentals, latest_prices)
            for frame, destination in zip([aligned, latest], derived, strict=True):
                temporary = staged / destination.name
                frame.write_parquet(temporary)
                if not frame.equals(pl.read_parquet(temporary)):
                    raise ValueError("derived output roundtrip failed")
                publish.append((temporary, destination))
            report["derived_rows"] = {"quarterly": aligned.height, "latest": latest.height}
        for relative, original in report["inputs"].items():
            if _fingerprint(root / relative) != {key: original[key] for key in ("bytes", "sha256")}:
                raise ValueError(f"input changed during migration: {relative}")
        report["rows"] = pq.ParquetFile(canonical).metadata.num_rows
        report["reconciliation"] = "exact full-row keys/OHLCV/source metadata; exact legacy features/company identities; missing unassigned mapping statuses enriched; exact legacy primary projection; persisted output reread"
        report["status"] = "validated"
        for temporary, destination in publish:
            report["outputs"][str(destination.relative_to(root))] = _fingerprint(temporary)
        save_report()
        print("Validation passed; publishing staged outputs", flush=True)
        for temporary, destination in publish:
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temporary, destination)
        report["status"] = "published"
        save_report()
        for path in legacy:
            if path.exists():
                destination = run / "retired" / path.name
                destination.parent.mkdir(exist_ok=True)
                os.replace(path, destination)
                report["retired"].append({"original": str(path), "backup": str(destination)})
                save_report()
        report["status"] = "complete"
        save_report()
        shutil.rmtree(scratch)
        return report
    except Exception as error:
        report["failure_phase"] = report["status"]
        report["status"] = "blocked"
        report["error"] = str(error)
        save_report()
        raise ValueError(f"Migration blocked: {error}; manifest: {manifest}") from error


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Offline, recoverable daily-price migration")
    parser.add_argument("project_root", type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--adjustment", required=True)
    parser.add_argument("--partitions", type=int, default=32)
    parser.add_argument("--skip-derived", action="store_true")
    arguments = parser.parse_args()
    result = migrate_daily_prices(arguments.project_root, source=arguments.source,
        adjustment=arguments.adjustment, partitions=arguments.partitions, rebuild_derived=not arguments.skip_derived)
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))