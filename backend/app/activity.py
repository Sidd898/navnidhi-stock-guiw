"""User activity history — every action taken in the web app, with who / when / from where.

Sources
* RM register events (create / edit / reverse / reconcile …) are written by ``rm.service.audit`` inside the
  same database transaction as the change itself, so the history can never disagree with the data.
* Endpoints with a meaningful business action (uploads, downloads, assistant questions, …) call
  :func:`record` explicitly with a readable summary.
* A middleware catches every other state-changing API request (and failures), so nothing is missed.
* The UI reports page views (``POST /api/activity/view``) — shown on demand in the History page.
"""
from __future__ import annotations

import contextvars
import csv
import io
import logging
import re
import time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import Response
from psycopg.types.json import Jsonb

from .rm import db

log = logging.getLogger("navnidhi.activity")
_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar("activity_ctx", default=None)

CATEGORIES = {
    "rm": "RM entries",
    "processing": "Work orders",
    "fg": "FG entries",
    "dispatch": "Dispatch & billing",
    "workbook": "Excel workbooks",
    "files": "Data uploads",
    "assistant": "AI assistant",
    "mail": "Email",
    "admin": "Settings & admin",
    "access": "Access & users",
    "session": "Work sessions",
    "statement": "Customer statements",
    "lodha": "Lodha stock",
    "system": "System",
    "view": "Page views",
}

# state-changing requests that are already logged with a better summary elsewhere, or are pure previews
_SKIP = [r"^/api/auth/(login|logout|auto)$", r"^/api/session(/new|/copy)?$", r"^/api/sessions/[^/]+$", r"^/api/rm/validate$", r"^/api/detect$", r"^/api/activity/(view|heartbeat)$", r"^/api/fg/preview$", r"^/api/dispatch/preview$", r"^/api/sheets/[^/]+/(cells|delete-rows)$", r"^/api/statement/(preview|letterhead)$", r"^/api/admin/voice/preview$", r"^/api/lodha/(upload|files/[^/]+)$"]
# readable labels for requests caught by the middleware
_LABELS = [
    (r"^POST /api/auth/change-password$", "access", "password_change", "Password not changed"),
    (r"^PUT /api/admin/voice$", "admin", "voice_settings", "Voice & sound settings not saved"),
    (r"^POST /api/users$", "access", "user_create", "User not created"),
    (r"^PATCH /api/users/(\d+)$", "access", "user_update", "User #{0} not updated"),
    (r"^DELETE /api/users/(\d+)$", "access", "user_delete", "User #{0} not deleted"),
    (r"^POST /api/customers$", "admin", "customer_create", "Customer not added"),
    (r"^PATCH /api/customers/([^/]+)$", "admin", "customer_update", "Customer {0} not updated"),
    (r"^DELETE /api/customers/([^/]+)$", "admin", "customer_delete", "Customer {0} not deleted"),
    (r"^POST /api/customers/([^/]+)/restore$", "admin", "customer_restore", "Customer {0} not restored"),
    (r"^POST /api/rm/admin/sync$", "admin", "sync", "Started RM register re-sync from Excel"),
    (r"^POST /api/admin/intents$", "admin", "intent_create", "Created an assistant intent"),
    (r"^PUT /api/admin/intents/([^/]+)$", "admin", "intent_update", "Updated assistant intent '{0}'"),
    (r"^DELETE /api/admin/intents/([^/]+)$", "admin", "intent_delete", "Deleted assistant intent '{0}'"),
    (r"^POST /api/admin/intents/reset$", "admin", "intent_reset", "Reset assistant intents to defaults"),
    (r"^POST /api/admin/intents/test$", "admin", "intent_test", "Tested an assistant question"),
    (r"^DELETE /api/admin/assistant/log$", "admin", "assistant_log_clear", "Cleared the assistant question log"),
    (r"^POST /api/processing/work-orders$", "processing", "post", "Work order not posted"),
    (r"^POST /api/processing/work-orders/(\d+)/reverse$", "processing", "reverse", "Work order #{0} reversal not done"),
    (r"^POST /api/rm/entries$", "rm", "create", "RM entry not saved"),
    (r"^POST /api/mail/send$", "mail", "send", "Email not sent"),
    (r"^POST /api/mail/sync$", "mail", "sync", "Mailbox sync failed"),
    (r"^POST /api/mail/attachments/(\d+)/work-order$", "processing", "preview", "Work order from email attachment #{0} could not be opened"),
    (r"^POST /api/mail/attachments/(\d+)/billing$", "dispatch", "billing_upload", "Billing details from email attachment #{0} not loaded"),
    (r"^PATCH /api/mail/messages/(\d+)$", "mail", "update", "Email #{0} not updated"),
    (r"^POST /api/fg/entries$", "fg", "post", "FG entry not saved"),
    (r"^POST /api/fg/entries/(\d+)/reverse$", "fg", "reverse", "FG entry #{0} reversal not done"),
    (r"^POST /api/dispatch/invoices$", "dispatch", "post", "Dispatch not saved"),
    (r"^POST /api/dispatch/invoices/(\d+)/reverse$", "dispatch", "reverse", "Dispatch #{0} reversal not done"),
    (r"^POST /api/dispatch/billing/upload$", "dispatch", "billing_upload", "Billing details upload not saved"),
    (r"^PATCH /api/rm/entries/(\d+)$", "rm", "update", "RM entry #{0} edit not saved"),
    (r"^POST /api/rm/entries/(\d+)/reverse$", "rm", "reverse", "RM entry #{0} reversal not done"),
]


