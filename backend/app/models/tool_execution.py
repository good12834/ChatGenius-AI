"""Audit log for every tool execution performed on behalf of a user."""

from datetime import datetime, timezone

from app.extensions import db


class ToolExecution(db.Model):
    __tablename__ = "tool_executions"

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

    tool_name = db.Column(db.String(100), nullable=False)
    arguments = db.Column(db.JSON, nullable=False)

    status = db.Column(db.String(30), nullable=False)  # running, success, failed
    result_summary = db.Column(db.Text, nullable=True)
    error_message = db.Column(db.String(500), nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
