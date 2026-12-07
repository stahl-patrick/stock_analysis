from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import polars as pl

from stock_analysis.features import QUALITY_TABLE_COLUMNS, RED_FLAG_TABLE_COLUMNS
from stock_analysis.watchlist.score_watchlist_strategies import QUALITY_WEIGHTS


_VERSION = 1
_EXAMPLE_LIMIT = 5
_REQUIRED = ("companies", "basics", "quality", "red_flags", "prices")
_FACT_KEYS = ["cik", "period_end"]
_PRICE_KEYS = ["ticker", "trade_date", "source", "adjustment"]
_BASIC_VALUES = (
    "revenue", "net_income", "operating_income", "operating_cash_flow",
    "cost_of_revenue", "sga_expense", "depreciation_and_amortization", "capex",
    "goodwill_impairment", "total_assets", "total_liabilities", "stockholders_equity",
    "total_current_assets", "total_current_liabilities", "accounts_receivable",
    "inventory", "goodwill", "long_term_debt", "retained_earnings",
    "property_plant_equipment", "common_shares_outstanding",
)
_GATES = ("is_financial", "is_utility", "is_physical_goods")
_ADJUSTMENTS = ("raw", "all", "unknown", "split", "dividend", "spin-off")
_MARKET_VALUES = (
    "dollar_volume", "median_dollar_volume_63d", "moving_average_200d",
    "momentum_12_1_price_return",
)
_DEFAULT_FILES = {
    "companies": "companies/companies.parquet",
    "basics": "basics/bulk_company_basics.parquet",
    "quality": "quality_features/bulk_features.parquet",
    "red_flags": "red_flags/bulk_features.parquet",
    "prices": "market_data/daily_prices.parquet",
}


def _contract(name: str) -> dict[str, str]:
    if name == "companies":
        return {"cik": "string", "sector": "string", "tickers": "string", **dict.fromkeys(_GATES, "bool")}
    result = {"cik": "string", "period_end": "date"}
    if name == "basics":
        result.update({
            "filing_date": "date", "fiscal_year": "integer", "fiscal_quarter": "integer",
            **dict.fromkeys(_BASIC_VALUES, "number"), **dict.fromkeys(_GATES, "bool"),
        })
    elif name == "quality":
        result.update({"filing_date": "date", **dict.fromkeys(QUALITY_TABLE_COLUMNS, "number")})
    elif name == "red_flags":
        result.update({
            column: "bool" if "_flag" in column else "number" for column in RED_FLAG_TABLE_COLUMNS
        })
    elif name == "prices":
        result = {
            **dict.fromkeys(("ticker", "source", "adjustment", "instrument_type", "cik",
                             "company_ticker", "mapping_status", "primary_selection_reason"), "string"),
            "trade_date": "date", "is_adjusted": "bool", "is_primary_series": "bool",
            "above_moving_average_200d": "bool",
            **dict.fromkeys(("open", "high", "low", "close", "volume", *_MARKET_VALUES), "number"),
        }
    return result


def _type_matches(dtype: pl.DataType, expected: str, nullable: bool) -> bool:
    if dtype == pl.Null and nullable:
        return True
    if expected == "number":
        return dtype.is_numeric()
    if expected == "integer":
        return dtype.is_integer()
    return dtype == {"string": pl.String, "date": pl.Date, "bool": pl.Boolean}[expected]