# ------------------------------------------------------------------ request context
def device_label(ua: str) -> str:
    ua = ua or ""
    if not ua:
        return ""
    browser = next((n for p, n in [(r"Edg/", "Edge"), (r"OPR/|Opera", "Opera"), (r"SamsungBrowser", "Samsung Internet"),
                                   (r"HeadlessChrome", "Headless Chrome"), (r"Chrome/", "Chrome"), (r"Firefox/", "Firefox"), (r"Safari/", "Safari"),
                                   (r"HeadlessChrome", "Headless Chrome"), (r"curl/", "curl"), (r"(?i)python", "Script")]
                    if re.search(p, ua)), "Browser")
    if "HeadlessChrome" in ua:
        browser = "Headless Chrome"
    os_ = next((n for p, n in [(r"iPhone", "iPhone"), (r"iPad", "iPad"), (r"Android", "Android"), (r"Windows", "Windows"),
                               (r"Mac OS X|Macintosh", "macOS"), (r"Linux", "Linux")] if re.search(p, ua)), "")
    return f"{browser} · {os_}" if os_ else browser


def _client(request: Request) -> dict:
    fwd = request.headers.get("x-forwarded-for", "")
    ip = fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "")
    return dict(ip=ip, device=device_label(request.headers.get("user-agent", "")),
                request=request, method=request.method, path=request.url.path,
                logged=False, user=None)


def _resolve_user(info: dict | None) -> dict | None:
    if not info:
        return None
    if info.get("user") is None:
        request = info.get("request")
        info["user"] = (getattr(request.state, "user", None) if request is not None else None) or {}
    return info["user"] or None


async def middleware(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/api/"):
        return await call_next(request)
    info = _client(request)
    token = _ctx.set(info)
    t0 = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        try:
            mutating = request.method in ("POST", "PUT", "PATCH", "DELETE")
            if mutating and (not info["logged"] or status >= 400) and not any(re.search(p, path) for p in _SKIP):
                key = f"{request.method} {path}"
                cat, action, summary = "system", request.method.lower(), f"{request.method} {path}"
                for rx, c_, a_, s_ in _LABELS:
                    m = re.match(rx, key)
                    if m:
                        cat, action, summary = c_, a_, s_.format(*m.groups())
                        break
                if status >= 400:
                    if " not " not in summary:
                        summary += " — failed"
                    action += "_failed"
                record(cat, action, summary, details=dict(http_status=status,
                                                          duration_ms=round((time.perf_counter() - t0) * 1000)),
                       status=status, info=info)
        finally:
            _ctx.reset(token)


# ------------------------------------------------------------------ writing
def record(category: str, action: str, summary: str, *, user: dict | None = None, customer: str | None = None,
           entity: str | None = None, entity_id=None, details: dict | None = None, status: int | None = None,
           c=None, audit_id: int | None = None, info: dict | None = None, at: datetime | None = None) -> None:
    """Add one line to the activity history. Never raises — logging must not break the action itself."""
    info = info if info is not None else _ctx.get()
    if info is not None:
        info["logged"] = True
    try:
        u = user if user is not None else _resolve_user(info)
        if user is None and info is None:
            u = {"id": None, "username": "system"}
        row = (at, (u or {}).get("id"), (u or {}).get("username") or "system", category, action, summary[:500],
               customer, entity, None if entity_id is None else str(entity_id),
               Jsonb(_jsonable(details)) if details else None, (info or {}).get("ip"), (info or {}).get("device"),
               (info or {}).get("method"), (info or {}).get("path"), status, audit_id)
        sql = ("INSERT INTO activity_log(at, user_id, username, category, action, summary, customer_code, entity, entity_id, "
               "details, ip, device, method, path, status, audit_id) "
               "VALUES (coalesce(%s, now()),%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)")
        if c is not None:
            c.execute(sql, row)
        else:
            with db.conn() as cc:
                cc.execute(sql, row)
    except Exception:  # noqa: BLE001
        log.exception("activity log write failed: %s", summary)


def _jsonable(x):
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, (date, datetime)):
        return x.isoformat()
    if hasattr(x, "is_finite"):        # Decimal
        return float(x)
    return x


