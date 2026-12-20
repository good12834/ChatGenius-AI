from datetime import datetime, timezone

from app.extensions import db


class EntityRelationship(db.Model):
    __tablename__ = "entity_relationships"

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

    source_entity_id = db.Column(
        db.Integer,
        db.ForeignKey("knowledge_entities.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    target_entity_id = db.Column(
        db.Integer,
        db.ForeignKey("knowledge_entities.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    relationship_type = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=True)
    properties = db.Column(db.JSON, nullable=True)

    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    source_entity = db.relationship(
        "KnowledgeEntity",
        foreign_keys=[source_entity_id]
    )
    target_entity = db.relationship(
        "KnowledgeEntity",
        foreign_keys=[target_entity_id]
    )

    document_evidence = db.relationship(
        "DocumentRelationshipEvidence",
        back_populates="relationship",
        cascade="all, delete-orphan"
    )

    __table_args__ = (
        db.UniqueConstraint(
            "knowledge_base_id",
            "source_entity_id",
            "target_entity_id",
            "relationship_type",
            name="uq_kb_relationship"
        ),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "source": str(self.source_entity_id),
            "target": str(self.target_entity_id),
            "label": self.relationship_type,
            "description": self.description,
            "source_name": (
                self.source_entity.name if self.source_entity else None
            ),
            "target_name": (
                self.target_entity.name if self.target_entity else None
            ),
        }
