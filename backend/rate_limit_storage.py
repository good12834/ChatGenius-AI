"""SQLAlchemy-backed rate limit storage for Flask-Limiter.

Flask-Limiter/limits ships with memory, Redis, Memcached, MongoDB and a few
other backends, but no SQL backend. This module adds a small limits
``Storage`` implementation backed by the application's existing SQLAlchemy
engine so production deployments get shared, persistent rate limit counters
without a new service or dependency.

The ``sqlalchemy://`` scheme uses Flask-SQLAlchemy's default engine. A
``database_uri`` storage option (used when ``RATE_LIMIT_STORAGE_URL`` is set to
a database URL) creates a standalone engine instead.
"""

from __future__ import annotations

import threading
import time
import weakref
from typing import Any, Optional, Tuple

from limits.storage import Storage
from sqlalchemy import (
    Column,
    Double,
    Integer,
    MetaData,
    String,
    Table,
    delete,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

_RATE_LIMITS = Table(
    "rate_limit_counters",
    MetaData(),
    Column("key", String(255), primary_key=True),
    Column("count", Integer, nullable=False, default=0),
    Column("expires_at", Double, nullable=False),
)

_table_lock = threading.Lock()
_ready_engines: "weakref.WeakSet[Any]" = weakref.WeakSet()

_INCR_RETRIES = 3


class SQLAlchemyStorage(Storage):
    """Fixed-window rate limit storage persisted through SQLAlchemy."""

    STORAGE_SCHEME = ["sqlalchemy"]

    def __init__(
        self,
        uri: Optional[str] = None,
        wrap_exceptions: bool = False,
        **options: Any,
    ):
        self.database_uri = options.pop("database_uri", None)
        self._standalone_engine = None
        self._engine_lock = threading.Lock()
        super().__init__(uri, wrap_exceptions=wrap_exceptions, **options)

    @property
    def base_exceptions(self) -> type[Exception] | Tuple[type[Exception], ...]:
        return SQLAlchemyError

    def _engine(self):
        if self.database_uri:
            with self._engine_lock:
                if self._standalone_engine is None:
                    from sqlalchemy import create_engine

                    self._standalone_engine = create_engine(
                        self.database_uri,
                        pool_pre_ping=True,
                    )
                return self._standalone_engine

        from flask import current_app

        sqlalchemy_ext = current_app.extensions.get("sqlalchemy")
        if sqlalchemy_ext is None:
            raise RuntimeError(
                "The sqlalchemy:// rate limit storage requires "
                "Flask-SQLAlchemy to be initialized."
            )
        return sqlalchemy_ext.engines[None]

    @staticmethod
    def _ensure_table(engine) -> None:
        with _table_lock:
            if engine in _ready_engines:
                return
            _RATE_LIMITS.create(bind=engine, checkfirst=True)
            _ready_engines.add(engine)

    def incr(self, key: str, expiry: int, amount: int = 1) -> int:
        now = time.time()
        expires_at = now + float(expiry)
        amount = int(amount)
        engine = self._engine()
        self._ensure_table(engine)

        for attempt in range(_INCR_RETRIES):
            try:
                with engine.begin() as conn:
                    result = conn.execute(
                        update(_RATE_LIMITS)
                        .where(
                            _RATE_LIMITS.c.key == key,
                            _RATE_LIMITS.c.expires_at > now,
                        )
                        .values(count=_RATE_LIMITS.c.count + amount)
                    )
                    if result.rowcount:
                        value = conn.execute(
                            select(_RATE_LIMITS.c.count).where(
                                _RATE_LIMITS.c.key == key
                            )
                        ).scalar_one()
                        return int(value)

                    # No active counter: remove an expired row (if any) and
                    # start a new window. If another worker inserted first,
                    # the unique-key violation retries the increment path.
                    conn.execute(
                        delete(_RATE_LIMITS).where(
                            _RATE_LIMITS.c.key == key,
                            _RATE_LIMITS.c.expires_at <= now,
                        )
                    )
                    conn.execute(
                        insert(_RATE_LIMITS).values(
                            key=key,
                            count=amount,
                            expires_at=expires_at,
                        )
                    )
                    return amount
            except IntegrityError:
                if attempt == _INCR_RETRIES - 1:
                    raise
        # Unreachable: the loop either returns or re-raises.
        raise RuntimeError("Unable to increment rate limit counter.")

    def get(self, key: str) -> int:
        engine = self._engine()
        self._ensure_table(engine)
        now = time.time()
        with engine.connect() as conn:
            row = conn.execute(
                select(
                    _RATE_LIMITS.c.count,
                    _RATE_LIMITS.c.expires_at,
                ).where(_RATE_LIMITS.c.key == key)
            ).first()
        if row is None or float(row.expires_at) <= now:
            return 0
        return int(row.count)

    def get_expiry(self, key: str) -> float:
        engine = self._engine()
        self._ensure_table(engine)
        now = time.time()
        with engine.connect() as conn:
            row = conn.execute(
                select(_RATE_LIMITS.c.expires_at).where(
                    _RATE_LIMITS.c.key == key
                )
            ).first()
        if row is None or float(row.expires_at) <= now:
            return now
        return float(row.expires_at)

    def check(self) -> bool:
        try:
            engine = self._engine()
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            self._ensure_table(engine)
            return True
        except Exception:
            return False

    def reset(self) -> Optional[int]:
        engine = self._engine()
        self._ensure_table(engine)
        with engine.begin() as conn:
            result = conn.execute(delete(_RATE_LIMITS))
        return int(result.rowcount or 0)

    def clear(self, key: str) -> None:
        engine = self._engine()
        self._ensure_table(engine)
        with engine.begin() as conn:
            conn.execute(
                delete(_RATE_LIMITS).where(_RATE_LIMITS.c.key == key)
            )

    def close(self) -> None:
        with self._engine_lock:
            if self._standalone_engine is not None:
                self._standalone_engine.dispose()
                self._standalone_engine = None


__all__ = ["SQLAlchemyStorage"]
