
from app import create_app
from extensions import db
from app.models import AIModel

app = create_app()

DEFAULT_MODELS = [
    {
        "name": "Llama 3.2",
        "model_key": "llama3.2",
        "provider": "ollama",
        "description": "General-purpose conversational AI",
        "is_default": True,
        "context_length": 8192
    },
    {
        "name": "Mistral",
        "model_key": "mistral",
        "provider": "ollama",
        "description": "General-purpose language model",
        "is_default": False,
        "context_length": 8192
    },
    {
        "name": "Gemma 3",
        "model_key": "gemma3",
        "provider": "ollama",
        "description": "Google Gemma language model",
        "is_default": False,
        "context_length": 8192
    },
    {
        "name": "Gemma 4 (E4B)",
        "model_key": "gemma4:e4b",
        "provider": "ollama",
        "description": "Google Gemma 4 instruction-following model",
        "is_default": False,
        "context_length": 8192
    },
    {
        "name": "Llama 3.2 (3B)",
        "model_key": "llama3.2:3b",
        "provider": "ollama",
        "description": "Smaller Llama 3.2 variant for faster inference",
        "is_default": False,
        "context_length": 8192
    },
]

with app.app_context():
    for model_data in DEFAULT_MODELS:
        existing = AIModel.query.filter_by(
            model_key=model_data["model_key"]
        ).first()

        if not existing:
            db.session.add(AIModel(**model_data))

    db.session.commit()

    print("AI models seeded successfully!")
