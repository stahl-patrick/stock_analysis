from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from stock_analysis.backtest.validate_backtest_inputs import validate_backtest_inputs
from stock_analysis.features import QUALITY_TABLE_COLUMNS, RED_FLAG_TABLE_COLUMNS


_AS_OF = date(2024, 9, 13)
_CIK = "0000000001"
_BASIC_VALUES = (
    "revenue", "net_income", "operating_income", "operating_cash_flow", "cost_of_revenue",
    "sga_expense", "depreciation_and_amortization", "capex", "goodwill_impairment",
    "total_assets", "total_liabilities", "stockholders_equity", "total_current_assets",
    "total_current_liabilities", "accounts_receivable", "inventory", "goodwill",
    "long_term_debt", "retained_earnings", "property_plant_equipment", "common_shares_outstanding",
)


@pytest.fixture
def paths(tmp_path: Path) -> dict[str, Path]:
    periods = [date(2023, 9, 30), date(2023, 12, 31), date(2024, 3, 31), date(2024, 6, 30)]
    keys = {"cik": [_CIK] * 4, "period_end": periods}
    filings = [period + timedelta(days=45) for period in periods]
    companies = pl.DataFrame({
        "cik": [_CIK], "sector": ["Technology"], "tickers": ["AAA"],
        "is_financial": [False], "is_utility": [False], "is_physical_goods": [True],
    })
    basics = pl.DataFrame({
        **keys, "filing_date": filings, "fiscal_year": [2023, 2023, 2024, 2024],
        "fiscal_quarter": [3, 4, 1, 2], **{column: [10.0] * 4 for column in _BASIC_VALUES},
        "is_financial": [False] * 4, "is_utility": [False] * 4, "is_physical_goods": [True] * 4,
    })
    quality = pl.DataFrame({
        **keys, "filing_date": filings, **{column: [1.0] * 4 for column in QUALITY_TABLE_COLUMNS},
    })
    red_flags = pl.DataFrame({
        **keys, **{column: ([False] if "_flag" in column else [0.0]) * 4
                   for column in RED_FLAG_TABLE_COLUMNS},
    }).with_columns(pl.lit(-3.0).alias("beneish_m_score"), pl.lit(3.0).alias("altman_z_double_prime_score"))
    prices = pl.DataFrame({
        "ticker": ["AAA"] * 5 + ["IVV"] * 5,
        "trade_date": [date(2024, 9, day) for day in range(9, 14)] * 2,
        "source": ["alpaca_sip"] * 10, "adjustment": ["all"] * 10,
        "is_adjusted": [True] * 10,
        "instrument_type": ["STOCK"] * 5 + ["ETF"] * 5,
        "cik": [_CIK] * 5 + [None] * 5,
        "company_ticker": ["AAA"] * 5 + [None] * 5,
        "mapping_status": ["matched_exact"] * 5 + ["excluded_non_stock"] * 5,
        "is_primary_series": [True] * 5 + [False] * 5,
        "primary_selection_reason": ["company_primary_ticker"] * 5 + [None] * 5,
        "open": [10.0] * 10, "high": [12.0] * 10, "low": [9.0] * 10,
        "close": [11.0] * 10, "volume": [1000.0] * 10,
        "dollar_volume": [11000.0] * 10, "median_dollar_volume_63d": [11000.0] * 10,
        "moving_average_200d": [10.0] * 10, "above_moving_average_200d": [True] * 10,
        "momentum_12_1_price_return": [0.1] * 10,
    })
    locations = {
        "companies": "companies/companies.parquet", "basics": "basics/bulk_company_basics.parquet",
        "quality": "quality_features/bulk_features.parquet", "red_flags": "red_flags/bulk_features.parquet",
        "prices": "market_data/daily_prices.parquet",
    }
    result = {name: tmp_path / "data" / "modelled" / relative for name, relative in locations.items()}
    for name, frame in {"companies": companies, "basics": basics, "quality": quality,
                        "red_flags": red_flags, "prices": prices}.items():
        result[name].parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(result[name], row_group_size=2)
    return result


def _finding(report: dict, dataset: str, check_id: str) -> dict:
    return next(item for item in report["checks"] if item["dataset"] == dataset and item["check_id"] == check_id)


