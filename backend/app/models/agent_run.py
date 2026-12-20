"""Multi-agent runs and their assigned tasks.

Note: ``app/models/agent_task.py`` already holds the Agent Core task
(``AgentTask``) used by the execution loop and checkpoint recovery. The rows in
this module are the per-run task assignments of the multi-agent supervisor
(``agent_run_tasks``).
"""

from datetime import datetime, timezone

from app.extensions import db


def _utcnow():
    return datetime.now(timezone.utc)


RUN_PENDING = "pending"
RUN_RUNNING = "running"
RUN_COMPLETED = "completed"
RUN_PARTIAL = "partial"
RUN_FAILED = "failed"
RUN_CANCELLED = "cancelled"

RUN_STATUSES = (
    RUN_PENDING,
    RUN_RUNNING,
    RUN_COMPLETED,
    RUN_PARTIAL,
    RUN_FAILED,
    RUN_CANCELLED,
)
ACTIVE_RUN_STATUSES = (RUN_PENDING, RUN_RUNNING)


class AgentRun(db.Model):
    """One overall multi-agent execution."""

    __tablename__ = "agent_runs"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Identifier used by the supervisor/communication layer.
    task_id = db.Column(db.String(64), nullable=False, index=True)

    message = db.Column(db.Text, nullable=True)
    requested_model = db.Column(db.String(64), nullable=True)
    status = db.Column(
        db.String(30), nullable=False, default=RUN_PENDING, index=True
    )

    agent_count = db.Column(db.Integer, nullable=False, default=0)
    completed_count = db.Column(db.Integer, nullable=False, default=0)
    failed_count = db.Column(db.Integer, nullable=False, default=0)
    skipped_count = db.Column(db.Integer, nullable=False, default=0)

    plan = db.Column(db.JSON, nullable=True)
    result = db.Column(db.JSON, nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    duration_ms = db.Column(db.Integer, nullable=True)
    cancel_requested_at = db.Column(
        db.DateTime(timezone=True), nullable=True
    )

    created_at = db.Column(
        db.DateTime(timezone=True), default=_utcnow, nullable=False
    )
    started_at = db.Column(
        db.DateTime(timezone=True), default=_utcnow, nullable=False
    )
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    tasks = db.relationship(
        "AgentRunTask",
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="AgentRunTask.id.asc()",
    )
    results = db.relationship(
        "AgentResultRecord",
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="AgentResultRecord.id.asc()",
    )
    executions = db.relationship(
        "AgentExecutionRecord",
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="AgentExecutionRecord.id.asc()",
    )

    def to_dict(self, *, include_result=True, include_details=False):
        payload = {
            "id": self.id,
            "user_id": self.user_id,
            "conversation_id": self.conversation_id,
            "task_id": self.task_id,
            "message": self.message,
            "requested_model": self.requested_model,
            "status": self.status,
            "agent_count": self.agent_count,
            "completed_count": self.completed_count,
            "failed_count": self.failed_count,
            "skipped_count": self.skipped_count,
            "error_message": self.error_message,
            "duration_ms": self.duration_ms,
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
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
            payload["plan"] = dict(self.plan or {})
        if include_details:
            payload["tasks"] = [task.to_dict() for task in self.tasks]
            payload["results"] = [item.to_dict() for item in self.results]
            payload["executions"] = [
                item.to_dict() for item in self.executions
            ]
        return payload


class AgentRunTask(db.Model):
    """A task assigned to one agent inside a run."""

    __tablename__ = "agent_run_tasks"

    id = db.Column(db.Integer, primary_key=True)

    run_id = db.Column(
        db.Integer,
        db.ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    step_id = db.Column(db.String(20), nullable=False, default="")
    agent_name = db.Column(db.String(60), nullable=False, index=True)
    task = db.Column(db.Text, nullable=True)
    status = db.Column(
        db.String(30), nullable=False, default="pending", index=True
    )
    attempts = db.Column(db.Integer, nullable=False, default=0)
    duration_ms = db.Column(db.Integer, nullable=True)
    error = db.Column(db.Text, nullable=True)
    depends_on = db.Column(db.JSON, nullable=True)

    # Structured execution context used for faithful resume:
    # task description, assigned agent, agent snapshot, input payload,
    # knowledge base id, uploaded file ids, tool permissions, dependency
    # results, execution status and retry bookkeeping.
    execution_context = db.Column(db.JSON, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True), default=_utcnow, nullable=False
    )
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    run = db.relationship("AgentRun", back_populates="tasks")
    results = db.relationship(
        "AgentResultRecord",
        back_populates="task",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        db.Index("ix_agent_run_tasks_run_step", "run_id", "step_id"),
        db.Index("ix_agent_run_tasks_user_status", "user_id", "status"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "run_id": self.run_id,
            "user_id": self.user_id,
            "step_id": self.step_id,
            "agent_name": self.agent_name,
            "task": self.task,
            "status": self.status,
            "attempts": self.attempts,
            "duration_ms": self.duration_ms,
            "error": self.error,
            "depends_on": list(self.depends_on or []),
            "execution_context": dict(self.execution_context or {}),
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
            "completed_at": (
                self.completed_at.isoformat() if self.completed_at else None
            ),
        }
