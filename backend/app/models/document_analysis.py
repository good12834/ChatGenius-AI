from datetime import datetime, timezone

from app.extensions import db


class DocumentAnalysis(db.Model):
    __tablename__ = "document_analyses"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    uploaded_file_id = db.Column(
        db.Integer,
        db.ForeignKey("uploaded_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # summary, classification, extraction, comparison, report ...
    analysis_type = db.Column(db.String(50), nullable=False)

    result = db.Column(db.JSON, nullable=True)
    model_name = db.Column(db.String(100), nullable=True)

    status = db.Column(
        db.String(20),
        nullable=False,
        default="pending"
    )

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

    uploaded_file = db.relationship("UploadedFile")

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "uploaded_file_id": self.uploaded_file_id,
            "analysis_type": self.analysis_type,
            "result": self.result,
            "model_name": self.model_name,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