# ------------------------------------------------------------------ RM audit → readable history
FIELD_LABELS = dict(net_wt="Net wt", recv_date="Received", challan_no="Challan", grade="Grade", thick="Thick", width="Width",
                    length="Length", finish="Finish", edge="Edge", nos="Nos", location="Location", remarks="Remarks",
                    party_name="Party", batch_no="Batch", mother_coil="Mother coil", coil_no="Coil no.",
                    avail_rm="Avail RM", scrap="Scrap", bal_scrap="Bal scrap")


def _mt(x) -> str:
    try:
        return f"{float(x):.3f} MT"
    except (TypeError, ValueError):
        return "—"


def audit_summary(action: str, entity: str, entity_id, customer, before, after, diff, reason) -> tuple[str, str]:
    """(category, summary) for a domain audit event."""
    a, b, d = after or {}, before or {}, diff or {}
    coil = a.get("coil_no") or b.get("coil_no") or f"#{entity_id}"
    if entity == "rm_coil":
        if action == "create":
            party = f" · {a['party_name']}" if a.get("party_name") else ""
            return "rm", f"Saved RM entry {coil} · {customer}{party} · {_mt(a.get('net_wt'))}"
        if action == "update":
            parts = []
            for k, ch in list(d.items())[:4]:
                if k in ("coil_norm", "serial_key", "prefix", "seq_num", "batch_norm", "avail_rm", "scrap", "bal_scrap"):
                    continue
                parts.append(f"{FIELD_LABELS.get(k, k)} {ch.get('old') if ch.get('old') not in (None, '') else '—'} → {ch.get('new')}")
            return "rm", f"Edited RM entry {coil}: {', '.join(parts) or 'details changed'}" + (f" — {reason}" if reason else "")
        if action == "reverse":
            return "rm", f"Reversed RM entry {coil} ({_mt(b.get('net_wt'))})" + (f" — {reason}" if reason else "")
        if action == "reconcile":
            return "rm", f"RM entry #{entity_id} found in uploaded Excel ({d.get('file')} row {d.get('row')}) — reconciled"
    if entity == "work_order":
        if action == "post":
            coils = a.get("coils") or []
            t = a.get("totals") or {}
            names = ", ".join(x.get("coil", "") for x in coils[:3]) + (f" +{len(coils) - 3}" if len(coils) > 3 else "")
            return "processing", (f"Posted work order {a.get('wo_key')} · {customer} · {len(coils)} coil(s) ({names}) · "
                                  f"{a.get('lines')} processing lines · WIP +{_mt(t.get('wip_added'))}")
        if action == "reverse":
            return "processing", f"Reversed work order {b.get('wo_key') or '#' + str(entity_id)}" + (f" — {reason}" if reason else "")
    if entity == "fg_entry":
        if action == "post":
            t = a.get("totals") or {}
            sizes = ", ".join((a.get("sizes") or [])[:4]) + (" …" if len(a.get("sizes") or []) > 4 else "")
            return "fg", (f"FG entry {a.get('coil_no')} · {customer} · {t.get('rows')} row(s) ({sizes}) · "
                          f"FG +{_mt(t.get('actual'))} · WIP −{_mt(t.get('planned'))}")
        if action == "reverse":
            return "fg", f"Reversed FG entry #{entity_id} ({b.get('coil_no')})" + (f" — {reason}" if reason else "")
    if entity == "prod_report":
        if action == "upload":
            return "fg", f"Uploaded production report #{entity_id} ({a.get('pages')} page(s): {', '.join((a.get('files') or [])[:3])})"
        if action == "post":
            coils = a.get("coils") or []
            names = ", ".join(coils[:4]) + (f" +{len(coils) - 4}" if len(coils) > 4 else "")
            return "fg", (f"FG from production report {a.get('report_no') or '#' + str(entity_id)} ({a.get('date')}) · "
                          f"{len(coils)} coil(s) ({names}) · FG +{_mt(a.get('qty'))}")
        if action == "delete":
            return "fg", f"Deleted production report {b.get('report_no') or '#' + str(entity_id)}"
    if entity == "dispatch":
        if action == "post":
            t = a.get("totals") or {}
            coils = a.get("coils") or []
            names = ", ".join(coils[:3]) + (f" +{len(coils) - 3}" if len(coils) > 3 else "")
            src = " · from billing table" if a.get("billing") else ""
            return "dispatch", (f"Dispatched invoice {a.get('invoice')} · {customer} · {t.get('rows')} FG row(s) · "
                                f"{_mt(t.get('qty'))} · {names}{src}")
        if action == "reverse":
            return "dispatch", f"Reversed dispatch {b.get('invoice') or '#' + str(entity_id)}" + (f" — {reason}" if reason else "")
    if action == "party_create":
        return "rm", f"New market party {a.get('name')} (series {a.get('prefix') or '—'}) · {customer}"
    if action == "sync":
        per = [v for v in d.values() if isinstance(v, dict)] if "rows" not in d else [d]
        tot = {k: sum(int(v.get(k) or 0) for v in per) for k in ("rows", "new", "updated", "reconciled")}
        return "system", (f"RM register synced with Excel snapshot {entity_id}: {len(per)} customers, "
                          f"{tot['rows']} rows ({tot['new']} new, {tot['updated']} updated, {tot['reconciled']} reconciled)")
    if action == "sheet_sync":
        extra = f", {d['removed']} removed" if d.get("removed") else ""
        return "workbook", (f"RM register updated from the edited {customer} workbook: {d.get('updated', 0)} coil(s) changed, "
                            f"{d.get('new', 0)} new{extra}")
    if action == "template_detect":
        return "system", f"Template detected for {customer} ({entity_id})"
    return "system", f"{action.replace('_', ' ').capitalize()} · {entity} {entity_id or ''}".strip()


