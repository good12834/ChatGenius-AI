"""Extract useful, user-specific memories from conversation turns.

Memories are extracted locally (Ollama only) so private conversations are
never sent to a cloud provider just for memory extraction. Extracted facts
are stored as ``UserMemory`` rows and can be edited or deleted by the user.
"""

import logging

from flask import current_app

from app.extensions import db
from app.models import Message, UserMemory
from app.services.ollama_service import OllamaService

logger = logging.getLogger(__name__)

MAX_MEMORIES_PER_EXTRACTION = 5
MAX_EXTRACT_CHARS = 12000

SYSTEM_PROMPT = (
    "You extract lasting user preferences and facts from a conversation. "
    "Return a JSON array of memory objects. Each object has exactly these "
    'fields: "content" (a concise, self-contained fact, max 200 chars), '
    '"category" (one of: general, preference, style, language, interest, '
    'goal, constraint, fact). Only extract information the user explicitly '
    "states about themselves or their preferences. Do not extract temporary "
    "topics, questions, or answers about the assistant. Do not extract "
    "passwords, tokens, or sensitive personal identifiers. If no lasting "
    "memories exist, return an empty array."
)


def _format_conversation_for_extraction(messages):
    lines = []
    for m in messages:
        if m.role not in ("user", "assistant"):
            continue
        role = "User" if m.role == "user" else "Assistant"
        content = " ".join((m.content or "").split())
        lines.append(f"{role}: {content[:500]}")
    return "\n".join(lines)


def extract_memories_from_conversation(conversation, user_id, max_memories=MAX_MEMORIES_PER_EXTRACTION):
    """Extract memories from a conversation and persist new ones.

    Only runs locally via Ollama. Returns a list of newly created
    UserMemory dicts.
    """
    if not current_app.config.get("MEMORY_EXTRACTION_ENABLED", True):
        return []

    messages = (
        Message.query
        .filter_by(conversation_id=conversation.id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .all()
    )

    if len(messages) < 2:
        return []

    conversation_text = _format_conversation_for_extraction(messages)
    if len(conversation_text) > MAX_EXTRACT_CHARS:
        conversation_text = conversation_text[:MAX_EXTRACT_CHARS] + "\n... (truncated)"

    # Build the existing-memory set so we don't duplicate.
    existing = {
        m.content.strip().lower()
        for m in UserMemory.query.filter_by(user_id=user_id, is_active=True).all()
    }

    prompt = (
        f"{SYSTEM_PROMPT}\n\n"
        f"=== CONVERSATION ===\n{conversation_text}\n=== END CONVERSATION ==="
    )

    try:
        result = OllamaService.generate_response(
            prompt=prompt,
        )
    except Exception as exc:
        logger.warning("Memory extraction skipped: %s", exc)
        return []

    answer = (result.get("answer") or "").strip()
    if not answer:
        return []

    import json as _json
    try:
        extracted = _json.loads(answer)
    except _json.JSONDecodeError:
        logger.warning("Memory extraction returned non-JSON: %r", answer[:200])
        return []

    if not isinstance(extracted, list):
        return []

    created = []
    count = 0
    for item in extracted:
        if count >= max_memories:
            break
        if not isinstance(item, dict):
            continue
        content = (item.get("content") or "").strip()
        category = (item.get("category") or "general").strip()[:50]
        if not content:
            continue
        if content.lower() in existing:
            continue

        memory = UserMemory(
            user_id=user_id,
            content=content,
            category=category,
            source_conversation_id=conversation.id,
        )
        db.session.add(memory)
        existing.add(content.lower())
        created.append(memory.to_dict())
        count += 1

    if created:
        db.session.commit()

    return created