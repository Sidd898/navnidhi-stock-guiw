"""Proactive suggestions: what each person could do next, from live data, their reminders and their habits."""
from __future__ import annotations

import threading
import time
from datetime import datetime

from .. import auth as app_auth
from ..rm import db
from . import memory

_cache: dict = {}
_lock = threading.Lock()
TTL = 120


def _item(title, detail, query, icon, tone="info", prio=5):
    return dict(title=title, detail=detail, query=query, icon=icon, tone=tone, prio=prio)


def for_user(user: dict, d: str | None) -> list[dict]:
    from .. import workspace
    key = (user["id"], workspace.cache_key(), d, int(time.time() // TTL))
    with _lock:
        if key in _cache:
            return _cache[key]
    out: list[dict] = []
    uid = user["id"]
    # reminders the person asked for
    for f in memory.facts(uid, 60):
        if f["kind"] == "task":
            out.append(_item(f["text"].replace("Reminder: ", ""), "Your reminder", "what do you remember about me", "bell", "warn", 9))
    # coils waiting for FG
    if app_auth.can(user, "fg.create"):
        try:
            from ..rm import fg
            q = [r for r in fg.queue(None, None)["rows"] if r.get("coil_id")]
            if q:
                old = max(q, key=lambda r: r.get("days") or 0)
                out.append(_item(f"{len(q)} coil{'s' if len(q) != 1 else ''} waiting for FG entry",
                                 f"Oldest: {old['coil_no']} · {old.get('days') or 0} day(s) in processing", "enter fg", "fg",
                                 "warn" if (old.get("days") or 0) > 3 else "info", 7))
        except Exception:  # noqa: BLE001
            pass
    # FG ready but not dispatched, and reconciliation
    try:
        from .. import engine
        snap = engine.get_snapshot(d) if d else None
        if snap:
            fgp = sorted(snap["customers"], key=lambda c: -(c["kpi"].get("fg_sheet_pending") or 0))
            top = fgp[0] if fgp else None
            if top and (top["kpi"].get("fg_sheet_pending") or 0) > 1 and app_auth.can(user, "dispatch.create"):
                out.append(_item(f"{top['kpi']['fg_sheet_pending']:.3f} MT FG ready for {top['name']}", "Finished goods not yet dispatched",
                                 "fg pending dispatch", "truck", "info", 5))
            crit = sum(1 for i in snap.get("issues", []) if i.get("severity") == "critical")
            if crit:
                out.append(_item(f"{crit} critical mismatch{'es' if crit != 1 else ''} to review", "Customer files vs processing file",
                                 "critical issues", "alert", "danger" if crit > 10 else "warn", 6))
    except Exception:  # noqa: BLE001
        pass
    # habits: what they usually do around this time, and RM inward today
    p = memory.profile(uid)
    hab = {"RM entry": ("enter coil in RM", "rm"), "FG entry": ("enter fg", "fg"), "Dispatch": ("make dispatch", "truck"),
           "Statements": ("download statement", "file"), "Processing entry": ("open processing entry", "factory")}
    for w in p.get("usual_now") or []:
        if w in hab and not any(x["query"] == hab[w][0] for x in out):
            out.append(_item(f"Time for {w if w.isupper() or w[:2].isupper() else w.lower()}?", "You usually do this around now", hab[w][0], hab[w][1], "info", 4))
            break
    if app_auth.can(user, "rm.create") and "RM entry" in (p.get("top_work") or []):
        try:
            n = db.one("SELECT count(*) AS n FROM rm_coils WHERE source='entry' AND created_by=%s AND created_at::date = current_date", (uid,))["n"]
            if not n:
                out.append(_item("No RM entries yet today", "Received any coils? Just say the details — I'll ask for the rest",
                                 "enter coil in RM", "rm", "info", 3))
        except Exception:  # noqa: BLE001
            pass
    if datetime.now().hour >= 18:
        out.append(_item("End of day", "Download all files and sign out", "end day", "moon", "info", 2))
    out.sort(key=lambda x: -x["prio"])
    out = out[:6]
    with _lock:
        _cache.clear() if len(_cache) > 200 else None
        _cache[key] = out
    return out
