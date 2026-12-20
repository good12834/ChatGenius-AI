from datetime import datetime, timezone

from app.extensions import db


class KnowledgeChatMessage(db.Model):
    __tablename__ = "knowledge_chat_messages"

    id = db.Column(db.Integer, primary_key=True)

    session_id = db.Column(
        db.Integer,
        db.ForeignKey("knowledge_chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    role = db.Column(db.String(20), nullable=False)
    content = db.Column(db.Text, nullable=False)
    model_name = db.Column(db.String(100), nullable=True)

    # JSON array of document source references.
    sources = db.Column(db.JSON, nullable=True)

    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    session = db.relationship(
        "KnowledgeChatSession",
        back_populates="messages"
    )

    def to_dict(self):
        return {
            "id": self.id,
            "session_id": self.session_id,
            "role": self.role,
            "content": self.content,
            "model_name": self.model_name,
            "sources": self.sources or [],
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
