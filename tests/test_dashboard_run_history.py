from __future__ import annotations

from datetime import datetime, timezone

from stock_analysis.dashboard.run_history import (
    format_duration,
    summarize_recent_runs,
    summarize_table_syncs,
)


def test_summarize_recent_runs_orders_newest_first_and_caps_at_limit() -> None:
    history = [
        {
            "mode": "daily",
            "status": "ok",
            "started_at": f"2026-12-0{day}T05:00:00+00:00",
            "finished_at": f"2026-12-0{day}T05:10:00+00:00",
            "duration_seconds": 600.0,
            "steps_planned": ["fundamentals", "watchlist"],
            "steps_completed": ["fundamentals", "watchlist"],
            "error": None,
        }
        for day in range(1, 8)
    ]
    rows = summarize_recent_runs(history, limit=5)
    assert len(rows) == 5
    assert [row["Finished (UTC)"] for row in rows] == [
        "2026-12-07 05:10",
        "2026-12-06 05:10",
        "2026-12-05 05:10",
        "2026-12-04 05:10",
        "2026-12-03 05:10",
    ]
    assert rows[0]["Duration"] == "10m 00s"
    assert rows[0]["Steps"] == "2/2 (fundamentals, watchlist)"
    assert rows[0]["Error"] == "—"


def test_summarize_recent_runs_falls_back_to_latest_status_and_deduplicates() -> None:
    latest = {
        "mode": "weekly",
        "status": "failed",
        "started_at": "2026-12-02T19:00:00+00:00",
        "finished_at": "2026-12-02T20:05:30+00:00",
        "steps_planned": ["companies", "fundamentals", "watchlist"],
        "steps": {"companies": {"duration_seconds": 120.0}},
        "error": "RuntimeError: boom",
    }
    fallback_rows = summarize_recent_runs([], latest, limit=5)
    assert len(fallback_rows) == 1
    assert fallback_rows[0]["Status"] == "failed"
    assert fallback_rows[0]["Duration"] == "1h 05m"
    assert fallback_rows[0]["Steps"] == "1/3 (companies)"
    assert fallback_rows[0]["Error"] == "RuntimeError: boom"

    # Passing the same run in both history and latest_status must not duplicate it.
    deduped_rows = summarize_recent_runs([latest], latest, limit=5)
    assert len(deduped_rows) == 1


def test_format_duration_and_table_syncs() -> None:
    assert format_duration(None) == "—"
    assert format_duration(-1) == "—"
    assert format_duration(45) == "45s"
    assert format_duration(125) == "2m 05s"
    assert format_duration(3665) == "1h 01m"

    ts = datetime(2026, 12, 7, 5, 15, tzinfo=timezone.utc).timestamp()
    rows = summarize_table_syncs({"watchlist": ts, "basics": None})
    assert rows == [
        {"Table": "watchlist", "Last synced (UTC)": "2026-12-07 05:15", "Status": "ok"},
        {"Table": "basics", "Last synced (UTC)": "—", "Status": "missing"},
    ]
