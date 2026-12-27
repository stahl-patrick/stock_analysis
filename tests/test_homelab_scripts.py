from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from stock_analysis.market_data.build_alpaca_price_universe import BENCHMARK_TICKERS

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import backfill_stooq_history  # noqa: E402
import refresh_companies  # noqa: E402
import refresh_corporate_actions  # noqa: E402
import refresh_fundamentals  # noqa: E402
import refresh_watchlist  # noqa: E402
import run_schedule  # noqa: E402


def test_cli_parsers_accept_standard_flags() -> None:
    assert refresh_companies._parse_args(["--download"]).download is True
    f_args = refresh_fundamentals._parse_args(["--download", "--cik", "789019", "--workers", "2"])
    assert f_args.download is True
    assert f_args.cik == ["789019"]
    assert f_args.workers == 2
    w_args = refresh_watchlist._parse_args(["--refresh-market", "--alpaca", "--skip-ownership"])
    assert w_args.refresh_market is True
    assert w_args.alpaca is True
    assert w_args.skip_ownership is True
    assert w_args.price_start_date == "2016-01-01"
    s_args = run_schedule._parse_args(["daily", "--no-download", "--from", "watchlist"])
    assert s_args.mode == "daily"
    assert s_args.no_download is True
    assert s_args.start_from == "watchlist"


def test_market_refresh_fetches_sip_for_companies_with_fundamentals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    modelled = tmp_path / "data/modelled"
    for folder in ("companies", "basics"):
        (modelled / folder).mkdir(parents=True)
    pl.DataFrame({
        "cik": ["0000000001", "0000000002"], "tickers": ["BRK-B", "NOFUND"], "exchanges": ["NYSE", "NYSE"],
    }).write_parquet(modelled / "companies/companies.parquet")
    pl.DataFrame({"cik": ["0000000001"]}).write_parquet(modelled / "basics/bulk_company_basics.parquet")
    calls: dict[str, Any] = {}

    def fake_prices(path: Path, universe: pl.DataFrame, **kwargs: Any) -> dict[str, Any]:
        calls["tickers"] = universe["ticker"].to_list()
        calls["start_date"] = kwargs["start_date"]
        path.parent.mkdir(parents=True, exist_ok=True)
        pl.DataFrame({"ticker": ["BRK.B"]}).write_parquet(path)
        return {"universe_tickers": universe.height}

    monkeypatch.setattr(refresh_watchlist, "refresh_alpaca_daily_prices", fake_prices)
    monkeypatch.setattr(refresh_watchlist, "refresh_market_models", lambda root: {"root": str(root)})
    with pytest.raises(FileNotFoundError, match="run with --alpaca"):
        refresh_watchlist._refresh_market_outputs(project_root=tmp_path, use_alpaca=False)
    result = refresh_watchlist._refresh_market_outputs(project_root=tmp_path, use_alpaca=True)
    assert calls == {"tickers": sorted(["BRK.B", *BENCHMARK_TICKERS]), "start_date": "2016-01-01"}
    assert result == {"prices": {"universe_tickers": 1 + len(BENCHMARK_TICKERS)}, "models": {"root": str(tmp_path)}}