def _change(paths: dict[str, Path], dataset: str, *expressions: pl.Expr) -> None:
    pl.read_parquet(paths[dataset]).with_columns(*expressions).write_parquet(paths[dataset], row_group_size=2)


def test_full_scan_rejects_nonfinite_financial_values(tmp_path: Path) -> None:
    path = tmp_path / "quality.parquet"
    pl.DataFrame({"ratio": [1.0, 2.0, float("nan"), float("inf")]}).write_parquet(
        path, row_group_size=2,
    )
    report = validate_backtest_inputs({"quality": path}, date(2026, 9, 13))
    finding = next(
        item for item in report["checks"]
        if item["dataset"] == "quality" and item["check_id"] == "finite_numeric_values"
    )
    assert finding["counts"] == {"ratio": 2}
    assert finding["status"] == "FAIL"
    assert report["inventory"]["quality"]["profile"]["rows"] == 4
    assert report["core_blocked"] is True
    json.dumps(report, allow_nan=False)


def test_valid_input_is_limited_not_economic_readiness(paths: dict[str, Path]) -> None:
    report = validate_backtest_inputs(paths, _AS_OF)
    failures = [item for item in report["checks"] if item["severity"] == "ERROR" and item["status"] == "FAIL"]
    assert failures == []
    assert report["core_blocked"] is False
    assert report["status"] == "LIMITED"
    assert report["scenario_readiness"]["retrospective_price_only"]["status"] == "LIMITED"
    assert report["scenario_readiness"]["retrospective_qvm_price_only"]["status"] == "LIMITED"
    for scenario in ("eur_after_tax", "total_return", "survivorship_controlled_point_in_time"):
        assert report["scenario_readiness"][scenario]["status"] == "BLOCKED"
    assert report["coverage"]["prices"]["company_count"] == 1
    assert report["coverage"]["prices"]["years"][0]["rows"] == 10
    assert report["coverage"]["scenario_input_availability"]["quality_input_rows"] == 4
    json.dumps(report, allow_nan=False)


