import json
import os

import requests
from google import genai


class ChatResponseService:
    """Generate responses using the selected AI provider."""

    def __init__(self):
        self.ollama_url = os.getenv(
            "OLLAMA_BASE_URL",
            "http://localhost:11434"
        )
        self.ollama_model = os.getenv(
            "OLLAMA_MODEL",
            "llama3.2"
        )
        self.gemini_api_key = os.getenv("GEMINI_API_KEY")
        self.gemini_model = os.getenv(
            "GEMINI_MODEL",
            "gemini-3.8-flash"
        )

    def ask_ollama(self, message, history=None):
        """Generate a response using Ollama (local AI)."""
        messages = []
        for item in history or []:
            if item.get("role") in ("user", "assistant"):
                messages.append({
                    "role": item["role"],
                    "content": item["content"]
                })
        messages.append({
            "role": "user",
            "content": message
        })

        try:
            response = requests.post(
                f"{self.ollama_url}/api/chat",
                json={"model": self.ollama_model, "messages": messages},
                timeout=int(os.getenv("AI_REQUEST_TIMEOUT", "180"))
            )
            if response.status_code == 200:
                data = response.json()
                return data.get("message", {}).get("content", "")
            return ""
        except Exception:
            return ""

    def ask_gemini(self, message, history=None):
        """Generate a response using Gemini (cloud AI)."""
        if not self.gemini_api_key:
            return ""

        try:
            client = genai.Client(api_key=self.gemini_api_key)

            gemini_messages = []
            for item in history or []:
                if item.get("role") in ("user", "assistant"):
                    gemini_messages.append({
                        "role": item["role"],
                        "parts": [{"text": item["content"]}]
                    })
            gemini_messages.append({
                "role": "user",
                "parts": [{"text": message}]
            })

            response = client.models.generate_content(
                model=self.gemini_model,
                contents=gemini_messages
            )
            return response.text or ""
        except Exception:
            return ""

    def stream_ollama(self, message, history=None):
        """Stream text chunks from Ollama (local AI)."""
        messages = []
        for item in history or []:
            if item.get("role") in ("user", "assistant"):
                messages.append({
                    "role": item["role"],
                    "content": item["content"],
                })
        messages.append({
            "role": "user",
            "content": message,
        })

        response = requests.post(
            f"{self.ollama_url.rstrip('/')}/api/chat",
            json={
                "model": self.ollama_model,
                "messages": messages,
                "stream": True,
            },
            stream=True,
            timeout=(10, 300),
        )
        response.raise_for_status()
        try:
            for line in response.iter_lines():
                if not line:
                    continue
                try:
                    data = line.decode("utf-8")
                except UnicodeDecodeError:
                    continue
                if not data.startswith("data:"):
                    continue
                json_text = data[len("data:"):].strip()
                if not json_text:
                    continue
                try:
                    chunk = json.loads(json_text)
                except ValueError:
                    continue
                message_obj = chunk.get("message", {})
                content = message_obj.get("content")
                if content:
                    yield content
                if chunk.get("done"):
                    break
        finally:
            response.close()

    def stream_gemini(self, message, history=None):
        """Stream text chunks from Gemini (cloud AI)."""
        if not self.gemini_api_key:
            raise RuntimeError("Gemini API key is not configured.")

        from google import genai
        client = genai.Client(api_key=self.gemini_api_key)

        history_text = ""
        for item in history or []:
            if item.get("role") in ("user", "assistant"):
                history_text += (
                    f"\n{item['role'].upper()}: {item['content']}"
                )
        prompt = f"""You are ChatGenius AI, a helpful AI assistant.
Previous conversation:{history_text}
Current question:{message}
Answer clearly and accurately."""

        stream = client.models.generate_content_stream(
            model=self.gemini_model,
            contents=prompt,
        )
        for chunk in stream:
            text = getattr(chunk, "text", None)
            if text:
                yield text

    def stream_generate(self, message, provider="auto", history=None):
        """Return (selected_provider, generator) for streaming.

        For this first streaming implementation, ``auto`` selects Ollama.
        It does not silently switch to Gemini if Ollama fails, because
        switching providers after sending part of an answer could produce
        duplicate or contradictory text.
        """
        if provider in ("auto", "local"):
            selected_provider = "ollama"
            generator = self.stream_ollama(message, history)
        elif provider == "cloud":
            selected_provider = "gemini"
            generator = self.stream_gemini(message, history)
        else:
            raise ValueError("Unsupported provider.")
        return selected_provider, generator

    def generate(self, message, provider="auto", history=None):
        """
        Generate a response using the selected provider.

        Privacy behavior:
        - provider="local": always stays local (Ollama only)
        - provider="cloud": always uses Gemini
        - provider="auto": tries local first, falls back to cloud if configured
        """
        if provider == "local":
            answer = self.ask_ollama(message, history)
            selected_provider = "ollama"
            return answer, selected_provider

        if provider == "cloud":
            answer = self.ask_gemini(message, history)
            selected_provider = "gemini"
            return answer, selected_provider

        # provider == "auto": try local first, then cloud
        answer = self.ask_ollama(message, history)
        selected_provider = "ollama"

        if not answer.strip() and self.gemini_api_key:
            answer = self.ask_gemini(message, history)
            selected_provider = "gemini"

        return answer, selected_provider