"""In-process registry for active Ollama generations.

The registry coordinates three things:

* a per-generation ``threading.Event`` that signals cancellation,
* the live HTTP stream/client so cancellation can close it, and
* a per-conversation lock that prevents duplicate generations.

This is intentionally process-local. If the Flask app is later served by
multiple workers, replace the registries with shared coordination such as
Redis or database-backed locks.
"""

import threading
import uuid

from ollama import Client

from app.services.ollama_service import (
    OLLAMA_HOST,
    TIMEOUT,
    _build_options,
)


_jobs_lock = threading.Lock()
_jobs = {}

_conversation_locks = {}
_conversation_locks_lock = threading.Lock()


class GenerationCancelledError(Exception):
    """Raised when an active Ollama stream is cancelled by the user."""


def create_job():
    """Register a new generation and return ``(generation_id, cancel_event)``."""
    generation_id = str(uuid.uuid4())
    cancel_event = threading.Event()

    with _jobs_lock:
        _jobs[generation_id] = {
            "cancel_event": cancel_event,
            "stream": None,
            "client": None,
        }

    return generation_id, cancel_event


def get_cancel_event(generation_id):
    with _jobs_lock:
        entry = _jobs.get(generation_id)
        return entry["cancel_event"] if entry else None


def cancel_job(generation_id):
    """Request cancellation and close the upstream Ollama stream.

    Returns ``False`` when the generation is not active in this process.
    """
    with _jobs_lock:
        entry = _jobs.get(generation_id)
        if not entry:
            return False

        entry["cancel_event"].set()
        stream = entry.get("stream")
        stream_client = entry.get("client")

    if stream is not None:
        try:
            if hasattr(stream, "close"):
                stream.close()
        except Exception:
            pass

    if stream_client is not None and hasattr(stream_client, "_client"):
        try:
            stream_client._client.close()
        except Exception:
            pass

    return True


def remove_job(generation_id):
    with _jobs_lock:
        _jobs.pop(generation_id, None)


def _is_cancelled(cancel_event):
    return bool(cancel_event and cancel_event.is_set())


def stream_ollama(
    messages,
    model,
    temperature=0.7,
    cancel_event=None,
    generation_id=None,
    context_length=None,
):
    """Yield response tokens from Ollama, honouring backend cancellation.

    Breaking out of the iterator (or closing the stream from another thread)
    stops the Python-side consumption and closes the HTTP response. Upstream
    termination depends on the installed Ollama client/server version.
    """
    stream_client = Client(host=OLLAMA_HOST, timeout=TIMEOUT)

    if generation_id:
        with _jobs_lock:
            entry = _jobs.get(generation_id)
            if entry is not None:
                entry["client"] = stream_client

    try:
        stream = stream_client.chat(
            model=model,
            messages=messages,
            options=_build_options(temperature, context_length),
            stream=True,
        )

        if generation_id:
            with _jobs_lock:
                entry = _jobs.get(generation_id)
                if entry is not None:
                    entry["stream"] = stream

        for chunk in stream:
            if _is_cancelled(cancel_event):
                raise GenerationCancelledError("Generation stopped by user")

            content = chunk.message.content
            if content:
                yield content

        if _is_cancelled(cancel_event):
            raise GenerationCancelledError("Generation stopped by user")

    except GenerationCancelledError:
        raise
    except Exception:
        # Closing the HTTP stream from the stop endpoint surfaces here as a
        # client/server error. Treat it as cancellation when the flag is set.
        if _is_cancelled(cancel_event):
            raise GenerationCancelledError("Generation stopped by user")
        raise
    finally:
        if generation_id:
            remove_job(generation_id)

        if hasattr(stream_client, "_client"):
            try:
                stream_client._client.close()
            except Exception:
                pass


def acquire_conversation(conversation_id):
    """Try to take the lock for a conversation without blocking.

    Returns ``(acquired, lock)``. Always pass the returned lock to
    :func:`release_conversation` once the generation is finished.
    """
    with _conversation_locks_lock:
        lock = _conversation_locks.setdefault(
            conversation_id,
            threading.Lock()
        )

    return lock.acquire(blocking=False), lock


def release_conversation(lock):
    if lock is None:
        return

    try:
        if lock.locked():
            lock.release()
    except RuntimeError:
        pass
