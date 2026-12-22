"""Work sessions: every user works in a private session for one working day.

A session is a complete, isolated copy of the stock data:

* its own PostgreSQL schema ``ws_<id>`` (RM register, ledger, work orders, FG, dispatch, templates …),
  created from ``rm/schema_ws.sql``; users, customers, history and mail stay shared in ``public``;
* its own folder ``backend/data/sessions/<id>/`` with the uploaded files, the parsed snapshots and the
  live workbooks the app writes to (``rm_workbooks``), work orders and billing tables.

Signing in on a new day starts a fresh, empty session. "Copy previous session" clones the latest session
(database rows and files) into a new session for today, so work continues exactly where it stopped.
"""
from __future__ import annotations

import contextvars
import io
import logging
import os
import re
import secrets
import shutil
import threading
import zipfile
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from pathlib import Path

from . import envfile
from .config import DATA_DIR
from .rm import db

log = logging.getLogger("navnidhi.session")

SESSIONS_DIR = DATA_DIR / "sessions"
SID_RE = re.compile(r"^[a-z0-9_]{6,48}$")
# tables of a session schema that existed in public before sessions were introduced (moved on upgrade)
LEGACY_TABLES = ("customer_templates", "parties", "coil_sequences", "rm_coils", "stock_ledger", "audit_log", "idempotency",
                 "work_orders", "work_order_coils", "processing_lines", "fg_batches", "fg_rows", "fg_proc_lines",
                 "dispatches", "dispatch_lines", "dispatch_coils")
LEGACY_PATHS = ("uploads", "parsed", "manifest.json", "rm_workbooks", "work_orders", "billing")

_cur: ContextVar[dict | None] = ContextVar("nv_session", default=None)
_ready: set[str] = set()            # session schemas brought up to date by this process
_ready_lock = threading.Lock()
_user_lock: dict[int, threading.Lock] = {}
_first_use_hooks: list = []           # run (in the background) the first time this process touches a session
_guard = threading.Lock()


class NoSession(RuntimeError):
    pass


# ------------------------------------------------------------------ naming / context
def today() -> date:
    return datetime.now().date()          # the server PC's local date (the office clock)


def schema_of(sid: str) -> str:
    if not SID_RE.match(sid or ""):
        raise ValueError(f"bad session id {sid!r}")
    return f"ws_{sid}"


def dir_of(sid: str) -> Path:
    schema_of(sid)
    return SESSIONS_DIR / sid


def current() -> dict | None:
    return _cur.get()


def require() -> dict:
    s = _cur.get()
    if not s:
        raise NoSession("no work session is active for this request")
    return s


def data_dir() -> Path:
    """The folder of the active session (uploads, parsed, rm_workbooks, work_orders, billing …)."""
    return dir_of(require()["id"])


def cache_key() -> str:
    s = _cur.get()
    return s["id"] if s else "-"


def activate(sess: dict | None):
    """Make `sess` the session of the running request / thread. Returns a token for deactivate()."""
    if sess:
        _ensure_ready(sess["id"])
    t1 = _cur.set(sess)
    t2 = db._ws.set((sess["id"], schema_of(sess["id"])) if sess else None)
    return (t1, t2)


def deactivate(tok):
    _cur.reset(tok[0])
    db._ws.reset(tok[1])


@contextmanager
def use(sess: dict | None):
    tok = activate(sess)
    try:
        yield sess
    finally:
        deactivate(tok)


def spawn(fn, *args, name: str | None = None, **kw) -> threading.Thread:
    """Start a background thread that keeps the caller's session (and user) context."""
    ctx = contextvars.copy_context()
    t = threading.Thread(target=ctx.run, args=(fn, *args), kwargs=kw, daemon=True, name=name)
    t.start()
    return t


def keep_days() -> int:
    try:
        return max(3, int(envfile.get("SESSION_KEEP_DAYS") or 45))
    except ValueError:
        return 45


# ------------------------------------------------------------------ schema management
def _apply_ws_ddl(c, schema: str):
    c.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
    c.execute("SELECT set_config('search_path', %s, true)", (f'"{schema}", public',))
    c.execute(db.WS_SCHEMA.read_text(encoding="utf-8"))


