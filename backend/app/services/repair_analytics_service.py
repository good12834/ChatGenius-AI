"""Repair history analytics (11.6.7).

Aggregates persisted repair sessions for one owner. Records are read-only
history: nothing here mutates or deletes them.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ("queued", "running", "cancel_requested")


def _seconds(start, end) -> Optional[float]:
    if start is None or end is None:
        return None
    if start.tzinfo is None and end.tzinfo is not None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None and start.tzinfo is not None:
        end = end.replace(tzinfo=timezone.utc)
    try:
        return (end - start).total_seconds()
    except TypeError:  # pragma: no cover - defensive
        return None


class RepairAnalyticsService:
    @classmethod
    def summarize(cls, user_id: int) -> Dict[str, Any]:
        from sqlalchemy import func

        from app.models import RepairIterationRecord, RepairSessionRecord
        from extensions import db

        sessions = RepairSessionRecord.query.filter_by(
            user_id=user_id
        ).all()

        total = len(sessions)
        counts = Counter(str(session.status) for session in sessions)

        completed = counts.get("completed", 0)

        iterations = [
            int(session.current_iteration or 0) for session in sessions
        ]

        durations = [
            seconds
            for seconds in (
                _seconds(session.started_at, session.completed_at)
                for session in sessions
            )
            if seconds is not None
        ]

        regression_sessions = int(
            db.session.query(
                func.count(func.distinct(RepairIterationRecord.session_id))
            )
            .filter(
                RepairIterationRecord.user_id == user_id,
                RepairIterationRecord.status == "regression",
            )
            .scalar()
            or 0
        )

        return {
            "total_sessions": total,
            "completed": completed,
            "failed": counts.get("failed", 0),
            "cancelled": counts.get("cancelled", 0),
            "interrupted": counts.get("interrupted", 0),
            "active": sum(
                counts.get(status, 0) for status in ACTIVE_STATUSES
            ),
            "success_rate": (
                round(completed / total, 3) if total else 0.0
            ),
            "average_iterations": (
                round(sum(iterations) / len(iterations), 2)
                if iterations
                else 0.0
            ),
            "regression_sessions": regression_sessions,
            "regression_frequency": (
                round(regression_sessions / total, 3) if total else 0.0
            ),
            "average_duration_seconds": (
                round(sum(durations) / len(durations), 2)
                if durations
                else 0.0
            ),
        }

    @staticmethod
    def regression_distinguishable(user_id: int) -> int:
        """Sessions whose result explicitly reports an introduced regression."""
        from app.models import RepairSessionRecord

        count = 0
        for session in RepairSessionRecord.query.filter_by(
            user_id=user_id
        ).all():
            status = str((session.result or {}).get("status") or "")
            if status == "regression_introduced":
                count += 1
        return count
