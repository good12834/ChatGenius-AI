"""Persisted iterative-repair records."""

from datetime import datetime, timezone

from app.extensions import db


class RepairIterationRecord(db.Model):
    __tablename__ = "repair_iterations"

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
    session_id = db.Column(
        db.Integer,
        db.ForeignKey("repair_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    proposal_id = db.Column(db.String(40), nullable=True, index=True)

    iteration = db.Column(db.Integer, nullable=False, default=1)
    status = db.Column(db.String(30), nullable=False, index=True)
    failing_tests = db.Column(db.JSON, nullable=True)
    new_failures = db.Column(db.JSON, nullable=True)
    feedback = db.Column(db.Text, nullable=True)
    patch_count = db.Column(db.Integer, nullable=False, default=0)
    duration_ms = db.Column(db.Integer, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "plan_id": self.plan_id,
            "session_id": self.session_id,
            "proposal_id": self.proposal_id,
            "iteration": self.iteration,
            "status": self.status,
            "failing_tests": list(self.failing_tests or []),
            "new_failures": list(self.new_failures or []),
            "feedback": self.feedback,
            "patch_count": self.patch_count,
            "duration_ms": self.duration_ms,
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
        }