def backfill_from_audit() -> int:
    """Copy older audit rows (written before the history existed) into the activity log once."""
    try:
        with db.tx() as c:
            rows = c.execute("SELECT * FROM audit_log a WHERE NOT EXISTS "
                             "(SELECT 1 FROM activity_log l WHERE l.audit_id=a.id AND l.at=a.at) "   # ids repeat across sessions; (id, time) does not
                             # users / customers / sign-ins are written to the history directly (app/auth_api.py)
                             "AND a.entity NOT IN ('user', 'customer') ORDER BY id").fetchall()
            for r in rows:
                cat, summary = audit_summary(r["action"], r["entity"], r["entity_id"], r["customer_code"],
                                             r["before"], r["after"], r["diff"], r["reason"])
                record(cat, r["action"], summary, user={"id": r["user_id"], "username": r["username"] or "system"},
                       customer=r["customer_code"], entity=r["entity"], entity_id=r["entity_id"],
                       details=_audit_details(r["action"], r["before"], r["after"], r["diff"], r["reason"]),
                       c=c, audit_id=r["id"], info={}, at=r["at"])
            return len(rows)
    except Exception:  # noqa: BLE001
        log.exception("activity backfill failed")
        return 0


def _audit_details(action, before, after, diff, reason) -> dict:
    out = {}
    if diff:
        out["changes"] = diff
    if reason:
        out["reason"] = reason
    a = after or before or {}
    if a.get("coil_no"):
        out["coil"] = {k: a.get(k) for k in ("coil_no", "customer_code", "party_name", "recv_date", "challan_no", "grade",
                                             "thick", "width", "net_wt", "location") if a.get(k) not in (None, "")}
        out["entry_id"] = a.get("id")
    return out


# ------------------------------------------------------------------ reading (API)
router = APIRouter(prefix="/api/activity", tags=["activity"])

RANGES = {"today": 0, "7d": 6, "30d": 29}


def _where(range_: str | None, category: str | None, user: str | None, q: str | None, views: bool,
           customer: str | None, day: str | None) -> tuple[str, list]:
    w, p = [], []
    if day:
        w.append("(at AT TIME ZONE 'Asia/Kolkata')::date = %s")
        p.append(day)
    elif range_ in RANGES:
        w.append("(at AT TIME ZONE 'Asia/Kolkata')::date >= (now() AT TIME ZONE 'Asia/Kolkata')::date - %s")
        p.append(RANGES[range_])
    if category:
        cats = [x for x in category.split(",") if x]
        w.append("category = ANY(%s)")
        p.append(cats)
    elif not views:
        w.append("category <> 'view'")
    if user:
        w.append("username = %s")
        p.append(user)
    if customer:
        w.append("customer_code = %s")
        p.append(customer.upper())
    if q:
        w.append("(summary ILIKE %s OR coalesce(customer_code,'') ILIKE %s OR coalesce(entity_id,'') = %s "
                 "OR coalesce(details::text,'') ILIKE %s)")
        like = f"%{q.strip()}%"
        p += [like, like, q.strip(), like]
    return ("WHERE " + " AND ".join(w)) if w else "", p