def _json_safe(value: Any) -> Any:
    if isinstance(value, (date, datetime, Path)):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(_json_safe(value), sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()


def _file_identity(path: Path) -> dict[str, Any]:
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise OSError("Input changed while hashing")
    return {"size_bytes": after.st_size, "mtime_ns": after.st_mtime_ns, "sha256": digest.hexdigest()}


def _collect(frame: pl.LazyFrame) -> pl.DataFrame:
    return frame.collect(engine="streaming")


def _profile(frame: pl.LazyFrame, schema: pl.Schema) -> dict[str, Any]:
    expressions = [pl.len().alias("rows")]
    for column, dtype in schema.items():
        expressions.extend([
            pl.col(column).null_count().alias(f"null:{column}"),
            pl.col(column).hash(seed=0).sum().alias(f"hash:{column}"),
        ])
        if dtype.is_numeric():
            expressions.append(
                (~pl.col(column).cast(pl.Float64).is_finite()).sum().alias(f"nonfinite:{column}")
            )
        if dtype == pl.Date:
            expressions.extend([
                pl.col(column).min().alias(f"min:{column}"),
                pl.col(column).max().alias(f"max:{column}"),
            ])
    return _collect(frame.select(expressions)).row(0, named=True)


def _bounded(frame: pl.LazyFrame, order: list[str], limit: int = _EXAMPLE_LIMIT) -> list[dict[str, Any]]:
    tie_breakers = sorted(set(frame.collect_schema().names()) - set(order))
    return _collect(frame.sort([*order, *tie_breakers], nulls_last=True).head(limit)).to_dicts()


def _count(frame: pl.LazyFrame) -> int:
    return int(_collect(frame.select(pl.len())).item())


def _group_summary(
    frame: pl.LazyFrame, order: list[str], limit: int = _EXAMPLE_LIMIT,
) -> dict[str, Any]:
    tie_breakers = sorted(set(frame.collect_schema().names()) - set(order))
    return _collect(frame.select(
        pl.len().alias("groups"),
        pl.struct(pl.all()).sort_by([*order, *tie_breakers], nulls_last=True)
        .head(limit).implode().alias("examples"),
    )).row(0, named=True)


def validate_backtest_inputs(
    paths: dict[str, Path],
    as_of_date: date,
    benchmark_ticker: str = "IVV",
    selected_source: str = "alpaca_sip",
    selected_adjustment: str = "all",
    requested_start: date | None = None,
    requested_end: date | None = None,
) -> dict[str, Any]:
    """Return a JSON-safe preflight report; never repair, download, persist, or simulate.

    Dates are native dates, required names are companies/basics/quality/red_flags/prices.
    All observations are checked, not just the requested analysis window. Only aggregates
    and bounded examples are collected; high-cardinality grouping uses Polars streaming.
    Additional named datasets are inventoried but cannot certify economic dependencies.
    """
    for name, value in (("as_of_date", as_of_date), ("requested_start", requested_start),
                        ("requested_end", requested_end)):
        if value is not None and type(value) is not date:
            raise TypeError(f"{name} must be a datetime.date, not a string or datetime")
    if as_of_date is None:
        raise TypeError("as_of_date is required")
    end = requested_end or as_of_date
    if end > as_of_date or (requested_start is not None and requested_start > end):
        raise ValueError("Require requested_start <= requested_end <= as_of_date")
    if not benchmark_ticker or not selected_source or selected_adjustment not in _ADJUSTMENTS:
        raise ValueError("Require a benchmark ticker, source, and supported exact adjustment basis")
    config = {
        "paths": {name: str(Path(path).resolve()) for name, path in sorted(paths.items())},
        "as_of_date": as_of_date,
        "benchmark_ticker": benchmark_ticker,
        "selected_source": selected_source,
        "selected_adjustment": selected_adjustment,
        "requested_start": requested_start,
        "requested_end": requested_end,
        "effective_end": end,
        "maximum_filing_age_days": 180, "maximum_price_age_days": 7,
        "warmup_observations": {"liquidity": 63, "moving_average": 200, "momentum": 253},
        "example_limit": _EXAMPLE_LIMIT,
        "calendar": "observed_benchmark_dates_proxy_only",
    }
    checks: list[dict[str, Any]] = []
    inventory: dict[str, Any] = {}
    frames: dict[str, pl.LazyFrame] = {}
    coverage: dict[str, Any] = {}

    def check(
        check_id: str, dataset: str, count: int, *, severity: str = "ERROR",
        details: Any = None, examples: list[dict[str, Any]] | None = None,
        counts: dict[str, int] | None = None,
    ) -> None:
        checks.append({
            "check_id": check_id, "dataset": dataset, "severity": severity,
            "status": "FAIL" if count else "PASS",
            "counts": counts if counts is not None else {"affected": count},
            "examples": (examples or [])[:_EXAMPLE_LIMIT], "details": details,
        })

    @contextmanager
    def scan_guard(dataset: str, phase: str) -> Iterator[None]:
        try:
            yield
        except (OSError, pl.exceptions.PolarsError) as error:
            check("scan_failed", dataset, 1,
                  details={"phase": phase, "error": f"{type(error).__name__}: {error}"})

    def rows_check(
        check_id: str, dataset: str, bad: pl.LazyFrame, keys: list[str],
        severity: str = "ERROR", details: Any = None,
    ) -> int:
        count = _count(bad)
        check(check_id, dataset, count, severity=severity, details=details,
              examples=_bounded(bad, keys) if count else [])
        return count

    def predicates(
        dataset: str, frame: pl.LazyFrame, keys: list[str],
        rules: list[tuple[str, pl.Expr, str]],
    ) -> None:
        totals = _collect(frame.select([
            expression.fill_null(False).sum().alias(check_id) for check_id, expression, _ in rules
        ])).row(0, named=True)
        for check_id, expression, severity in rules:
            count = int(totals[check_id])
            check(check_id, dataset, count, severity=severity,
                  examples=_bounded(frame.filter(expression).select(keys), keys) if count else [])

    def unique_keys(dataset: str, frame: pl.LazyFrame, keys: list[str], label: str = "keys") -> None:
        null_key = pl.any_horizontal(pl.col(keys).is_null())
        groups = frame.group_by(keys).len(name="rows")
        duplicate = pl.col("rows") > 1
        totals = _collect(groups.select(
            pl.col("rows").filter(null_key).sum().alias("null_rows"),
            duplicate.sum().alias("duplicate_groups"),
            pl.col("rows").filter(duplicate).sum().alias("affected_rows"),
            (pl.col("rows") - 1).filter(duplicate).sum().alias("excess_rows"),
        )).row(0, named=True)
        null_rows = totals.pop("null_rows")
        check(f"{label}_null", dataset, null_rows,
              examples=_bounded(frame.filter(null_key).select(keys), keys) if null_rows else [])
        check(f"{label}_duplicates", dataset, totals["duplicate_groups"], counts=totals,
              details={"keys": keys, "risk": "join fanout; no deduplication performed"},
              examples=_bounded(groups.filter(duplicate), keys) if totals["duplicate_groups"] else [])

    def grouped_coverage(dataset: str, frame: pl.LazyFrame, date_column: str,
                         features: list[str]) -> None:
        yearly = frame.group_by(pl.col(date_column).dt.year().alias("year")).agg(
            pl.len().alias("rows"), pl.col("cik").drop_nulls().n_unique().alias("companies"),
            pl.col(date_column).min().alias("first_date"),
            pl.col(date_column).max().alias("last_date"),
                        *[pl.col(column).cast(pl.Float64).is_finite().fill_null(False).sum()
                            .alias(f"available:{column}") for column in features],
        )
        entities = frame.filter(pl.col("cik").is_not_null()).group_by("cik").agg(
            pl.len().alias("rows"), pl.col(date_column).min().alias("first_date"),
            pl.col(date_column).max().alias("last_date"),
        )
        year_summary = _group_summary(yearly, ["year"], 100)
        entity_summary = _group_summary(entities, ["cik"])
        coverage[dataset] = {
            "year_groups": year_summary["groups"], "years": year_summary["examples"],
            "company_count": entity_summary["groups"], "company_examples": entity_summary["examples"],
            "availability_note": "Finite non-null counts; false flags count as available, not as evidence of metric coverage",
        }

    for name in (*_REQUIRED, *sorted(set(paths) - set(_REQUIRED))):
        severity = "ERROR" if name in _REQUIRED else "WARNING"
        if name not in paths:
            inventory[name] = {"path": None, "readable": False}
            check("file_readable", name, 1, severity=severity, details="Required named path not supplied")
            continue
        path = Path(paths[name]).resolve()
        inventory[name] = {"path": str(path), "readable": False}
        try:
            inventory[name].update(_file_identity(path))
            frame = pl.scan_parquet(path)
            schema = frame.collect_schema()
            profile = _profile(frame, schema)
            inventory[name].update({
                "readable": True, "schema": {column: str(dtype) for column, dtype in schema.items()},
                "profile": profile,
            })
            check("file_readable", name, 0, details="Full-column lazy streaming scan completed")
            check("nonempty", name, int(profile["rows"] == 0), severity=severity)
            invalid = {
                column: profile[f"nonfinite:{column}"] for column, dtype in schema.items()
                if dtype.is_numeric() and profile[f"nonfinite:{column}"]
            }
            check("finite_numeric_values", name, sum(invalid.values()), counts=invalid, severity=severity)
            if name not in _REQUIRED:
                check("unvalidated_dependency", name, 1, severity="WARNING",
                      details="Inventoried only; no economic schema, orientation, or coverage certification")
                continue
            contract = _contract(name)
            keys = _PRICE_KEYS if name == "prices" else ["cik"] if name == "companies" else _FACT_KEYS
            nullable = set(_BASIC_VALUES) | set(QUALITY_TABLE_COLUMNS) | set(RED_FLAG_TABLE_COLUMNS)
            if name == "prices":
                nullable |= {"cik", "company_ticker", "primary_selection_reason", "is_adjusted",
                             "above_moving_average_200d", *_MARKET_VALUES}
            missing = sorted(set(contract) - set(schema))
            wrong = {
                column: {"expected": expected, "actual": str(schema[column])}
                for column, expected in contract.items() if column in schema
                and not _type_matches(schema[column], expected, column in nullable)
            }
            check("schema", name, len(missing) + len(wrong),
                  details={"missing_columns": missing, "wrong_types": wrong})
            if missing or wrong:
                continue
            frame = frame.with_columns([
                pl.col(column).cast({"number": pl.Float64, "bool": pl.Boolean, "string": pl.String}[contract[column]])
                for column in contract if schema[column] == pl.Null
            ])
            unique_keys(name, frame, keys)
            rules = [("cik_format", pl.col("cik").is_not_null() &
                      ~pl.col("cik").str.contains(r"^[0-9]{10}$"), "ERROR")]
            if name in ("basics", "quality", "red_flags"):
                rules.append(("future_period", pl.col("period_end") > as_of_date, "ERROR"))
                features = list(QUALITY_TABLE_COLUMNS if name == "quality" else
                                RED_FLAG_TABLE_COLUMNS if name == "red_flags" else _BASIC_VALUES)
                missing_counts = {column: profile[f"null:{column}"] for column in features}
                check("feature_missing_values", name, sum(missing_counts.values()),
                      severity="WARNING", counts=missing_counts,
                      details="Missing inputs, sector gating and warm-up are diagnostic, not integrity errors")
                grouped_coverage(name, frame, "period_end", features)
            if name in ("basics", "quality"):
                rules.extend([
                    ("filing_date_missing", pl.col("filing_date").is_null(), "ERROR"),
                    ("period_after_filing", pl.col("period_end") > pl.col("filing_date"), "ERROR"),
                    ("future_filing", pl.col("filing_date") > as_of_date, "ERROR"),
                ])
                latest = frame.filter(pl.col("filing_date") <= end).group_by("cik").agg(
                    pl.col("filing_date").max().alias("last_filing_date")
                )
                rows_check("stale_filing_companies", name, latest.filter(
                    pl.col("last_filing_date") < end - timedelta(days=180)), ["cik"], "WARNING")
            if name == "basics":
                rules.extend([
                    ("fiscal_coordinates", pl.col("fiscal_year").is_null() |
                     pl.col("fiscal_quarter").is_null() | ~pl.col("fiscal_quarter").is_between(1, 4), "ERROR"),
                    ("nonpositive_shares", pl.col("common_shares_outstanding") <= 0, "WARNING"),
                    ("nonpositive_assets", pl.col("total_assets") <= 0, "WARNING"),
                ])
                fiscal = frame.select("cik", "period_end", (
                    pl.col("fiscal_year").cast(pl.Int64) * 4 + pl.col("fiscal_quarter")
                ).alias("quarter_index")).sort(["cik", "period_end", "quarter_index"]).with_columns(
                    pl.col("quarter_index").diff().over("cik").alias("quarter_step")
                )
                rows_check("quarter_sequence_gaps", name, fiscal.filter(pl.col("quarter_step") != 1),
                           _FACT_KEYS, "WARNING", "Missing/nonmonotone fiscal quarters invalidate row-count TTM assumptions")
            if name == "companies":
                rules.append(("sector_missing", pl.col("sector").is_null() |
                              pl.col("sector").str.to_lowercase().is_in(["unknown", ""]), "WARNING"))
            if name in ("basics", "companies"):
                rules.append(("sector_gate_missing", pl.any_horizontal(pl.col(_GATES).is_null()), "ERROR"))
            predicates(name, frame, keys, rules)
            frames[name] = frame
        except (OSError, pl.exceptions.PolarsError) as error:
            check("scan_failed", name, 1, severity=severity, details=f"{type(error).__name__}: {error}")

    def unmatched(left: str, right: str, keys: list[str], severity: str = "ERROR") -> None:
        if left not in frames or right not in frames:
            return
        with scan_guard(left, f"unmatched_{right}"):
            missing = frames[left].select(keys).unique().join(
                frames[right].select(keys).unique(), on=keys, how="anti"
            )
            rows_check(f"unmatched_{right}", left, missing, keys, severity)

    for name in ("basics", "quality", "red_flags"):
        unmatched(name, "companies", ["cik"])
    for name in ("quality", "red_flags"):
        unmatched(name, "basics", _FACT_KEYS)
        unmatched("basics", name, _FACT_KEYS, "WARNING")
    unmatched("quality", "red_flags", _FACT_KEYS)
    unmatched("red_flags", "quality", _FACT_KEYS)

    @scan_guard("quality", "filing_provenance")
    def validate_filing_provenance() -> None:
        dates = frames["quality"].select(*_FACT_KEYS, "filing_date").unique().join(
            frames["basics"].group_by(_FACT_KEYS).agg(
                pl.col("filing_date").min().alias("basic_min_filing"),
                pl.col("filing_date").max().alias("basic_max_filing"),
            ), on=_FACT_KEYS, how="inner",
        )
        rows_check("filing_provenance_mismatch", "quality", dates.filter(
            (pl.col("filing_date") != pl.col("basic_min_filing")) |
            (pl.col("filing_date") != pl.col("basic_max_filing"))), _FACT_KEYS)

    @scan_guard("basics", "sector_gates")
    def validate_sector_gates() -> None:
        gates = frames["basics"].select(*_FACT_KEYS, *_GATES).join(
            frames["companies"].group_by("cik").agg(*[
                expression for column in _GATES for expression in (
                    pl.col(column).min().alias(f"{column}_min"),
                    pl.col(column).max().alias(f"{column}_max"),
                )
            ]), on="cik", how="inner",
        )
        rows_check("sector_gate_mismatch", "basics", gates.filter(pl.any_horizontal([
            ~pl.col(column).eq_missing(pl.col(f"{column}_{bound}"))
            for column in _GATES for bound in ("min", "max")
        ])), _FACT_KEYS)

    @scan_guard("red_flags", "flag_consistency")
    def validate_flags() -> None:
        red_rules = [
            ("sloan_accruals", "sloan_accruals_flag", pl.col("sloan_accruals").abs() > 0.10),
            ("cfo_ni_divergence_count_8q", "cfo_ni_divergence_flag", pl.col("cfo_ni_divergence_count_8q") >= 6),
            ("beneish_m_score", "beneish_m_score_flag", pl.col("beneish_m_score") > -1.78),
            ("altman_z_double_prime_score", "altman_z_score_flag", pl.col("altman_z_double_prime_score") < 1.1),
            ("goodwill_impairment_trailing_3y", "goodwill_impairment_flag_3y", pl.col("goodwill_impairment_trailing_3y") > 0),
            ("inventory_revenue_divergence", "inventory_revenue_divergence_flag", pl.col("inventory_revenue_divergence") > 0.10),
        ]
        predicates("red_flags", frames["red_flags"], _FACT_KEYS, [
            (f"consistent_{flag}", pl.col(metric).is_not_null() &
             ~pl.col(flag).eq_missing(expected), "ERROR") for metric, flag, expected in red_rules
        ])
        if "basics" in frames:
            sector_flags = frames["red_flags"].join(frames["basics"].group_by(_FACT_KEYS).agg(
                pl.col("is_financial").max(), pl.col("is_physical_goods").min(),
            ), on=_FACT_KEYS, how="inner")
            predicates("red_flags", sector_flags, _FACT_KEYS, [
                ("altman_sector_gate", pl.col("is_financial") &
                 (pl.col("altman_z_double_prime_score").is_not_null() | pl.col("altman_z_score_flag").is_not_null()), "ERROR"),
                ("inventory_sector_gate", ~pl.col("is_physical_goods") &
                 (pl.col("inventory_revenue_divergence").is_not_null() | pl.col("inventory_revenue_divergence_flag").is_not_null()), "ERROR"),
            ])

    if "quality" in frames and "basics" in frames:
        validate_filing_provenance()
    if "basics" in frames and "companies" in frames:
        validate_sector_gates()
    if "red_flags" in frames:
        validate_flags()

    company_prices: pl.LazyFrame | None = None

    @scan_guard("prices", "price_integrity_and_coverage")
    def validate_prices() -> None:
        nonlocal company_prices
        prices = frames["prices"]
        adjusted = pl.when(pl.col("adjustment") == "unknown").then(None).otherwise(pl.col("adjustment") != "raw")
        matched = pl.col("mapping_status").is_in(["matched_exact", "matched_ticker_only"])
        mapped = pl.col("cik").is_not_null()
        primary = pl.col("is_primary_series")
        known_primary_reason = pl.col("primary_selection_reason").is_in([
            "company_primary_ticker", "highest_trailing_252d_dollar_volume",
        ]).fill_null(False)
        ohlc = ["open", "high", "low", "close"]
        predicates("prices", prices, _PRICE_KEYS, [
            ("invalid_ohlc", pl.any_horizontal([
                pl.col(column).is_null() | ~pl.col(column).cast(pl.Float64).is_finite() |
                (pl.col(column) <= 0) for column in ohlc
            ]) | (pl.col("low") > pl.col("high")) | (pl.col("open") < pl.col("low")) |
             (pl.col("open") > pl.col("high")) | (pl.col("close") < pl.col("low")) |
             (pl.col("close") > pl.col("high")), "ERROR"),
            ("invalid_volume", pl.col("volume").is_null() | ~pl.col("volume").cast(pl.Float64).is_finite() |
             (pl.col("volume") < 0), "ERROR"),
            ("zero_volume", pl.col("volume") == 0, "WARNING"),
            ("future_trade_date", pl.col("trade_date") > as_of_date, "ERROR"),
            ("ticker_format", (pl.col("ticker") == "") |
             (pl.col("ticker") != pl.col("ticker").str.strip_chars().str.to_uppercase()), "ERROR"),
            ("source_metadata", pl.col("source").str.strip_chars() == "", "ERROR"),
            ("adjustment_metadata", ~pl.col("adjustment").is_in(_ADJUSTMENTS) |
             ~pl.col("is_adjusted").eq_missing(adjusted), "ERROR"),
            ("instrument_metadata", pl.col("instrument_type").is_null() |
             ~pl.col("instrument_type").is_in(["STOCK", "ETF", "UNKNOWN"]), "ERROR"),
            ("mapping_consistency", pl.col("mapping_status").is_null() |
             ~pl.col("mapping_status").is_in(["matched_exact", "matched_ticker_only", "unmatched", "ambiguous", "excluded_non_stock"]) |
             (matched != mapped) | (matched != pl.col("company_ticker").is_not_null()) |
             ((pl.col("instrument_type") != "STOCK") & (mapped | (pl.col("mapping_status") != "excluded_non_stock"))) |
             ((pl.col("instrument_type") == "STOCK") & (pl.col("mapping_status") == "excluded_non_stock")) |
             (matched & (pl.col("ticker").str.replace_all(r"[^A-Z0-9]", "") !=
                         pl.col("company_ticker").str.to_uppercase().str.replace_all(r"[^A-Z0-9]", ""))), "ERROR"),
            ("primary_consistency", primary.is_null() | (primary & (~mapped | (pl.col("instrument_type") != "STOCK"))) |
             (primary != known_primary_reason) | (~primary & pl.col("primary_selection_reason").is_not_null()), "ERROR"),
        ])
        basis = prices.group_by("source", "adjustment", "instrument_type").agg(pl.len().alias("rows"))
        coverage["price_bases"] = _group_summary(basis, ["source", "adjustment", "instrument_type"])
        selected = prices.filter((pl.col("source") == selected_source) & (pl.col("adjustment") == selected_adjustment))
        in_window = pl.col("trade_date") <= end
        if requested_start is not None:
            in_window &= pl.col("trade_date") >= requested_start
        selected_counts = _collect(selected.select(
            pl.len().alias("rows"), in_window.fill_null(False).sum().alias("window_rows"),
        )).row(0, named=True)
        check("selected_basis_available", "prices", int(selected_counts["rows"] == 0),
              details={"source": selected_source, "adjustment": selected_adjustment})
        check("selected_basis_unknown", "prices", int(selected_adjustment == "unknown"), severity="WARNING",
              details="Unknown is neither verified raw nor verified adjusted; no total-return claim")
        unique_keys("prices", selected, ["ticker", "trade_date"], "selected_ticker_date")
        company_prices = selected.filter(primary & (pl.col("instrument_type") == "STOCK") & mapped)
        unique_keys("prices", company_prices, ["cik", "trade_date"], "selected_company_date")
        primary_counts = selected.filter(mapped & (pl.col("instrument_type") == "STOCK")).group_by("cik").agg(
            pl.col("ticker").filter(primary).n_unique().alias("primary_tickers")
        )
        rows_check("one_primary_ticker_per_company", "prices", primary_counts.filter(
            pl.col("primary_tickers") != 1), ["cik"])
        ticker_mapping = prices.group_by("ticker").agg(
            pl.col("cik").n_unique().alias("cik_variants"),
            pl.col("instrument_type").n_unique().alias("type_variants"),
            pl.col("is_primary_series").n_unique().alias("primary_variants"),
        )
        rows_check("ticker_annotation_conflicts", "prices", ticker_mapping.filter(
            pl.any_horizontal(pl.col("cik_variants", "type_variants", "primary_variants") > 1)), ["ticker"])
        if "companies" in frames:
            rows_check("unmatched_companies", "prices", prices.filter(mapped).select("cik").unique().join(
                frames["companies"].select("cik").unique(), on="cik", how="anti"), ["cik"])
            company_tickers = frames["companies"].select("cik", pl.col("tickers").str.split("|").alias("company_ticker")).explode(
                "company_ticker"
            ).with_columns(pl.col("company_ticker").str.to_uppercase().str.replace_all(r"[^A-Z0-9]", ""))
            mapped_tickers = prices.filter(mapped).select("cik", "company_ticker").unique().with_columns(
                pl.col("company_ticker").str.to_uppercase().str.replace_all(r"[^A-Z0-9]", "")
            )
            rows_check("ticker_company_ownership", "prices", mapped_tickers.join(
                company_tickers.unique(), on=["cik", "company_ticker"], how="anti"), ["cik", "company_ticker"])
        window = selected.filter(in_window)
        check("selected_window_nonempty", "prices", int(selected_counts["window_rows"] == 0))
        grouped_coverage("prices", window, "trade_date", list(_MARKET_VALUES))
        latest = _collect(selected.filter(pl.col("trade_date") <= end).group_by("ticker").agg(
            pl.col("trade_date").min().alias("first_date"),
            pl.col("trade_date").max().alias("last_date"),
            pl.col("trade_date").n_unique().alias("observations"),
            (pl.col("trade_date") <= (requested_start or end)).sum().alias("warmup_observations"),
        )).lazy()
        rows_check("stale_price_tickers", "prices", latest.filter(
            pl.col("last_date") < end - timedelta(days=7)), ["ticker"], "WARNING")
        rows_check("momentum_warmup_shortfall", "prices", latest.filter(
            pl.col("warmup_observations") < 253), ["ticker"], "WARNING",
            "Observed rows before/at requested start, or effective end; not exchange sessions")
        benchmark = window.filter(pl.col("ticker") == benchmark_ticker)
        session_table = _collect(benchmark.select("trade_date").unique().sort("trade_date")).with_row_index("session")
        session_count = session_table.height
        check("benchmark_available", "prices", int(session_count == 0), details={"ticker": benchmark_ticker})
        checks.append({"check_id": "exchange_calendar", "dataset": "prices", "severity": "WARNING",
                       "status": "UNAVAILABLE", "counts": {}, "examples": [],
                       "details": "No exchange calendar validated. Observed benchmark dates are only a proxy; zero gaps is not proof of gapless history."})
        if session_count:
            sessions = session_table.lazy()
            observed = window.select("ticker", "trade_date").join(sessions, on="trade_date", how="inner")
            gaps = _collect(observed.group_by("ticker").agg(
                pl.col("session").min().cast(pl.Int64).alias("first_session"),
                pl.col("session").max().cast(pl.Int64).alias("last_session"),
                pl.col("session").n_unique().cast(pl.Int64).alias("observed_sessions"),
            ).with_columns(
                (pl.col("last_session") - pl.col("first_session") + 1 - pl.col("observed_sessions")).alias("internal_missing_proxy_dates"),
                pl.col("first_session").alias("leading_missing_proxy_dates"),
                (session_count - 1 - pl.col("last_session")).alias("trailing_missing_proxy_dates"),
            )).lazy()
            coverage["benchmark_proxy"] = {
                "benchmark_dates": session_count, "calendar_validated": False,
                "totals": _collect(gaps.select(pl.col(
                    "internal_missing_proxy_dates", "leading_missing_proxy_dates", "trailing_missing_proxy_dates"
                ).sum())).row(0, named=True),
                "listing_lifetimes_known": False,
            }
            rows_check("observed_benchmark_internal_gaps", "prices", gaps.filter(
                pl.col("internal_missing_proxy_dates") > 0), ["ticker"], "WARNING")
            rows_check("observed_benchmark_edge_shortfall", "prices", gaps.filter(
                (pl.col("leading_missing_proxy_dates") + pl.col("trailing_missing_proxy_dates")) > 0), ["ticker"], "WARNING",
                "May reflect IPO/delisting/halts; listing lifetimes are not available")
            rows_check("dates_outside_benchmark_proxy", "prices", window.select("ticker", "trade_date").unique().join(
                sessions.select("trade_date"), on="trade_date", how="anti"), ["ticker", "trade_date"], "WARNING",
                "May indicate missing benchmark data or different sessions, not a proven exchange-calendar defect")
            first_session = session_table["trade_date"].min()
            last_session = session_table["trade_date"].max()
            if not isinstance(first_session, date) or not isinstance(last_session, date):
                raise ValueError("benchmark session bounds must be dates")
            check("benchmark_requested_range", "prices", int(
                (requested_start is not None and first_session > requested_start + timedelta(days=7)) or
                last_session < end - timedelta(days=7)), severity="WARNING",
                details={"first": first_session, "last": last_session,
                         "tolerance_calendar_days": 7, "calendar_validated": False})

    eligible_counts: dict[str, int] = {}

    @scan_guard("prices", "scenario_input_availability")
    def validate_availability(company_prices: pl.LazyFrame) -> None:
        eligible_prices = company_prices.filter(pl.col("trade_date") <= end)
        if requested_start is not None:
            eligible_prices = eligible_prices.filter(pl.col("trade_date") >= requested_start)
        market_coverage = _collect(eligible_prices.group_by("cik").agg(
            pl.col("trade_date").max().alias("last_price_date"),
            (pl.col("momentum_12_1_price_return").is_not_null() &
             pl.col("median_dollar_volume_63d").is_not_null()).any().alias("qvm_market_available"),
        ))
        market_companies = market_coverage.lazy().select("cik")
        eligible_counts["priced_companies"] = market_coverage.height
        check("company_prices_available", "prices", int(eligible_counts["priced_companies"] == 0))
        for name in ("basics", "quality", "red_flags"):
            if name in frames:
                rows_check("companies_without_selected_prices", name, frames[name].select("cik").unique().join(
                    market_companies, on="cik", how="anti"), ["cik"], "WARNING")
        if "basics" in frames:
            rows_check("priced_companies_without_basics", "prices", market_companies.join(
                frames["basics"].select("cik").unique(), on="cik", how="anti"), ["cik"], "WARNING")
        if all(name in frames for name in ("basics", "quality", "red_flags")):
            quality_available = pl.sum_horizontal([
                (pl.col(column).is_not_null() & pl.col(column).cast(pl.Float64).is_finite()).cast(pl.Int8)
                for column in QUALITY_WEIGHTS
            ]) >= 3
            eligible = frames["quality"].filter((pl.col("filing_date") <= end) & quality_available).select(*_FACT_KEYS, "filing_date").unique().join(
                frames["basics"].filter((pl.col("filing_date") <= end) &
                    (pl.col("common_shares_outstanding") > 0)).select(_FACT_KEYS).unique(),
                on=_FACT_KEYS, how="inner",
            ).join(frames["red_flags"].select(_FACT_KEYS).unique(), on=_FACT_KEYS, how="inner").join(
                market_coverage.lazy().select("cik", "last_price_date"),
                on="cik", how="inner",
            ).filter(pl.col("filing_date") <= pl.col("last_price_date")).select(_FACT_KEYS).unique()
            fcf_keys = frames["quality"].filter(pl.col("fcf_ttm").is_not_null()).select(_FACT_KEYS).unique().with_columns(
                pl.lit(True).alias("fcf_available")
            )
            availability = eligible.join(fcf_keys, on=_FACT_KEYS, how="left").join(
                market_coverage.lazy().select("cik", "qvm_market_available"), on="cik", how="left",
            )
            eligible_counts.update(_collect(availability.select(
                pl.len().alias("quality_input_rows"),
                (pl.col("fcf_available") & pl.col("qvm_market_available")).fill_null(False).sum().alias("qvm_input_rows"),
            )).row(0, named=True))
            check("quality_inputs_available", "quality", int(eligible_counts["quality_input_rows"] == 0))

    if "prices" in frames:
        validate_prices()
    if company_prices is not None:
        validate_availability(company_prices)
    coverage["scenario_input_availability"] = {
        **eligible_counts,
        "note": "Necessary input overlap only; not proof of causal rebalance-date/execution availability or forward horizons",
    }

    dependencies: dict[str, Any] = {}
    for name, reason in {
        "fx": "EUR/USD orientation, dated coverage and executable conversion costs are not validated",
        "dividends": "Dated cash distributions, reinvestment and withholding are not validated",
        "corporate_actions": "Splits, adjustments, delistings and terminal payouts are not validated",
        "historical_membership": "Current security/company mappings do not establish a survivorship-controlled historical universe",
        "point_in_time_fundamentals": "Bulk filing dates are first-available dates, but values are latest restated facts, not as-known-at-the-time evidence",
        "tax_rules": "Historical tax/account eligibility rules and fee assumptions are not validated",
    }.items():
        dependencies[name] = {
            "status": "UNVALIDATED" if name in paths else "ABSENT",
            "reason": reason,
        }
        checks.append({"check_id": f"dependency_{name}", "dataset": name, "severity": "WARNING",
                       "status": "UNAVAILABLE", "counts": {"supplied": int(name in paths)},
                       "examples": [], "details": reason})
    for name, item in inventory.items():
        if "mtime_ns" in item:
            try:
                current = Path(item["path"]).stat()
                changed = (current.st_size, current.st_mtime_ns) != (item["size_bytes"], item["mtime_ns"])
            except OSError:
                changed = True
            check("input_unchanged", name, int(changed),
                  severity="ERROR" if name in _REQUIRED else "WARNING",
                  details="Size/mtime rechecked after all scans; inputs must remain immutable for reuse")

    core_blocked = any(item["severity"] == "ERROR" and item["status"] == "FAIL" for item in checks)
    scenarios = {
        "retrospective_price_only": {
            "status": "BLOCKED" if core_blocked else "LIMITED",
            "reasons": ["Core integrity failures"] if core_blocked else [
                "Current universe/mapping, unverified adjustment semantics and non-PIT fundamentals",
                "Observed benchmark sessions only; no dividends, FX or tax simulation",
            ],
        },
        "retrospective_qvm_price_only": {
            "status": "BLOCKED" if core_blocked or not eligible_counts.get("qvm_input_rows") else "LIMITED",
            "reasons": ["Requires core integrity and overlapping FCF, momentum and liquidity inputs; causal horizon checks remain necessary"],
        },
        "eur_after_tax": {"status": "BLOCKED", "dependencies": ["fx", "tax_rules", "dividends", "corporate_actions"]},
        "total_return": {"status": "BLOCKED", "dependencies": ["dividends", "corporate_actions"]},
        "survivorship_controlled_point_in_time": {
            "status": "BLOCKED", "dependencies": ["historical_membership", "point_in_time_fundamentals", "corporate_actions"],
        },
    }
    report = {
        "validation_version": _VERSION,
        "run": {"generated_at": datetime.now(timezone.utc).isoformat()},
        "config": config, "inventory": inventory, "checks": checks, "coverage": coverage,
        "dependencies": dependencies, "scenario_readiness": scenarios,
        "status": "BLOCKED" if core_blocked else "LIMITED", "core_blocked": core_blocked,
        "config_fingerprint": _digest(config), "inventory_fingerprint": _digest(inventory),
    }
    report["findings_fingerprint"] = _digest({key: value for key, value in report.items() if key != "run"})
    return _json_safe(report)


def _main() -> int:
    parser = argparse.ArgumentParser(description="Validate local backtest inputs only; no simulation or downloads")
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--as-of-date", type=date.fromisoformat, required=True)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--benchmark-ticker", default="IVV")
    parser.add_argument("--selected-source", default="alpaca_sip")
    parser.add_argument("--selected-adjustment", default="all", choices=_ADJUSTMENTS)
    parser.add_argument("--requested-start", type=date.fromisoformat)
    parser.add_argument("--requested-end", type=date.fromisoformat)
    args = parser.parse_args()
    modelled = args.project_root.resolve() / "data" / "modelled"
    output = args.output_dir.resolve() if args.output_dir else modelled / "backtest" / "validation"
    paths = {name: modelled / relative for name, relative in _DEFAULT_FILES.items()}
    report = validate_backtest_inputs(
        paths, args.as_of_date, args.benchmark_ticker, args.selected_source,
        args.selected_adjustment, args.requested_start, args.requested_end,
    )
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8",
    )
    summary = [
        "# Backtest Input Validation", "", f"Status: {report['status']}",
        f"Core blocked: {report['core_blocked']}", f"As of: {args.as_of_date}",
        f"Findings fingerprint: {report['findings_fingerprint']}", "", "## Scenarios", "",
        *[f"- {name}: {item['status']}" for name, item in report["scenario_readiness"].items()],
        "", "## Findings", "",
        *[f"- {item['severity']} {item['dataset']}.{item['check_id']}: "
          f"{json.dumps(item['counts'], ensure_ascii=False)}; {item['details']}"
          for item in report["checks"] if item["status"] != "PASS"],
        "", "No scenarios executed. Benchmark date checks are a proxy, not an exchange-calendar guarantee.",
    ]
    (output / "summary.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print(f"{report['status']}: {output / 'report.json'}")
    return 1 if report["core_blocked"] else 0


if __name__ == "__main__":
    raise SystemExit(_main())