"""Stored output of one agent task."""

from datetime import datetime, timezone

from app.extensions import db


class AgentResultRecord(db.Model):
    __tablename__ = "agent_results"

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

    agent_name = db.Column(db.String(60), nullable=False, index=True)
    success = db.Column(db.Boolean, nullable=False, default=True)
    answer = db.Column(db.Text, nullable=True)
    data = db.Column(db.JSON, nullable=True)
    error = db.Column(db.Text, nullable=True)
    tools_used = db.Column(db.JSON, nullable=True)
    duration_ms = db.Column(db.Integer, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    run = db.relationship("AgentRun", back_populates="results")
    task = db.relationship("AgentRunTask", back_populates="results")

    def to_dict(self):
        return {
            "id": self.id,
            "run_id": self.run_id,
            "task_id": self.task_id,
            "user_id": self.user_id,
            "agent_name": self.agent_name,
            "success": self.success,
            "answer": self.answer,
            "data": dict(self.data or {}),
            "error": self.error,
            "tools_used": list(self.tools_used or []),
            "duration_ms": self.duration_ms,
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
        }
