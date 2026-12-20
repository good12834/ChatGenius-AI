"""Per-request context shared by agents in one multi-agent run."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

MAX_MESSAGE_CHARS = 50000
MAX_HISTORY_MESSAGES = 20


@dataclass
class AgentContext:
    user_id: int
    message: str
    conversation_id: Optional[int] = None
    history: List[Dict[str, str]] = field(default_factory=list)
    document_context: str = ""
    requested_model: str = "auto"
    metadata: Dict[str, Any] = field(default_factory=dict)
    # Shared blackboard: agents may publish findings for later agents.
    shared_state: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.user_id, int) or isinstance(
            self.user_id, bool
        ):
            raise ValueError("A valid user_id is required.")
        if not isinstance(self.message, str) or not self.message.strip():
            raise ValueError("A message is required.")
        self.message = self.message.strip()[:MAX_MESSAGE_CHARS]
        if not isinstance(self.history, list):
            self.history = []
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        if not isinstance(self.shared_state, dict):
            self.shared_state = {}

    def child(
        self,
        *,
        message: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> "AgentContext":
        """Copy for one agent step, keeping the shared blackboard."""
        merged = dict(self.metadata)
        merged.update(metadata or {})
        return AgentContext(
            user_id=self.user_id,
            message=message if message is not None else self.message,
            conversation_id=self.conversation_id,
            history=list(self.history),
            document_context=self.document_context,
            requested_model=self.requested_model,
            metadata=merged,
            shared_state=self.shared_state,
        )

    def history_text(self, limit: int = 8) -> str:
        recent = self.history[-MAX_HISTORY_MESSAGES:][-limit:]
        lines = []
        for item in recent:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "user")
            content = " ".join(str(item.get("content") or "").split())
            if content:
                lines.append(f"{role}: {content[:1000]}")
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "user_id": self.user_id,
            "conversation_id": self.conversation_id,
            "message": self.message,
            "history_count": len(self.history),
            "has_document_context": bool(self.document_context),
            "requested_model": self.requested_model,
            "metadata": dict(self.metadata),
        }