@contextmanager
def _raw_conn():
    """A pooled connection that is NOT pointed at any session (shared tables, DDL across schemas)."""
    with db.use_schema(None, None):
        with db.conn() as c:
            yield c


def prepare(sid: str):
    _ensure_ready(sid)


def _ensure_ready(sid: str):
    if sid in _ready:
        return
    with _ready_lock:
        if sid in _ready:
            return
        with _raw_conn() as c:
            with c.transaction():
                _apply_ws_ddl(c, schema_of(sid))
            c._nv_path = None                 # search_path was changed: re-point on next use
        dir_of(sid).mkdir(parents=True, exist_ok=True)
        # Rebuild uploads/, parsed/, manifest.json and rm_workbooks/ from PostgreSQL if the host's local
        # filesystem was wiped (e.g. Render Free sleep/restart). Runs before _session_boot hooks & requests.
        try:
            from . import persist
            persist.restore_session_from_db(sid)
        except Exception:  # noqa: BLE001
            log.exception("session files restore from PostgreSQL failed (%s)", sid)
        _ready.add(sid)
    if _first_use_hooks:
        sess = get(sid)
        if sess:
            def run():
                with use(sess):
                    for fn in _first_use_hooks:
                        try:
                            fn()
                        except Exception:  # noqa: BLE001
                            log.exception("session start-up task failed (%s)", sid)
            threading.Thread(target=run, daemon=True, name=f"session-boot-{sid}").start()


def on_first_use(fn):
    """Register a task that brings a session's derived data up to date after a server start."""
    _first_use_hooks.append(fn)
    return fn


def _new_id(uid: int, day: date) -> str:
    return f"{day:%Y%m%d}_{uid}_{secrets.token_hex(3)}"


def _row(r: dict | None) -> dict | None:
    if not r:
        return None
    out = dict(r)
    for k in ("day", "created_at", "closed_at", "last_seen"):
        if out.get(k) is not None:
            out[k] = out[k].isoformat()
    return out


def _lock_for(uid: int) -> threading.Lock:
    with _guard:
        return _user_lock.setdefault(uid, threading.Lock())


# ------------------------------------------------------------------ upgrade from the single shared data set
def migrate_legacy() -> str | None:
    """Before sessions existed all stock data lived in public + backend/data. Move it into a session of the admin."""
    with _raw_conn() as c:
        if not c.execute("SELECT to_regclass('public.rm_coils') AS t").fetchone()["t"]:
            return None
        owner = c.execute("SELECT id FROM public.users WHERE role='admin' AND active AND deleted_at IS NULL "
                          "ORDER BY from_env DESC, id LIMIT 1").fetchone()
        if not owner:
            log.warning("existing stock data waits for an admin account before it can be moved into a session")
            return None
        uid, day = owner["id"], today()
        sid = _new_id(uid, day)
        schema = schema_of(sid)
        with c.transaction():
            c.execute(f'CREATE SCHEMA "{schema}"')
            for t in LEGACY_TABLES:
                if c.execute("SELECT to_regclass(%s) AS t", (f"public.{t}",)).fetchone()["t"]:
                    c.execute(f'ALTER TABLE public.{t} SET SCHEMA "{schema}"')
            # a fresh shared audit table for sign-ins / users / customers (the old one stays with the stock history)
            c.execute("SET LOCAL search_path TO public")
            c.execute(db.SCHEMA.read_text(encoding="utf-8"))
            c.execute(f'INSERT INTO public.audit_log SELECT * FROM "{schema}".audit_log WHERE entity IN (\'user\', \'customer\')')
            c.execute("SELECT setval(pg_get_serial_sequence('public.audit_log', 'id'), "
                      "coalesce((SELECT max(id) FROM public.audit_log), 0) + 1, false)")
            _apply_ws_ddl(c, schema)
            c.execute(f'INSERT INTO "{schema}".app_meta SELECT * FROM public.app_meta WHERE key <> \'token_secret\' '
                      "ON CONFLICT (key) DO NOTHING")
            c.execute(f"UPDATE \"{schema}\".work_orders SET file_path = regexp_replace(file_path, '^data/', '')")
            c.execute("UPDATE public.activity_log SET session_id=%s WHERE session_id IS NULL AND audit_id IS NOT NULL", (sid,))
            c.execute("INSERT INTO public.work_sessions(id, user_id, day, origin, note) VALUES (%s,%s,%s,'import',%s)",
                      (sid, uid, day, "Data from before work sessions were introduced"))
        c._nv_path = None
    dst = dir_of(sid)
    dst.mkdir(parents=True, exist_ok=True)
    for name in LEGACY_PATHS:
        src = DATA_DIR / name
        if src.exists():
            os.replace(src, dst / name)
    log.info("existing stock data moved into work session %s", sid)
    return sid


