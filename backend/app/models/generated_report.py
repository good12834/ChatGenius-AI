from datetime import datetime, timezone

from app.extensions import db


class GeneratedReport(db.Model):
    __tablename__ = "generated_reports"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    title = db.Column(db.String(255), nullable=False)
    report_type = db.Column(db.String(50), nullable=False)

    document_ids = db.Column(db.JSON, nullable=False)
    analysis_ids = db.Column(db.JSON, nullable=False)

    file_name = db.Column(db.String(255), nullable=False)

    # Private server path. Never expose this in an API response.
    file_path = db.Column(db.String(1000), nullable=False)

    status = db.Column(
        db.String(30),
        nullable=False,
        default="completed"
    )

    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "report_type": self.report_type,
            "document_ids": self.document_ids or [],
            "analysis_ids": self.analysis_ids or [],
            "file_name": self.file_name,
            "status": self.status,
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
        }
