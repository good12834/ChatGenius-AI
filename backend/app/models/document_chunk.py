from datetime import datetime, timezone

from extensions import db


class DocumentChunk(db.Model):
    __tablename__ = "document_chunks"

    id = db.Column(db.Integer, primary_key=True)

    uploaded_file_id = db.Column(
        db.Integer,
        db.ForeignKey("uploaded_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    chunk_index = db.Column(db.Integer, nullable=False)
    content = db.Column(db.Text, nullable=False)
    token_estimate = db.Column(db.Integer, nullable=False, default=0)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    uploaded_file = db.relationship(
        "UploadedFile",
        back_populates="chunks"
    )

    def to_dict(self):
        return {
            "id": self.id,
            "uploaded_file_id": self.uploaded_file_id,
            "chunk_index": self.chunk_index,
            "content": self.content,
            "token_estimate": self.token_estimate,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
