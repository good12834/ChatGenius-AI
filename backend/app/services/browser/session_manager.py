"""Browser session management for the Browser & Computer Use Agent.

Sessions live in-process (bounded, expiring, owner-scoped) and their metadata
is persisted to ``browser_sessions`` when a database is available. After a
restart the browser process itself is gone, so recovery is explicit:
:meth:`BrowserSessionManager.recover` creates a new driver and re-opens the
recorded URL for the same session id.

Only metadata is persisted - never cookies, passwords or browser state.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 1800
MAX_SESSIONS_PER_USER = 3
MAX_HISTORY = 100
DEFAULT_RETENTION_DAYS = 7


@dataclass
class BrowserSession:
    session_id: str
    user_id: int
    conversation_id: Optional[int]
    driver: Any
    created_at: float = field(default_factory=time.time)
    last_used_at: float = field(default_factory=time.time)
    current_url: str = ""
    history: List[Dict[str, Any]] = field(default_factory=list)
    recovered: bool = False
    reauth_required: bool = False

    def touch(self) -> None:
        self.last_used_at = time.time()

    def record(
        self,
        action: str,
        status: str,
        detail: str = "",
        url: str = "",
    ) -> None:
        self.history.append({
            "action": action,
            "status": status,
            "detail": str(detail or "")[:500],
            "url": url or self.current_url,
            "at": time.time(),
        })
        if len(self.history) > MAX_HISTORY:
            del self.history[: len(self.history) - MAX_HISTORY]

    def to_dict(self, *, include_history: bool = False) -> Dict[str, Any]:
        payload = {
            "session_id": self.session_id,
            "conversation_id": self.conversation_id,
            "current_url": self.current_url,
            "driver": getattr(self.driver, "name", "unknown"),
            "created_at": self.created_at,
            "last_used_at": self.last_used_at,
            "history_count": len(self.history),
            "recovered": self.recovered,
            "reauth_required": self.reauth_required,
        }
        if include_history:
            payload["history"] = list(self.history)
        return payload


class BrowserSessionManager:
    """Thread-safe, owner-scoped, expiring browser sessions."""

    _lock = threading.RLock()
    _sessions: Dict[str, BrowserSession] = {}

    # ------------------------------------------------------------------
    # Persistence helpers (best effort - never break a session)
    # ------------------------------------------------------------------
    @staticmethod
    def _store_available() -> bool:
        try:
            from flask import has_app_context

            if not has_app_context():
                return False

            from sqlalchemy import inspect

            from app.models import BrowserSessionRecord
            from extensions import db

            return inspect(db.engine).has_table(
                BrowserSessionRecord.__tablename__
            )
        except Exception:
            return False

    @classmethod
    def _record_for(cls, session: BrowserSession):
        from app.models import BrowserSessionRecord

        return BrowserSessionRecord.query.filter_by(
            session_id=session.session_id, user_id=session.user_id
        ).first()

    @classmethod
    def _persist_create(
        cls, session: BrowserSession, ttl_seconds: int
    ) -> None:
        if not cls._store_available():
            return
        try:
            from app.models import BROWSER_ACTIVE, BrowserSessionRecord
            from extensions import db

            db.session.add(BrowserSessionRecord(
                session_id=session.session_id,
                user_id=session.user_id,
                conversation_id=session.conversation_id,
                driver=getattr(session.driver, "name", "http")[:20],
                status=BROWSER_ACTIVE,
                state={"history_count": 0},
                expires_at=datetime.now(timezone.utc) + timedelta(
                    seconds=max(60, int(ttl_seconds))
                ),
            ))
            db.session.commit()
        except Exception:
            logger.warning(
                "Could not persist browser session", exc_info=True
            )
            cls._rollback()

    @classmethod
    def _persist_update(cls, session: BrowserSession) -> None:
        if not cls._store_available():
            return
        try:
            from extensions import db

            record = cls._record_for(session)
            if record is None:
                return
            record.current_url = (session.current_url or "")[:1000]
            record.last_used_at = datetime.now(timezone.utc)
            record.driver = getattr(session.driver, "name", "http")[:20]
            record.state = {
                **(record.state or {}),
                "history_count": len(session.history),
                "recovered": session.recovered,
            }
            db.session.commit()
        except Exception:
            logger.debug("Could not update browser session", exc_info=True)
            cls._rollback()

    @classmethod
    def _persist_close(
        cls, session: BrowserSession, status: str
    ) -> None:
        if not cls._store_available():
            return
        try:
            from extensions import db

            record = cls._record_for(session)
            if record is None:
                return
            record.status = status
            record.closed_at = datetime.now(timezone.utc)
            record.current_url = (session.current_url or "")[:1000]
            db.session.commit()
        except Exception:
            logger.debug("Could not close browser session record", exc_info=True)
            cls._rollback()

    @staticmethod
    def _rollback() -> None:
        try:
            from extensions import db

            db.session.rollback()
        except Exception:  # pragma: no cover - defensive
            pass

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    @classmethod
    def create(
        cls,
        user_id: int,
        conversation_id: Optional[int] = None,
        *,
        driver: Any = None,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> BrowserSession:
        from app.services.browser.driver import create_driver

        cls._cleanup_expired(ttl_seconds)

        with cls._lock:
            owned = [
                session
                for session in cls._sessions.values()
                if session.user_id == user_id
            ]
            if len(owned) >= MAX_SESSIONS_PER_USER:
                oldest = min(owned, key=lambda item: item.last_used_at)
                cls._sessions.pop(oldest.session_id, None)
                try:
                    oldest.driver.close()
                except Exception:  # pragma: no cover - defensive
                    pass
                cls._persist_close(oldest, "closed")

            session = BrowserSession(
                session_id=f"br_{uuid.uuid4().hex[:16]}",
                user_id=user_id,
                conversation_id=conversation_id,
                driver=driver or create_driver(),
            )
            cls._sessions[session.session_id] = session

        cls._persist_create(session, ttl_seconds)
        return session

    @classmethod
    def get(
        cls,
        session_id: str,
        user_id: int,
        *,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> Optional[BrowserSession]:
        cls._cleanup_expired(ttl_seconds)
        with cls._lock:
            session = cls._sessions.get(str(session_id or ""))
            if session is None or session.user_id != user_id:
                return None
            session.touch()
            return session

    @classmethod
    def list(cls, user_id: int) -> List[Dict[str, Any]]:
        with cls._lock:
            return [
                session.to_dict()
                for session in cls._sessions.values()
                if session.user_id == user_id
            ]

    @classmethod
    def close(cls, session_id: str, user_id: int) -> bool:
        with cls._lock:
            session = cls._sessions.get(str(session_id or ""))
            if session is None or session.user_id != user_id:
                return False
            cls._sessions.pop(session.session_id, None)

        try:
            session.driver.close()
        except Exception:  # pragma: no cover - defensive
            logger.debug("Browser driver close failed", exc_info=True)

        cls._persist_close(session, "closed")
        return True

    @classmethod
    def _cleanup_expired(cls, ttl_seconds: int) -> None:
        now = time.time()
        expired = []
        with cls._lock:
            for session_id, session in list(cls._sessions.items()):
                if now - session.last_used_at > max(60, int(ttl_seconds)):
                    expired.append(cls._sessions.pop(session_id))

        for session in expired:
            try:
                session.driver.close()
            except Exception:  # pragma: no cover - defensive
                pass
            cls._persist_close(session, "expired")

    # ------------------------------------------------------------------
    # Recovery after a restart
    # ------------------------------------------------------------------
    @classmethod
    def recoverable(cls, user_id: int) -> List[Dict[str, Any]]:
        """Persisted sessions whose browser is no longer in memory."""
        if not cls._store_available():
            return []

        try:
            from app.models import (
                BROWSER_ACTIVE,
                BROWSER_INTERRUPTED,
                BrowserSessionRecord,
            )

            rows = (
                BrowserSessionRecord.query
                .filter(
                    BrowserSessionRecord.user_id == user_id,
                    BrowserSessionRecord.status.in_(
                        (BROWSER_ACTIVE, BROWSER_INTERRUPTED)
                    ),
                )
                .order_by(BrowserSessionRecord.last_used_at.desc())
                .all()
            )
        except Exception:
            logger.debug("Could not list recoverable sessions", exc_info=True)
            return []

        with cls._lock:
            live = set(cls._sessions)

        return [
            row.to_dict(recoverable=row.session_id not in live)
            for row in rows
            if row.session_id not in live
        ]

    @classmethod
    def recover(
        cls,
        session_id: str,
        user_id: int,
        *,
        driver: Any = None,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> Optional[BrowserSession]:
        """Recreate the browser for a persisted session and reopen its URL.

        The original browser process cannot be resurrected; this starts a
        fresh driver for the same session id and recorded URL.
        """
        existing = cls.get(session_id, user_id, ttl_seconds=ttl_seconds)
        if existing is not None:
            return existing

        if not cls._store_available():
            return None

        try:
            from app.models import (
                BROWSER_ACTIVE,
                BROWSER_INTERRUPTED,
                BrowserSessionRecord,
            )
            from extensions import db

            record = BrowserSessionRecord.query.filter_by(
                session_id=session_id, user_id=user_id
            ).first()
            if record is None or record.status not in (
                BROWSER_ACTIVE,
                BROWSER_INTERRUPTED,
            ):
                return None
        except Exception:
            logger.debug("Could not load session record", exc_info=True)
            return None

        from app.services.browser.driver import create_driver

        new_driver = driver or create_driver()
        session = BrowserSession(
            session_id=record.session_id,
            user_id=user_id,
            conversation_id=record.conversation_id,
            driver=new_driver,
            current_url=record.current_url or "",
            recovered=True,
        )

        if session.current_url:
            try:
                snapshot = new_driver.open(session.current_url)
                session.current_url = snapshot.url or session.current_url
            except Exception:
                logger.warning("Could not reopen the recovered URL", exc_info=True)
                try:
                    new_driver.close()
                except Exception:
                    pass
                return None
            # Cookies and storage are never persisted, so an authenticated
            # page must be logged into again.
            session.reauth_required = True

        with cls._lock:
            cls._sessions[session.session_id] = session

        try:
            record.status = BROWSER_ACTIVE
            record.last_used_at = datetime.now(timezone.utc)
            record.state = {
                **(record.state or {}),
                "recovered": True,
            }
            db.session.commit()
        except Exception:
            cls._rollback()

        return session

    @classmethod
    def purge(cls, retention_days: int = DEFAULT_RETENTION_DAYS) -> int:
        """Expire stale rows and delete closed rows past retention."""
        if not cls._store_available():
            return 0

        try:
            from app.models import (
                BROWSER_ACTIVE,
                BROWSER_CLOSED,
                BROWSER_EXPIRED,
                BROWSER_INTERRUPTED,
                BrowserSessionRecord,
            )
            from extensions import db

            now = datetime.now(timezone.utc)
            expired = BrowserSessionRecord.query.filter(
                BrowserSessionRecord.status.in_(
                    (BROWSER_ACTIVE, BROWSER_INTERRUPTED)
                ),
                BrowserSessionRecord.expires_at.isnot(None),
                BrowserSessionRecord.expires_at < now,
            ).update(
                {"status": BROWSER_EXPIRED}, synchronize_session=False
            )

            cutoff = now - timedelta(days=max(1, int(retention_days)))
            old = BrowserSessionRecord.query.filter(
                BrowserSessionRecord.status.in_(
                    (BROWSER_CLOSED, BROWSER_EXPIRED)
                ),
                BrowserSessionRecord.closed_at.isnot(None),
                BrowserSessionRecord.closed_at < cutoff,
            ).all()
            for row in old:
                db.session.delete(row)

            db.session.commit()
            return int(expired) + len(old)
        except Exception:
            logger.warning("Could not purge browser sessions", exc_info=True)
            cls._rollback()
            return 0

    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            sessions = list(cls._sessions.values())
            cls._sessions.clear()
        for session in sessions:
            try:
                session.driver.close()
            except Exception:  # pragma: no cover - defensive
                pass
