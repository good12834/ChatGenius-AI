from datetime import datetime, timezone

from app.extensions import db


class DocumentEntityMention(db.Model):
    __tablename__ = "document_entity_mentions"

    id = db.Column(db.Integer, primary_key=True)

    entity_id = db.Column(
        db.Integer,
        db.ForeignKey("knowledge_entities.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    uploaded_file_id = db.Column(
        db.Integer,
        db.ForeignKey("uploaded_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    evidence = db.Column(db.Text, nullable=True)
    page_number = db.Column(db.Integer, nullable=True)

    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    entity = db.relationship(
        "KnowledgeEntity",
        back_populates="mentions"
    )
    uploaded_file = db.relationship("UploadedFile")

    # MySQL treats NULLs as distinct in unique indexes, so page-less
    # mentions are also de-duplicated in application code.
    __table_args__ = (
        db.UniqueConstraint(
            "entity_id",
            "uploaded_file_id",
            "page_number",
            name="uq_entity_document_page"
        ),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "entity_id": self.entity_id,
            "uploaded_file_id": self.uploaded_file_id,
            "evidence": self.evidence,
            "page_number": self.page_number,
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
        }
