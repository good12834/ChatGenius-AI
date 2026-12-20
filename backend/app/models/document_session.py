from datetime import datetime, timezone

from app.extensions import db


class DocumentSession(db.Model):
    __tablename__ = "document_sessions"

    id = db.Column(db.Integer, primary_key=True)

    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    uploaded_file_id = db.Column(
        db.Integer,
        db.ForeignKey("uploaded_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    __table_args__ = (
        db.UniqueConstraint(
            "conversation_id",
            "uploaded_file_id",
            name="uq_document_session_conv_file"
        ),
    )

    uploaded_file = db.relationship("UploadedFile")

    def to_dict(self):
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "uploaded_file_id": self.uploaded_file_id,
            "file": self.uploaded_file.to_dict() if self.uploaded_file else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
