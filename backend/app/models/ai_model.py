
from app.extensions import db


class AIModel(db.Model):
    __tablename__ = "ai_models"

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.String(100), nullable=False)
    model_key = db.Column(db.String(150), unique=True, nullable=False)
    provider = db.Column(db.String(50), nullable=False, default="ollama")

    description = db.Column(db.String(255), nullable=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    is_default = db.Column(db.Boolean, default=False, nullable=False)

    context_length = db.Column(db.Integer, nullable=True)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "model_key": self.model_key,
            "provider": self.provider,
            "description": self.description,
            "is_active": self.is_active,
            "is_default": self.is_default,
            "context_length": self.context_length
        }
