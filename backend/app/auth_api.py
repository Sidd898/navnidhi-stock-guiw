"""/api/auth (sign-in, session, password), /api/users and /api/customers (admin)."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response

from . import activity, auth, customers, envfile, presence
from .rm import db

router = APIRouter(tags=["auth"])


def _db():
    if not db.available():
        raise HTTPException(503, f"Database unavailable — start PostgreSQL first ({db.last_error()})")


def me_dep(request: Request) -> dict:
    _db()
    return auth.current_user(request)


def _set_cookie(response: Response, request: Request, token: str, exp: int):
    import time
    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    is_https = (fwd_proto or request.url.scheme) == "https"
    # In HTTPS previews that embed the app in a cross-site iframe, SameSite=None; Secure is required for cookies.
    # When embedded previews block third-party cookies, Bearer / X-Auth-Token headers still carry the session.
    response.set_cookie(auth.COOKIE, token, max_age=max(60, exp - int(time.time())), httponly=True,
                        samesite="none" if is_https else "lax", secure=is_https, path="/")


def _ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "")


# ------------------------------------------------------------------ session
@router.get("/api/auth/status")
def auth_status():
    """Public: lets the sign-in screen explain a missing .env admin instead of failing silently."""
    ok = db.available()
    st = auth.sync_env_admin() if ok else {"status": "db", "message": db.last_error()}
    if st["status"] != "ok":                # details go to the server log only — this endpoint is public
        import logging
        logging.getLogger("navnidhi.auth").warning("sign-in not ready (%s): %s — check %s", st["status"], st.get("message"), envfile.env_path())
    return dict(db=ok, admin_configured=st["status"] == "ok", session_hours=auth.session_hours(),
                auto_login=bool(ok and auth.auto_login_name()))


@router.post("/api/auth/login")
def login(request: Request, response: Response, payload: dict = Body(...)):
    _db()
    username = str(payload.get("username") or "")
    try:
        out = auth.login(username, str(payload.get("password") or ""), _ip(request))
    except HTTPException as exc:
        activity.record("access", "login_failed", f"Failed sign-in for “{username.strip()[:40]}” — {exc.detail}",
                        user={"id": None, "username": username.strip()[:40] or "?"}, status=exc.status_code)
        raise
    return _signed_in(request, response, out, "Signed in")


@router.post("/api/auth/auto")
def auto_login(request: Request, response: Response):
    """Preview / demo machines only (AUTO_LOGIN in .env): sign in without the sign-in screen."""
    _db()
    return _signed_in(request, response, auth.auto_login(), "Signed in automatically")


def _signed_in(request: Request, response: Response, out: dict, what: str) -> dict:
    _set_cookie(response, request, out["token"], out["expires_at"])
    u = out["user"]
    activity.record("access", "login", f"{what} ({u['role_label']})", user=u)
    presence.signed_in(u["id"])
    from . import workspace
    before = workspace.open_session(u["id"])
    sess = workspace.for_user(u, at_login=True)        # a sign-in on a new day starts a fresh work session
    if not before or before["id"] != sess["id"]:
        activity.record("session", "session_start", f"Started a new work session for {sess['day']}", user=u,
                        entity="session", entity_id=sess["id"])
    out["session"] = workspace.public(sess)
    return out


@router.post("/api/auth/logout")
def logout(request: Request, response: Response):
    response.delete_cookie(auth.COOKIE, path="/")
    try:
        u = auth.user_from_token(auth._request_token(request))
        if u:
            activity.record("access", "logout", "Signed out", user=u)
            presence.signed_out(u["id"])
    except db.DBUnavailable:
        pass
    return dict(ok=True)


@router.get("/api/auth/me")
def me(user=Depends(me_dep)):
    return auth.public(user)


@router.post("/api/auth/change-password")
def change_password(request: Request, response: Response, payload: dict = Body(...), user=Depends(me_dep)):
    out = auth.change_password(user, str(payload.get("current") or ""), str(payload.get("new") or ""))
    _set_cookie(response, request, out["token"], out["expires_at"])
    activity.record("access", "password_change", "Changed own password", user=user)
    return out


# ------------------------------------------------------------------ users (admin)
@router.get("/api/users")
def users(user=Depends(me_dep)):
    auth.require(user, "users.manage")
    return dict(users=auth.list_users(), roles=[dict(id=r, label=auth.ROLE_LABELS[r]) for r in auth.ROLES],
                password_min=auth.PASSWORD_MIN)


@router.post("/api/users")
def create_user(payload: dict = Body(...), user=Depends(me_dep)):
    auth.require(user, "users.manage")
    u = auth.create_user(user, payload)
    activity.record("access", "user_create", f"Created {u['role_label'].lower()} account “{u['username']}”",
                    entity="user", entity_id=u["id"])
    return u


@router.patch("/api/users/{uid}")
def update_user(uid: int, payload: dict = Body(...), user=Depends(me_dep)):
    auth.require(user, "users.manage")
    u = auth.update_user(user, uid, payload)
    what = []
    if "role" in payload:
        what.append(f"role → {u['role_label']}")
    if "active" in payload:
        what.append("enabled" if u["active"] else "disabled")
    if payload.get("password"):
        what.append("password reset")
    if "full_name" in payload or "username" in payload:
        what.append("details updated")
    activity.record("access", "user_update", f"Updated user “{u['username']}”" + (f" — {', '.join(what)}" if what else ""),
                    entity="user", entity_id=uid)
    return u


@router.delete("/api/users/{uid}")
def delete_user(uid: int, user=Depends(me_dep)):
    auth.require(user, "users.manage")
    out = auth.delete_user(user, uid)
    activity.record("access", "user_delete", f"Deleted user “{out['username']}”", entity="user", entity_id=uid)
    return out


# ------------------------------------------------------------------ customers
@router.get("/api/customers")
def list_customers(user=Depends(me_dep)):
    return customers.list_all()


@router.post("/api/customers")
def create_customer(payload: dict = Body(...), user=Depends(me_dep)):
    auth.require(user, "customers.manage")
    c = customers.create(user, payload)
    activity.record("admin", "customer_create", f"Added customer {c['code']} ({c['name']})", customer=c["code"],
                    entity="customer", entity_id=c["code"])
    return c


@router.patch("/api/customers/{code}")
def update_customer(code: str, payload: dict = Body(...), user=Depends(me_dep)):
    auth.require(user, "customers.manage")
    c = customers.update(user, code, payload)
    activity.record("admin", "customer_update", f"Updated customer {c['code']}", customer=c["code"],
                    entity="customer", entity_id=c["code"])
    return c


@router.delete("/api/customers/{code}")
def delete_customer(code: str, reason: str = "", user=Depends(me_dep)):
    auth.require(user, "customers.manage")
    out = customers.delete(user, code, reason)
    activity.record("admin", "customer_delete", f"Deleted customer {code}", customer=code, entity="customer", entity_id=code)
    return out


@router.post("/api/customers/{code}/restore")
def restore_customer(code: str, user=Depends(me_dep)):
    auth.require(user, "customers.manage")
    c = customers.restore(user, code)
    activity.record("admin", "customer_restore", f"Restored customer {code}", customer=code, entity="customer", entity_id=code)
    return c
