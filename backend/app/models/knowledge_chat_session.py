from datetime import datetime, timezone

from app.extensions import db


class KnowledgeChatSession(db.Model):
    __tablename__ = "knowledge_chat_sessions"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    knowledge_base_id = db.Column(
        db.Integer,
        db.ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    title = db.Column(db.String(200), nullable=False, default="New chat")

    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    messages = db.relationship(
        "KnowledgeChatMessage",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="KnowledgeChatMessage.id"
    )

    def to_dict(self):
        return {
            "id": self.id,
            "knowledge_base_id": self.knowledge_base_id,
            "title": self.title,
            "message_count": len(self.messages) if self.messages is not None else 0,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
