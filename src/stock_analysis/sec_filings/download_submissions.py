from __future__ import annotations

from typing import Any


def download_submissions(submissions: list[Any], local_storage_path: Any) -> None:
    """
    Pre-fetch and cache XBRL data for offline extraction iteration.

    Triggers edgar to fetch and parse XBRL data for each submission. Parsed
    XBRL is automatically stored in the local edgar cache when local storage
    is enabled. Subsequent extraction calls will use the cached data instead
    of network requests.

    Args:
        submissions: List of Submission objects from get_submissions.
        local_storage_path: Local storage path (for display/logging only).
    """
    print(f"Pre-fetching XBRL data to {local_storage_path}...")
    for i, submission in enumerate(submissions, 1):
        try:
            # Access XBRL to trigger fetch+parse+cache
            _ = submission.filing.obj()
            print(f"  [{i}/{len(submissions)}] Cached {submission.submission_number}")
        except Exception as e:
            print(f"  [{i}/{len(submissions)}] Failed {submission.submission_number}: {e}")