def test_stooq_backfill_replaces_stooq_rows_within_its_window(tmp_path: Path) -> None:
    import zipfile

    modelled = tmp_path / "data/modelled"
    for folder in ("companies", "basics", "market_data"):
        (modelled / folder).mkdir(parents=True)
    pl.DataFrame({"cik": ["0000000001"], "tickers": ["AAA"], "exchanges": ["NYSE"]}).write_parquet(
        modelled / "companies/companies.parquet"
    )
    pl.DataFrame({"cik": ["0000000001"]}).write_parquet(modelled / "basics/bulk_company_basics.parquet")
    pl.DataFrame({
        "ticker": ["AAA", "OLD"], "trade_date": [date(2016, 1, 4), date(2010, 1, 4)],
        "source": ["alpaca_sip", "stooq"], "adjustment": ["raw", "unknown"], "close": [20.0, 1.0],
    }).write_parquet(modelled / "market_data/daily_prices.parquet")
    header = "<TICKER>,<PER>,<DATE>,<TIME>,<OPEN>,<HIGH>,<LOW>,<CLOSE>,<VOL>,<OPENINT>\n"
    archive = tmp_path / "d_us_txt.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("data/daily/us/nyse stocks/1/aaa.us.txt", header + "".join(
            f"AAA.US,D,{day},000000,10,10,10,10,100,0\n" for day in ("20061229", "20100104", "20160104")
        ))
        zipped.writestr("data/daily/us/nyse stocks/1/zzz.us.txt", header + "ZZZ.US,D,20100104,000000,5,5,5,5,100,0\n")
        zipped.writestr("data/daily/us/nyse etfs/1/ivv.us.txt", header + "IVV.US,D,20100104,000000,9,9,9,9,100,0\n")

    summary = backfill_stooq_history.backfill_stooq_history(archive, project_root=tmp_path)

    prices = pl.read_parquet(modelled / "market_data/daily_prices.parquet").sort("source", "ticker", "trade_date")
    assert prices.select("ticker", "trade_date", "source").rows() == [
        ("AAA", date(2016, 1, 4), "alpaca_sip"),
        ("AAA", date(2010, 1, 4), "stooq"),
        ("IVV", date(2010, 1, 4), "stooq"),
    ]
    assert prices.filter(pl.col("ticker") == "AAA", pl.col("source") == "stooq")["cik"].item() == "0000000001"
    assert summary["companies"] == 1


def test_stooq_backfill_benchmarks_only_keeps_stooq_stock_history(tmp_path: Path) -> None:
    import zipfile

    modelled = tmp_path / "data/modelled"
    for folder in ("companies", "basics", "market_data"):
        (modelled / folder).mkdir(parents=True)
    pl.DataFrame({"cik": ["0000000001"], "tickers": ["AAA"], "exchanges": ["NYSE"]}).write_parquet(
        modelled / "companies/companies.parquet"
    )
    pl.DataFrame({"cik": ["0000000001"]}).write_parquet(modelled / "basics/bulk_company_basics.parquet")
    pl.DataFrame({
        "ticker": ["AAA", "IVV"], "trade_date": [date(2009, 1, 5), date(2009, 1, 5)],
        "source": ["stooq", "stooq"], "adjustment": ["unknown", "unknown"], "close": [1.0, 2.0],
    }).write_parquet(modelled / "market_data/daily_prices.parquet")
    header = "<TICKER>,<PER>,<DATE>,<TIME>,<OPEN>,<HIGH>,<LOW>,<CLOSE>,<VOL>,<OPENINT>\n"
    archive = tmp_path / "d_us_txt.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("data/daily/us/nyse stocks/1/aaa.us.txt", header + "AAA.US,D,20100104,000000,10,10,10,10,100,0\n")
        zipped.writestr("data/daily/us/nyse etfs/1/ivv.us.txt", header + "IVV.US,D,20100104,000000,9,9,9,9,100,0\n")
        zipped.writestr("data/daily/us/nyse etfs/1/vgk.us.txt", header + "VGK.US,D,20100104,000000,8,8,8,8,100,0\n")

    backfill_stooq_history.backfill_stooq_history(archive, benchmarks_only=True, project_root=tmp_path)

    prices = pl.read_parquet(modelled / "market_data/daily_prices.parquet").sort("ticker", "trade_date")
    assert prices.select("ticker", "trade_date", "close").rows() == [
        ("AAA", date(2009, 1, 5), 1.0),
        ("IVV", date(2010, 1, 4), 9.0),
        ("VGK", date(2010, 1, 4), 8.0),
    ]