# ------------------------------------------------------------------ lookup / lifecycle
def get(sid: str) -> dict | None:
    with _raw_conn() as c:
        return _row(c.execute("SELECT s.*, u.username, u.full_name FROM public.work_sessions s "
                              "JOIN public.users u ON u.id=s.user_id WHERE s.id=%s", (sid,)).fetchone())


def open_session(uid: int) -> dict | None:
    with _raw_conn() as c:
        return _row(c.execute("SELECT s.*, u.username, u.full_name FROM public.work_sessions s JOIN public.users u ON u.id=s.user_id "
                              "WHERE s.user_id=%s AND s.status='open'", (uid,)).fetchone())


def _create(c, uid: int, origin: str = "fresh", copied_from: str | None = None, note: str | None = None) -> dict:
    sid = _new_id(uid, today())
    with c.transaction():
        c.execute("UPDATE public.work_sessions SET status='closed', closed_at=now() WHERE user_id=%s AND status='open'", (uid,))
        _apply_ws_ddl(c, schema_of(sid))
        r = c.execute("INSERT INTO public.work_sessions(id, user_id, day, origin, copied_from, note, last_seen) "
                      "VALUES (%s,%s,%s,%s,%s,%s,now()) RETURNING *", (sid, uid, today(), origin, copied_from, note)).fetchone()
    c._nv_path = None
    dir_of(sid).mkdir(parents=True, exist_ok=True)
    with _ready_lock:
        _ready.add(sid)
    return _row(r)


def for_user(user: dict, at_login: bool = False) -> dict:
    """The session a request of `user` runs in. Created on first use; a sign-in on a new day starts a new one."""
    uid = user["id"]
    s = open_session(uid)
    if s and (not at_login or s["day"] == today().isoformat()):
        return s
    with _lock_for(uid):
        s = open_session(uid)
        if s and (not at_login or s["day"] == today().isoformat()):
            return s
        prev = s
        with _raw_conn() as c:
            s = _create(c, uid)
        if prev and is_empty(prev["id"]):
            discard(prev["id"])
        spawn(purge_old, name="session-purge")
        log.info("user %s: new work session %s", user.get("username"), s["id"])
        return s


def start_new(user: dict) -> dict:
    """'Start today's session' — close the open (older) session and begin an empty one."""
    with _lock_for(user["id"]):
        prev = open_session(user["id"])
        with _raw_conn() as c:
            s = _create(c, user["id"])
        if prev and is_empty(prev["id"]):
            discard(prev["id"])
        return s


