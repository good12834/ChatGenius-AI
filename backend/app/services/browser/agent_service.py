"""Executes browser action lists on a session with approval gates."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Dict, List, Optional

from app.services.browser.action_policy import (
    BrowserActionError,
    BrowserActionPolicy,
)
from app.services.browser.driver import (
    BrowserActionUnsupported,
    PageSnapshot,
)

logger = logging.getLogger(__name__)

MAX_ACTIONS = 10

ApprovalFn = Callable[[Dict[str, Any]], bool]


class BrowserTaskControl:
    """In-process cancellation events for active browser tasks."""

    _lock = threading.Lock()
    _events: Dict[str, threading.Event] = {}

    @classmethod
    def register(cls, session_id: str) -> threading.Event:
        event = threading.Event()
        with cls._lock:
            cls._events[session_id] = event
        return event

    @classmethod
    def cancel(cls, session_id: str) -> bool:
        with cls._lock:
            event = cls._events.get(session_id)
        if event is None:
            return False
        event.set()
        return True

    @classmethod
    def release(cls, session_id: str) -> None:
        with cls._lock:
            cls._events.pop(session_id, None)

    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            cls._events.clear()


class BrowserAgentService:
    """Runs validated, policy-checked actions on a browser session."""

    @staticmethod
    def _perform(
        session, action: str, arguments: Dict[str, Any]
    ) -> Any:
        driver = session.driver

        if action == "navigate":
            return driver.open(arguments["url"])
        if action == "inspect":
            return driver.inspect()
        if action == "click":
            return driver.click(arguments["selector"])
        if action == "type":
            return driver.type_text(
                arguments["selector"],
                arguments["text"],
                submit=bool(arguments.get("submit")),
            )
        if action == "scroll":
            return driver.scroll(
                arguments.get("direction", "down"),
                arguments.get("amount", 500),
            )
        if action == "screenshot":
            data = driver.screenshot()
            if not data:
                raise BrowserActionUnsupported(
                    "No screenshot was produced."
                )
            return {"screenshot": data}
        if action == "download":
            outcome = driver.download(
                user_id=session.user_id,
                selector=arguments.get("selector"),
                url=arguments.get("url"),
            )
            return BrowserAgentService._record_download(session, outcome)
        raise BrowserActionError(f"Unsupported action: {action}")

    @staticmethod
    def _record_download(
        session, outcome: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Register a stored download as an owned uploaded file."""
        if not isinstance(outcome, dict) or not outcome.get("file_path"):
            return outcome

        try:
            from app.models import UploadedFile
            from extensions import db

            mime_types = {
                ".pdf": "application/pdf",
                ".csv": "text/csv",
                ".json": "application/json",
                ".txt": "text/plain",
                ".md": "text/markdown",
                ".xml": "application/xml",
                ".xlsx": (
                    "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet"
                ),
            }
            extension = outcome.get("extension") or ""

            uploaded = UploadedFile(
                user_id=session.user_id,
                conversation_id=session.conversation_id,
                original_filename=outcome.get("file_name") or "download",
                stored_filename=outcome.get("stored_name") or "download",
                mime_type=mime_types.get(extension, "application/octet-stream"),
                file_extension=extension or "",
                size_bytes=int(outcome.get("size_bytes") or 0),
                storage_path=outcome["file_path"],
                status="uploaded",
            )
            db.session.add(uploaded)
            db.session.commit()
            return {**outcome, "uploaded_file_id": uploaded.id}
        except Exception:
            logger.warning(
                "Could not record the downloaded file", exc_info=True
            )
            try:
                from extensions import db

                db.session.rollback()
            except Exception:  # pragma: no cover - defensive
                pass
            return {**outcome, "uploaded_file_id": None}

    @classmethod
    def execute(
        cls,
        session,
        actions: List[Dict[str, Any]],
        *,
        approval_fn: Optional[ApprovalFn] = None,
        max_actions: int = MAX_ACTIONS,
        cancel_event=None,
    ) -> Dict[str, Any]:
        from app.services.browser_service import BrowserError

        policy = BrowserActionPolicy()
        results = []
        success = True

        if not isinstance(actions, list) or not actions:
            return {
                "success": False,
                "session_id": session.session_id,
                "driver": session.driver.name,
                "actions": [],
                "error": "At least one action is required.",
            }

        for index, raw in enumerate(actions[:max_actions], start=1):
            if cancel_event is not None and cancel_event.is_set():
                results.append({
                    "index": index,
                    "action": "",
                    "status": "cancelled",
                    "error": "The browser task was cancelled.",
                })
                session.record("cancel", "cancelled")
                success = False
                break

            if not isinstance(raw, dict):
                results.append({
                    "index": index,
                    "action": "",
                    "status": "failed",
                    "error": "Each action must be an object.",
                })
                success = False
                break

            action = str(raw.get("action") or "").strip().lower()
            arguments = (
                raw.get("arguments")
                if isinstance(raw.get("arguments"), dict)
                else {}
            )

            try:
                policy.validate(action, arguments)
            except BrowserActionError as error:
                results.append({
                    "index": index,
                    "action": action,
                    "status": "failed",
                    "error": str(error),
                })
                session.record(action, "failed", str(error))
                success = False
                break

            if policy.classify(action, arguments) == "sensitive":
                approved = False
                if callable(approval_fn):
                    try:
                        approved = bool(
                            approval_fn({
                                "action": action,
                                "arguments": arguments,
                            })
                        )
                    except Exception:
                        logger.exception("Browser approval callback failed")
                        approved = False

                if not approved:
                    results.append({
                        "index": index,
                        "action": action,
                        "status": "denied",
                        "error": (
                            "This action is sensitive and requires approval."
                        ),
                    })
                    session.record(
                        action, "denied", "approval not granted"
                    )
                    success = False
                    break

            try:
                outcome = cls._perform(
                    session, action, arguments
                )
            except BrowserActionUnsupported as error:
                results.append({
                    "index": index,
                    "action": action,
                    "status": "unsupported",
                    "error": str(error),
                })
                session.record(action, "unsupported", str(error))
                success = False
                break
            except BrowserError as error:
                results.append({
                    "index": index,
                    "action": action,
                    "status": "failed",
                    "error": str(error),
                })
                session.record(action, "failed", str(error))
                success = False
                break
            except Exception:
                logger.exception("Browser action failed")
                results.append({
                    "index": index,
                    "action": action,
                    "status": "failed",
                    "error": "The browser action failed.",
                })
                session.record(action, "failed", "unexpected error")
                success = False
                break

            if isinstance(outcome, PageSnapshot):
                session.current_url = outcome.url or session.current_url
                payload = {
                    "snapshot": outcome.to_dict(),
                    "url": outcome.url,
                    "title": outcome.title,
                }
            else:
                payload = outcome or {}

            results.append({
                "index": index,
                "action": action,
                "status": "completed",
                **payload,
            })
            session.record(action, "completed", url=session.current_url)

        return {
            "success": success,
            "session_id": session.session_id,
            "driver": session.driver.name,
            "actions": results,
            "final_url": session.current_url,
        }
