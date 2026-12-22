import os

import httpx
from flask import current_app
from ollama import Client, ResponseError


OLLAMA_HOST = os.getenv(
    "OLLAMA_HOST",
    "http://localhost:11434"
)

DEFAULT_MODEL = (
    os.getenv("OLLAMA_DEFAULT_MODEL")
    or os.getenv("OLLAMA_DEFAULT_CHAT_MODEL", "llama3.2")
)

TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))

# Ollama defaults to the model's full training context, which can require a
# very large KV-cache allocation (multiple GB) and fail with out-of-memory
# on typical machines. A bounded context keeps chat requests reliable.
DEFAULT_CONTEXT_LENGTH = int(
    os.getenv("OLLAMA_CONTEXT_LENGTH", "8192")
)

client = Client(
    host=OLLAMA_HOST,
    timeout=TIMEOUT
)


def _build_options(temperature, context_length=None):
    return {
        "temperature": temperature,
        "num_ctx": context_length or DEFAULT_CONTEXT_LENGTH,
    }

def check_ollama_connection():
    """Check whether the Ollama server is reachable."""
    try:
        return {
            "connected": True,
            "models": client.list()
        }
    except Exception as error:
        return {
            "connected": False,
            "error": str(error)
        }


def get_available_models():
    """Return installed Ollama models."""
    response = client.list()

    return [
        {
            "name": model.model,
            "size": model.size
        }
        for model in response.models
    ]


def generate_response(
    messages,
    model=DEFAULT_MODEL,
    temperature=0.7,
    context_length=None
):
    """Generate a complete AI response."""
    response = client.chat(
        model=model,
        messages=messages,
        options=_build_options(temperature, context_length),
        stream=False
    )

    return {
        "content": response.message.content,
        "model": response.model,
        "prompt_tokens": response.prompt_eval_count,
        "completion_tokens": response.eval_count
    }


def _chunk_content(chunk):
    """Extract text from an Ollama stream chunk across client versions."""
    if isinstance(chunk, dict):
        message = chunk.get("message") or {}
        return message.get("content") if isinstance(message, dict) else None

    message = getattr(chunk, "message", None)
    if message is None:
        return None

    if isinstance(message, dict):
        return message.get("content")

    return getattr(message, "content", None)


def stream_response(
    messages,
    model=DEFAULT_MODEL,
    temperature=0.7,
    context_length=None
):
    """Yield plain text tokens from a streaming Ollama chat response."""
    stream = client.chat(
        model=model,
        messages=messages,
        options=_build_options(temperature, context_length),
        stream=True
    )

    for chunk in stream:
        content = _chunk_content(chunk)
        if content:
            yield content


class OllamaService:
    @staticmethod
    def generate_response(prompt):
        """Generate a complete response using the local Ollama model."""
        if not current_app.config.get("OLLAMA_ENABLED", True):
            raise RuntimeError("Ollama integration is disabled.")

        base_url = current_app.config.get("OLLAMA_HOST", OLLAMA_HOST)
        model = current_app.config.get(
            "OLLAMA_DEFAULT_MODEL",
            DEFAULT_MODEL
        )
        timeout = current_app.config.get("AI_REQUEST_TIMEOUT", 120)

        local_client = Client(host=base_url, timeout=timeout)

        try:
            response = local_client.chat(
                model=model,
                messages=[
                    {"role": "user", "content": prompt}
                ],
                options=_build_options(0.7),
                stream=False
            )
        except httpx.ReadTimeout:
            raise RuntimeError(
                "Ollama request timed out. The local model is still "
                "thinking; try a shorter question, pick a smaller model, "
                "or increase AI_REQUEST_TIMEOUT."
            ) from None
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise RuntimeError(
                f"Could not connect to Ollama at {base_url}. "
                "Make sure Ollama is running."
            ) from None
        except ResponseError:
            # Do not forward raw Ollama provider errors to callers.
            raise RuntimeError(
                "Ollama could not complete the request. Check that the "
                "selected model is installed."
            ) from None
        except httpx.RequestError:
            raise RuntimeError(
                "Ollama request failed. Make sure Ollama is running."
            ) from None

        answer = (
            getattr(getattr(response, "message", None), "content", None)
            or ""
        ).strip()

        if not answer:
            raise RuntimeError("Ollama returned an empty response.")

        return {
            "success": True,
            "provider": "ollama",
            "model": model,
            "answer": answer,
        }
