"""Persistent records of external actions (idempotency + reconciliation)."""

from datetime import datetime, timezone

from app.extensions import db

ACTION_PENDING = "pending"
ACTION_EXECUTING = "executing"
ACTION_SUCCEEDED = "succeeded"
ACTION_FAILED = "failed"
ACTION_UNKNOWN = "unknown"

ACTION_STATUSES = (
    ACTION_PENDING,
    ACTION_EXECUTING,
    ACTION_SUCCEEDED,
    ACTION_FAILED,
    ACTION_UNKNOWN,
)


class AgentActionRecord(db.Model):
    __tablename__ = "agent_actions"

    id = db.Column(db.Integer, primary_key=True)

    run_id = db.Column(
        db.Integer,
        db.ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_id = db.Column(
        db.Integer,
        db.ForeignKey("agent_run_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    action_name = db.Column(db.String(80), nullable=False)
    idempotency_key = db.Column(
        db.String(220), nullable=False, unique=True, index=True
    )
    status = db.Column(
        db.String(20),
        nullable=False,
        default=ACTION_PENDING,
        index=True,
    )

    result = db.Column(db.JSON, nullable=True)
    error = db.Column(db.Text, nullable=True)
    reconciled_by = db.Column(db.Integer, nullable=True)
    # Append-only audit of every reconciliation: by, at, decision, note.
    reconciliation_log = db.Column(db.JSON, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    def to_dict(self):
        return {
            "id": self.id,
            "run_id": self.run_id,
            "task_id": self.task_id,
            "user_id": self.user_id,
            "action_name": self.action_name,
            "idempotency_key": self.idempotency_key,
            "status": self.status,
            "result": dict(self.result or {}),
            "error": self.error,
            "reconciled_by": self.reconciled_by,
            "reconciliation_log": list(self.reconciliation_log or []),
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
            "updated_at": (
                self.updated_at.isoformat() if self.updated_at else None
            ),
        }