def touch(sid: str):
    try:
        with _raw_conn() as c:
            c.execute("UPDATE public.work_sessions SET last_seen=now() WHERE id=%s AND "
                      "(last_seen IS NULL OR last_seen < now() - interval '2 minutes')", (sid,))
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ contents
def stats(sid: str) -> dict:
    """What a session holds: files, app entries, edits."""
    import json
    d = dir_of(sid)
    files = []
    try:
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        files = list(man.get("files", {}).values())
    except (OSError, ValueError):
        pass
    out = dict(files=len(files), customers=len({f.get("customer_code") for f in files if f.get("kind") == "customer"}),
               processing=any(f.get("kind") == "processing" for f in files),
               snapshot=max((f["date"] for f in files), default=None),
               rm_entries=0, work_orders=0, fg_entries=0, dispatches=0, sheet_edits=0)
    schema = schema_of(sid)
    backed_up_files = 0
    if not files:
        # Local manifest missing (e.g. host disk reset since upload): count backed-up uploads in PostgreSQL
        # so Work Sessions and Copy previous session still see this session's files.
        try:
            with _raw_conn() as c:
                r = c.execute(f'SELECT count(*) AS n FROM "{schema}"."session_file_backups" WHERE relpath LIKE %s',
                              ("uploads/%",)).fetchone()
                backed_up_files = int(r["n"]) if r else 0
        except Exception:  # noqa: BLE001  (table may not exist on older untouched schemas — that's fine)
            backed_up_files = 0
    out["files"] = len(files) or backed_up_files
    q = {"rm_entries": "SELECT count(*) AS n FROM {s}.rm_coils WHERE source='entry' AND status<>'reversed'",
         "work_orders": "SELECT count(*) AS n FROM {s}.work_orders WHERE status='posted'",
         "fg_entries": "SELECT count(*) AS n FROM {s}.fg_batches WHERE status='posted'",
         "dispatches": "SELECT count(*) AS n FROM {s}.dispatches WHERE status='posted'",
         "sheet_edits": "SELECT count(*) AS n FROM {s}.sheet_edits"}
    try:
        with _raw_conn() as c:
            for k, sql in q.items():
                try:
                    with c.transaction():
                        out[k] = c.execute(sql.format(s=f'"{schema}"')).fetchone()["n"]
                except Exception:  # noqa: BLE001  (table missing in an old / archived session)
                    pass
    except db.DBUnavailable:
        pass
    out["changes"] = out["rm_entries"] + out["work_orders"] + out["fg_entries"] + out["dispatches"] + out["sheet_edits"]
    return out


def is_empty(sid: str) -> bool:
    s = stats(sid)
    if s["files"] or s["changes"]:
        return False
    # Never discard a session just because the host wiped its local disk: if its PostgreSQL schema still
    # holds backed-up files or uploaded/synced RM coils, it holds real data and must be kept.
    try:
        with _raw_conn() as c:
            try:
                with c.transaction():
                    r = c.execute(f'SELECT 1 AS x FROM "{schema_of(sid)}"."session_file_backups" LIMIT 1').fetchone()
                    if r:
                        return False
            except Exception:  # noqa: BLE001  (older schema without table -> rollback sub-tx and check rm_coils)
                pass
            r = c.execute(f'SELECT 1 AS x FROM "{schema_of(sid)}"."rm_coils" LIMIT 1').fetchone()
            return not bool(r)
    except Exception:  # noqa: BLE001  (on uncertainty: never auto-drop a schema)
        return False


def public(s: dict, with_stats: bool = True) -> dict:
    out = {k: s.get(k) for k in ("id", "user_id", "username", "full_name", "day", "status", "origin", "copied_from",
                                 "created_at", "closed_at", "last_seen", "note")}
    out["is_today"] = s.get("day") == today().isoformat()
    if with_stats and s.get("status") != "archived":
        out["stats"] = stats(s["id"])
    return out


def list_for(user: dict, everyone: bool = False, limit: int = 60) -> list[dict]:
    sql = ("SELECT s.*, u.username, u.full_name FROM public.work_sessions s JOIN public.users u ON u.id=s.user_id "
           "WHERE s.status <> 'discarded' " + ("" if everyone else "AND s.user_id=%(uid)s ") +
           "ORDER BY s.created_at DESC LIMIT %(lim)s")
    with _raw_conn() as c:
        rows = c.execute(sql, dict(uid=user["id"], lim=limit)).fetchall()
    return [public(_row(r)) for r in rows]


def copy_sources(user: dict) -> list[dict]:
    """Sessions this user may copy into today's session: their own earlier ones (admins: anyone's)."""
    cur = open_session(user["id"])
    rows = list_for(user, everyone=user.get("role") == "admin", limit=40)
    t = today().isoformat()
    return [r for r in rows if r["status"] in ("open", "closed") and (not cur or r["id"] != cur["id"] or cur["day"] != t)
            and (r["stats"]["files"] or r["stats"]["changes"])]


# ------------------------------------------------------------------ copy
def _link_or_copy(src: str, dst: str):
    """Workbooks are only ever replaced atomically (written to a temp file, then renamed), so the new session can
    share the file with the old one through a hard link until either side changes it. Everything else is copied."""
    if src.lower().endswith((".xlsx", ".xlsm")) and (os.sep + "uploads" + os.sep in src or os.sep + "rm_workbooks" + os.sep in src):
        try:
            os.link(src, dst)
            return
        except OSError:
            pass
    shutil.copy2(src, dst)


