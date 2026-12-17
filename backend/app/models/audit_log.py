"""Audit log for security-relevant system events.

Records authentication, chat, tool execution, memory, and administrative
actions so operators can trace who did what and when. Each entry is immutable
(after creation) and keyed to the user that triggered it.
"""

from datetime import datetime, timezone

from app.extensions import db


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # High-level category: auth, chat, tool, memory, system, admin.
    category = db.Column(db.String(30), nullable=False, index=True)

    # Short description of the action (e.g. "login", "send_message", "extract_memory").
    action = db.Column(db.String(60), nullable=False)

    # Human-readable outcome: success, failure, error, rate_limited.
    status = db.Column(db.String(20), nullable=False, default="success")

    # Arbitrary context (IP, endpoint, tool name, etc.) stored as JSON.
    details = db.Column(db.JSON, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "category": self.category,
            "action": self.action,
            "status": self.status,
            "details": self.details,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