def test_run_schedule_executes_ordered_steps_and_writes_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[str] = []

    def _fake_companies(**kwargs: Any) -> dict[str, Any]:
        called.append(f"companies:dl={kwargs['download']}")
        return {"rows": 10}

    def _fake_fundamentals(**kwargs: Any) -> dict[str, Any]:
        called.append(f"fundamentals:dl={kwargs['download']}")
        return {"basics_rows": 100}

    def _fake_watchlist(**kwargs: Any) -> dict[str, Any]:
        called.append("watchlist")
        return {"watchlist_rows": 20, "diff": {"added": [], "removed": []}}

    monkeypatch.setattr(run_schedule, "refresh_companies", _fake_companies)
    monkeypatch.setattr(run_schedule, "refresh_fundamentals", _fake_fundamentals)
    monkeypatch.setattr(run_schedule, "refresh_watchlist", _fake_watchlist)

    lock_file = tmp_path / "test.lock"
    record = run_schedule.run_schedule(
        "weekly",
        download=True,
        lock_path=lock_file,
        project_root=tmp_path,
    )
    assert called == ["companies:dl=True", "fundamentals:dl=True", "watchlist"]
    assert record["status"] == "ok"
    status_path = tmp_path / "data" / "modelled" / "run_status.json"
    assert status_path.exists()
    persisted = json.loads(status_path.read_text(encoding="utf-8"))
    assert persisted["status"] == "ok"
    assert list(persisted["steps"]) == ["companies", "fundamentals", "watchlist"]

    called.clear()
    run_schedule.run_schedule(
        "weekly",
        download=False,
        start_from="fundamentals",
        lock_path=lock_file,
        project_root=tmp_path,
    )
    assert called == ["fundamentals:dl=False", "watchlist"]

    history_path = tmp_path / "data" / "modelled" / "run_history.json"
    assert history_path.exists()
    history = json.loads(history_path.read_text(encoding="utf-8"))
    assert len(history) == 2
    assert history[0]["steps_completed"] == ["fundamentals", "watchlist"]
    assert history[1]["steps_completed"] == ["companies", "fundamentals", "watchlist"]


