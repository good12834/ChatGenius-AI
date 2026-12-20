
from datetime import datetime, timezone

from app.extensions import db


class UserSettings(db.Model):
    __tablename__ = "user_settings"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False
    )

    default_model_id = db.Column(
        db.Integer,
        db.ForeignKey("ai_models.id", ondelete="SET NULL"),
        nullable=True
    )

    theme = db.Column(db.String(20), default="dark", nullable=False)
    language = db.Column(db.String(10), default="en", nullable=False)
    response_style = db.Column(
        db.String(20),
        default="balanced",
        nullable=False
    )

    temperature = db.Column(db.Float, default=0.7, nullable=False)
    max_tokens = db.Column(db.Integer, default=2048, nullable=False)
    stream_responses = db.Column(db.Boolean, default=True, nullable=False)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    default_model = db.relationship("AIModel")

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "default_model_id": self.default_model_id,
            "theme": self.theme,
            "language": self.language,
            "response_style": self.response_style,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream_responses": self.stream_responses
        }
