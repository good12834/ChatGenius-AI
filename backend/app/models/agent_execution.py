"""Execution history and audit rows for multi-agent runs."""

from datetime import datetime, timezone

from app.extensions import db


class AgentExecutionRecord(db.Model):
    __tablename__ = "agent_executions"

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
    step_id = db.Column(db.String(20), nullable=False, default="")
    attempt = db.Column(db.Integer, nullable=False, default=1)
    status = db.Column(db.String(30), nullable=False, default="running")
    error = db.Column(db.Text, nullable=True)
    duration_ms = db.Column(db.Integer, nullable=True)

    started_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    finished_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    run = db.relationship("AgentRun", back_populates="executions")

    __table_args__ = (
        db.Index(
            "ix_agent_executions_run_agent", "run_id", "agent_name"
        ),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "run_id": self.run_id,
            "task_id": self.task_id,
            "user_id": self.user_id,
            "agent_name": self.agent_name,
            "step_id": self.step_id,
            "attempt": self.attempt,
            "status": self.status,
            "error": self.error,
            "duration_ms": self.duration_ms,
            "started_at": (
                self.started_at.isoformat() if self.started_at else None
            ),
            "finished_at": (
                self.finished_at.isoformat() if self.finished_at else None
            ),
        }