def test_price_scans_reuse_reduced_coverage(paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    validator = importlib.import_module("stock_analysis.backtest.validate_backtest_inputs")
    original_collect = validator._collect
    collections: list[tuple[bool, list[str], int]] = []

    def tracked_collect(frame: pl.LazyFrame) -> pl.DataFrame:
        reads_prices = str(paths["prices"]) in frame.explain()
        result = original_collect(frame)
        collections.append((reads_prices, result.columns, result.height))
        return result

    monkeypatch.setattr(validator, "_collect", tracked_collect)
    report = validator.validate_backtest_inputs(paths, _AS_OF)
    price_collections = [item for item in collections if item[0]]
    assert report["core_blocked"] is False
    assert len(collections) <= 65
    assert len(price_collections) <= 20
    assert sum("internal_missing_proxy_dates" in columns for _, columns, _ in price_collections) == 1
    assert sum("warmup_observations" in columns for _, columns, _ in price_collections) == 1
    assert sum("qvm_market_available" in columns for _, columns, _ in price_collections) == 1
    assert all(rows < 10 for _, _, rows in price_collections)


@pytest.mark.parametrize("error_type", [OSError, pl.exceptions.ComputeError])
@pytest.mark.parametrize("dataset,phase,column", [
    ("quality", "filing_provenance", "basic_min_filing"),
    ("prices", "price_integrity_and_coverage", "internal_missing_proxy_dates"),
    ("prices", "scenario_input_availability", "qvm_market_available"),
])
def test_late_scan_failure_preserves_blocking_report(
    paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch,
    error_type: type[Exception], dataset: str, phase: str, column: str,
) -> None:
    validator = importlib.import_module("stock_analysis.backtest.validate_backtest_inputs")
    original_collect = validator._collect
    failed = False

    def failing_collect(frame: pl.LazyFrame) -> pl.DataFrame:
        nonlocal failed
        if not failed and column in frame.explain():
            failed = True
            raise error_type("fixture late scan failure")
        return original_collect(frame)

    monkeypatch.setattr(validator, "_collect", failing_collect)
    report = validator.validate_backtest_inputs(paths, _AS_OF)
    assert failed
    assert report["core_blocked"] is True
    assert report["status"] == "BLOCKED"
    assert all(item["readable"] for item in report["inventory"].values())
    assert report["inventory"]["prices"]["profile"]["rows"] == 10
    assert _finding(report, "prices", "keys_duplicates")["status"] == "PASS"
    finding = _finding(report, dataset, "scan_failed")
    assert finding["severity"] == "ERROR"
    assert finding["details"] == {
        "phase": phase, "error": f"{error_type.__name__}: fixture late scan failure",
    }
    assert all(item["status"] == "BLOCKED" for item in report["scenario_readiness"].values())
    assert report["dependencies"]["fx"]["status"] == "ABSENT"
    assert all(_finding(report, name, "input_unchanged")["status"] == "PASS" for name in paths)
    if phase == "filing_provenance":
        assert _finding(report, "prices", "benchmark_available")["status"] == "PASS"
    json.dumps(report, allow_nan=False)


def test_group_summary_retains_total_and_bounded_sorted_examples() -> None:
    validator = importlib.import_module("stock_analysis.backtest.validate_backtest_inputs")
    frame = pl.DataFrame({
        "year": [None, *range(2024, 1900, -1)], "rows": [1] * 125,
    }).lazy()
    summary = validator._group_summary(frame, ["year"], 100)
    assert summary["groups"] == 125
    assert summary["examples"] == [{"year": year, "rows": 1} for year in range(1901, 2001)]
    assert validator._group_summary(frame.head(0), ["year"]) == {"groups": 0, "examples": []}


@pytest.mark.parametrize("dataset", ["companies", "basics", "quality", "red_flags", "prices"])
def test_missing_required_file_does_not_skip_other_datasets(paths: dict[str, Path], dataset: str) -> None:
    paths[dataset].unlink()
    report = validate_backtest_inputs(paths, _AS_OF)
    assert report["core_blocked"] is True
    assert report["inventory"][dataset]["readable"] is False
    assert sum(item["readable"] for item in report["inventory"].values()) == 4


def test_corrupt_parquet_is_reported(paths: dict[str, Path]) -> None:
    paths["prices"].write_bytes(b"not a parquet file")
    report = validate_backtest_inputs(paths, _AS_OF)
    assert report["core_blocked"] is True
    assert report["inventory"]["prices"]["readable"] is False
    assert _finding(report, "prices", "scan_failed")["status"] == "FAIL"


@pytest.mark.parametrize("dataset,column,dtype", [
    ("prices", "trade_date", pl.String), ("basics", "revenue", pl.String),
    ("quality", "fcf_margin", pl.String), ("red_flags", "sloan_accruals_flag", pl.Int8),
    ("companies", "cik", pl.Int64),
])
def test_wrong_types_are_not_silently_coerced(paths: dict[str, Path], dataset: str, column: str, dtype: pl.DataType) -> None:
    _change(paths, dataset, pl.col(column).cast(dtype))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, dataset, "schema")["details"]["wrong_types"][column]["actual"] == str(dtype)
    assert report["core_blocked"] is True


def test_missing_feature_column_is_structural(paths: dict[str, Path]) -> None:
    pl.read_parquet(paths["red_flags"]).drop("beneish_m_score_flag").write_parquet(paths["red_flags"])
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "red_flags", "schema")["details"]["missing_columns"] == ["beneish_m_score_flag"]
    assert report["core_blocked"] is True


@pytest.mark.parametrize("dataset", ["companies", "basics", "quality", "red_flags", "prices"])
def test_duplicate_grain_blocks_join_fanout(paths: dict[str, Path], dataset: str) -> None:
    frame = pl.read_parquet(paths[dataset])
    pl.concat([frame, frame.head(1)]).write_parquet(paths[dataset])
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, dataset, "keys_duplicates")["counts"] == {
        "duplicate_groups": 1, "affected_rows": 2, "excess_rows": 1,
    }
    assert report["core_blocked"] is True


