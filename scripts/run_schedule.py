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
import logging
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from _common import PROJECT_ROOT, configure_logging, write_json_atomic
from refresh_companies import refresh_companies
from refresh_corporate_actions import refresh_corporate_actions
from refresh_fundamentals import refresh_fundamentals
from refresh_watchlist import refresh_watchlist

logger = logging.getLogger(__name__)

_STEP_ORDER = ("companies", "fundamentals", "watchlist", "corporate_actions")
# corporate_actions needs Alpaca credentials, so it runs only with --alpaca.
_MODE_STEPS: dict[str, tuple[str, ...]] = {
    "daily": ("fundamentals", "watchlist", "corporate_actions"),
    "weekly": ("companies", "fundamentals", "watchlist", "corporate_actions"),
}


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
    steps = tuple(step for step in _MODE_STEPS[mode] if use_alpaca or step != "corporate_actions")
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
    started_at = datetime.now(timezone.utc)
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
                            or (project_root / "data" / "raw" / "stooq" / "d_us_txt.zip").exists()
                            or (project_root / "data" / "raw" / "alpaca_sip").exists()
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
            write_json_atomic(record, status_path)
            raise

        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_json_atomic(record, status_path)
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
    parser.add_argument("--alpaca", action="store_true", help="Fetch incremental daily bars and corporate actions from Alpaca.")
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
