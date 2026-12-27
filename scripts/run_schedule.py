"""Scheduled home-lab entry point for daily and weekly stock_analysis refreshes.

Usage:
    .venv/bin/python scripts/run_schedule.py daily
    .venv/bin/python scripts/run_schedule.py weekly
    .venv/bin/python scripts/run_schedule.py daily --no-download --skip-ownership
    .venv/bin/python scripts/run_schedule.py weekly --from fundamentals
"""
from __future__ import annotations

import argparse
import fcntl
import json
import logging
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from _common import PROJECT_ROOT, configure_logging, write_json_atomic
from backfill_delisted_prices import run_backfill_delisted_prices
from refresh_companies import refresh_companies
from refresh_corporate_actions import refresh_corporate_actions
from refresh_fundamentals import refresh_fundamentals
from refresh_watchlist import refresh_watchlist

logger = logging.getLogger(__name__)

_STEP_ORDER = ("companies", "fundamentals", "watchlist", "corporate_actions", "delisted_prices")
# Steps that call Alpaca run only with --alpaca.
_ALPACA_STEPS = ("corporate_actions", "delisted_prices")
_MODE_STEPS: dict[str, tuple[str, ...]] = {
    "daily": ("fundamentals", "watchlist", "corporate_actions"),
    "weekly": ("companies", "fundamentals", "watchlist", "corporate_actions", "delisted_prices"),
}
RUN_HISTORY_LIMIT = 50


def _summarize_run(record: dict[str, Any], duration_seconds: float | None = None) -> dict[str, Any]:
    if duration_seconds is None:
        steps = record.get("steps") or {}
        if isinstance(steps, dict) and steps:
            duration_seconds = sum(
                float(step["duration_seconds"])
                for step in steps.values()
                if isinstance(step, dict) and step.get("duration_seconds") is not None
            )
    return {
        "mode": record.get("mode"),
        "status": record.get("status"),
        "started_at": record.get("started_at"),
        "finished_at": record.get("finished_at"),
        "duration_seconds": round(duration_seconds, 2) if duration_seconds is not None else None,
        "steps_planned": list(record.get("steps_planned") or []),
        "steps_completed": list((record.get("steps") or {}).keys()),
        "error": record.get("error"),
    }


