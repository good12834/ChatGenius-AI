"""In-process message bus for agent-to-agent communication.

Messages are standardized (:mod:`agent_message`), can be scoped to one user
and task, and can be persisted to ``agent_task_messages`` when a store is
configured. Persistence is best-effort and never breaks a running turn.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from typing import Callable, Deque, Dict, List, Optional

from app.agents.multi_agent.agent_message import AgentMessage

logger = logging.getLogger(__name__)

DEFAULT_MAX_HISTORY = 200
MAX_MAILBOX_MESSAGES = 50

MessageHandler = Callable[[AgentMessage], None]


class AgentScopeError(ValueError):
    """A message does not belong to the bus's user/task scope."""


class AgentMessageStore:
    """Persists task-scoped messages in ``agent_task_messages``."""

    @staticmethod
    def available() -> bool:
        try:
            from flask import has_app_context

            if not has_app_context():
                return False

            from sqlalchemy import inspect

            from app.models import AgentMessageRecord
            from extensions import db

            return inspect(db.engine).has_table(
                AgentMessageRecord.__tablename__
            )
        except Exception:
            return False

    @staticmethod
    def save(message: AgentMessage) -> Optional[int]:
        if not message.task_id or message.user_id is None:
            return None

        try:
            from app.models import AgentMessageRecord
            from extensions import db

            record = AgentMessageRecord(
                task_id=message.task_id,
                user_id=message.user_id,
                sender=message.sender,
                recipient=message.recipient,
                message_type=message.message_type,
                content=message.content,
                payload=dict(message.payload),
            )
            db.session.add(record)
            db.session.commit()
            return record.id
        except Exception:
            logger.warning("Could not persist agent message", exc_info=True)
            try:
                from extensions import db

                db.session.rollback()
            except Exception:  # pragma: no cover - defensive
                pass
            return None

    @staticmethod
    def history(
        task_id: str, user_id: int, limit: int = 100
    ) -> List[Dict]:
        from app.models import AgentMessageRecord

        rows = (
            AgentMessageRecord.query
            .filter_by(task_id=str(task_id or ""), user_id=user_id)
            .order_by(AgentMessageRecord.id.desc())
            .limit(max(1, min(int(limit or 100), 500)))
            .all()
        )
        return [row.to_dict() for row in reversed(rows)]


class AgentCommunicationBus:
    """Thread-safe mailbox/pub-sub bus with optional scope and storage."""

    def __init__(
        self,
        max_history: int = DEFAULT_MAX_HISTORY,
        *,
        store: Optional[AgentMessageStore] = None,
        user_id: Optional[int] = None,
        task_id: Optional[str] = None,
    ):
        self._lock = threading.RLock()
        self._history: Deque[AgentMessage] = deque(
            maxlen=max(1, int(max_history))
        )
        self._mailboxes: Dict[str, List[AgentMessage]] = {}
        self._subscribers: Dict[str, List[MessageHandler]] = {}
        self._store = store
        self._scope_user_id = user_id
        self._scope_task_id = task_id

    # ------------------------------------------------------------------
    # Scope and storage
    # ------------------------------------------------------------------
    def bind_scope(
        self,
        *,
        user_id: Optional[int] = None,
        task_id: Optional[str] = None,
    ) -> None:
        """Restrict future messages to this user/task (None = unchecked)."""
        with self._lock:
            self._scope_user_id = user_id
            self._scope_task_id = task_id

    def set_store(self, store: Optional[AgentMessageStore]) -> None:
        with self._lock:
            self._store = store

    @property
    def store(self) -> Optional[AgentMessageStore]:
        with self._lock:
            return self._store

    @property
    def scope(self) -> Dict[str, Optional[object]]:
        with self._lock:
            return {
                "user_id": self._scope_user_id,
                "task_id": self._scope_task_id,
            }

    def _check_scope(self, message: AgentMessage) -> None:
        if (
            self._scope_task_id is not None
            and message.task_id != self._scope_task_id
        ):
            raise AgentScopeError(
                "Message task does not match the active task scope."
            )
        if (
            self._scope_user_id is not None
            and message.user_id != self._scope_user_id
        ):
            raise AgentScopeError(
                "Message user does not match the active user scope."
            )

    # ------------------------------------------------------------------
    # Messaging
    # ------------------------------------------------------------------
    def send(self, message: AgentMessage) -> AgentMessage:
        if not isinstance(message, AgentMessage):
            raise TypeError("Only AgentMessage instances can be sent.")

        with self._lock:
            self._check_scope(message)

            self._history.append(message)

            mailbox = self._mailboxes.setdefault(message.recipient, [])
            mailbox.append(message)
            if len(mailbox) > MAX_MAILBOX_MESSAGES:
                del mailbox[: len(mailbox) - MAX_MAILBOX_MESSAGES]

            handlers = list(self._subscribers.get(message.recipient, []))
            store = self._store

        for handler in handlers:
            try:
                handler(message)
            except Exception:  # pragma: no cover - defensive
                logger.warning(
                    "Agent message subscriber failed", exc_info=True
                )

        if store is not None:
            try:
                store.save(message)
            except Exception:  # pragma: no cover - defensive
                logger.warning(
                    "Agent message store failed", exc_info=True
                )

        return message

    def broadcast(
        self,
        sender: str,
        content: str = "",
        recipients: Optional[List[str]] = None,
        *,
        kind: str = "event",
        message_type: str = "",
        payload: Optional[Dict] = None,
        task_id: Optional[str] = None,
        user_id: Optional[int] = None,
    ) -> List[AgentMessage]:
        with self._lock:
            targets = (
                list(recipients)
                if recipients
                else sorted(self._mailboxes)
            )
            effective_task = (
                task_id if task_id is not None else self._scope_task_id
            )
            effective_user = (
                user_id if user_id is not None else self._scope_user_id
            )

        return [
            self.send(
                AgentMessage(
                    sender=sender,
                    recipient=target,
                    content=content,
                    kind=kind,
                    message_type=message_type,
                    task_id=effective_task or "",
                    user_id=effective_user,
                    payload=payload or {},
                )
            )
            for target in targets
        ]

    def inbox(
        self, agent_name: str, *, clear: bool = False
    ) -> List[AgentMessage]:
        with self._lock:
            messages = list(self._mailboxes.get(agent_name, []))
            if clear:
                self._mailboxes[agent_name] = []
        return messages

    def history(
        self,
        *,
        correlation_id: Optional[str] = None,
        task_id: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[AgentMessage]:
        with self._lock:
            messages = list(self._history)

        if correlation_id:
            messages = [
                message
                for message in messages
                if message.correlation_id == correlation_id
            ]
        if task_id:
            messages = [
                message for message in messages if message.task_id == task_id
            ]
        if isinstance(limit, int) and limit > 0:
            messages = messages[-limit:]
        return messages

    def subscribe(
        self, agent_name: str, handler: MessageHandler
    ) -> Callable[[], None]:
        if not callable(handler):
            raise TypeError("A message handler must be callable.")

        with self._lock:
            self._subscribers.setdefault(agent_name, []).append(handler)

        def unsubscribe() -> None:
            with self._lock:
                handlers = self._subscribers.get(agent_name, [])
                if handler in handlers:
                    handlers.remove(handler)

        return unsubscribe

    def clear(self) -> None:
        with self._lock:
            self._history.clear()
            self._mailboxes.clear()
            self._subscribers.clear()