def test_null_duplicate_keys_keep_both_counts(paths: dict[str, Path]) -> None:
    original = pl.read_parquet(paths["prices"])
    null_key = original.head(1).with_columns(pl.lit(None, dtype=pl.String).alias("ticker"))
    pl.concat([original, null_key, null_key]).write_parquet(paths["prices"])
    report = validate_backtest_inputs(paths, _AS_OF)
    assert report["inventory"]["prices"]["profile"]["rows"] == 12
    assert _finding(report, "prices", "keys_null")["counts"] == {"affected": 2}
    assert _finding(report, "prices", "keys_duplicates")["counts"] == {
        "duplicate_groups": 1, "affected_rows": 2, "excess_rows": 1,
    }
    assert report["core_blocked"] is True


@pytest.mark.parametrize("missing_market", [False, True])
def test_qvm_coverage_requires_same_company_and_fundamental_period(
    paths: dict[str, Path], missing_market: bool,
) -> None:
    _change(paths, "quality", pl.when(pl.col("period_end") < date(2024, 1, 1))
            .then(pl.col("fcf_ttm")).otherwise(None).alias("fcf_ttm"))
    if missing_market:
        _change(paths, "prices", pl.when(pl.col("ticker") == "AAA")
                .then(None).otherwise(pl.col("momentum_12_1_price_return"))
                .alias("momentum_12_1_price_return"))
    report = validate_backtest_inputs(paths, _AS_OF)
    availability = report["coverage"]["scenario_input_availability"]
    assert report["core_blocked"] is False
    assert availability["quality_input_rows"] == 4
    assert availability["qvm_input_rows"] == (0 if missing_market else 2)
    assert report["scenario_readiness"]["retrospective_qvm_price_only"]["status"] == (
        "BLOCKED" if missing_market else "LIMITED"
    )


def test_market_coverage_reuse_respects_requested_window(paths: dict[str, Path]) -> None:
    _change(paths, "prices", pl.when(pl.col("trade_date") < date(2024, 9, 12))
            .then(pl.col("median_dollar_volume_63d")).otherwise(None).alias("median_dollar_volume_63d"))
    report = validate_backtest_inputs(paths, _AS_OF, requested_start=date(2024, 9, 12))
    assert report["core_blocked"] is False
    assert report["coverage"]["prices"]["years"][0]["rows"] == 4
    assert report["coverage"]["scenario_input_availability"]["quality_input_rows"] == 4
    assert report["coverage"]["scenario_input_availability"]["qvm_input_rows"] == 0
    assert report["coverage"]["benchmark_proxy"]["benchmark_dates"] == 2


def test_raw_adjusted_and_provider_observations_can_coexist(paths: dict[str, Path]) -> None:
    original = pl.read_parquet(paths["prices"])
    raw = original.with_columns(pl.lit("raw").alias("adjustment"), pl.lit(False).alias("is_adjusted"))
    other = raw.with_columns(pl.lit("alpaca_iex").alias("source"))
    legacy = original.with_columns(
        pl.lit("stooq").alias("source"), pl.lit("unknown").alias("adjustment"),
        pl.lit(None, dtype=pl.Boolean).alias("is_adjusted"),
    )
    pl.concat([original, raw, other, legacy]).write_parquet(paths["prices"])
    report = validate_backtest_inputs(paths, _AS_OF)
    assert report["core_blocked"] is False
    assert report["inventory"]["prices"]["profile"]["rows"] == 40
    assert _finding(report, "prices", "selected_company_date_duplicates")["status"] == "PASS"
    assert report["coverage"]["prices"]["years"][0]["rows"] == 10


@pytest.mark.parametrize("column,value,check_id", [
    ("close", float("nan"), "invalid_ohlc"), ("open", float("inf"), "invalid_ohlc"),
    ("low", -1.0, "invalid_ohlc"), ("high", 8.0, "invalid_ohlc"),
    ("close", 13.0, "invalid_ohlc"), ("open", 8.0, "invalid_ohlc"),
    ("volume", -1.0, "invalid_volume"), ("volume", float("inf"), "invalid_volume"),
    ("volume", None, "invalid_volume"),
])
def test_invalid_prices_and_volume(paths: dict[str, Path], column: str, value: float | None, check_id: str) -> None:
    _change(paths, "prices", pl.lit(value, dtype=pl.Float64).alias(column))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "prices", check_id)["counts"]["affected"] == 10
    assert len(_finding(report, "prices", check_id)["examples"]) == 5
    assert report["core_blocked"] is True
    json.dumps(report, allow_nan=False)


