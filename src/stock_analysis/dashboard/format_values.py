from __future__ import annotations

import math


def format_value(value: float | int | None, kind: str = "number") -> str:
    """Format a metric for display; missing values (None/NaN) render as an em dash, never as 0.

    kinds: "money" ($1.23B), "percent" (12.3%), "ratio" (1.23), "multiple" (12.3×),
    "count" (7), "number" (1.23M).
    """
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "—"
    if kind == "percent":
        return f"{value:.1%}"
    if kind == "ratio":
        return f"{value:,.2f}"
    if kind == "multiple":
        return f"{value:,.1f}×"
    if kind == "count":
        return f"{int(value):,}"
    sign = "-" if value < 0 else ""
    magnitude = abs(float(value))
    prefix = "$" if kind == "money" else ""
    for threshold, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if magnitude >= threshold:
            return f"{sign}{prefix}{magnitude / threshold:,.2f}{suffix}"
    return f"{sign}{prefix}{magnitude:,.2f}"
