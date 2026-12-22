"""Persistent backup of work-session files in PostgreSQL (e.g. Neon), so ephemeral local disks can be rebuilt.

Why this exists
---------------
The app reads and writes stock snapshots, uploaded workbooks and live Excel-editor workbooks from files in
``backend/data/sessions/<session id>/`` (``uploads/``, ``parsed/``, ``manifest.json``, ``rm_workbooks/``).
On Render Free (and other container hosts with ephemeral local storage) that folder is wiped whenever the
container sleeps, restarts or redeploys — even though PostgreSQL (Neon) survives.

How it works
------------
* Local disk is still the working folder the app uses (openpyxl, Excel editor, downloads all work unchanged).
* A copy of every tracked file is stored gzip-compressed in the session's OWN PostgreSQL schema
  ``ws_<id>.session_file_backups`` (table defined in ``app/rm/schema_ws.sql``).
  Because it lives inside ``ws_<id>``:
    - ``_clone_schema`` automatically copies backups when a session is copied ("Copy previous session"),
    - ``_drop`` / ``purge_old`` (``DROP SCHEMA ... CASCADE``) automatically clean up backups after SESSION_KEEP_DAYS,
    - different sessions never mix files.
* Backups are UPSERT-ONLY during sync: rows are deleted ONLY on explicit file delete/replace in ``store.py``
  (by exact relative path) — never merely because local files are missing. This makes it impossible for an
  empty disk after a container restart to wipe the good backups in PostgreSQL.
* Restore runs synchronously inside ``workspace._ensure_ready(sid)`` before session boot hooks and before
  any request is served for a session not yet loaded in this process.

Background syncs are event-driven only (uploads, sheet edits, live workbook updates — never timers polling
PostgreSQL on a schedule), so Neon Free can still scale down to zero when the app is idle.
"""
from __future__ import annotations

import gzip
import hashlib
import logging
import os
import threading
import time
from pathlib import Path

from . import workspace
from .rm import db

log = logging.getLogger("navnidhi.persist")

TABLE = "session_file_backups"

_DDL = """
CREATE TABLE IF NOT EXISTS "{schema}"."session_file_backups" (
    relpath     text PRIMARY KEY,
    content_gz  bytea NOT NULL,
    size        integer NOT NULL,
    sha256      text NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
)
"""

# One sync per session at a time (sync checks hashes first so repeat runs are tiny).
_sync_locks: dict[str, threading.Lock] = {}
_sync_locks_guard = threading.Lock()

# Debounce queue for post-edit / post-live-workbook backups (max one worker thread per session).
_pending: dict[str, float] = {}
_pending_guard = threading.Lock()

# Tables ensured via DDL once per process (in addition to schema_ws.sql via _ensure_ready).
_table_ready: set[str] = set()


# ------------------------------------------------------------------ path helpers (pure filesystem, no contextvars)
def _base(sid: str) -> Path:
    # workspace.dir_of validates sid against SID_RE before returning SESSIONS_DIR / sid.
    return workspace.dir_of(sid)


def _safe_local(base: Path, relpath: str) -> Path | None:
    parts = relpath.split("/")
    if not relpath or relpath.startswith("/") or ".." in parts or any(p in ("", ".") for p in parts):
        return None
    p = base
    for part in parts:
        p = p / part
    return p


def _skip_name(name: str) -> bool:
    return (not name or name.startswith(".") or name.endswith(".tmp")
            or name.endswith(".seed") or name.endswith(".restore"))


def _tracked_local_files(sid: str) -> dict[str, Path]:
    """All tracked files currently present in the session folder, keyed by POSIX relative path."""
    base = _base(sid)
    out: dict[str, Path] = {}

    mp = base / "manifest.json"
    if mp.is_file():
        out["manifest.json"] = mp

    def walk(rel_dir: str, allow):
        root = base / rel_dir
        if not root.is_dir():
            return
        stack = [root]
        while stack:
            cur = stack.pop()
            try:
                entries = sorted(os.scandir(cur), key=lambda e: e.name)
            except OSError:
                continue
            for e in entries:
                if e.name.startswith("."):
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        if e.name == "previous":
                            continue          # archived older workbook versions are not needed for live state
                        stack.append(Path(e.path))
                    elif e.is_file(follow_symlinks=False) and not _skip_name(e.name) and allow(e.name, cur == root):
                        lp = Path(e.path)
                        rel = lp.relative_to(base).as_posix()
                        out[rel] = lp
                except OSError:
                    continue

    # Uploaded stock/processing workbooks (all non-temporary files saved by store.save)
    walk("uploads", lambda name, _at_root: True)
    # Parsed snapshot JSON (both original <id>.json and live-edited <id>.live.json)
    walk("parsed", lambda name, _at_root: name.endswith(".json"))
    # Live workbooks used by Workbook Editor / RM write-back + their manifest.json
    walk("rm_workbooks", lambda name, at_root: name == "manifest.json" and at_root
         or name.lower().endswith((".xlsx", ".xlsm")))
    return out


