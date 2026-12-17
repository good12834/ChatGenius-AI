from datetime import datetime, timezone

from app.extensions import db


class KnowledgeEntity(db.Model):
    __tablename__ = "knowledge_entities"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    knowledge_base_id = db.Column(
        db.Integer,
        db.ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    name = db.Column(db.String(255), nullable=False)
    normalized_name = db.Column(db.String(255), nullable=False)
    entity_type = db.Column(db.String(50), nullable=False)
    description = db.Column(db.Text, nullable=True)
    properties = db.Column(db.JSON, nullable=True)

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

    mentions = db.relationship(
        "DocumentEntityMention",
        back_populates="entity",
        cascade="all, delete-orphan"
    )

    __table_args__ = (
        db.UniqueConstraint(
            "knowledge_base_id",
            "normalized_name",
            "entity_type",
            name="uq_kb_entity_name_type"
        ),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "entity_type": self.entity_type,
            "description": self.description,
            "properties": self.properties or {},
            "mention_count": len(self.mentions) if self.mentions is not None else 0,
        }
