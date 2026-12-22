"""Per-request context shared by agents in one multi-agent run."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

MAX_MESSAGE_CHARS = 50000
MAX_HISTORY_MESSAGES = 20
MAX_SHARED_KEYS = 100
MAX_SHARED_KEY_CHARS = 100
MAX_SHARED_VALUE_CHARS = 4000
MAX_SHARED_LIST_ITEMS = 50


def _bounded_shared_value(value: Any) -> Any:
    """JSON-friendly and bounded; small dicts/lists are preserved."""
    if isinstance(value, str):
        return value[:MAX_SHARED_VALUE_CHARS]
    if value is None or isinstance(value, (int, float, bool)):
        return value

    try:
        text = json.dumps(value, default=str)
    except (TypeError, ValueError):
        text = str(value)

    if len(text) <= MAX_SHARED_VALUE_CHARS:
        return value
    return text[:MAX_SHARED_VALUE_CHARS]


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
    # Guards compound reads/writes of the blackboard across worker threads.
    shared_state_lock: Any = field(
        default=None, repr=False, compare=False
    )
    # Per-key version counters for versioned blackboard updates.
    shared_versions: Dict[str, int] = field(
        default_factory=dict, repr=False, compare=False
    )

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
        if self.shared_state_lock is None:
            self.shared_state_lock = threading.RLock()

    # ------------------------------------------------------------------
    # Shared blackboard helpers (bounded and lock-protected)
    # ------------------------------------------------------------------
    def publish(self, key: str, value: Any) -> "AgentContext":
        key = str(key)[:MAX_SHARED_KEY_CHARS]
        with self.shared_state_lock:
            self._store_shared_locked(key, value)
        return self

    def _store_shared_locked(self, key: str, value: Any) -> None:
        if (
            key not in self.shared_state
            and len(self.shared_state) >= MAX_SHARED_KEYS
        ):
            evicted = next(iter(self.shared_state), None)
            if evicted is not None:
                self.shared_state.pop(evicted, None)
                self.shared_versions.pop(evicted, None)
        self.shared_state[key] = _bounded_shared_value(value)

    def publish_versioned(
        self,
        key: str,
        value: Any,
        *,
        source: str = "",
    ) -> int:
        """Publish a value and increment its per-key version counter."""
        key = str(key)[:MAX_SHARED_KEY_CHARS]
        with self.shared_state_lock:
            self._store_shared_locked(key, value)
            version = int(self.shared_versions.get(key, 0)) + 1
            self.shared_versions[key] = version
        return version

    def shared_version(self, key: str) -> int:
        with self.shared_state_lock:
            return int(self.shared_versions.get(str(key), 0))

    def publish_finding(self, finding: Dict[str, Any]) -> Dict[str, Any]:
        """Publish a structured finding with source agent and version."""
        if not isinstance(finding, dict):
            raise TypeError("A finding must be a dictionary.")
        record = dict(finding)
        source_agent = str(
            record.get("source_agent") or record.get("agent") or "unknown"
        )[:MAX_SHARED_KEY_CHARS]
        record["source_agent"] = source_agent
        record.setdefault("agent", source_agent)

        version_key = f"finding:{source_agent}"
        with self.shared_state_lock:
            version = int(self.shared_versions.get(version_key, 0)) + 1
            self.shared_versions[version_key] = version
            record["version"] = version
            bounded = _bounded_shared_value(record)
            current = self.shared_state.get("findings")
            items = list(current) if isinstance(current, list) else []
            items.append(bounded)
            if (
                "findings" not in self.shared_state
                and len(self.shared_state) >= MAX_SHARED_KEYS
            ):
                evicted = next(iter(self.shared_state), None)
                if evicted is not None:
                    self.shared_state.pop(evicted, None)
                    self.shared_versions.pop(evicted, None)
            self.shared_state["findings"] = items[
                -MAX_SHARED_LIST_ITEMS:
            ]
        return bounded

    def shared_versions_snapshot(self) -> Dict[str, int]:
        with self.shared_state_lock:
            return dict(self.shared_versions)

    def shared(self, key: str, default: Any = None) -> Any:
        with self.shared_state_lock:
            return self.shared_state.get(str(key), default)

    def append_shared(
        self,
        key: str,
        item: Any,
        *,
        limit: int = MAX_SHARED_LIST_ITEMS,
    ) -> "AgentContext":
        key = str(key)[:MAX_SHARED_KEY_CHARS]
        with self.shared_state_lock:
            current = self.shared_state.get(key)
            items = list(current) if isinstance(current, list) else []
            items.append(_bounded_shared_value(item))
            self.shared_state[key] = items[-max(1, int(limit)):]
        return self

    def upsert_shared(
        self,
        key: str,
        item: Any,
        *,
        id_field: str = "id",
        limit: int = MAX_SHARED_LIST_ITEMS,
    ) -> "AgentContext":
        """Insert or replace a bounded item in a shared list by ID."""
        key = str(key)[:MAX_SHARED_KEY_CHARS]
        bounded = _bounded_shared_value(item)
        item_id = (
            bounded.get(id_field)
            if isinstance(bounded, dict)
            else None
        )
        with self.shared_state_lock:
            current = self.shared_state.get(key)
            items = list(current) if isinstance(current, list) else []
            replaced = False
            if item_id is not None:
                for index, existing in enumerate(items):
                    if (
                        isinstance(existing, dict)
                        and existing.get(id_field) == item_id
                    ):
                        items[index] = bounded
                        replaced = True
                        break
            if not replaced:
                items.append(bounded)
            self.shared_state[key] = items[-max(1, int(limit)):]
        return self

    def shared_snapshot(self) -> Dict[str, Any]:
        with self.shared_state_lock:
            return dict(self.shared_state)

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
            shared_state_lock=self.shared_state_lock,
            shared_versions=self.shared_versions,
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
