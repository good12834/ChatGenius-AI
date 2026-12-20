"""Standardized message envelope exchanged between agents."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional

# Standardized message types for agent-to-agent communication.
MESSAGE_TYPES = (
    "task_assignment",
    "task_started",
    "task_completed",
    "task_failed",
    "result_ready",
    "request_information",
    "approval_required",
)

# Legacy "kind" values are still accepted and mapped to a message type.
LEGACY_KINDS = ("request", "response", "event", "error", "handoff")

KIND_BY_TYPE = {
    "task_assignment": "request",
    "task_started": "event",
    "task_completed": "response",
    "task_failed": "error",
    "result_ready": "response",
    "request_information": "event",
    "approval_required": "event",
}

TYPE_BY_KIND = {
    "request": "task_assignment",
    "response": "result_ready",
    "event": "task_started",
    "error": "task_failed",
    "handoff": "task_assignment",
}

MAX_MESSAGE_CONTENT_CHARS = 20000
MAX_TASK_ID_CHARS = 64


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class AgentMessage:
    sender: str
    recipient: str
    content: str = ""
    kind: str = "request"
    task_id: str = ""
    user_id: Optional[int] = None
    message_type: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)
    correlation_id: str = field(
        default_factory=lambda: uuid.uuid4().hex
    )
    message_id: str = field(
        default_factory=lambda: f"msg_{uuid.uuid4().hex[:12]}"
    )
    reply_to: Optional[str] = None
    created_at: str = field(default_factory=_now)

    def __post_init__(self):
        self.sender = str(self.sender or "").strip()
        self.recipient = str(self.recipient or "").strip()
        if not self.sender or not self.recipient:
            raise ValueError("Message sender and recipient are required.")

        self.content = str(self.content or "")[:MAX_MESSAGE_CONTENT_CHARS]

        self.task_id = str(self.task_id or "").strip()
        if len(self.task_id) > MAX_TASK_ID_CHARS:
            raise ValueError("Task id is too long.")

        if self.user_id is not None:
            if isinstance(self.user_id, bool) or not isinstance(
                self.user_id, int
            ):
                raise ValueError("Invalid message user id.")

        if self.message_type:
            self.message_type = str(self.message_type).strip().lower()
            if self.message_type not in MESSAGE_TYPES:
                raise ValueError("Invalid message type.")
            self.kind = KIND_BY_TYPE[self.message_type]
        else:
            self.kind = str(self.kind or "").strip().lower()
            if self.kind not in LEGACY_KINDS:
                raise ValueError("Invalid message kind.")
            self.message_type = TYPE_BY_KIND[self.kind]

        if not isinstance(self.payload, dict):
            self.payload = {}

    @classmethod
    def create(
        cls,
        sender: str,
        recipient: str,
        task_id: str,
        message_type: str,
        content: str = "",
        *,
        user_id: Optional[int] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> "AgentMessage":
        """Build a standardized, task-scoped message."""
        return cls(
            sender=sender,
            recipient=recipient,
            task_id=task_id,
            message_type=message_type,
            content=content,
            user_id=user_id,
            payload=payload or {},
        )

    @classmethod
    def response_to(
        cls,
        request: "AgentMessage",
        *,
        sender: str,
        content: str = "",
        payload: Optional[Dict[str, Any]] = None,
        kind: str = "",
        message_type: str = "",
    ) -> "AgentMessage":
        return cls(
            sender=sender,
            recipient=request.sender,
            content=content,
            kind=kind or "response",
            task_id=request.task_id,
            user_id=request.user_id,
            message_type=message_type,
            payload=payload or {},
            correlation_id=request.correlation_id,
            reply_to=request.message_id,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "message_id": self.message_id,
            "sender": self.sender,
            "recipient": self.recipient,
            "kind": self.kind,
            "message_type": self.message_type,
            "task_id": self.task_id,
            "user_id": self.user_id,
            "content": self.content,
            "payload": dict(self.payload),
            "correlation_id": self.correlation_id,
            "reply_to": self.reply_to,
            "created_at": self.created_at,
        }
