"""Persisted debugging plans and their link to errors and reproduction runs."""

from datetime import datetime, timezone

from app.extensions import db

PLAN_READY = "ready_for_review"
PLAN_NEEDS_EVIDENCE = "needs_evidence"
PLAN_BLOCKED = "blocked"

PLAN_STATUSES = (PLAN_READY, PLAN_NEEDS_EVIDENCE, PLAN_BLOCKED)


class DebuggingPlanRecord(db.Model):
    __tablename__ = "debugging_plans"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id = db.Column(
        db.Integer,
        db.ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    error_type = db.Column(db.String(120), nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    reproduction_status = db.Column(db.String(30), nullable=True)
    status = db.Column(
        db.String(30), nullable=False, default=PLAN_READY, index=True
    )

    # Full structured plan (strategies, steps, verification, evidence).
    plan = db.Column(db.JSON, nullable=False)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "run_id": self.run_id,
            "conversation_id": self.conversation_id,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "reproduction_status": self.reproduction_status,
            "status": self.status,
            "plan": dict(self.plan or {}),
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
        }
