from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def format_utc_timestamp(value: str | datetime | None) -> str:
    """Format an ISO timestamp or datetime as `YYYY-MM-DD HH:MM` UTC, or `—` when missing."""
    if value is None:
        return "—"
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")
    text = str(value).strip()
    if not text:
        return "—"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return text[:16].replace("T", " ")
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.strftime("%Y-%m-%d %H:%M")


def format_duration(seconds: float | None) -> str:
    """Format elapsed seconds as a compact human-readable duration, or `—` when unavailable."""
    if seconds is None or seconds < 0:
        return "—"
    total = int(round(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def _duration_seconds(entry: dict[str, Any]) -> float | None:
    raw = entry.get("duration_seconds")
    if isinstance(raw, (int, float)) and raw >= 0:
        return float(raw)
    started, finished = entry.get("started_at"), entry.get("finished_at")
    if started and finished:
        try:
            delta = (
                datetime.fromisoformat(str(finished)) - datetime.fromisoformat(str(started))
            ).total_seconds()
            if delta >= 0:
                return delta
        except ValueError:
            pass
    steps = entry.get("steps")
    if isinstance(steps, dict) and steps:
        durations = [
            float(step["duration_seconds"])
            for step in steps.values()
            if isinstance(step, dict) and isinstance(step.get("duration_seconds"), (int, float))
        ]
        if durations:
            return sum(durations)
    return None


def _steps_label(entry: dict[str, Any]) -> str:
    planned = entry.get("steps_planned")
    completed = entry.get("steps_completed")
    if completed is None and isinstance(entry.get("steps"), dict):
        completed = list(entry["steps"].keys())
    completed_list = list(completed) if isinstance(completed, list) else []
    planned_list = list(planned) if isinstance(planned, list) else []
    if planned_list:
        names = ", ".join(str(s) for s in completed_list) if completed_list else "none"
        return f"{len(completed_list)}/{len(planned_list)} ({names})"
    if completed_list:
        return ", ".join(str(s) for s in completed_list)
    return "—"


def summarize_recent_runs(
    history: list[dict[str, Any]] | None,
    latest_status: dict[str, Any] | None = None,
    *,
    limit: int = 5,
) -> list[dict[str, str]]:
    """Return up to `limit` most-recent scheduled runs formatted for display, newest first."""
    entries: list[dict[str, Any]] = [
        entry for entry in (history or []) if isinstance(entry, dict)
    ]
    if isinstance(latest_status, dict):
        latest_key = (latest_status.get("started_at"), latest_status.get("finished_at"))
        existing_keys = {(e.get("started_at"), e.get("finished_at")) for e in entries}
        if latest_key not in existing_keys:
            entries.insert(0, latest_status)

    ordered = sorted(
        entries,
        key=lambda e: str(e.get("finished_at") or e.get("started_at") or ""),
        reverse=True,
    )[:limit]

    return [
        {
            "Finished (UTC)": format_utc_timestamp(entry.get("finished_at")),
            "Started (UTC)": format_utc_timestamp(entry.get("started_at")),
            "Mode": str(entry.get("mode") or "—"),
            "Status": str(entry.get("status") or "unknown"),
            "Duration": format_duration(_duration_seconds(entry)),
            "Steps": _steps_label(entry),
            "Error": str(entry.get("error") or "—"),
        }
        for entry in ordered
    ]


def summarize_table_syncs(
    table_mtimes: dict[str, float | None],
) -> list[dict[str, str]]:
    """Format modelled-table file modification timestamps (epoch seconds) as UTC sync rows."""
    rows: list[dict[str, str]] = []
    for name, mtime in table_mtimes.items():
        if mtime is None:
            rows.append({"Table": name, "Last synced (UTC)": "—", "Status": "missing"})
        else:
            dt = datetime.fromtimestamp(mtime, tz=timezone.utc)
            rows.append(
                {
                    "Table": name,
                    "Last synced (UTC)": format_utc_timestamp(dt),
                    "Status": "ok",
                }
            )
    return rows
