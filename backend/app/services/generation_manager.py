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
import time
import uuid
from dataclasses import replace

from ollama import Client

from app.services.ollama_service import (
    OLLAMA_HOST,
    TIMEOUT,
    _build_options,
    _chunk_content,
    _ollama_failure,
)
from app.services.provider_resilience import (
    OPERATION_STREAM,
    PROVIDER_OLLAMA,
    ProviderCallError,
    get_registry,
    resolve_ollama_timeout_seconds,
    retry_after_failure,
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
    registry = get_registry()
    timeout = resolve_ollama_timeout_seconds(OPERATION_STREAM)
    retries_used = 0

    while True:
        denied = registry.before_call(PROVIDER_OLLAMA, OPERATION_STREAM)
        if denied is not None:
            raise ProviderCallError(
                replace(
                    denied,
                    public_message="Ollama is temporarily unavailable.",
                )
            )

        stream_client = Client(host=OLLAMA_HOST, timeout=timeout)

        if generation_id:
            with _jobs_lock:
                entry = _jobs.get(generation_id)
                if entry is not None:
                    entry["client"] = stream_client

        started = time.monotonic()
        emitted = False
        retrying = False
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

                content = _chunk_content(chunk)
                if content:
                    emitted = True
                    yield content

            if _is_cancelled(cancel_event):
                raise GenerationCancelledError("Generation stopped by user")

        except GenerationCancelledError:
            raise
        except Exception as error:
            # Closing the HTTP stream from the stop endpoint surfaces here as
            # a client/server error. Treat it as cancellation when flagged.
            if _is_cancelled(cancel_event):
                raise GenerationCancelledError("Generation stopped by user")

            info = _ollama_failure(
                error,
                operation=OPERATION_STREAM,
                partial=emitted,
                base_url=OLLAMA_HOST,
            )
            registry.record_failure(
                PROVIDER_OLLAMA,
                info,
                latency_ms=(time.monotonic() - started) * 1000,
            )
            # Never retry after tokens were delivered: a second attempt would
            # duplicate output the client has already seen.
            if not emitted and retry_after_failure(
                PROVIDER_OLLAMA, info, retries_used
            ):
                retries_used += 1
                retrying = True
                continue
            raise ProviderCallError(info) from None
        else:
            registry.record_success(
                PROVIDER_OLLAMA,
                latency_ms=(time.monotonic() - started) * 1000,
                operation=OPERATION_STREAM,
            )
            if generation_id:
                remove_job(generation_id)
            return
        finally:
            if not retrying and generation_id:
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
