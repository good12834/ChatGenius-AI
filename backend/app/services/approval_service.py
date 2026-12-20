"""Human approval registry for confirmation-gated agent tools.

The tool registry is the security authority: tools flagged
``requires_confirmation`` (write actions such as ``calculation``) may only run
after a human approves the exact call. This module carries the pending request
between the agent worker (which blocks and waits) and the HTTP endpoint (which
resolves it).

Design notes:

* Requests are in-process, owned by one user, bounded per user, and expire.
* A timeout is always a denial – silence never approves anything.
* Arguments are shown to the owner only; an approval ID cannot be resolved by
  another account.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from flask import current_app

logger = logging.getLogger(__name__)

APPROVED = "approved"
DENIED = "denied"
PENDING = "pending"

MAX_PENDING_PER_USER = 20
DEFAULT_TIMEOUT_SECONDS = 120
MAX_REASON_CHARS = 500


class ApprovalError(RuntimeError):
    """The approval request is invalid or already resolved."""


class ApprovalNotFound(LookupError):
    """No approval request exists for the given ID."""


class ApprovalForbidden(PermissionError):
    """The approval request belongs to another user."""


class _ApprovalRequest:
    def __init__(
        self,
        *,
        approval_id: str,
        user_id: int,
        tool_name: str,
        arguments: Dict[str, Any],
        conversation_id: Optional[int],
        timeout_seconds: int,
    ):
        self.approval_id = approval_id
        self.user_id = user_id
        self.tool_name = tool_name
        self.arguments = dict(arguments or {})
        self.conversation_id = conversation_id
        self.timeout_seconds = timeout_seconds
        self.created_at = time.monotonic()
        self.event = threading.Event()
        self.decision: Optional[str] = None
        self.reason: Optional[str] = None
        self.resolved_by: Optional[int] = None
        self.resolved_at: Optional[float] = None

    @property
    def resolved(self) -> bool:
        return self.event.is_set()

    def to_dict(self) -> Dict[str, Any]:
        elapsed = time.monotonic() - self.created_at
        return {
            "approval_id": self.approval_id,
            "tool_name": self.tool_name,
            "arguments": dict(self.arguments),
            "conversation_id": self.conversation_id,
            "status": self.decision or PENDING,
            "reason": self.reason,
            "requested_at": self.created_at,
            "expires_in_seconds": max(
                0, int(self.timeout_seconds - elapsed)
            ),
        }


_lock = threading.Lock()
_requests: Dict[str, _ApprovalRequest] = {}


def _timeout_seconds() -> int:
    try:
        return max(
            1,
            int(
                current_app.config.get(
                    "AGENT_APPROVAL_TIMEOUT_SECONDS",
                    DEFAULT_TIMEOUT_SECONDS,
                )
            ),
        )
    except Exception:  # pragma: no cover - no app context
        return DEFAULT_TIMEOUT_SECONDS


class ApprovalService:
    """Thread-safe registry of pending human approvals."""

    @staticmethod
    def enabled() -> bool:
        try:
            return bool(
                current_app.config.get(
                    "AGENT_HUMAN_APPROVAL_ENABLED", True
                )
            )
        except Exception:  # pragma: no cover - no app context
            return False

    @staticmethod
    def open_request(
        *,
        user_id: int,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Register a pending request and return its public description."""
        approval_id = f"ap_{uuid.uuid4().hex}"
        entry = _ApprovalRequest(
            approval_id=approval_id,
            user_id=user_id,
            tool_name=str(tool_name or "tool")[:100],
            arguments=arguments if isinstance(arguments, dict) else {},
            conversation_id=conversation_id,
            timeout_seconds=_timeout_seconds(),
        )

        with _lock:
            pending = [
                item
                for item in _requests.values()
                if item.user_id == user_id and not item.resolved
            ]
            if len(pending) >= MAX_PENDING_PER_USER:
                raise ApprovalError(
                    "Too many pending approval requests."
                )
            _requests[approval_id] = entry

        return entry.to_dict()

    @staticmethod
    def wait_for(approval_id: str) -> Dict[str, Any]:
        """Block until resolved, then return the decision.

        A timeout returns a denial: the tool never runs on silence.
        """
        with _lock:
            entry = _requests.get(approval_id)
        if entry is None:
            raise ApprovalNotFound("Approval request not found.")

        resolved = entry.event.wait(timeout=entry.timeout_seconds)

        with _lock:
            _requests.pop(approval_id, None)

        if not resolved:
            return {
                "approval_id": approval_id,
                "approved": False,
                "decision": DENIED,
                "reason": "Approval timed out.",
            }

        return {
            "approval_id": approval_id,
            "approved": entry.decision == APPROVED,
            "decision": entry.decision or DENIED,
            "reason": entry.reason,
        }

    @staticmethod
    def resolve(
        approval_id: str,
        user_id: int,
        decision: str,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Approve or deny a pending request."""
        normalized = str(decision or "").strip().lower()
        mapping = {
            "approve": APPROVED,
            "approved": APPROVED,
            "allow": APPROVED,
            "deny": DENIED,
            "denied": DENIED,
            "reject": DENIED,
        }
        if normalized not in mapping:
            raise ValueError("Invalid approval decision.")

        clean_reason = " ".join(str(reason or "").split())[:MAX_REASON_CHARS]

        with _lock:
            entry = _requests.get(approval_id)
            if entry is None:
                raise ApprovalNotFound("Approval request not found.")
            if entry.user_id != user_id:
                raise ApprovalForbidden(
                    "Approval request belongs to another user."
                )
            if entry.resolved:
                raise ApprovalError(
                    "Approval request was already resolved."
                )

            entry.decision = mapping[normalized]
            entry.reason = clean_reason or None
            entry.resolved_by = user_id
            entry.resolved_at = time.monotonic()
            entry.event.set()

            return entry.to_dict()

    @staticmethod
    def pending(user_id: int) -> List[Dict[str, Any]]:
        """Unresolved requests owned by the user."""
        with _lock:
            entries = [
                entry
                for entry in _requests.values()
                if entry.user_id == user_id and not entry.resolved
            ]
        return [entry.to_dict() for entry in entries]

    @staticmethod
    def discard(approval_id: str) -> None:
        with _lock:
            _requests.pop(approval_id, None)

    @staticmethod
    def reset() -> None:
        """Clear the registry (tests)."""
        with _lock:
            _requests.clear()
