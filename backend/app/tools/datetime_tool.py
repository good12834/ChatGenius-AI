"""Current date and time tool.

Returns UTC time so results are stable across environments. A per-user
timezone preference can be layered on top later without changing this tool.
"""

from datetime import datetime, timezone


def get_current_time():
    """Return the current UTC date and time."""
    now = datetime.now(timezone.utc)
    return {
        "success": True,
        "utc_time": now.isoformat(),
        "date": now.date().isoformat(),
        "time": now.strftime("%H:%M:%S"),
        "timezone": "UTC",
    }