@router.get("")
def feed(range: str | None = "7d", category: str | None = None, user: str | None = None, q: str | None = None,
         views: bool = False, customer: str | None = None, day: str | None = None,
         before_id: int | None = None, limit: int = Query(100, le=500)):
    where, p = _where(range, category, user, q, views, customer, day)
    page_where = where + ((" AND " if where else "WHERE ") + "id < %s" if before_id else "")
    with db.conn() as c:
        items = c.execute(f"SELECT * FROM activity_log {page_where} ORDER BY id DESC LIMIT %s",
                          p + ([before_id] if before_id else []) + [limit + 1]).fetchall()
        total = c.execute(f"SELECT count(*) AS n FROM activity_log {where}", p).fetchone()["n"]
        cats = c.execute(f"SELECT category, count(*) AS n FROM activity_log "
                         f"{_where(range, None, user, q, True, customer, day)[0]} GROUP BY category",
                         _where(range, None, user, q, True, customer, day)[1]).fetchall()
        users = [r["username"] for r in c.execute("SELECT username, max(at) FROM activity_log GROUP BY username "
                                                  "ORDER BY max(at) DESC").fetchall()]
        today = c.execute("SELECT count(*) FILTER (WHERE category<>'view') AS events, "
                          "count(DISTINCT username) FILTER (WHERE category<>'view') AS users, "
                          "count(*) FILTER (WHERE category='rm' AND action IN ('create','update','reverse')) AS rm, "
                          "count(*) FILTER (WHERE category='files' AND action='upload') AS uploads, "
                          "count(*) FILTER (WHERE status>=400) AS failed, "
                          "max(at) AS last_at FROM activity_log "
                          "WHERE (at AT TIME ZONE 'Asia/Kolkata')::date = (now() AT TIME ZONE 'Asia/Kolkata')::date").fetchone()
        latest = c.execute("SELECT max(id) AS id FROM activity_log").fetchone()["id"]
    more = len(items) > limit
    return dict(items=[_jsonable(dict(r)) for r in items[:limit]], more=more, total=total, latest_id=latest,
                categories={r["category"]: r["n"] for r in cats}, category_labels=CATEGORIES, users=users,
                today=_jsonable(dict(today)))


@router.get("/since")
def since(after_id: int, views: bool = False):
    """New events after the given id — polled by the History page for live updates."""
    with db.conn() as c:
        rows = c.execute("SELECT * FROM activity_log WHERE id > %s" + ("" if views else " AND category <> 'view'") +
                         " ORDER BY id DESC LIMIT 200", (after_id,)).fetchall()
        latest = c.execute("SELECT max(id) AS id FROM activity_log").fetchone()["id"]
    return dict(items=[_jsonable(dict(r)) for r in rows], latest_id=latest)


@router.get("/export.csv")
def export(range: str | None = "30d", category: str | None = None, user: str | None = None, q: str | None = None,
           views: bool = False, customer: str | None = None, day: str | None = None):
    where, p = _where(range, category, user, q, views, customer, day)
    rows = db.all_(f"SELECT *, (at AT TIME ZONE 'Asia/Kolkata') AS local FROM activity_log {where} "
                   f"ORDER BY id DESC LIMIT 50000", p)
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(["Date", "Time (IST)", "User", "Category", "Action", "Activity", "Customer", "Device", "IP", "Status"])
    for r in rows:
        wr.writerow([r["local"].strftime("%d-%m-%Y"), r["local"].strftime("%H:%M:%S"), r["username"],
                     CATEGORIES.get(r["category"], r["category"]), r["action"], r["summary"], r["customer_code"] or "",
                     r["device"] or "", r["ip"] or "", r["status"] or ""])
    record("admin", "export_history", f"Exported activity history ({len(rows)} rows)")
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="Navnidhi_Activity_{stamp}.csv"'})


@router.post("/view")
def page_view(payload: dict = Body(...)):
    path = str(payload.get("path") or "")[:200]
    title = str(payload.get("title") or path)[:120]
    record("view", "page_view", f"Opened {title}", details=dict(page=path))
    return {"ok": True}
