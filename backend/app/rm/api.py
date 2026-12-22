"""/api/rm — Raw Material entry module endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request

from . import auth, db, service

router = APIRouter(prefix="/api/rm", tags=["rm"])


def _db():
    if not db.available():
        raise HTTPException(503, f"RM database unavailable — run backend/scripts/setup_db.sh ({db.last_error()})")


def user_dep(request: Request):
    """The signed-in user (every /api request is authenticated by app.auth.middleware)."""
    _db()
    return auth.current_user(request)


# ------------------------------------------------------------------ status
@router.get("/status")
def status():
    ok = db.available()
    out = dict(db=ok, auth=True, error=None if ok else db.last_error(), sync=service.sync_status() if ok else None)
    if ok:
        r = db.one("SELECT (SELECT count(*) FROM rm_coils) AS coils, (SELECT count(*) FROM rm_coils WHERE source='entry') AS entries, "
                   "(SELECT count(*) FROM stock_ledger) AS movements, (SELECT count(*) FROM audit_log) AS audit, "
                   "(SELECT count(*) FROM customer_templates WHERE is_current) AS templates, "
                   "(SELECT count(*) FROM users WHERE deleted_at IS NULL) AS users")
        out["counts"] = r
        out["snapshot"] = service.latest_snapshot()
    return out


# ------------------------------------------------------------------ templates / customers
@router.get("/customers")
def customers(user=Depends(user_dep)):
    return service.customers_overview()


@router.get("/templates/{code}")
def template(code: str, user=Depends(user_dep)):
    return service.template_view(code.upper())


@router.get("/customers/{code}/workbook")
def customer_workbook(code: str, user=Depends(user_dep)):
    """Download the customer's stock workbook including every RM entry written back by the app."""
    from urllib.parse import quote
    from fastapi.responses import Response
    name, data = service.workbook_file(code.upper())
    from .. import activity
    activity.record("workbook", "download", f"Downloaded {code.upper()} live workbook ({name})", user=user,
                    customer=code.upper(), entity="workbook", entity_id=code.upper())
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
                             "Cache-Control": "no-store"})


@router.get("/next-number")
def next_number(customer: str, party: str | None = None, batch: str | None = None, sub: str | None = None,
                new_prefix: str | None = None, user=Depends(user_dep)):
    with db.conn() as c:
        return service.next_number(c, customer.upper(), party, batch, sub, new_prefix)


@router.get("/defaults")
def defaults(customer: str, party: str | None = None, user=Depends(user_dep)):
    return dict(last=service.last_entry_defaults(customer, party))


# ------------------------------------------------------------------ entry lifecycle
@router.post("/validate")
def validate(payload: dict = Body(...), user=Depends(user_dep)):
    with db.conn() as c:
        return service.validate(c, payload, exclude_id=payload.get("exclude_id"))


@router.post("/entries")
def create(payload: dict = Body(...), user=Depends(user_dep), idempotency_key: str | None = Header(None)):
    auth.require(user, "rm.create")
    return service.create(payload, user, idempotency_key)


@router.get("/entries")
def entries(customer: str | None = None, party: str | None = None, q: str | None = None, batch: str | None = None,
            grade: str | None = None, date_from: str | None = None, date_to: str | None = None,
            min_avail: float | None = None, max_avail: float | None = None, source: str | None = None,
            status: str | None = None, stock: str | None = None, sort: str | None = None, dir: str | None = None,
            page: int = 1, size: int = 50, user=Depends(user_dep)):
    return service.list_entries(dict(customer=customer, party=party, q=q, batch=batch, grade=grade, date_from=date_from,
                                     date_to=date_to, min_avail=min_avail, max_avail=max_avail, source=source,
                                     status=status, stock=stock, sort=sort, dir=dir, page=page, size=size))


@router.get("/entries/{cid}")
def entry(cid: int, user=Depends(user_dep)):
    return auth.with_role_can(service.detail(cid), user)


@router.patch("/entries/{cid}")
def update(cid: int, payload: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "rm.edit")
    return service.update(cid, payload, user)


@router.post("/entries/{cid}/reverse")
def reverse(cid: int, payload: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "rm.reverse")
    return service.reverse(cid, payload.get("reason", ""), user)


@router.get("/recent")
def recent(limit: int = 8, customer: str | None = None, user=Depends(user_dep)):
    return service.recent_entries(limit, customer)


# ------------------------------------------------------------------ lookups
@router.get("/autocomplete")
def autocomplete(q: str = "", customer: str | None = None, limit: int = Query(10, le=30), user=Depends(user_dep)):
    return service.autocomplete(q, customer, limit)


@router.get("/suggest")
def suggest(customer: str, field: str, q: str = "", user=Depends(user_dep)):
    return service.suggest(customer, field, q)


@router.get("/audit")
def audit(limit: int = Query(100, le=500), entity: str | None = None, user=Depends(user_dep)):
    auth.require(user, "rm.view")
    return service.audit_feed(limit, entity)


# ------------------------------------------------------------------ admin
@router.post("/admin/sync")
def sync(user=Depends(user_dep)):
    auth.require(user, "rm.sync")
    if service.sync_status().get("running"):
        raise HTTPException(409, "A sync is already running")
    service.sync_in_background(None, user)
    return dict(started=True)