def _persist_run_status(
    record: dict[str, Any],
    duration_seconds: float,
    status_path: Path,
    history_path: Path,
) -> None:
    history: list[dict[str, Any]] = []
    if history_path.exists():
        try:
            loaded = json.loads(history_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                history = [entry for entry in loaded if isinstance(entry, dict)]
        except (OSError, ValueError):
            history = []
    elif status_path.exists():
        try:
            previous = json.loads(status_path.read_text(encoding="utf-8"))
            if isinstance(previous, dict) and previous.get("started_at") != record.get("started_at"):
                history = [_summarize_run(previous)]
        except (OSError, ValueError):
            history = []

    updated_history = [_summarize_run(record, duration_seconds), *history][:RUN_HISTORY_LIMIT]
    write_json_atomic(record, status_path)
    write_json_atomic(updated_history, history_path)


@contextmanager
def _exclusive_lock(lock_path: Path) -> Iterator[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(
                f"Another refresh run is already active (lock held: {lock_path})."
            ) from exc
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _steps_to_run(mode: str, start_from: str | None, use_alpaca: bool = False) -> tuple[str, ...]:
    steps = tuple(step for step in _MODE_STEPS[mode] if use_alpaca or step not in _ALPACA_STEPS)
    if start_from is None:
        return steps
    if start_from not in steps:
        raise ValueError(f"Step {start_from!r} is not part of mode {mode!r} ({steps}).")
    return steps[steps.index(start_from):]


def run_schedule(
    mode: str,
    *,
    download: bool = True,
    start_from: str | None = None,
    workers: int = 4,
    refresh_market: bool | None = None,
    use_alpaca: bool = False,
    skip_ownership: bool = False,
    skip_events: bool = False,
    top_n: int = 100,
    ownership_top_n: int = 25,
    storage_path: Path | None = None,
    lock_path: Path = Path("/tmp/stock_analysis_refresh.lock"),
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    """Run the scheduled steps in order under a non-blocking lock and persist run_status.json."""
    steps = _steps_to_run(mode, start_from, use_alpaca)
    status_path = project_root / "data" / "modelled" / "run_status.json"
    history_path = project_root / "data" / "modelled" / "run_history.json"
    started_at = datetime.now(timezone.utc)
    run_t0 = time.monotonic()
    record: dict[str, Any] = {
        "mode": mode,
        "steps_planned": list(steps),
        "started_at": started_at.isoformat(),
        "status": "running",
        "steps": {},
    }

    with _exclusive_lock(lock_path):
        try:
            for step in steps:
                t0 = time.monotonic()
                logger.info("Starting step: %s", step)
                if step == "companies":
                    result = refresh_companies(
                        download=download,
                        storage_path=storage_path,
                        project_root=project_root,
                    )
                elif step == "fundamentals":
                    result = refresh_fundamentals(
                        download=download,
                        workers=workers,
                        storage_path=storage_path,
                        project_root=project_root,
                    )
                elif step == "watchlist":
                    should_refresh_market = (
                        refresh_market
                        if refresh_market is not None
                        else (
                            use_alpaca
                            or (project_root / "data" / "modelled" / "market_data" / "daily_prices.parquet").exists()
                        )
                    )
                    result = refresh_watchlist(
                        refresh_market=should_refresh_market,
                        use_alpaca=use_alpaca,
                        skip_ownership=skip_ownership,
                        skip_events=skip_events,
                        top_n=top_n,
                        ownership_top_n=ownership_top_n,
                        storage_path=storage_path,
                        project_root=project_root,
                    )
                elif step == "corporate_actions":
                    result = refresh_corporate_actions(project_root=project_root)
                elif step == "delisted_prices":
                    result = run_backfill_delisted_prices(fetch=True, project_root=project_root)
                else:
                    raise ValueError(f"Unknown step: {step}")

                record["steps"][step] = {
                    "duration_seconds": round(time.monotonic() - t0, 2),
                    "result": result,
                }
            record["status"] = "ok"
        except Exception as exc:
            record["status"] = "failed"
            record["error"] = f"{type(exc).__name__}: {exc}"
            record["finished_at"] = datetime.now(timezone.utc).isoformat()
            _persist_run_status(record, time.monotonic() - run_t0, status_path, history_path)
            raise

        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        _persist_run_status(record, time.monotonic() - run_t0, status_path, history_path)
        logger.info("Schedule %s finished successfully -> %s", mode, status_path)
        return record


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run daily or weekly stock_analysis refresh.")
    parser.add_argument("mode", choices=sorted(_MODE_STEPS), help="Schedule cadence to execute.")
    parser.add_argument("--no-download", action="store_true", help="Reuse local SEC archives without downloading.")
    parser.add_argument("--from", dest="start_from", choices=_STEP_ORDER, default=None, help="Resume from a specific step.")
    parser.add_argument("--workers", type=int, default=4, help="Parallel bulk extraction workers.")
    parser.add_argument("--refresh-market", dest="refresh_market", action="store_true", default=None, help="Force market data rebuild.")
    parser.add_argument("--skip-market", dest="refresh_market", action="store_false", help="Skip market data rebuild.")
    parser.add_argument("--alpaca", action="store_true", help="Fetch Alpaca SIP daily bars for all companies, corporate actions and (weekly) delisted-ticker bars.")
    parser.add_argument("--skip-ownership", action="store_true", help="Skip Form 4 and 13D/13G extraction.")
    parser.add_argument("--skip-events", action="store_true", help="Skip 8-K and NT 10-K/Q event extraction.")
    parser.add_argument("--top-n", type=int, default=100, help="Top N companies per strategy.")
    parser.add_argument("--ownership-top-n", type=int, default=25, help="Distinct watchlist companies for ownership/events.")
    parser.add_argument("--storage-path", type=Path, default=None, help="Edgar local storage root.")
    parser.add_argument("--lock-path", type=Path, default=Path("/tmp/stock_analysis_refresh.lock"), help="Exclusive lockfile path.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args.verbose)
    run_schedule(
        args.mode,
        download=not args.no_download,
        start_from=args.start_from,
        workers=args.workers,
        refresh_market=args.refresh_market,
        use_alpaca=args.alpaca,
        skip_ownership=args.skip_ownership,
        skip_events=args.skip_events,
        top_n=args.top_n,
        ownership_top_n=args.ownership_top_n,
        storage_path=args.storage_path,
        lock_path=args.lock_path,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