def _clone_files(src: Path, dst: Path):
    if not src.exists():
        return
    for name in os.listdir(src):
        s, d = src / name, dst / name
        if s.is_dir():
            if name in ("previous",):            # archived older copies are not needed in the new day
                continue
            shutil.copytree(s, d, copy_function=_link_or_copy, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("previous", "*.tmp", ".*.tmp", "*.seed", "*.restore"))
        elif not name.endswith(".tmp"):
            _link_or_copy(str(s), str(d))


def _clone_schema(c, src: str, dst: str):
    tables = [r["t"] for r in c.execute(
        "SELECT c.relname AS t FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname=%s AND c.relkind='r'", (dst,)).fetchall()]
    have = {r["t"] for r in c.execute(
        "SELECT c.relname AS t FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname=%s AND c.relkind='r'", (src,)).fetchall()}
    deps = {t: set() for t in tables}
    for r in c.execute("SELECT cl.relname AS child, pr.relname AS parent FROM pg_constraint co "
                       "JOIN pg_class cl ON cl.oid=co.conrelid JOIN pg_namespace n ON n.oid=cl.relnamespace "
                       "JOIN pg_class pr ON pr.oid=co.confrelid JOIN pg_namespace pn ON pn.oid=pr.relnamespace "
                       "WHERE co.contype='f' AND n.nspname=%s AND pn.nspname=%s", (dst, dst)).fetchall():
        if r["child"] != r["parent"]:
            deps[r["child"]].add(r["parent"])
    order, done = [], set()
    while len(order) < len(tables):
        ready = [t for t in tables if t not in done and deps[t] <= done]
        if not ready:                                    # cycle (should not happen) — keep going in any order
            ready = [t for t in tables if t not in done]
        for t in sorted(ready):
            order.append(t)
            done.add(t)
    for t in order:
        if t not in have:
            continue
        cols_dst = [r["column_name"] for r in c.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s "
            "AND is_generated='NEVER' ORDER BY ordinal_position", (dst, t)).fetchall()]
        cols_src = {r["column_name"] for r in c.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s", (src, t)).fetchall()}
        cols = [x for x in cols_dst if x in cols_src]
        if not cols:
            continue
        cl = ", ".join(f'"{x}"' for x in cols)
        c.execute(f'INSERT INTO "{dst}"."{t}" ({cl}) SELECT {cl} FROM "{src}"."{t}"')
        for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s "
                           "AND column_default LIKE 'nextval(%%'", (dst, t)).fetchall():
            col = r["column_name"]
            c.execute(f"SELECT setval(pg_get_serial_sequence(%s, %s), coalesce((SELECT max(\"{col}\") FROM \"{dst}\".\"{t}\"), 0) + 1, false)",
                      (f'"{dst}"."{t}"', col))


def copy_into_today(user: dict, source_id: str | None = None) -> dict:
    """Start a new session for today that continues from `source_id` (default: the user's latest earlier session)."""
    uid = user["id"]
    with _lock_for(uid):
        cur = open_session(uid)
        srcs = copy_sources(user)
        if source_id:
            src = next((s for s in srcs if s["id"] == source_id), None)
            if not src:
                raise PermissionError("That session cannot be copied (not yours, empty, or already archived).")
        else:
            own = [s for s in srcs if s["user_id"] == uid]
            if not own:
                raise LookupError("There is no earlier session with files or entries to copy.")
            src = own[0]
        sid = _new_id(uid, today())
        src_schema, dst_schema = schema_of(src["id"]), schema_of(sid)
        _ensure_ready(src["id"])
        dst_dir = dir_of(sid)
        dst_dir.mkdir(parents=True, exist_ok=True)
        try:
            _clone_files(dir_of(src["id"]), dst_dir)
            with _raw_conn() as c:
                with c.transaction():
                    _apply_ws_ddl(c, dst_schema)
                    _clone_schema(c, src_schema, dst_schema)
                    c.execute("UPDATE public.work_sessions SET status='closed', closed_at=now() WHERE user_id=%s AND status='open'",
                              (uid,))
                    who = "" if src["user_id"] == uid else f" of {src.get('username')}"
                    r = c.execute("INSERT INTO public.work_sessions(id, user_id, day, origin, copied_from, note, last_seen) "
                                  "VALUES (%s,%s,%s,'copy',%s,%s,now()) RETURNING *",
                                  (sid, uid, today(), src["id"], f"Copied from the session of {src['day']}{who}")).fetchone()
                c._nv_path = None
        except Exception:
            shutil.rmtree(dst_dir, ignore_errors=True)
            try:
                with _raw_conn() as c:
                    c.execute(f'DROP SCHEMA IF EXISTS "{dst_schema}" CASCADE')
            except Exception:  # noqa: BLE001
                pass
            raise
        with _ready_lock:
            _ready.add(sid)
        if cur and is_empty(cur["id"]):
            discard(cur["id"])
        return dict(session=_row(r), source=src, replaced=cur["id"] if cur else None)