def test_full_scan_checks_rows_outside_requested_window(paths: dict[str, Path]) -> None:
    _change(paths, "prices", pl.when(pl.col("trade_date") == _AS_OF).then(float("nan")).otherwise(pl.col("close")).alias("close"))
    report = validate_backtest_inputs(paths, _AS_OF, requested_end=date(2024, 9, 11))
    assert _finding(report, "prices", "invalid_ohlc")["counts"]["affected"] == 2


@pytest.mark.parametrize("dataset,column", [("basics", "revenue"), ("quality", "fcf_margin"), ("red_flags", "dso")])
def test_financial_nan_is_never_treated_as_feature_availability(paths: dict[str, Path], dataset: str, column: str) -> None:
    _change(paths, dataset, pl.lit(float("nan")).alias(column))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, dataset, "finite_numeric_values")["counts"][column] == 4
    assert all(year[f"available:{column}"] == 0 for year in report["coverage"][dataset]["years"])
    assert report["scenario_readiness"]["retrospective_price_only"]["status"] == "BLOCKED"


def test_warmup_and_sector_nulls_are_diagnostics(paths: dict[str, Path]) -> None:
    _change(paths, "quality", pl.lit(None).alias("revenue_acceleration"), pl.lit(None).alias("roa_volatility_12q"))
    _change(paths, "red_flags", pl.lit(None).alias("beneish_m_score"), pl.lit(None).alias("beneish_m_score_flag"))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert report["core_blocked"] is False
    assert _finding(report, "red_flags", "feature_missing_values")["counts"]["beneish_m_score"] == 4
    assert report["coverage"]["red_flags"]["years"][0]["available:beneish_m_score"] == 0
    assert _finding(report, "prices", "momentum_warmup_shortfall")["severity"] == "WARNING"


def test_missing_all_quality_inputs_blocks_quality_research(paths: dict[str, Path]) -> None:
    _change(paths, "quality", *[pl.lit(None).alias(column) for column in QUALITY_TABLE_COLUMNS])
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "quality", "quality_inputs_available")["status"] == "FAIL"


@pytest.mark.parametrize("expression,check_id", [
    (pl.lit(False).alias("is_adjusted"), "adjustment_metadata"),
    (pl.lit("ambiguous").alias("mapping_status"), "mapping_consistency"),
    (pl.lit(True).alias("is_primary_series"), "primary_consistency"),
    (pl.lit("UNKNOWN").alias("instrument_type"), "mapping_consistency"),
])
def test_mapping_and_basis_consistency(paths: dict[str, Path], expression: pl.Expr, check_id: str) -> None:
    _change(paths, "prices", expression)
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "prices", check_id)["status"] == "FAIL"
    assert report["core_blocked"] is True


def test_multiple_primary_tickers_block_company_join(paths: dict[str, Path]) -> None:
    frame = pl.read_parquet(paths["prices"])
    other = frame.filter(pl.col("ticker") == "AAA").with_columns(pl.lit("BBB").alias("ticker"), pl.lit("BBB").alias("company_ticker"))
    pl.concat([frame, other]).write_parquet(paths["prices"])
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "prices", "selected_company_date_duplicates")["counts"]["duplicate_groups"] == 5
    assert _finding(report, "prices", "one_primary_ticker_per_company")["counts"]["affected"] == 1


def test_unmatched_company_and_period_keys(paths: dict[str, Path]) -> None:
    _change(paths, "red_flags", pl.lit("0000000099").alias("cik"))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "red_flags", "unmatched_companies")["counts"]["affected"] == 1
    assert _finding(report, "red_flags", "unmatched_basics")["counts"]["affected"] == 4
    assert _finding(report, "quality", "unmatched_red_flags")["counts"]["affected"] == 4


def test_basics_warmup_rows_without_features_are_diagnostic(paths: dict[str, Path]) -> None:
    for dataset in ("quality", "red_flags"):
        pl.read_parquet(paths[dataset]).tail(2).write_parquet(paths[dataset])
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "basics", "unmatched_quality")["counts"]["affected"] == 2
    assert report["core_blocked"] is False


