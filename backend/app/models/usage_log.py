
from datetime import datetime, timezone

from app.extensions import db


class UsageLog(db.Model):
    __tablename__ = "usage_logs"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True
    )

    model_id = db.Column(
        db.Integer,
        db.ForeignKey("ai_models.id", ondelete="SET NULL"),
        nullable=True
    )

    input_tokens = db.Column(db.Integer, default=0, nullable=False)
    output_tokens = db.Column(db.Integer, default=0, nullable=False)

    request_type = db.Column(db.String(50), default="chat")
    status = db.Column(db.String(30), default="success")
    response_time_ms = db.Column(db.Integer, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
