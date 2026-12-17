
from datetime import datetime, timezone

from app.extensions import db


class Message(db.Model):
    __tablename__ = "messages"

    id = db.Column(db.Integer, primary_key=True)

    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    role = db.Column(db.String(20), nullable=False)
    content = db.Column(db.Text, nullable=False)

    model_name = db.Column(db.String(100), nullable=True)

    input_tokens = db.Column(db.Integer, nullable=True)
    output_tokens = db.Column(db.Integer, nullable=True)
    response_time_ms = db.Column(db.Integer, nullable=True)

    # Structured record of the AI tool calls that produced this assistant
    # message (name, arguments, execution id/status per call). Kept as JSON so
    # the chat UI can render per-tool running/completed/failed states.
    tool_calls = db.Column(db.JSON, nullable=True)

    # "completed" for normal answers, "interrupted" for partial answers that
    # were stopped by the user before the model finished.
    generation_status = db.Column(
        db.String(20),
        nullable=False,
        default="completed",
        server_default="completed"
    )

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    conversation = db.relationship(
        "Conversation",
        back_populates="messages"
    )

    __table_args__ = (
        db.CheckConstraint(
            "role IN ('user', 'assistant', 'system')",
            name="check_message_role"
        ),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "role": self.role,
            "content": self.content,
            "model_name": self.model_name,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "response_time_ms": self.response_time_ms,
            "tool_calls": self.tool_calls,
            "generation_status": self.generation_status,
            "created_at": self.created_at.isoformat()
        }