def test_run_schedule_records_failures_and_seeds_from_prior_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status_path = tmp_path / "data" / "modelled" / "run_status.json"
    status_path.parent.mkdir(parents=True, exist_ok=True)
    status_path.write_text(
        json.dumps(
            {
                "mode": "weekly",
                "status": "ok",
                "started_at": "2026-12-01T05:00:00+00:00",
                "finished_at": "2026-12-01T05:20:00+00:00",
                "steps_planned": ["companies"],
                "steps": {"companies": {"duration_seconds": 1200.0}},
            }
        ),
        encoding="utf-8",
    )

    def _boom(**kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("network down")

    monkeypatch.setattr(run_schedule, "refresh_fundamentals", _boom)

    with pytest.raises(RuntimeError, match="network down"):
        run_schedule.run_schedule(
            "daily",
            lock_path=tmp_path / "test.lock",
            project_root=tmp_path,
        )

    history = json.loads((tmp_path / "data" / "modelled" / "run_history.json").read_text(encoding="utf-8"))
    assert len(history) == 2
    assert history[0]["status"] == "failed"
    assert history[0]["error"] == "RuntimeError: network down"
    assert history[0]["steps_completed"] == []
    assert history[1]["mode"] == "weekly"
    assert history[1]["status"] == "ok"


def test_corporate_actions_step_runs_only_with_alpaca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[str] = []
    monkeypatch.setattr(run_schedule, "refresh_fundamentals", lambda **kwargs: called.append("fundamentals") or {})
    monkeypatch.setattr(run_schedule, "refresh_watchlist", lambda **kwargs: called.append("watchlist") or {})
    monkeypatch.setattr(
        run_schedule, "refresh_corporate_actions", lambda **kwargs: called.append("corporate_actions") or {}
    )
    monkeypatch.setattr(
        run_schedule,
        "run_backfill_delisted_prices",
        lambda **kwargs: called.append(f"delisted_prices:fetch={kwargs['fetch']}") or {},
    )

    run_schedule.run_schedule("daily", use_alpaca=True, lock_path=tmp_path / "a.lock", project_root=tmp_path)
    assert called == ["fundamentals", "watchlist", "corporate_actions"]
    called.clear()
    run_schedule.run_schedule(
        "weekly", use_alpaca=True, start_from="corporate_actions",
        lock_path=tmp_path / "a.lock", project_root=tmp_path,
    )
    assert called == ["corporate_actions", "delisted_prices:fetch=True"]
    called.clear()
    run_schedule.run_schedule("daily", lock_path=tmp_path / "a.lock", project_root=tmp_path)
    assert called == ["fundamentals", "watchlist"]
    with pytest.raises(ValueError, match="not part of mode"):
        run_schedule.run_schedule(
            "weekly", start_from="delisted_prices", lock_path=tmp_path / "a.lock", project_root=tmp_path
        )


def test_refresh_corporate_actions_writes_actions_returns_and_listings_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stock_analysis.market_data.fetch_alpaca_corporate_actions import CORPORATE_ACTION_SCHEMA

    market_data = tmp_path / "data/modelled/market_data"
    market_data.mkdir(parents=True)
    pl.DataFrame({
        "ticker": ["AAA", "AAA", "AAA"],
        "trade_date": [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 3)],
        "close": [10.0, 10.0, 99.0],
        "source": ["alpaca_sip", "alpaca_sip", "alpaca_sip"],
        "adjustment": ["raw", "raw", "all"],
    }).write_parquet(market_data / "daily_prices.parquet")
    requests: list[dict[str, Any]] = []

    def fake_fetch(start: str, end: str, **kwargs: Any) -> pl.DataFrame:
        requests.append({"start": start, "end": end, "symbols": kwargs.get("symbols")})
        rows = [{"action_id": "d", "action_type": "cash_dividend", "symbol": "AAA",
                 "ex_date": date(2024, 1, 3), "process_date": date(2024, 1, 3), "cash_rate": 0.5}]
        return pl.DataFrame(rows if kwargs.get("symbols") else [], schema=CORPORATE_ACTION_SCHEMA)

    monkeypatch.setattr(refresh_corporate_actions, "fetch_alpaca_corporate_actions", fake_fetch)
    summary = refresh_corporate_actions.refresh_corporate_actions(
        end_date="2024-01-05", project_root=tmp_path
    )

    assert requests == [
        {"start": "2024-01-02", "end": "2024-01-05", "symbols": ["AAA"]},
        {"start": "2024-01-02", "end": "2024-01-05", "symbols": None},
    ]
    returns = pl.read_parquet(market_data / "total_return.parquet")
    assert returns["total_return"].to_list() == [None, pytest.approx(0.05)]
    assert pl.read_parquet(market_data / "listing_history.parquet")["status"].to_list() == ["active"]
    assert summary["dividend_days"] == 1 and summary["corporate_actions"] == 1


