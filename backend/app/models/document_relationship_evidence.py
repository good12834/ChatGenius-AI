from datetime import datetime, timezone

from app.extensions import db


class DocumentRelationshipEvidence(db.Model):
    __tablename__ = "document_relationship_evidence"

    id = db.Column(db.Integer, primary_key=True)

    relationship_id = db.Column(
        db.Integer,
        db.ForeignKey("entity_relationships.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    uploaded_file_id = db.Column(
        db.Integer,
        db.ForeignKey("uploaded_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    evidence = db.Column(db.Text, nullable=False)
    page_number = db.Column(db.Integer, nullable=True)

    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    relationship = db.relationship(
        "EntityRelationship",
        back_populates="document_evidence"
    )
    uploaded_file = db.relationship("UploadedFile")

    # MySQL treats NULLs as distinct in unique indexes, so page-less
    # evidence is also de-duplicated in application code.
    __table_args__ = (
        db.UniqueConstraint(
            "relationship_id",
            "uploaded_file_id",
            "page_number",
            name="uq_relationship_document_page"
        ),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "relationship_id": self.relationship_id,
            "uploaded_file_id": self.uploaded_file_id,
            "document_name": (
                self.uploaded_file.original_filename
                if self.uploaded_file
                else None
            ),
            "evidence": self.evidence,
            "page_number": self.page_number,
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
        }