@pytest.mark.parametrize("dataset,column,value,check_id", [
    ("quality", "filing_date", date(2025, 1, 1), "future_filing"),
    ("basics", "filing_date", date(2023, 1, 1), "period_after_filing"),
    ("prices", "trade_date", date(2025, 1, 1), "future_trade_date"),
    ("basics", "filing_date", None, "filing_date_missing"),
])
def test_causal_dates(paths: dict[str, Path], dataset: str, column: str, value: date | None, check_id: str) -> None:
    _change(paths, dataset, pl.lit(value, dtype=pl.Date).alias(column))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, dataset, check_id)["status"] == "FAIL"
    assert report["core_blocked"] is True


def test_future_quality_filing_cannot_match_earlier_basic_provenance(paths: dict[str, Path]) -> None:
    _change(paths, "quality", (pl.col("filing_date") + pl.duration(days=1)).alias("filing_date"))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "quality", "filing_provenance_mismatch")["counts"]["affected"] == 4


def test_inconsistent_red_flag_threshold(paths: dict[str, Path]) -> None:
    _change(paths, "red_flags", pl.lit(0.5).alias("sloan_accruals"))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "red_flags", "consistent_sloan_accruals_flag")["counts"]["affected"] == 4


def test_missing_benchmark_in_selected_basis(paths: dict[str, Path]) -> None:
    _change(paths, "prices", pl.when(pl.col("ticker") == "IVV").then(pl.lit("other_provider")).otherwise(pl.col("source")).alias("source"))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "prices", "benchmark_available")["status"] == "FAIL"
    assert report["core_blocked"] is True


def test_observed_benchmark_gap_is_only_a_proxy(paths: dict[str, Path]) -> None:
    pl.read_parquet(paths["prices"]).filter(~((pl.col("ticker") == "AAA") &
        (pl.col("trade_date") == date(2024, 9, 11)))).write_parquet(paths["prices"])
    report = validate_backtest_inputs(paths, _AS_OF)
    assert report["coverage"]["benchmark_proxy"]["totals"]["internal_missing_proxy_dates"] == 1
    assert _finding(report, "prices", "observed_benchmark_internal_gaps")["counts"]["affected"] == 1
    assert _finding(report, "prices", "exchange_calendar")["status"] == "UNAVAILABLE"
    assert report["core_blocked"] is False


def test_shared_missing_date_is_not_claimed_gapless(paths: dict[str, Path]) -> None:
    pl.read_parquet(paths["prices"]).filter(pl.col("trade_date") != date(2024, 9, 11)).write_parquet(paths["prices"])
    report = validate_backtest_inputs(paths, _AS_OF)
    assert report["coverage"]["benchmark_proxy"]["totals"]["internal_missing_proxy_dates"] == 0
    assert report["coverage"]["benchmark_proxy"]["calendar_validated"] is False
    assert "not proof of gapless" in _finding(report, "prices", "exchange_calendar")["details"]


def test_supplied_fx_file_is_not_automatically_certified(paths: dict[str, Path], tmp_path: Path) -> None:
    fx = tmp_path / "fx.parquet"
    pl.DataFrame({"rate": [1.1]}).write_parquet(fx)
    report = validate_backtest_inputs({**paths, "fx": fx}, _AS_OF)
    assert report["inventory"]["fx"]["readable"] is True
    assert report["dependencies"]["fx"]["status"] == "UNVALIDATED"
    assert report["scenario_readiness"]["eur_after_tax"]["status"] == "BLOCKED"


def test_deterministic_findings_and_read_only_api(paths: dict[str, Path], tmp_path: Path) -> None:
    before = sorted(str(path) for path in tmp_path.rglob("*"))
    first = validate_backtest_inputs(paths, _AS_OF)
    second = validate_backtest_inputs(dict(reversed(list(paths.items()))), _AS_OF)
    first.pop("run")
    second.pop("run")
    assert first == second
    assert sorted(str(path) for path in tmp_path.rglob("*")) == before
    assert all(len(item["examples"]) <= 5 for item in first["checks"])
    _change(paths, "basics", pl.lit(123.0).alias("revenue"))
    changed = validate_backtest_inputs(paths, _AS_OF)
    assert changed["inventory_fingerprint"] != first["inventory_fingerprint"]
    assert changed["findings_fingerprint"] != first["findings_fingerprint"]
    assert changed["config_fingerprint"] == first["config_fingerprint"]


