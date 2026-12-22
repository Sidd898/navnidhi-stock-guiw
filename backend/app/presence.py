"""Presence and active time per user — for the admin "Team activity" page.

The web app sends a heartbeat once a minute while it is open (``POST /api/activity/heartbeat``) saying whether the
person used the keyboard or mouse during that minute and the tab was visible. One row per user per minute is kept in
``public.user_presence``; from it we get, per day:

* **active time**  – minutes with real keyboard / mouse use
* **online time**  – minutes the app was open (active or idle)
* **first seen / last seen**, the work spans (gaps longer than ``GAP_MIN`` split a span) and an hour-by-hour profile.

Together with the activity log (sign-ins, entries, uploads, page views …) the admin sees what each user did all day.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, HTTPException, Query, Request

from . import auth
from .rm import db

log = logging.getLogger("navnidhi.presence")
IST = ZoneInfo("Asia/Kolkata")
GAP_MIN = 5          # a break longer than this starts a new work span
ONLINE_SEC = 150     # last heartbeat within this many seconds → shown as online
IDLE_MIN = 5         # online, but no keyboard / mouse use for this many minutes → shown as idle
KEEP_DAYS = 400

router = APIRouter(prefix="/api/activity", tags=["presence"])


@router.post("/heartbeat")
def heartbeat(request: Request, payload: dict = Body(default={})):
    u = auth.current_user(request)
    active = bool(payload.get("active"))
    page = str(payload.get("page") or "")[:120] or None
    with db.conn() as c:
        c.execute("INSERT INTO public.user_presence(user_id, username, minute, active, page) "
                  "VALUES (%s, %s, date_trunc('minute', now()), %s, %s) "
                  "ON CONFLICT (user_id, minute) DO UPDATE SET active = public.user_presence.active OR EXCLUDED.active, "
                  "page = coalesce(EXCLUDED.page, public.user_presence.page)",
                  (u["id"], u["username"], active, page))
        c.execute("UPDATE public.users SET last_seen = now() WHERE id = %s", (u["id"],))
    return {"ok": True}


def signed_in(uid: int):
    """Called by sign-in: the user shows as online straight away (before the first heartbeat)."""
    try:
        with db.conn() as c:
            c.execute("UPDATE public.users SET last_seen = now() WHERE id = %s", (uid,))
    except Exception as exc:  # noqa: BLE001 — presence must never block a sign-in
        log.warning("presence sign-in mark skipped: %s", exc)


def signed_out(uid: int):
    """Called by sign-out: the user shows as signed out straight away instead of fading out after a few minutes."""
    try:
        with db.conn() as c:
            c.execute("UPDATE public.users SET last_logout = now() WHERE id = %s", (uid,))
    except Exception as exc:  # noqa: BLE001
        log.warning("presence sign-out mark skipped: %s", exc)


def status_of(u: dict, last_active: datetime | None, now: datetime) -> tuple[str, str | None]:
    """(status, since) — online / idle / signed_out / offline.

    * signed_out — the last thing the user did was press *Sign out* (no heartbeat since)
    * online     — the app is open (heartbeat within ONLINE_SEC) and was used within IDLE_MIN minutes
    * idle       — the app is open but untouched for IDLE_MIN minutes or more
    * offline    — no heartbeat for a while without signing out (tab or browser closed, computer asleep)
    """
    seen, out = u.get("last_seen"), u.get("last_logout")
    if out and (not seen or out >= seen):
        return "signed_out", out.isoformat()
    if seen and (now - seen).total_seconds() <= ONLINE_SEC:
        if last_active and (now - last_active) < timedelta(minutes=IDLE_MIN + 1):
            return "online", seen.isoformat()
        login = u.get("last_login")
        if login and (now - login) < timedelta(minutes=IDLE_MIN + 1):
            return "online", login.isoformat()   # just signed in: no full minute recorded yet
        return "idle", (last_active or seen).isoformat()
    return "offline", seen.isoformat() if seen else None


@router.get("/live")
def live(after_id: int = -1):
    """Sign-in / sign-out events after ``after_id`` — polled by the admin's app for the live toasts.
    ``after_id`` < 0 returns only the latest id, so opening the app does not replay old events."""
    with db.conn() as c:
        latest = c.execute("SELECT coalesce(max(id), 0) AS id FROM public.activity_log").fetchone()["id"]
        if after_id < 0:
            return dict(events=[], latest_id=latest)
        rows = c.execute(
            "SELECT a.id, a.at, a.category, a.action, a.username, a.summary, a.details, u.id AS user_id, u.full_name, u.role "
            "FROM public.activity_log a LEFT JOIN public.users u ON lower(u.username) = lower(a.username) "
            "WHERE a.id > %s AND ((a.category = 'access' AND a.action IN ('login', 'logout')) OR a.category = 'ai_keys') "
            "ORDER BY a.id LIMIT 50",
            (after_id,)).fetchall()
    return dict(latest_id=latest, events=[dict(id=r["id"], at=r["at"].isoformat(), action=r["action"],
                                               username=r["username"], user_id=r["user_id"],
                                               full_name=r["full_name"], role=r["role"],
                                               automatic="automatic" in (r["summary"] or "").lower())
                                          for r in rows if r["category"] == "access"],
                ai=[dict(id=r["id"], at=r["at"].isoformat(), level=r["action"], title=(r["details"] or {}).get("title") or r["summary"],
                         text=(r["details"] or {}).get("text") or "") for r in rows if r["category"] == "ai_keys"])


def _day(d: str | None) -> date:
    if not d:
        return datetime.now(IST).date()
    try:
        return date.fromisoformat(d)
    except ValueError:
        raise HTTPException(422, "day must be YYYY-MM-DD") from None


def _spans(minutes: list[tuple[datetime, bool]]) -> list[dict]:
    out: list[dict] = []
    for m, act in minutes:
        if out and (m - out[-1]["_last"]) <= timedelta(minutes=GAP_MIN):
            s = out[-1]
            s["_last"] = m
            s["online"] += 1
            s["active"] += int(act)
        else:
            out.append(dict(start=m, _last=m, online=1, active=int(act)))
    for s in out:
        s["end"] = (s.pop("_last") + timedelta(minutes=1)).isoformat()
        s["start"] = s["start"].isoformat()
    return out


@router.get("/presence")
def presence(day: str | None = None, days: int = Query(7, ge=1, le=31)):
    """Per user: online now, last seen, active / online minutes for the day, spans, hour profile, event counts and
    the active minutes of the last ``days`` days."""
    d = _day(day)
    start = datetime.combine(d, datetime.min.time(), IST)
    end = start + timedelta(days=1)
    wk_start = start - timedelta(days=days - 1)
    with db.conn() as c:
        users = c.execute("SELECT id, username, full_name, role, active, last_seen, last_login, last_logout FROM public.users "
                          "WHERE deleted_at IS NULL ORDER BY (role = 'admin'), lower(username)").fetchall()
        mins = c.execute("SELECT user_id, minute, active FROM public.user_presence WHERE minute >= %s AND minute < %s "
                         "ORDER BY user_id, minute", (start, end)).fetchall()
        week = c.execute("SELECT user_id, (minute AT TIME ZONE 'Asia/Kolkata')::date AS d, count(*) AS online, "
                         "count(*) FILTER (WHERE active) AS active FROM public.user_presence "
                         "WHERE minute >= %s AND minute < %s GROUP BY 1, 2", (wk_start, end)).fetchall()
        ev = c.execute("SELECT username, category, count(*) AS n, min(at) AS first_at, max(at) AS last_at "
                       "FROM public.activity_log WHERE at >= %s AND at < %s GROUP BY 1, 2", (start, end)).fetchall()
        recent = {r["user_id"]: r["at"] for r in c.execute(
            "SELECT user_id, max(minute) + interval '1 minute' AS at FROM public.user_presence "
            "WHERE active AND minute >= now() - interval '30 minutes' GROUP BY 1").fetchall()}
        logins = c.execute("SELECT username, action, at FROM public.activity_log WHERE at >= %s AND at < %s "
                           "AND category = 'access' AND action IN ('login', 'logout') ORDER BY at", (start, end)).fetchall()
    now = datetime.now(timezone.utc)
    per_min: dict[int, list] = {}
    for r in mins:
        per_min.setdefault(r["user_id"], []).append((r["minute"], r["active"]))
    per_week: dict[int, dict] = {}
    for r in week:
        per_week.setdefault(r["user_id"], {})[r["d"].isoformat()] = dict(online=r["online"], active=r["active"])
    per_ev: dict[str, dict] = {}
    for r in ev:
        e = per_ev.setdefault(r["username"], dict(total=0, actions=0, views=0, categories={}, first_at=None, last_at=None))
        e["categories"][r["category"]] = r["n"]
        e["total"] += r["n"]
        if r["category"] == "view":
            e["views"] += r["n"]
        else:
            e["actions"] += r["n"]
        e["first_at"] = min(filter(None, [e["first_at"], r["first_at"]]))
        e["last_at"] = max(filter(None, [e["last_at"], r["last_at"]]))
    per_login: dict[str, list] = {}
    for r in logins:
        per_login.setdefault(r["username"], []).append(dict(action=r["action"], at=r["at"].isoformat()))

    day_keys = [(d - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
    out = []
    for u in users:
        m = per_min.get(u["id"], [])
        hours = [dict(online=0, active=0) for _ in range(24)]
        for t, act in m:
            h = t.astimezone(IST).hour
            hours[h]["online"] += 1
            hours[h]["active"] += int(act)
        e = per_ev.get(u["username"], dict(total=0, actions=0, views=0, categories={}, first_at=None, last_at=None))
        firsts = [x for x in [m[0][0] if m else None, e["first_at"]] if x]
        lasts = [x for x in [(m[-1][0] + timedelta(minutes=1)) if m else None, e["last_at"]] if x]
        wk = per_week.get(u["id"], {})
        st, st_since = status_of(u, recent.get(u["id"]), now)
        out.append(dict(
            id=u["id"], username=u["username"], full_name=u["full_name"], role=u["role"], enabled=u["active"],
            online=st in ("online", "idle"), status=st, status_since=st_since,
            last_seen=u["last_seen"].isoformat() if u["last_seen"] else None,
            last_logout=u["last_logout"].isoformat() if u["last_logout"] else None,
            last_login=u["last_login"].isoformat() if u["last_login"] else None,
            online_min=len(m), active_min=sum(1 for _, a in m if a),
            first_at=min(firsts).isoformat() if firsts else None, last_at=max(lasts).isoformat() if lasts else None,
            spans=_spans(m), hours=hours, logins=per_login.get(u["username"], []),
            events=dict(total=e["total"], actions=e["actions"], views=e["views"], categories=e["categories"]),
            week=[dict(day=k, **wk.get(k, dict(online=0, active=0))) for k in day_keys],
        ))
    tot_active = sum(x["active_min"] for x in out)
    return dict(day=d.isoformat(), today=datetime.now(IST).date().isoformat(), gap_min=GAP_MIN, users=out,
                summary=dict(online_now=sum(1 for x in out if x["online"]),
                             idle_now=sum(1 for x in out if x["status"] == "idle"),
                             worked=sum(1 for x in out if x["online_min"] or x["events"]["actions"]),
                             active_min=tot_active, actions=sum(x["events"]["actions"] for x in out)))


def prune() -> int:
    """Drop presence rows older than KEEP_DAYS (called at startup)."""
    try:
        with db.conn() as c:
            return c.execute("DELETE FROM public.user_presence WHERE minute < now() - make_interval(days => %s)",
                             (KEEP_DAYS,)).rowcount
    except Exception as exc:     # noqa: BLE001 — housekeeping must never stop the app
        log.warning("presence prune skipped: %s", exc)
        return 0
