import base64
import os

import requests
from flask import current_app
from google import genai
from google.genai import types

from app.services.file_service import IMAGE_EXTENSIONS, MIME_TYPES, get_extension


class VisionService:
    """Analyze uploaded images using local Ollama vision or cloud Gemini."""

    @staticmethod
    def _validate_image(image_path):
        if not image_path or not os.path.isfile(image_path):
            raise FileNotFoundError("Image file not found.")

        extension = get_extension(image_path)
        if extension not in IMAGE_EXTENSIONS:
            raise ValueError("Unsupported image format for vision analysis.")

        max_bytes = int(
            current_app.config.get("MAX_IMAGE_VISION_BYTES", 10 * 1024 * 1024)
        )
        size = os.path.getsize(image_path)
        if size <= 0:
            raise ValueError("Image file is empty.")
        if size > max_bytes:
            raise ValueError("Image exceeds maximum vision size limit.")

        return MIME_TYPES.get(extension, "image/png")

    @classmethod
    def _analyze_with_ollama(cls, image_bytes, question):
        if not current_app.config.get("OLLAMA_VISION_ENABLED", True):
            raise RuntimeError("Local Ollama vision is disabled.")

        base_url = current_app.config.get(
            "OLLAMA_BASE_URL", "http://localhost:11434"
        ).rstrip("/")
        model = current_app.config.get("OLLAMA_VISION_MODEL", "llava")
        timeout = int(current_app.config.get("AI_REQUEST_TIMEOUT", 120))

        image_base64 = base64.b64encode(image_bytes).decode("utf-8")
        response = requests.post(
            f"{base_url}/api/chat",
            json={
                "model": model,
                "stream": False,
                "messages": [
                    {
                        "role": "user",
                        "content": question,
                        "images": [image_base64],
                    }
                ],
            },
            timeout=timeout,
        )
        response.raise_for_status()
        data = response.json()
        content = (data.get("message") or {}).get("content", "").strip()
        if not content:
            raise RuntimeError("Ollama vision returned an empty response.")
        return content, "ollama"

    @classmethod
    def _analyze_with_gemini(cls, image_bytes, mime_type, question):
        api_key = current_app.config.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("Gemini API key is not configured.")

        model = current_app.config.get("GEMINI_MODEL", "gemini-3.8-flash")
        timeout_ms = int(current_app.config.get("GEMINI_TIMEOUT_MS", 120000))
        client = genai.Client(
            api_key=api_key,
            http_options={"timeout": timeout_ms},
        )
        response = client.models.generate_content(
            model=model,
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                question,
            ],
        )
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            raise RuntimeError("Gemini returned an empty vision response.")
        return text, "gemini"

    @classmethod
    def analyze_image(cls, image_path, question, provider="local"):
        """Analyze an image and return ``{"answer": str, "provider": str}``."""
        mime_type = cls._validate_image(image_path)
        with open(image_path, "rb") as image_file:
            image_bytes = image_file.read()

        if provider == "local":
            answer, used = cls._analyze_with_ollama(image_bytes, question)
            return {"answer": answer, "provider": used}

        if provider == "cloud":
            answer, used = cls._analyze_with_gemini(
                image_bytes, mime_type, question
            )
            return {"answer": answer, "provider": used}

        if provider == "auto":
            try:
                answer, used = cls._analyze_with_ollama(image_bytes, question)
                return {"answer": answer, "provider": used}
            except Exception:
                if current_app.config.get("GEMINI_API_KEY"):
                    answer, used = cls._analyze_with_gemini(
                        image_bytes, mime_type, question
                    )
                    return {"answer": answer, "provider": used}
                raise

        raise ValueError("Unsupported provider.")
