"""Sign-in, roles and session tokens for the whole web app.

Two roles:
  admin — everything: users, customers, assistant intents, history, email, settings, corrections (edit / reverse).
  user  — day-to-day work: stock files & dashboards, uploads, RM entry, Processing Entry, FG Entry, Dispatch.

There is no self-registration. The first admin comes from the `.env` file (ADMIN_USERNAME / ADMIN_PASSWORD);
it is created — or brought back in line with the file — on every start and whenever `.env` changes.
Every other account is created by an admin inside the app.

Every /api request needs a valid session (see `middleware`), except the few listed in PUBLIC.
Admin-only areas are listed once in ADMIN_ONLY so the rules are easy to audit.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
import time
from contextvars import ContextVar

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from psycopg.types.json import Jsonb

from . import activity, envfile
from .rm import db

log = logging.getLogger("navnidhi.auth")

ROLES = ("admin", "user")
ROLE_LABELS = {"admin": "Admin", "user": "User"}
_USER_PERMS = {
    "stock.view", "stock.upload", "assistant.use",
    "rm.view", "rm.create",                       # RM entry (inward)
    "processing.create", "fg.create", "dispatch.create",
    "sheets.edit",                                # free cell editing in the Excel editor, coil info
    "statement.create",                           # customer stock statements (PDF / Excel)
    "session.use",                                # own day sessions: start, copy previous, download files
}
_ADMIN_PERMS = _USER_PERMS | {
    "rm.edit", "rm.reverse", "rm.sync",           # corrections & Excel re-sync
    "users.manage", "customers.manage", "intents.manage",
    "files.delete", "history.view", "mail.use", "settings.manage",
    "sessions.all",                               # see / download / copy / delete every user's sessions
}
PERMISSIONS = {"user": _USER_PERMS, "admin": _ADMIN_PERMS}

PASSWORD_MIN = 8
COOKIE = "nv_session"

# ------------------------------------------------------------------ access rules (one place)
PUBLIC = [
    ("GET", r"/api/health"),
    ("GET", r"/api/auth/status"),
    ("POST", r"/api/auth/login"),
    ("POST", r"/api/auth/auto"),
    ("POST", r"/api/auth/logout"),
]
# (methods, path regex, what the user is told)
ADMIN_ONLY = [
    ("*", r"/api/users(/.*)?", "Managing users"),
    ("POST|PUT|PATCH|DELETE", r"/api/customers(/.*)?", "Changing customers"),
    ("*", r"/api/admin/.*", "Assistant settings"),
    ("DELETE", r"/api/files/.*", "Deleting uploaded files"),
    ("DELETE", r"/api/lodha/files/.*", "Deleting Lodha stock files"),
    ("GET", r"/api/activity(/since|/export\.csv|/presence|/live)?", "The activity history"),
    ("*", r"/api/mail(/.*)?", "Email"),
    ("PATCH", r"/api/rm/entries/\d+", "Editing an RM entry"),
    ("POST", r"/api/rm/entries/\d+/reverse", "Reversing an RM entry"),
    ("*", r"/api/rm/admin/.*", "RM re-sync"),
    ("GET", r"/api/rm/audit", "The RM audit trail"),
    ("GET", r"/api/rm/templates/.*", "RM templates"),
    ("POST", r"/api/processing/work-orders/\d+/reverse", "Reversing a work order"),
    ("POST", r"/api/fg/entries/\d+/reverse", "Reversing an FG entry"),
    ("POST", r"/api/dispatch/invoices/\d+/reverse", "Reversing a dispatch"),
    ("DELETE", r"/api/sessions/[^/]+", "Deleting a work session"),
    ("PUT", r"/api/statement/letterhead", "Changing the statement letterhead"),
]
_PUBLIC_RX = [(m, re.compile(f"^{p}$")) for m, p in PUBLIC]
_ADMIN_RX = [(m, re.compile(f"^{p}$"), what) for m, p, what in ADMIN_ONLY]

_current: ContextVar[dict | None] = ContextVar("nv_user", default=None)


def is_public(method: str, path: str) -> bool:
    return any(m == method and rx.match(path) for m, rx in _PUBLIC_RX)


_MAIL_ADMIN_RX = re.compile(r"^/api/mail/(connect|disconnect|test|reclassify|settings|prefs)$")


def _mail_open_to_users(method: str, path: str) -> bool:
    if _MAIL_ADMIN_RX.match(path) and not (method == "GET" and path == "/api/mail/prefs"):
        return False
    try:
        from .mail import prefs
        return prefs.load()["access"] == "everyone"
    except Exception:  # noqa: BLE001
        return False


def admin_rule(method: str, path: str) -> str | None:
    for m, rx, what in _ADMIN_RX:
        if (m == "*" or method in m.split("|")) and rx.match(path):
            return what
    return None


# ------------------------------------------------------------------ passwords
def hash_password(pw: str, salt: bytes | None = None, iters: int = 240_000) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, iters)
    return f"pbkdf2_sha256${iters}${salt.hex()}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        parts = stored.split("$")
        if len(parts) == 4:                      # current format
            _, iters, salt, digest = parts
            calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(iters)).hex()
        elif len(parts) == 3:                    # earlier PIN format (pbkdf2$salt$hash, 120k rounds)
            _, salt, digest = parts
            calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 120_000).hex()
        else:
            return False
        return hmac.compare_digest(calc, digest)
    except (ValueError, TypeError):
        return False


def check_password_rules(pw: str, username: str = "") -> None:
    if not pw or len(pw) < PASSWORD_MIN:
        raise HTTPException(422, f"Password must be at least {PASSWORD_MIN} characters")
    if len(pw) > 128:
        raise HTTPException(422, "Password is too long (max 128 characters)")
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        raise HTTPException(422, "Password must contain letters and numbers")
    if username and pw.lower() == username.lower():
        raise HTTPException(422, "Password cannot be the same as the username")


# ------------------------------------------------------------------ the .env admin
_env_lock = threading.Lock()
_env_state: dict = {"key": None, "status": "unknown", "username": None, "message": None}


def env_admin_settings() -> dict:
    return dict(username=envfile.get("ADMIN_USERNAME").strip(), password=envfile.get("ADMIN_PASSWORD"),
                full_name=envfile.get("ADMIN_NAME").strip() or "Administrator")


def sync_env_admin(force: bool = False) -> dict:
    """Create the admin from .env, or bring the existing account in line with it (name, role, password)."""
    s = env_admin_settings()
    key = (s["username"].lower(), hashlib.sha256(s["password"].encode()).hexdigest(), s["full_name"])
    with _env_lock:
        if not force and key == _env_state["key"]:
            return dict(_env_state)
        if not s["username"] or not s["password"]:
            _env_state.update(key=key, status="missing", username=s["username"] or None,
                              message="ADMIN_USERNAME and ADMIN_PASSWORD are not set in the .env file")
            return dict(_env_state)
        if not re.fullmatch(r"[A-Za-z0-9._-]{3,40}", s["username"]):
            _env_state.update(key=key, status="invalid", username=s["username"],
                              message="ADMIN_USERNAME may only use letters, digits, '.', '_' or '-' (3–40 characters)")
            return dict(_env_state)
        events: list[str] = []
        try:
            with db.tx() as c:
                u = c.execute("SELECT * FROM users WHERE lower(username)=lower(%s) AND deleted_at IS NULL FOR UPDATE",
                              (s["username"],)).fetchone()
                if u is None:
                    u = c.execute("INSERT INTO users(username, full_name, role, password_hash, from_env, pw_changed_at) "
                                  "VALUES (%s,%s,'admin',%s,true,now()) RETURNING *",
                                  (s["username"], s["full_name"], hash_password(s["password"]))).fetchone()
                    _audit(c, None, "env_admin_create", u["id"], after=dict(username=u["username"], role="admin"))
                    log.info("created admin '%s' from .env", u["username"])
                    events.append(f"Admin account “{u['username']}” created from the .env file")
                else:
                    changes = {}
                    if not verify_password(s["password"], u["password_hash"]):
                        changes.update(password_hash=hash_password(s["password"]), pw_changed_at="now")
                    if u["role"] != "admin":
                        changes["role"] = "admin"
                    if not u["active"]:
                        changes["active"] = True
                    if not u["from_env"]:
                        changes["from_env"] = True
                    if u["must_change"]:
                        changes["must_change"] = False
                    if u["full_name"] != s["full_name"]:
                        changes["full_name"] = s["full_name"]
                    if changes:
                        _update(c, u["id"], changes)
                        events.append(f"Admin account “{u['username']}” updated from the .env file"
                                      + (" — password changed" if "password_hash" in changes else ""))
                        _audit(c, None, "env_admin_sync", u["id"],
                               diff={k: ("changed" if k in ("password_hash", "pw_changed_at") else v) for k, v in changes.items()})
                # an earlier .env admin (the username was changed in .env) no longer has access
                for old in c.execute("SELECT id, username FROM users WHERE from_env AND id<>%s", (u["id"],)).fetchall():
                    c.execute("UPDATE users SET from_env=false, active=false, updated_at=now() WHERE id=%s", (old["id"],))
                    _audit(c, None, "env_admin_retire", old["id"], reason=f"ADMIN_USERNAME changed to {u['username']}")
                    events.append(f"Admin account “{old['username']}” disabled — ADMIN_USERNAME is now “{u['username']}”")
                # the old bootstrap account (admin / default PIN) must not stay usable
                legacy = c.execute("SELECT * FROM users WHERE lower(username)='admin' AND id<>%s AND active AND must_change "
                                   "AND NOT from_env", (u["id"],)).fetchone()
                if legacy and verify_password(os.environ.get("NAVNIDHI_ADMIN_PIN", "1234"), legacy["password_hash"]):
                    c.execute("UPDATE users SET active=false, updated_at=now() WHERE id=%s", (legacy["id"],))
                    _audit(c, None, "legacy_admin_disable", legacy["id"], reason="default PIN account replaced by the .env admin")
                    events.append("Old default-PIN admin account disabled")
            for summary in events:
                activity.record("access", "env_admin", summary, user={"id": None, "username": "system"}, entity="user")
            weak = len(s["password"]) < PASSWORD_MIN
            _env_state.update(key=key, status="ok", username=s["username"],
                              message=f"ADMIN_PASSWORD is shorter than {PASSWORD_MIN} characters — please use a stronger one" if weak else None)
        except db.DBUnavailable as exc:
            _env_state.update(key=None, status="db", message=str(exc))
        return dict(_env_state)


# ------------------------------------------------------------------ session tokens
def session_hours() -> float:
    try:
        return min(max(float(envfile.get("SESSION_HOURS", "12")), 0.25), 24 * 30)
    except ValueError:
        return 12.0


def _secret(c) -> bytes:
    s = envfile.get("AUTH_SECRET").strip()
    if s:
        return s.encode()
    s = db.meta_get(c, "token_secret", shared=True)
    if not s:
        s = secrets.token_hex(32)
        db.meta_set(c, "token_secret", s, shared=True)
    return s.encode()


def _fingerprint(u: dict) -> str:
    """Changes whenever the password changes, so a password change or reset signs out every old session."""
    return hashlib.sha256(u["password_hash"].encode()).hexdigest()[:12]


def _sign(c, u: dict, exp: int) -> str:
    return hmac.new(_secret(c), f"{u['id']}.{exp}.{_fingerprint(u)}".encode(), hashlib.sha256).hexdigest()[:43]


def issue_token(c, u: dict) -> tuple[str, int]:
    exp = int(time.time() + session_hours() * 3600)
    raw = f"{u['id']}.{exp}.{_sign(c, u, exp)}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("="), exp


def user_from_token(token: str | None) -> dict | None:
    if not token or len(token) > 400:
        return None
    try:
        uid, exp, sig = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode().split(".")
        uid, exp = int(uid), int(exp)
    except Exception:  # noqa: BLE001
        return None
    if exp < time.time():
        return None
    with db.conn() as c:
        u = c.execute("SELECT * FROM users WHERE id=%s AND active AND deleted_at IS NULL", (uid,)).fetchone()
        if not u or not hmac.compare_digest(_sign(c, u, exp), sig):
            return None
        return u


def _request_token(request: Request) -> str | None:
    h = request.headers.get("authorization") or ""
    if h.lower().startswith("bearer "):
        return h.split(" ", 1)[1].strip()
    custom = (request.headers.get("x-auth-token") or "").strip()
    if custom:
        return custom
    if request.method == "GET" and request.query_params.get("access_token"):
        return request.query_params["access_token"]       # file downloads opened as plain links
    return request.cookies.get(COOKIE)


# ------------------------------------------------------------------ request guard
def _request_tokens(request: Request) -> list[str]:
    """Every credential the request carries, in order of preference (header, custom header, link token, cookie)."""
    out = []
    h = request.headers.get("authorization") or ""
    if h.lower().startswith("bearer "):
        out.append(h.split(" ", 1)[1].strip())
    for hk in ("x-auth-token", "x-navnidhi-token"):
        v = (request.headers.get(hk) or "").strip()
        if v:
            out.append(v)
    if request.method == "GET" and request.query_params.get("access_token"):
        out.append(request.query_params["access_token"])
    if request.cookies.get(COOKIE):
        out.append(request.cookies[COOKIE])
    return [t for i, t in enumerate(out) if t and t not in out[:i]]


def _auto_user() -> dict | None:
    """AUTO_LOGIN machines (preview / demo only): a request without a valid token runs as that user, so a stale
    or dropped browser token can never lock the app. Off (None) on every real installation."""
    name = auto_login_name()
    if not name:
        return None
    with db.conn() as c:
        return c.execute("SELECT * FROM users WHERE lower(username)=lower(%s) AND deleted_at IS NULL AND active",
                         (name,)).fetchone()


def _authenticate(tokens: list[str]) -> dict | None:
    sync_env_admin()        # no-op unless .env changed; a new ADMIN_PASSWORD ends the old admin sessions at once
    for t in tokens:        # a stale header token must not hide a valid cookie
        u = user_from_token(t)
        if u:
            return u
    return _auto_user()


async def middleware(request: Request, call_next):
    path, method = request.url.path, request.method
    if not path.startswith("/api/") or method == "OPTIONS" or is_public(method, path):
        return await call_next(request)
    try:
        user = await run_in_threadpool(_authenticate, _request_tokens(request))
    except db.DBUnavailable as exc:
        return JSONResponse({"detail": f"Database unavailable — start PostgreSQL first ({exc})"}, status_code=503)
    if user is None:
        import logging
        logging.getLogger("uvicorn.error").warning(
            "AUTH401 %s %s client=%s host=%s proto=%s xfp=%s fwd_host=%s origin=%s referer=%s sfs=%s has_authz=%s has_xauth=%s cookies=%s",
            method, path, request.client.host if request.client else None, request.headers.get("host"),
            request.url.scheme, request.headers.get("x-forwarded-proto"), request.headers.get("x-forwarded-host"),
            request.headers.get("origin"), (request.headers.get("referer") or "")[:80],
            request.headers.get("sec-fetch-site"),
            bool(request.headers.get("authorization")), bool(request.headers.get("x-auth-token")),
            list(request.cookies.keys()),
        )
        return JSONResponse({"detail": "Please sign in to continue", "code": "auth_required"}, status_code=401)
    what = admin_rule(method, path)
    if what == "Email" and user["role"] != "admin" and _mail_open_to_users(method, path):
        what = None                      # the admin shared Email with users (Email settings -> Who can do what)
    if what and user["role"] != "admin":
        # deliberately generic: a user account learns nothing about what exists behind admin-only endpoints
        return JSONResponse({"detail": "You don't have access to this", "code": "forbidden"}, status_code=403)
    request.state.user = user
    tok = _current.set(user)
    try:
        from . import workspace
        try:
            sess = await run_in_threadpool(workspace.for_user, user)   # the user's work session for this request
        except db.DBUnavailable as exc:
            return JSONResponse({"detail": f"Database unavailable — start PostgreSQL first ({exc})"}, status_code=503)
        request.state.session = sess
        await run_in_threadpool(workspace.prepare, sess["id"])         # schema up to date (DB work off the loop)
        wtok = workspace.activate(sess)                                 # context var: must be set on the loop
        try:
            response = await call_next(request)
        finally:
            workspace.deactivate(wtok)
        response.headers["X-Session"] = sess["id"]
        return response
    finally:
        _current.reset(tok)


def current_user(request: Request) -> dict:
    """FastAPI dependency: the signed-in user (the middleware has already rejected anonymous requests)."""
    u = getattr(request.state, "user", None) or _current.get()
    if u is None:
        raise HTTPException(401, "Please sign in to continue")
    return u


def require(user: dict | None, perm: str) -> dict:
    if user is None:
        raise HTTPException(401, "Please sign in to continue")
    if perm not in PERMISSIONS.get(user["role"], ()):
        raise HTTPException(403, "You don't have access to this")
    return user


def can(user: dict | None, perm: str) -> bool:
    return bool(user) and perm in PERMISSIONS.get(user["role"], ())


# ------------------------------------------------------------------ login
_fails: dict[str, list[float]] = {}
_fails_lock = threading.Lock()
MAX_FAILS, FAIL_WINDOW = 5, 10 * 60


def _throttle_key(username: str, ip: str) -> str:
    return f"{username.lower()}|{ip}"


def _check_throttle(key: str):
    now = time.time()
    with _fails_lock:
        recent = [t for t in _fails.get(key, []) if now - t < FAIL_WINDOW]
        _fails[key] = recent
        if len(recent) >= MAX_FAILS:
            wait = int(FAIL_WINDOW - (now - recent[0])) // 60 + 1
            raise HTTPException(429, f"Too many failed attempts — try again in {wait} min")


def _note_fail(key: str):
    with _fails_lock:
        _fails.setdefault(key, []).append(time.time())


def login(username: str, password: str, ip: str = "") -> dict:
    username = (username or "").strip()
    sync_env_admin()
    key = _throttle_key(username, ip)
    _check_throttle(key)
    with db.tx() as c:
        u = c.execute("SELECT * FROM users WHERE lower(username)=lower(%s) AND deleted_at IS NULL", (username,)).fetchone()
        ok = bool(u) and verify_password(password or "", u["password_hash"])
        if not ok or not u["active"]:
            c.execute("INSERT INTO public.audit_log(username, action, entity, entity_id, reason) VALUES (%s,'login_failed','user',%s,%s)",
                      (username[:60] or "?", username[:60] or "?", "account disabled" if ok else "invalid credentials"))
        if not ok:
            _note_fail(key)
            raise HTTPException(401, "Incorrect username or password")
        if not u["active"]:
            raise HTTPException(403, "This account is disabled — contact your admin")
        c.execute("UPDATE users SET last_login=now() WHERE id=%s", (u["id"],))
        c.execute("INSERT INTO public.audit_log(user_id, username, action, entity, entity_id) VALUES (%s,%s,'login','user',%s)",
                  (u["id"], u["username"], str(u["id"])))
        token, exp = issue_token(c, u)
    with _fails_lock:
        _fails.pop(key, None)
    return dict(token=token, expires_at=exp, user=public(u))


def auto_login_name() -> str:
    """AUTO_LOGIN=<username> in .env: open the app signed in as that user, no sign-in screen.
    For a private demo / preview machine only — leave it empty on a real installation."""
    return (envfile.get("AUTO_LOGIN") or "").strip()


def auto_login() -> dict:
    name = auto_login_name()
    if not name:
        raise HTTPException(404, "Automatic sign-in is off")
    sync_env_admin()
    with db.tx() as c:
        u = c.execute("SELECT * FROM users WHERE lower(username)=lower(%s) AND deleted_at IS NULL AND active", (name,)).fetchone()
        if not u:
            raise HTTPException(404, "Automatic sign-in user not found")
        c.execute("UPDATE users SET last_login=now() WHERE id=%s", (u["id"],))
        c.execute("INSERT INTO public.audit_log(user_id, username, action, entity, entity_id, reason) "
                  "VALUES (%s,%s,'login','user',%s,'automatic sign-in')", (u["id"], u["username"], str(u["id"])))
        token, exp = issue_token(c, u)
    return dict(token=token, expires_at=exp, user=public(u))


# ------------------------------------------------------------------ users
def public(u: dict) -> dict:
    return dict(id=u["id"], username=u["username"], full_name=u["full_name"], role=u["role"],
                role_label=ROLE_LABELS.get(u["role"], u["role"]), must_change=u["must_change"], active=u["active"],
                from_env=u.get("from_env", False), permissions=sorted(PERMISSIONS.get(u["role"], ())),
                last_login=u["last_login"].isoformat() if u.get("last_login") else None,
                created_at=u["created_at"].isoformat() if u.get("created_at") else None,
                created_by=u.get("created_by_name"))


def _audit(c, actor: dict | None, action: str, uid, *, after=None, diff=None, reason=None):
    c.execute("INSERT INTO public.audit_log(user_id, username, action, entity, entity_id, after, diff, reason) "
              "VALUES (%s,%s,%s,'user',%s,%s,%s,%s)",
              ((actor or {}).get("id"), (actor or {}).get("username") or "system", action, str(uid),
               Jsonb(after) if after else None, Jsonb(diff) if diff else None, reason))


def _update(c, uid: int, changes: dict) -> dict:
    cols, vals = [], []
    for k, v in changes.items():
        if v == "now":
            cols.append(f"{k}=now()")
        else:
            cols.append(f"{k}=%s")
            vals.append(v)
    return c.execute(f"UPDATE users SET {', '.join(cols)}, updated_at=now() WHERE id=%s RETURNING *", (*vals, uid)).fetchone()


def _clean_username(name: str) -> str:
    name = (name or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,40}", name):
        raise HTTPException(422, "Username: 3–40 characters — letters, digits, '.', '_' or '-'")
    return name


def list_users() -> list[dict]:
    rows = db.all_("SELECT u.*, cb.username AS created_by_name FROM users u LEFT JOIN users cb ON cb.id=u.created_by "
                   "WHERE u.deleted_at IS NULL ORDER BY u.role='admin' DESC, u.active DESC, lower(u.username)")
    return [public(u) for u in rows]


def create_user(actor: dict, data: dict) -> dict:
    username = _clean_username(data.get("username"))
    role = data.get("role") or "user"
    if role not in ROLES:
        raise HTTPException(422, "Role must be admin or user")
    pw = str(data.get("password") or "")
    check_password_rules(pw, username)
    with db.tx() as c:
        if c.execute("SELECT 1 FROM users WHERE lower(username)=lower(%s) AND deleted_at IS NULL", (username,)).fetchone():
            raise HTTPException(409, f"The username '{username}' is already taken")
        u = c.execute("INSERT INTO users(username, full_name, role, password_hash, must_change, created_by, pw_changed_at) "
                      "VALUES (%s,%s,%s,%s,%s,%s,now()) RETURNING *",
                      (username, (data.get("full_name") or "").strip()[:80], role, hash_password(pw),
                       bool(data.get("must_change", True)), actor["id"])).fetchone()
        _audit(c, actor, "user_create", u["id"], after=dict(username=username, role=role))
        return public(u)


def _guard_target(c, actor: dict, u: dict | None, *, removing: bool) -> None:
    if not u or u["deleted_at"]:
        raise HTTPException(404, "User not found")
    if u["from_env"]:
        raise HTTPException(400, "This admin is defined in the .env file — change ADMIN_USERNAME / ADMIN_PASSWORD there")
    if removing and u["id"] == actor["id"]:
        raise HTTPException(400, "You cannot disable, demote or delete your own account")
    if removing and u["role"] == "admin" and u["active"]:
        n = c.execute("SELECT count(*) AS n FROM users WHERE role='admin' AND active AND deleted_at IS NULL AND id<>%s",
                      (u["id"],)).fetchone()["n"]
        if n == 0:
            raise HTTPException(400, "At least one active admin is required")


def update_user(actor: dict, uid: int, data: dict) -> dict:
    with db.tx() as c:
        u = c.execute("SELECT * FROM users WHERE id=%s FOR UPDATE", (uid,)).fetchone()
        changes: dict = {}
        if "role" in data and data["role"] != (u or {}).get("role"):
            if data["role"] not in ROLES:
                raise HTTPException(422, "Role must be admin or user")
            changes["role"] = data["role"]
        if "active" in data and u and bool(data["active"]) != u["active"]:
            changes["active"] = bool(data["active"])
        if "full_name" in data and u and (data["full_name"] or "").strip()[:80] != u["full_name"]:
            changes["full_name"] = (data["full_name"] or "").strip()[:80]
        if "username" in data and u and data["username"] != u["username"]:
            name = _clean_username(data["username"])
            if c.execute("SELECT 1 FROM users WHERE lower(username)=lower(%s) AND deleted_at IS NULL AND id<>%s", (name, uid)).fetchone():
                raise HTTPException(409, f"The username '{name}' is already taken")
            changes["username"] = name
        if data.get("password"):
            check_password_rules(str(data["password"]), changes.get("username") or (u or {}).get("username", ""))
            changes.update(password_hash=hash_password(str(data["password"])), pw_changed_at="now",
                           must_change=bool(data.get("must_change", True)))
        removing = changes.get("active") is False or changes.get("role") == "user"
        _guard_target(c, actor, u, removing=removing)
        if u["id"] == actor["id"] and "password_hash" in changes:
            raise HTTPException(400, "Use “Change password” in your account menu for your own account")
        if u["id"] == actor["id"] and "username" in changes:
            raise HTTPException(400, "You cannot change your own username")
        if not changes:
            return public(u)
        u = _update(c, uid, changes)
        shown = {k: v for k, v in changes.items() if k not in ("password_hash", "pw_changed_at")}
        if "password_hash" in changes:
            shown["password"] = "reset"
        _audit(c, actor, "user_update", uid, diff=shown)
        return public(u)


def delete_user(actor: dict, uid: int) -> dict:
    """Soft delete: the account can never sign in again, but its name stays on the entries it made."""
    with db.tx() as c:
        u = c.execute("SELECT * FROM users WHERE id=%s FOR UPDATE", (uid,)).fetchone()
        _guard_target(c, actor, u, removing=True)
        c.execute("UPDATE users SET active=false, deleted_at=now(), updated_at=now() WHERE id=%s", (uid,))
        _audit(c, actor, "user_delete", uid, after=dict(username=u["username"], role=u["role"]))
        return dict(ok=True, username=u["username"])


def change_password(user: dict, old: str, new: str) -> dict:
    if user.get("from_env"):
        raise HTTPException(400, "Your password is set in the .env file (ADMIN_PASSWORD) — change it there")
    if not verify_password(old or "", user["password_hash"]):
        raise HTTPException(400, "Current password is incorrect")
    check_password_rules(new, user["username"])
    if verify_password(new, user["password_hash"]):
        raise HTTPException(422, "Choose a password different from the current one")
    with db.tx() as c:
        u = _update(c, user["id"], dict(password_hash=hash_password(new), must_change=False, pw_changed_at="now"))
        _audit(c, user, "password_change", user["id"])
        token, exp = issue_token(c, u)         # old sessions end; this browser stays signed in
    return dict(token=token, expires_at=exp, user=public(u))
