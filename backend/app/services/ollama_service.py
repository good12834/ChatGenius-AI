import os
import threading
from ollama import Client


OLLAMA_HOST = os.getenv(
    "OLLAMA_HOST",
    "http://localhost:11434"
)

DEFAULT_MODEL = os.getenv(
    "OLLAMA_DEFAULT_MODEL",
    "llama3.2"
)

TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))

client = Client(
    host=OLLAMA_HOST,
    timeout=TIMEOUT
)

_ACTIVE_STREAMS_LOCK = threading.Lock()
_ACTIVE_STREAMS = {}


class GenerationCancelledError(Exception):
    """Raised when an active Ollama stream is cancelled by the user."""


def is_job_cancelled(job_id):
    if not job_id:
        return False

    with _ACTIVE_STREAMS_LOCK:
        entry = _ACTIVE_STREAMS.get(job_id)
        return bool(entry and entry["cancel_event"].is_set())


def cancel_stream_job(job_id):
    """Signal an active streaming job to stop and close its underlying stream."""
    with _ACTIVE_STREAMS_LOCK:
        entry = _ACTIVE_STREAMS.get(job_id)
        if not entry:
            return False

        entry["cancel_event"].set()
        stream_obj = entry.get("stream")
        stream_client = entry.get("client")

    if stream_obj and hasattr(stream_obj, "close"):
        try:
            stream_obj.close()
        except Exception:
            pass

    if stream_client and hasattr(stream_client, "_client"):
        try:
            stream_client._client.close()
        except Exception:
            pass

    return True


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
    temperature=0.7
):
    """Generate a complete AI response."""
    response = client.chat(
        model=model,
        messages=messages,
        options={
            "temperature": temperature
        },
        stream=False
    )

    return {
        "content": response.message.content,
        "model": response.model,
        "prompt_tokens": response.prompt_eval_count,
        "completion_tokens": response.eval_count
    }


def stream_response(
    messages,
    model=DEFAULT_MODEL,
    temperature=0.7,
    job_id=None
):
    """Yield response chunks from Ollama, supporting backend cancellation via job_id."""
    stream_client = Client(host=OLLAMA_HOST, timeout=TIMEOUT) if job_id else client
    cancel_event = threading.Event()

    if job_id:
        with _ACTIVE_STREAMS_LOCK:
            _ACTIVE_STREAMS[job_id] = {
                "cancel_event": cancel_event,
                "client": stream_client,
                "stream": None,
            }

    try:
        stream = stream_client.chat(
            model=model,
            messages=messages,
            options={
                "temperature": temperature
            },
            stream=True
        )

        if job_id:
            with _ACTIVE_STREAMS_LOCK:
                if job_id in _ACTIVE_STREAMS:
                    _ACTIVE_STREAMS[job_id]["stream"] = stream

        for chunk in stream:
            if cancel_event.is_set():
                raise GenerationCancelledError("Generation stopped by user")

            content = chunk.message.content
            if content:
                yield content

        if cancel_event.is_set():
            raise GenerationCancelledError("Generation stopped by user")
    except Exception:
        if cancel_event.is_set():
            raise GenerationCancelledError("Generation stopped by user")
        raise
    finally:
        if job_id:
            with _ACTIVE_STREAMS_LOCK:
                _ACTIVE_STREAMS.pop(job_id, None)
            if hasattr(stream_client, "_client"):
                try:
                    stream_client._client.close()
                except Exception:
                    pass
