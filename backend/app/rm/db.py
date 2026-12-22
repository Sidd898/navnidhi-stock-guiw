"""PostgreSQL connection pool + schema bootstrap for the RM module."""
from __future__ import annotations

import logging
import os
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

log = logging.getLogger("navnidhi.rm")

DB_URL = os.environ.get("NAVNIDHI_DB_URL") or os.environ.get("DATABASE_URL") or "postgresql://postgres@127.0.0.1:5432/navnidhi"
SCHEMA = Path(__file__).with_name("schema.sql")            # shared tables (public): users, customers, history, mail …
WS_SCHEMA = Path(__file__).with_name("schema_ws.sql")      # per day-session tables (one PostgreSQL schema per session)

# PostgreSQL schema of the work session the current request runs in (None = shared tables only)
_ws: ContextVar[tuple[str, str] | None] = ContextVar("nv_ws_schema", default=None)

_pool: ConnectionPool | None = None
_lock = threading.Lock()
_error: str | None = None


class DBUnavailable(RuntimeError):
    pass


def _open() -> ConnectionPool:
    global _pool, _error
    with _lock:
        if _pool is None:
            try:
                p = ConnectionPool(DB_URL, min_size=1, max_size=8, kwargs={"row_factory": dict_row},
                                   open=False, timeout=15, check=ConnectionPool.check_connection)
                p.open(wait=True, timeout=15)
                with p.connection() as c:
                    c.execute(SCHEMA.read_text(encoding="utf-8"))
                _pool, _error = p, None
            except Exception as exc:  # noqa: BLE001
                _error = f"{exc.__class__.__name__}: {exc}".strip()
                log.warning("RM database unavailable: %s", _error)
                raise DBUnavailable(_error) from exc
    return _pool


def available() -> bool:
    try:
        _open()
        return True
    except DBUnavailable:
        return False


def last_error() -> str | None:
    return _error


def _path_for() -> tuple[str, str]:
    cur = _ws.get()
    if not cur:
        return "public", ""
    sid, schema = cur
    return f'"{schema}", public', sid


def _prepare(c):
    """Point the pooled connection at the current work session's schema (then the shared public schema)."""
    path, sid = _path_for()
    if getattr(c, "_nv_path", None) != path:
        c.execute("SELECT set_config('search_path', %s, false), set_config('navnidhi.session', %s, false)", (path, sid))
        c.commit()
        try:
            c._nv_path = path
        except AttributeError:   # pragma: no cover - connection class without a __dict__
            pass


@contextmanager
def use_schema(sid: str | None, schema: str | None):
    """Run the enclosed block against one work session's tables (None: shared tables only)."""
    tok = _ws.set((sid, schema) if schema else None)
    try:
        yield
    finally:
        _ws.reset(tok)


def current_schema() -> str | None:
    cur = _ws.get()
    return cur[1] if cur else None


@contextmanager
def conn():
    """Autocommit-off connection; commit on success, rollback on error."""
    pool = _open()
    with pool.connection() as c:
        _prepare(c)
        yield c


@contextmanager
def tx():
    """Explicit atomic transaction (SERIALIZABLE not needed: sequences are row-locked)."""
    pool = _open()
    with pool.connection() as c:
        _prepare(c)
        with c.transaction():
            yield c


def one(sql: str, params=None):
    with conn() as c:
        return c.execute(sql, params).fetchone()


def all_(sql: str, params=None) -> list[dict]:
    with conn() as c:
        return c.execute(sql, params).fetchall()


def meta_get(c, key: str, default: str | None = None, shared: bool = False) -> str | None:
    """Key/value settings: the work session's own (default) or the shared ones (shared=True)."""
    t = "public.app_meta" if shared else "app_meta"
    r = c.execute(f"SELECT value FROM {t} WHERE key=%s", (key,)).fetchone()
    return r["value"] if r else default


def meta_set(c, key: str, value: str, shared: bool = False):
    t = "public.app_meta" if shared else "app_meta"
    c.execute(f"INSERT INTO {t}(key, value) VALUES (%s, %s) "
              "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (key, value))


__all__ = ["DBUnavailable", "available", "conn", "tx", "one", "all_", "meta_get", "meta_set", "psycopg", "use_schema",
           "current_schema", "WS_SCHEMA"]
