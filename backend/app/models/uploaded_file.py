from datetime import datetime, timezone

from app.extensions import db


class UploadedFile(db.Model):
    __tablename__ = "uploaded_files"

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

    knowledge_base_id = db.Column(
        db.Integer,
        db.ForeignKey("knowledge_bases.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    original_filename = db.Column(db.String(255), nullable=False)
    stored_filename = db.Column(db.String(255), nullable=False, unique=True)
    mime_type = db.Column(db.String(100), nullable=True)
    file_extension = db.Column(db.String(10), nullable=False)
    size_bytes = db.Column(db.BigInteger, nullable=False)

    storage_path = db.Column(db.String(500), nullable=False)
    status = db.Column(db.String(30), default="uploaded", nullable=False)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    chunks = db.relationship(
        "DocumentChunk",
        back_populates="uploaded_file",
        cascade="all, delete-orphan",
        order_by="DocumentChunk.chunk_index"
    )

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "conversation_id": self.conversation_id,
            "knowledge_base_id": self.knowledge_base_id,
            "original_filename": self.original_filename,
            "mime_type": self.mime_type,
            "file_extension": self.file_extension,
            # ``file_size`` follows the Phase 7.4 API contract; ``size_bytes``
            # is kept for older clients.
            "file_size": self.size_bytes,
            "size_bytes": self.size_bytes,
            "status": self.status,
            "chunk_count": len(self.chunks) if self.chunks is not None else 0,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
