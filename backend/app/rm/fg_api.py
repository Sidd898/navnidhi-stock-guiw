"""/api/fg (FG entry) and /api/dispatch (invoices, billing tables)."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, File, UploadFile

from .. import activity
from . import auth, billing, dispatch, fg
from .api import user_dep

fg_router = APIRouter(prefix="/api/fg", tags=["fg"])
disp_router = APIRouter(prefix="/api/dispatch", tags=["dispatch"])
MAX = 15 * 1024 * 1024


# ------------------------------------------------------------------ FG entry
@fg_router.get("/queue")
def fg_queue(customer: str | None = None, q: str | None = None, user=Depends(user_dep)):
    return fg.queue(customer, q)


@fg_router.get("/coils/{coil_id}")
def fg_coil(coil_id: int, user=Depends(user_dep)):
    return fg.coil_view(coil_id)


@fg_router.post("/preview")
def fg_preview(payload: dict = Body(...), user=Depends(user_dep)):
    return fg.preview(payload)


@fg_router.post("/entries")
def fg_post(payload: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "rm.create")
    return fg.post(payload, user)


@fg_router.get("/entries")
def fg_list(q: str | None = None, customer: str | None = None, status: str | None = None, user=Depends(user_dep)):
    return fg.list_batches(q, customer, status)


@fg_router.get("/entries/{bid}")
def fg_detail(bid: int, user=Depends(user_dep)):
    return auth.with_role_can(fg.detail(bid), user)


@fg_router.post("/entries/{bid}/reverse")
def fg_reverse(bid: int, payload: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "rm.reverse")
    return fg.reverse(bid, payload.get("reason", ""), user)


# ------------------------------------------------------------------ dispatch
@disp_router.get("/pending")
def disp_pending(customer: str, user=Depends(user_dep)):
    return dispatch.pending(customer)


@disp_router.post("/preview")
def disp_preview(payload: dict = Body(...), user=Depends(user_dep)):
    return dispatch.preview(payload)


@disp_router.post("/invoices")
def disp_post(payload: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "rm.create")
    return dispatch.post(payload, user)


@disp_router.get("/invoices")
def disp_list(q: str | None = None, customer: str | None = None, status: str | None = None, user=Depends(user_dep)):
    return dispatch.list_dispatches(q, customer, status)


@disp_router.get("/invoices/{did}")
def disp_detail(did: int, user=Depends(user_dep)):
    return auth.with_role_can(dispatch.detail(did), user)


@disp_router.post("/invoices/{did}/reverse")
def disp_reverse(did: int, payload: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "rm.reverse")
    return dispatch.reverse(did, payload.get("reason", ""), user)


@disp_router.get("/rules")
def disp_rules(user=Depends(user_dep)):
    """Weight tolerance (MT) for billed vs FG weight: yellow / red limits above and below the FG weight."""
    from . import dispatch as dsp
    return dict(tolerance=dsp.tolerance_rules(), defaults=dsp.TOLERANCE_DEFAULT)


@disp_router.put("/rules")
def disp_rules_save(payload: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "settings.manage")
    from . import dispatch as dsp
    return dict(tolerance=dsp.save_tolerance(payload.get("tolerance") or payload, user), defaults=dsp.TOLERANCE_DEFAULT)


@disp_router.get("/billing")
def disp_billing(customer: str | None = None, user=Depends(user_dep)):
    return dispatch.billing_overview(customer)


@disp_router.get("/billing/blocks/{block_id}")
def disp_billing_block(block_id: str, user=Depends(user_dep)):
    return dispatch.billing_block(block_id)


@disp_router.post("/billing/upload")
async def disp_billing_upload(file: UploadFile = File(...), user=Depends(user_dep)):
    auth.require(user, "rm.create")
    content = await file.read()
    if len(content) > MAX:
        from fastapi import HTTPException
        raise HTTPException(413, "File is larger than 15 MB")
    m = billing.store(content, file.filename or "BILLING DETAILS.xlsx")
    activity.record("dispatch", "billing_upload", f"Uploaded billing details {m['original']} · {m['tables']} billing tables "
                    f"({', '.join(m['sheets'])})", user=user, details=m)
    return m


@disp_router.delete("/billing")
def disp_billing_remove(user=Depends(user_dep)):
    auth.require(user, "rm.create")
    r = billing.remove()
    activity.record("dispatch", "billing_remove", f"Removed billing details {r['removed']} ({r['tables']} billing tables)",
                    user=user, details=r)
    return r


# ------------------------------------------------------------------ invoices (PDF) → billing details → dispatch
inv_router = APIRouter(prefix="/api/invoices", tags=["invoices"])


@inv_router.get("")
def inv_batches(user=Depends(user_dep)):
    from . import invoices
    return dict(batches=invoices.batches(), max_files=invoices.MAX_FILES)


@inv_router.post("/upload")
async def inv_upload(files: list[UploadFile] = File(...), user=Depends(user_dep)):
    from fastapi import HTTPException
    from . import invoices
    auth.require(user, "rm.create")
    if len(files) > invoices.MAX_FILES:
        raise HTTPException(422, f"Up to {invoices.MAX_FILES} invoices at a time — {len(files)} were chosen")
    got = []
    for f in files:
        data = await f.read(invoices.MAX_BYTES + 1)
        got.append((f.filename or "invoice.pdf", data))
    from starlette.concurrency import run_in_threadpool
    b = await run_in_threadpool(invoices.upload, got, user)
    ok = [x for x in b["invoices"] if x["status"] == "parsed"]
    activity.record("dispatch", "invoice_upload", f"Uploaded {len(b['invoices'])} invoice PDF(s) · "
                    + ", ".join(f"{x['customer_label']} {x['invoice_no']}" for x in ok)[:300], user=user,
                    details=dict(batch=b["id"], files=[x["file"] for x in b["invoices"]]))
    return b


@inv_router.get("/{bid}")
def inv_batch(bid: str, user=Depends(user_dep)):
    from . import invoices
    return invoices.get(bid)


@inv_router.delete("/{bid}")
def inv_remove_batch(bid: str, user=Depends(user_dep)):
    from . import invoices
    auth.require(user, "rm.create")
    r = invoices.remove_batch(bid)
    activity.record("dispatch", "invoice_remove", f"Removed invoice upload · {r['count']} PDF(s): {', '.join(r['files'])[:250]}",
                    user=user, details=r)
    return r


@inv_router.delete("/{bid}/{idx}")
def inv_remove_one(bid: str, idx: int, user=Depends(user_dep)):
    from . import invoices
    auth.require(user, "rm.create")
    r = invoices.remove_invoice(bid, idx)
    activity.record("dispatch", "invoice_remove", f"Removed invoice PDF {r['removed']}", user=user,
                    details=dict(batch=bid, idx=idx, file=r["removed"]))
    return r


@inv_router.post("/{bid}/search/{idx}")
def inv_search(bid: str, idx: int, user=Depends(user_dep)):
    from . import invoices
    return invoices.search(bid, idx)


@inv_router.get("/{bid}/dispatch/{idx}")
def inv_dispatch(bid: str, idx: int, source: str | None = None, user=Depends(user_dep)):
    from . import invoices
    return invoices.dispatch_view(bid, idx, source)


@inv_router.get("/{bid}/pdf/{idx}")
def inv_pdf(bid: str, idx: int, user=Depends(user_dep)):
    from fastapi.responses import FileResponse
    from . import invoices
    p, name = invoices.pdf_path(bid, idx)
    return FileResponse(p, media_type="application/pdf", filename=name, content_disposition_type="inline")


@inv_router.get("/{bid}/excel")
def inv_excel(bid: str, user=Depends(user_dep)):
    from urllib.parse import quote
    from fastapi.responses import Response
    from . import invoices
    data, name = invoices.excel(bid)
    activity.record("dispatch", "invoice_export", f"Exported invoice billing details ({bid})", user=user)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})
