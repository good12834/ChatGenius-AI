"""Persistent Agent Task and checkpoint models.

An :class:`AgentTask` records a user's agent turn/task (the message, plan,
status, progress counters, and final result).  Each :class:`AgentCheckpoint`
is an immutable snapshot of the execution loop state at a meaningful boundary
(plan created, step completed, iteration completed, replanned, finalized).

Checkpoints let an interrupted or crashed task resume from the last completed
step without re-running already-recorded steps.  Tool executions still go
through validation, confirmation gates, rate limits, and audit logging when a
task is resumed.
"""

from datetime import datetime, timezone

from app.extensions import db


def _utcnow():
    return datetime.now(timezone.utc)


class AgentTask(db.Model):
    __tablename__ = "agent_tasks"

    id = db.Column(db.String(64), primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    loop_id = db.Column(db.String(64), nullable=True, index=True)
    kind = db.Column(db.String(30), nullable=False, default="agent_plan")

    # pending, running, awaiting_answer, interrupted, completed, failed,
    # cancelled
    status = db.Column(
        db.String(30), nullable=False, default="pending", index=True
    )

    message = db.Column(db.Text, nullable=True)
    current_plan_id = db.Column(db.String(64), nullable=True)
    step_count = db.Column(db.Integer, nullable=False, default=0)
    iteration_count = db.Column(db.Integer, nullable=False, default=0)
    tool_call_count = db.Column(db.Integer, nullable=False, default=0)
    replan_count = db.Column(db.Integer, nullable=False, default=0)
    checkpoint_count = db.Column(db.Integer, nullable=False, default=0)
    error_message = db.Column(db.Text, nullable=True)

    # Arbitrary task metadata (route, decision, loop status, etc.).
    details = db.Column(db.JSON, nullable=True)
    # Final assistant payload / loop result for completed tasks.
    result = db.Column(db.JSON, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
        nullable=False,
    )
    started_at = db.Column(
        db.DateTime(timezone=True), default=_utcnow, nullable=False
    )
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    checkpoints = db.relationship(
        "AgentCheckpoint",
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="AgentCheckpoint.sequence.asc()",
    )

    def to_dict(
        self,
        *,
        include_checkpoints: bool = False,
        include_result: bool = True,
    ):
        data = {
            "id": self.id,
            "task_id": self.id,
            "user_id": self.user_id,
            "conversation_id": self.conversation_id,
            "loop_id": self.loop_id,
            "kind": self.kind,
            "status": self.status,
            "message": self.message,
            "current_plan_id": self.current_plan_id,
            "step_count": self.step_count,
            "iteration_count": self.iteration_count,
            "tool_call_count": self.tool_call_count,
            "replan_count": self.replan_count,
            "checkpoint_count": self.checkpoint_count,
            "error_message": self.error_message,
            "details": dict(self.details or {}),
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
            data["result"] = self.result
        if include_checkpoints:
            data["checkpoints"] = [
                checkpoint.to_dict() for checkpoint in self.checkpoints
            ]
        return data


class AgentCheckpoint(db.Model):
    __tablename__ = "agent_task_checkpoints"

    id = db.Column(db.Integer, primary_key=True)

    task_id = db.Column(
        db.String(64),
        db.ForeignKey("agent_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    sequence = db.Column(db.Integer, nullable=False)
    # planned, step_completed, iteration_completed, replanned, resumed,
    # finalized, etc.
    phase = db.Column(db.String(40), nullable=False, index=True)
    status = db.Column(db.String(30), nullable=False, default="running")
    step_id = db.Column(db.String(64), nullable=True)
    summary = db.Column(db.String(500), nullable=True)
    state = db.Column(db.JSON, nullable=False)

    created_at = db.Column(
        db.DateTime(timezone=True), default=_utcnow, nullable=False
    )

    task = db.relationship("AgentTask", back_populates="checkpoints")

    __table_args__ = (
        db.UniqueConstraint(
            "task_id", "sequence", name="uq_agent_checkpoint_sequence"
        ),
    )

    def to_dict(self, *, include_state: bool = True):
        data = {
            "id": self.id,
            "checkpoint_id": self.id,
            "task_id": self.task_id,
            "sequence": self.sequence,
            "phase": self.phase,
            "status": self.status,
            "step_id": self.step_id,
            "summary": self.summary,
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
        }
        if include_state:
            data["state"] = self.state
        return data


# Friendly alias for discoverability in imports.
TaskCheckpoint = AgentCheckpoint