# ------------------------------------------------------------------ clean-up
def _drop(sid: str, status: str):
    try:
        from . import persist
        persist.cancel_pending(sid)
    except Exception:  # noqa: BLE001
        pass
    with _raw_conn() as c:
        c.execute(f'DROP SCHEMA IF EXISTS "{schema_of(sid)}" CASCADE')
        c.execute("UPDATE public.work_sessions SET status=%s, closed_at=coalesce(closed_at, now()) WHERE id=%s", (status, sid))
    shutil.rmtree(dir_of(sid), ignore_errors=True)
    _ready.discard(sid)


def discard(sid: str):
    """Remove an empty session completely (it was replaced before anything was done in it)."""
    try:
        _drop(sid, "discarded")
    except Exception:  # noqa: BLE001
        log.exception("could not discard session %s", sid)


def purge_old():
    """Sessions older than SESSION_KEEP_DAYS (default 45) give up their data; the list entry stays."""
    try:
        with _raw_conn() as c:
            rows = c.execute("SELECT id FROM public.work_sessions WHERE status='closed' AND day < current_date - %s",
                             (keep_days(),)).fetchall()
        for r in rows:
            _drop(r["id"], "archived")
            log.info("archived old work session %s", r["id"])
    except Exception:  # noqa: BLE001
        log.exception("session purge failed")


def delete(sid: str):
    s = get(sid)
    if not s:
        raise LookupError("Session not found")
    if s["status"] == "open":
        raise PermissionError("An open session cannot be deleted — start a new session first")
    _drop(sid, "archived")


# ------------------------------------------------------------------ end-of-day download
def dated_name(filename: str, day: date) -> str:
    """'NG STOCK 14.11.2026.xlsx' -> 'NG STOCK 22.11.2026.xlsx' (the date in the name is the session day)."""
    from .filename import _DMY, _YMD
    for rx, fmt in ((_YMD, "%Y-%m-%d"), (_DMY, "%d.%m.%Y")):
        m = rx.search(filename)
        if m:
            sep = re.search(r"[.\-_ /]", m.group(0)).group(0)
            txt = day.strftime(fmt).replace(".", sep).replace("-", sep)
            return filename[:m.start()] + txt + filename[m.end():]
    stem, ext = os.path.splitext(filename)
    return f"{stem} {day:%d.%m.%Y}{ext}"


def live_files(sid: str) -> list[dict]:
    """The session's current workbooks — the files to take home at the end of the day."""
    import json
    d = dir_of(sid) / "rm_workbooks"
    try:
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        man = {}
    out = []
    for code, m in sorted(man.items(), key=lambda kv: (kv[0] != "_PROCESSING", kv[0])):
        p = d / code / (m.get("file") or "")
        if m.get("file") and p.is_file():
            out.append(dict(code=code, file=m["file"], path=p, size=p.stat().st_size,
                            modified=datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"),
                            writes=int(m.get("writes") or 0), last_write=m.get("last_write")))
    return out


def zip_live(sid: str, day: date | None = None) -> tuple[bytes, list[str]]:
    s = get(sid)
    day = day or (date.fromisoformat(s["day"]) if s else today())
    buf = io.BytesIO()
    names = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in live_files(sid):
            n = dated_name(f["file"], day)
            names.append(n)
            z.write(f["path"], n)
    return buf.getvalue(), names