def test_run_schedule_writes_failed_status_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom(**kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("network timeout")

    monkeypatch.setattr(run_schedule, "refresh_fundamentals", _boom)

    with pytest.raises(RuntimeError, match="network timeout"):
        run_schedule.run_schedule(
            "daily",
            lock_path=tmp_path / "fail.lock",
            project_root=tmp_path,
        )

    status_path = tmp_path / "data" / "modelled" / "run_status.json"
    persisted = json.loads(status_path.read_text(encoding="utf-8"))
    assert persisted["status"] == "failed"
    assert "network timeout" in persisted["error"]


def test_exclusive_lock_blocks_overlapping_runs(tmp_path: Path) -> None:
    lock_file = tmp_path / "overlap.lock"
    with run_schedule._exclusive_lock(lock_file):
        with pytest.raises(RuntimeError, match="already active"):
            with run_schedule._exclusive_lock(lock_file):
                pass


def test_watchlist_diff_reports_added_and_removed() -> None:
    prev = pl.DataFrame(
        {
            "strategy": ["quality", "quality"],
            "cik": ["0000789019", "0000320193"],
            "company_ticker": ["MSFT", "AAPL"],
        }
    )
    curr = pl.DataFrame(
        {
            "strategy": ["quality", "quality"],
            "cik": ["0000789019", "0001045810"],
            "company_ticker": ["MSFT", "NVDA"],
        }
    )
    diff = refresh_watchlist._watchlist_diff(prev, curr)
    assert diff["had_previous"] is True
    assert diff["added"] == [{"strategy": "quality", "cik": "0001045810", "ticker": "NVDA"}]
    assert diff["removed"] == [{"strategy": "quality", "cik": "0000320193", "ticker": "AAPL"}]


def test_refresh_watchlist_writes_watchlist_and_events_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    modelled = tmp_path / "data" / "modelled"
    (modelled / "quality_features").mkdir(parents=True)
    (modelled / "red_flags").mkdir(parents=True)
    (modelled / "companies").mkdir(parents=True)

    quality = pl.DataFrame(
        {
            "cik": ["0000789019", "0000320193", "0001045810"],
            "period_end": [date(2026, 6, 30)] * 3,
            "filing_date": [date(2026, 7, 30)] * 3,
            "gross_profitability": [0.45, 0.40, 0.55],
            "fcf_margin": [0.30, 0.25, 0.35],
            "piotroski_f_score": [8, 7, 8],
            "roa_ttm": [0.18, 0.22, 0.28],
            "revenue_acceleration": [0.04, 0.02, 0.08],
        }
    )
    red_flags = pl.DataFrame(
        {
            "cik": ["0000789019", "0000320193", "0001045810"],
            "period_end": [date(2026, 6, 30)] * 3,
            "sloan_accruals_flag": [False, False, False],
        }
    )
    companies = pl.DataFrame(
        {
            "cik": ["0000789019", "0000320193", "0001045810"],
            "name": ["Microsoft Corp", "Apple Inc", "NVIDIA Corp"],
            "sector": ["Technology", "Technology", "Technology"],
            "tickers": ["MSFT", "AAPL", "NVDA"],
        }
    )
    quality.write_parquet(modelled / "quality_features" / "bulk_features.parquet")
    red_flags.write_parquet(modelled / "red_flags" / "bulk_features.parquet")
    companies.write_parquet(modelled / "companies" / "companies.parquet")

    class _FakeFiling:
        cik = 789019
        form = "8-K"
        filing_date = "2026-08-01"
        report_date = "2026-08-01"
        accession_no = "0000789019-26-000999"
        items = "4.02,9.01"

    class _FakeSub:
        filing = _FakeFiling()
        company_ticker = "MSFT"

    monkeypatch.setenv("SEC_IDENTITY", "Test User test@example.com")
    monkeypatch.setattr(refresh_watchlist, "configure_edgar_storage", lambda **kwargs: tmp_path)
    monkeypatch.setattr(refresh_watchlist, "refresh_submission_index", lambda cik, path: tmp_path)
    monkeypatch.setattr(refresh_watchlist, "get_submissions", lambda **kwargs: [_FakeSub()])

    summary = refresh_watchlist.refresh_watchlist(
        refresh_market=False,
        skip_ownership=True,
        skip_events=False,
        top_n=10,
        ownership_top_n=3,
        storage_path=tmp_path,
        project_root=tmp_path,
    )
    assert (modelled / "watchlist" / "watchlist.parquet").exists()
    assert (modelled / "filing_events" / "filing_events.parquet").exists()
    assert summary["watchlist_rows"] == 3
    assert summary["filing_events"]["forensic_flag_count"] == 1
