"""Persisted agent-to-agent messages (task-scoped)."""

from datetime import datetime, timezone

from app.extensions import db


class AgentMessageRecord(db.Model):
    __tablename__ = "agent_task_messages"

    id = db.Column(db.Integer, primary_key=True)

    task_id = db.Column(db.String(64), nullable=False, index=True)

    run_id = db.Column(
        db.Integer,
        db.ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    sender = db.Column(db.String(60), nullable=False)
    recipient = db.Column(db.String(60), nullable=False)
    message_type = db.Column(db.String(30), nullable=False)
    content = db.Column(db.Text, nullable=True)
    payload = db.Column(db.JSON, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        db.Index(
            "ix_agent_task_messages_task_user", "task_id", "user_id"
        ),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "user_id": self.user_id,
            "sender": self.sender,
            "recipient": self.recipient,
            "message_type": self.message_type,
            "content": self.content,
            "payload": dict(self.payload or {}),
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
        }
