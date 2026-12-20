"""Persisted browser session metadata.

Only metadata is stored: never cookies, passwords or browser storage state.
A record documents what a session was doing; recovering the browser itself is
an explicit operation (a new driver re-opens ``current_url``).
"""

from datetime import datetime, timezone

from app.extensions import db

BROWSER_ACTIVE = "active"
BROWSER_CLOSED = "closed"
BROWSER_EXPIRED = "expired"
BROWSER_INTERRUPTED = "interrupted"

BROWSER_STATUSES = (
    BROWSER_ACTIVE,
    BROWSER_CLOSED,
    BROWSER_EXPIRED,
    BROWSER_INTERRUPTED,
)


class BrowserSessionRecord(db.Model):
    __tablename__ = "browser_sessions"

    id = db.Column(db.Integer, primary_key=True)

    session_id = db.Column(
        db.String(40), nullable=False, unique=True, index=True
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    run_id = db.Column(
        db.Integer,
        db.ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    driver = db.Column(db.String(20), nullable=False, default="http")
    status = db.Column(
        db.String(20),
        nullable=False,
        default=BROWSER_ACTIVE,
        index=True,
    )
    current_url = db.Column(db.String(1000), nullable=True)
    title = db.Column(db.String(300), nullable=True)

    # Non-sensitive metadata only (driver capabilities, last action, counts).
    state = db.Column(db.JSON, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    last_used_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    expires_at = db.Column(db.DateTime(timezone=True), nullable=True)
    closed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    __table_args__ = (
        db.Index("ix_browser_sessions_user_status", "user_id", "status"),
    )

    def to_dict(self, *, recoverable: bool = False):
        return {
            "id": self.id,
            "session_id": self.session_id,
            "user_id": self.user_id,
            "conversation_id": self.conversation_id,
            "run_id": self.run_id,
            "driver": self.driver,
            "status": self.status,
            "current_url": self.current_url,
            "title": self.title,
            "state": dict(self.state or {}),
            "created_at": (
                self.created_at.isoformat() if self.created_at else None
            ),
            "last_used_at": (
                self.last_used_at.isoformat() if self.last_used_at else None
            ),
            "expires_at": (
                self.expires_at.isoformat() if self.expires_at else None
            ),
            "closed_at": (
                self.closed_at.isoformat() if self.closed_at else None
            ),
            "recoverable": recoverable,
        }
