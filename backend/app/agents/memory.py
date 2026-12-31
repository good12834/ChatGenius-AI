"""Memory and context assembly for the Agent Core.

Separates three context sources so every agent stage sees a consistent view:

* conversation history (bounded via :class:`ConversationService`),
* attached-document excerpts (RAG context),
* cross-conversation user memories + preferences (when conversation memory
  is enabled).

The planner only needs lightweight document metadata; the answer generator
and model-driven tool loop receive the full context text / message list.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from app.agents.contracts import StepOutcome
from app.extensions import db
from app.models import DocumentSession, UploadedFile, UserSettings
from app.services.conversation_service import ConversationService
from app.services.memory_service import (
    build_context_messages,
    get_user_memories_prompt,
)

BASE_SYSTEM_PROMPT = (
    "You are ChatGenius AI, a helpful, accurate, friendly AI assistant. "
    "Give clear and useful answers."
)


@dataclass
class AgentContext:
    """Context bundle passed through the agent turn."""

    messages: List[Dict[str, str]] = field(default_factory=list)
    context_text: str = ""
    memory_prompt: str = ""
    documents: List[Dict[str, Any]] = field(default_factory=list)
    memory_enabled: bool = True


def build_agent_context(
    *,
    user_id: int,
    conversation,
    history: List[Any],
    document_context: str = "",
) -> AgentContext:
    """Assemble memory, history, and attached-document metadata."""
    memory_enabled = bool(getattr(conversation, "memory_enabled", True))
    user_settings = db.session.scalar(
        select(UserSettings).where(UserSettings.user_id == user_id)
    )

    # History includes the current user message; strip it for "previous".
    previous = history[:-1] if history else []

    if memory_enabled:
        memory_prompt = get_user_memories_prompt(
            user_id, user_settings=user_settings
        )
        messages = build_context_messages(
            history,
            user_id,
            document_context=document_context,
            user_settings=user_settings,
        )
    else:
        memory_prompt = ""
        system_parts = [BASE_SYSTEM_PROMPT]
        if document_context:
            system_parts.append(document_context)
        messages = [
            {"role": "system", "content": "\n\n".join(system_parts)}
        ]
        messages.extend(
            {
                "role": message.role,
                "content": message.content,
            }
            for message in history
            if message.role in ("user", "assistant")
        )

    context_parts: List[str] = []
    if memory_prompt:
        context_parts.append(memory_prompt)

    conversation_context = ConversationService.build_context(
        previous, document_context
    )
    if conversation_context:
        context_parts.append(conversation_context)

    documents = _conversation_documents(conversation.id)

    return AgentContext(
        messages=messages,
        context_text="\n\n".join(context_parts),
        memory_prompt=memory_prompt,
        documents=documents,
        memory_enabled=memory_enabled,
    )


def _conversation_documents(conversation_id: int) -> List[Dict[str, Any]]:
    """Return metadata for files attached to a conversation."""
    rows = (
        db.session.query(UploadedFile)
        .join(
            DocumentSession,
            DocumentSession.uploaded_file_id == UploadedFile.id,
        )
        .filter(DocumentSession.conversation_id == conversation_id)
        .order_by(UploadedFile.id.asc())
        .all()
    )
    return [
        {
            "id": uploaded.id,
            "user_id": uploaded.user_id,
            "original_filename": uploaded.original_filename,
            "stored_filename": uploaded.stored_filename,
            "mime_type": uploaded.mime_type,
            "status": uploaded.status,
        }
        for uploaded in rows
    ]


def format_tool_results(outcomes: List[StepOutcome]) -> str:
    """Render observed tool outcomes for the answer-generation prompt."""
    parts: List[str] = []
    for outcome in outcomes:
        if outcome.succeeded:
            detail = _result_text(outcome.result)
            parts.append(
                f"[Tool: {outcome.step.tool}] result:\n{detail}"
            )
        elif outcome.status == "failed":
            parts.append(
                f"[Tool: {outcome.step.tool}] failed: "
                f"{outcome.error or 'unknown error'}"
            )
    return "\n\n".join(parts)


def _result_text(result: Any, limit: int = 4000) -> str:
    if isinstance(result, dict):
        detail = (
            result.get("result")
            if result.get("result") is not None
            else result.get("utc_time")
            if result.get("utc_time") is not None
            else result.get("content")
            if result.get("content") is not None
            else result
        )
    else:
        detail = result

    if isinstance(detail, (dict, list)):
        text = str(detail)
    else:
        text = str(detail)

    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text