# ------------------------------------------------------------------ small helpers
def _lock_for(sid: str) -> threading.Lock:
    with _sync_locks_guard:
        return _sync_locks.setdefault(sid, threading.Lock())


def _ready_check_tables(cur, schema: str) -> bool:
    if cur.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (schema,)).fetchone() is None:
        return False
    if schema not in _table_ready:
        cur.execute(_DDL.format(schema=schema))
        _table_ready.add(schema)
    return True


def _table_exists(cur, schema: str) -> bool:
    if cur.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (schema,)).fetchone() is None:
        return False
    row = cur.execute(
        "SELECT 1 AS ok FROM information_schema.tables WHERE table_schema = %s AND table_name = %s",
        (schema, TABLE),
    ).fetchone()
    if row is None:
        return False
    _table_ready.add(schema)
    return True


def _new_conn():
    """A short-lived pooled connection not pointed at any session schema (we qualify schema names explicitly)."""
    # Returns a context manager combining use_schema(None, None) with db.conn() (commits on normal exit).
    from contextlib import contextmanager

    @contextmanager
    def cm():
        with db.use_schema(None, None):
            with db.conn() as c:
                yield c

    return cm()


def _write_local_atomic(path: Path, raw: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.restore")
    tmp.write_bytes(raw)
    os.replace(tmp, path)


# ------------------------------------------------------------------ public API
def sync_session_to_db(sid: str) -> dict:
    """Back up changed local session files into ws_<sid>.session_file_backups (upsert only, never bulk-deletes)."""
    if not sid:
        return {"skipped": "no session id"}
    schema = workspace.schema_of(sid)          # validates sid format first
    base = _base(sid)

    with _lock_for(sid):
        local = _tracked_local_files(sid)
        if not local:
            return {"backed_up": 0, "reason": "no local files"}

        # Read + hash local files first (no DB held during disk reads).
        contents: dict[str, tuple[bytes, str]] = {}
        for rel, p in local.items():
            try:
                raw = p.read_bytes()
            except OSError:
                continue
            contents[rel] = (raw, hashlib.sha256(raw).hexdigest())

        if not db.available():
            return {"skipped": "database unavailable"}

        try:
            # 1) Short read: which paths are already backed up at the same sha256?
            with db.use_schema(None, None), db.conn() as c:
                if not _ready_check_tables(c, schema):
                    return {"skipped": "no session schema"}
                rows = c.execute(f'SELECT relpath, sha256 FROM "{schema}"."{TABLE}"').fetchall()
                existing = {r["relpath"]: r["sha256"] for r in rows}

            # 2) Compress changed files with NO database transaction held open (fast on 0.1 CPU containers).
            to_write = []
            for rel in sorted(contents):
                raw, digest = contents[rel]
                if digest == existing.get(rel):
                    continue
                to_write.append((rel, gzip.compress(raw, compresslevel=6, mtime=0), len(raw), digest))

            # 3) Short write: upsert everything in one atomic transaction.
            if to_write:
                with db.use_schema(None, None), db.tx() as c:
                    for rel, gz, raw_size, digest in to_write:
                        c.execute(
                            f'INSERT INTO "{schema}"."{TABLE}" (relpath, content_gz, size, sha256, updated_at) '
                            "VALUES (%s, %s, %s, %s, now()) "
                            "ON CONFLICT (relpath) DO UPDATE SET content_gz = EXCLUDED.content_gz, "
                            "size = EXCLUDED.size, sha256 = EXCLUDED.sha256, updated_at = now()",
                            (rel, gz, raw_size, digest),
                        )
            changed = to_write
            if changed:
                log.info("session %s: backed up %d changed file(s) to PostgreSQL", sid, len(changed))
            return {"backed_up": len(changed)}
        except Exception as exc:  # noqa: BLE001
            log.warning("session %s: file backup to PostgreSQL failed (%s): %s", sid, type(exc).__name__, str(exc)[:200])
            return {"error": str(exc)[:200]}


def backup_file_sync(sid: str) -> None:
    """Convenience wrapper used after uploads: synchronous best-effort backup (never breaks the upload itself)."""
    try:
        sync_session_to_db(sid)
    except Exception:  # noqa: BLE001
        log.exception("synchronous file backup failed for session %s", sid)


def delete_backups(sid: str, relpaths: list[str]) -> None:
    """Remove exact backup rows when files are explicitly deleted/replaced by the user."""
    rels = [r for r in relpaths if r]
    if not rels or not sid:
        return
    try:
        schema = workspace.schema_of(sid)
        if not db.available():
            return
        with db.use_schema(None, None), db.tx() as c:
            if not _table_exists(c, schema):
                return
            c.execute(f'DELETE FROM "{schema}"."{TABLE}" WHERE relpath = ANY(%s)', (rels,))
    except Exception as exc:  # noqa: BLE001
        log.warning("session %s: could not delete backup rows (%s)", sid, str(exc)[:160])


def relpaths_for_stored(stored: str, fid: str) -> list[str]:
    """The relative paths backed up for one store manifest record (stored = '<date>/<fid>__<safe name>')."""
    s = str(stored).replace("\\", "/").lstrip("/")
    return [f"uploads/{s}", f"parsed/{fid}.json", f"parsed/{fid}.live.json"]


def restore_session_from_db(sid: str) -> int:
    """Restore any tracked files that are missing on local disk from PostgreSQL. Returns count restored.

    Only restores files absent locally — never overwrites a newer file already on the live local disk.
    Safe to call for any session (no ambient request context needed).
    """
    schema = workspace.schema_of(sid)
    base = _base(sid)
    base.mkdir(parents=True, exist_ok=True)

    if not db.available():
        return 0
    try:
        with _new_conn() as c:
            if not _table_exists(c, schema):
                return 0
            all_rels = [r["relpath"] for r in c.execute(f'SELECT relpath FROM "{schema}"."{TABLE}"').fetchall()]
            missing = []
            for rel in all_rels:
                p = _safe_local(base, rel)
                if p is None or not p.exists():
                    missing.append(rel)
            if not missing:
                return 0

            found = c.execute(
                f'SELECT relpath, content_gz, sha256, size FROM "{schema}"."{TABLE}" WHERE relpath = ANY(%s)',
                (missing,),
            ).fetchall()
            rows = {r["relpath"]: r for r in found}

        restored = 0
        for rel in missing:
            row = rows.get(rel)
            p = _safe_local(base, rel)
            if not row or p is None:
                continue
            try:
                raw = gzip.decompress(bytes(row["content_gz"]))
                if hashlib.sha256(raw).hexdigest() != row["sha256"]:
                    log.error("session %s: sha256 mismatch restoring %s — skipped", sid, rel)
                    continue
                _write_local_atomic(p, raw)
                restored += 1
            except Exception:  # noqa: BLE001
                log.exception("session %s: failed to write restored file %s", sid, rel)
        if restored:
            log.info("session %s: restored %d file(s) from PostgreSQL onto local disk", sid, restored)
        return restored
    except Exception:  # noqa: BLE001
        log.exception("session %s: restore from PostgreSQL failed", sid)
        return 0


# ------------------------------------------------------------------ debounced background sync
def schedule_sync(sid: str | None, delay: float = 6.0) -> None:
    """Schedule one background backup for `sid` `delay` seconds from now (bursts coalesce into one run)."""
    if not sid:
        return
    sid = str(sid)
    try:
        workspace.schema_of(sid)
    except ValueError:
        return

    with _pending_guard:
        is_new = sid not in _pending
        _pending[sid] = time.monotonic() + max(0.0, delay)
        if is_new:
            t = threading.Thread(target=_sync_worker, args=(sid,), name=f"file-backup-{sid[:12]}", daemon=True)
            t.start()


def _sync_worker(sid: str):
    while True:
        with _pending_guard:
            due = _pending.get(sid)
            if due is None:
                return
            wait = due - time.monotonic()
        if wait > 0:
            time.sleep(min(wait, 10.0))
            continue
        with _pending_guard:
            _pending.pop(sid, None)
        try:
            sync_session_to_db(sid)
        except Exception:  # noqa: BLE001
            log.exception("background file backup failed for session %s", sid)
        return


def cancel_pending(sid: str) -> None:
    with _pending_guard:
        _pending.pop(sid, None)
