"""Agent definitions and configuration for the multi-agent platform."""

from datetime import datetime, timezone

from app.extensions import db


class AgentDefinition(db.Model):
    __tablename__ = "agents"

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(
        db.String(60), nullable=False, unique=True, index=True
    )
    display_name = db.Column(db.String(120), nullable=False, default="")
    description = db.Column(db.Text, nullable=True)
    role = db.Column(db.String(30), nullable=False, default="specialist")

    # JSON lists: capability identifiers, tool names, permission names.
    capabilities = db.Column(db.JSON, nullable=True)
    allowed_tools = db.Column(db.JSON, nullable=True)
    permissions = db.Column(db.JSON, nullable=True)

    enabled = db.Column(db.Boolean, nullable=False, default=True)
    config = db.Column(db.JSON, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "role": self.role,
            "capabilities": list(self.capabilities or []),
            "allowed_tools": list(self.allowed_tools or []),
            "permissions": list(self.permissions or []),
            "enabled": self.enabled,
            "config": dict(self.config or {}),
        }