def test_invalid_request_dates_are_rejected(paths: dict[str, Path]) -> None:
    with pytest.raises(ValueError, match="requested_start"):
        validate_backtest_inputs(paths, _AS_OF, requested_start=date(2025, 1, 1))
    with pytest.raises(TypeError, match="datetime.date"):
        validate_backtest_inputs(paths, "2024-09-13")  # type: ignore[arg-type]


@pytest.mark.parametrize("dataset,column,dtype", [
    ("companies", "cik", pl.String), ("basics", "period_end", pl.Date),
    ("quality", "cik", pl.String), ("red_flags", "period_end", pl.Date),
    ("prices", "ticker", pl.String),
])
def test_null_keys_block(paths: dict[str, Path], dataset: str, column: str, dtype: pl.DataType) -> None:
    _change(paths, dataset, pl.lit(None, dtype=dtype).alias(column))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, dataset, "keys_null")["status"] == "FAIL"
    assert report["core_blocked"] is True


def test_ticker_must_belong_to_named_company(paths: dict[str, Path]) -> None:
    _change(paths, "companies", pl.lit("OTHER").alias("tickers"))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "prices", "ticker_company_ownership")["counts"]["affected"] == 1


def test_secondary_and_unmapped_stock_observations_are_retained(paths: dict[str, Path]) -> None:
    original = pl.read_parquet(paths["prices"])
    secondary = original.filter(pl.col("ticker") == "AAA").with_columns(
        pl.lit("BBB").alias("ticker"), pl.lit("BBB").alias("company_ticker"),
        pl.lit(False).alias("is_primary_series"), pl.lit(None, dtype=pl.String).alias("primary_selection_reason"),
    )
    unmapped = secondary.with_columns(
        pl.lit("CCC").alias("ticker"), pl.lit(None, dtype=pl.String).alias("cik"),
        pl.lit(None, dtype=pl.String).alias("company_ticker"), pl.lit("unmatched").alias("mapping_status"),
    )
    pl.concat([original, secondary, unmapped]).write_parquet(paths["prices"])
    _change(paths, "companies", pl.lit("AAA|BBB").alias("tickers"))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert report["core_blocked"] is False
    assert report["inventory"]["prices"]["profile"]["rows"] == 20


def test_financial_sector_cannot_have_altman_score(paths: dict[str, Path]) -> None:
    for dataset in ("companies", "basics"):
        _change(paths, dataset, pl.lit(True).alias("is_financial"))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "red_flags", "altman_sector_gate")["counts"]["affected"] == 4


def test_requested_dates_before_any_filing_have_no_usable_quality(paths: dict[str, Path]) -> None:
    _change(paths, "prices", (pl.col("trade_date") - pl.duration(days=400)).alias("trade_date"))
    report = validate_backtest_inputs(paths, _AS_OF)
    assert _finding(report, "quality", "quality_inputs_available")["status"] == "FAIL"


@pytest.mark.parametrize("blocked", [False, True])
def test_cli_writes_report_and_exit_code(paths: dict[str, Path], tmp_path: Path, blocked: bool) -> None:
    if blocked:
        paths["companies"].unlink()
    output = tmp_path / "data" / "modelled" / "backtest" / "validation"
    process = subprocess.run(
        [sys.executable, "-m", "stock_analysis.backtest.validate_backtest_inputs",
         "--project-root", str(tmp_path), "--as-of-date", _AS_OF.isoformat(), "--output-dir", str(output)],
        capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
    )
    assert process.returncode == int(blocked), process.stderr
    report = json.loads((output / "report.json").read_text())
    assert report["core_blocked"] is blocked
    assert "No scenarios executed" in (output / "summary.md").read_text()
    assert sorted(path.name for path in output.iterdir()) == ["report.json", "summary.md"]