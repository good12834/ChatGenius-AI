"""Persisted iterative-repair sessions (start, cancel, recover, resume)."""

from datetime import datetime, timezone

from app.extensions import db

SESSION_QUEUED = "queued"
SESSION_RUNNING = "running"
SESSION_CANCEL_REQUESTED = "cancel_requested"
SESSION_CANCELLED = "cancelled"
SESSION_COMPLETED = "completed"
SESSION_FAILED = "failed"
SESSION_INTERRUPTED = "interrupted"

SESSION_STATUSES = (
    SESSION_QUEUED,
    SESSION_RUNNING,
    SESSION_CANCEL_REQUESTED,
    SESSION_CANCELLED,
    SESSION_COMPLETED,
    SESSION_FAILED,
    SESSION_INTERRUPTED,
)

ACTIVE_SESSION_STATUSES = (
    SESSION_QUEUED,
    SESSION_RUNNING,
    SESSION_CANCEL_REQUESTED,
)
RESUMABLE_SESSION_STATUSES = (SESSION_INTERRUPTED, SESSION_FAILED)


class RepairSessionRecord(db.Model):
    __tablename__ = "repair_sessions"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan_id = db.Column(
        db.Integer,
        db.ForeignKey("debugging_plans.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    status = db.Column(
        db.String(30),
        nullable=False,
        default=SESSION_QUEUED,
        index=True,
    )

    error_text = db.Column(db.Text, nullable=False)
    approved_scope = db.Column(db.JSON, nullable=True)
    test_files = db.Column(db.JSON, nullable=True)

    max_iterations = db.Column(db.Integer, nullable=False, default=3)
    current_iteration = db.Column(db.Integer, nullable=False, default=0)

    proposal_id = db.Column(db.String(40), nullable=True, index=True)

    cancel_requested_at = db.Column(
        db.DateTime(timezone=True), nullable=True
    )
    recovery_status = db.Column(db.String(30), nullable=True)
    recovered_at = db.Column(db.DateTime(timezone=True), nullable=True)

    result = db.Column(db.JSON, nullable=True)
    error_message = db.Column(db.Text, nullable=True)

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
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    def to_dict(self, *, include_result: bool = True):
        payload = {
            "id": self.id,
            "session_id": self.id,
            "plan_id": self.plan_id,
            "status": self.status,
            "max_iterations": self.max_iterations,
            "current_iteration": self.current_iteration,
            "proposal_id": self.proposal_id,
            "cancel_requested_at": (
                self.cancel_requested_at.isoformat()
                if self.cancel_requested_at
                else None
            ),
            "recovery_status": self.recovery_status,
            "recovered_at": (
                self.recovered_at.isoformat() if self.recovered_at else None
            ),
            "error_message": self.error_message,
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
            "updated_at": (
                self.updated_at.isoformat() if self.updated_at else None
            ),
            "started_at": (
                self.started_at.isoformat() if self.started_at else None
            ),
            "completed_at": (
                self.completed_at.isoformat() if self.completed_at else None
            ),
        }
        if include_result:
            payload["result"] = dict(self.result or {})
        return payload
