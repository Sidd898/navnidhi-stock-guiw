"""/api/processing — upload a job work order and auto-create the processing entries."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response

from .. import activity
from . import auth, processing
from .api import user_dep

router = APIRouter(prefix="/api/processing", tags=["processing"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX = 15 * 1024 * 1024


def _download(name: str, data: bytes) -> Response:
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
                                                   "Cache-Control": "no-store"})


@router.post("/work-orders/preview")
async def preview(files: list[UploadFile] = File(...), user=Depends(user_dep)):
    """Parse the uploaded work order(s) and show exactly what will be written — nothing is saved yet."""
    auth.require(user, "rm.create")
    out = []
    for uf in files[:20]:
        content = await uf.read()
        if len(content) > MAX:
            out.append(dict(filename=uf.filename, ok=False, errors=["File is larger than 15 MB"], warnings=[], wo=None))
            continue
        out.append(processing.preview_upload(content, uf.filename or "work order.xlsx"))
    activity.record("processing", "preview", f"Checked {len(out)} work order(s): "
                    + ", ".join((x.get("wo") or {}).get("wo_key") or x["filename"] for x in out), user=user,
                    details=dict(files=[dict(file=x["filename"], ok=x["ok"], errors=x["errors"][:5]) for x in out]))
    return dict(previews=out)


@router.post("/work-orders")
def post(payload: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "rm.create")
    return processing.post(payload.get("token", ""), user, payload.get("overrides") or {})


@router.get("/work-orders")
def work_orders(q: str | None = None, customer: str | None = None, status: str | None = None, user=Depends(user_dep)):
    return processing.list_wos(q, customer, status)


@router.get("/work-orders/{wid}")
def work_order(wid: int, user=Depends(user_dep)):
    return auth.with_role_can(processing.detail(wid), user)


@router.post("/work-orders/{wid}/reverse")
def reverse(wid: int, payload: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "rm.reverse")
    return processing.reverse(wid, payload.get("reason", ""), user)


@router.get("/work-orders/{wid}/file")
def original(wid: int, user=Depends(user_dep)):
    name, data = processing.original_file(wid)
    activity.record("workbook", "download", f"Downloaded work order file {name}", user=user, entity="work_order",
                    entity_id=wid)
    return _download(name, data)


@router.get("/workbook")
def workbook(user=Depends(user_dep)):
    """The processing file including every work order posted in the app."""
    name, data = processing.proc_workbook_file()
    activity.record("workbook", "download", f"Downloaded live processing file ({name})", user=user, entity="workbook",
                    entity_id=processing.PROC_CODE)
    return _download(name, data)


@router.get("/status")
def status(user=Depends(user_dep)):
    f = processing.latest_processing_file()
    if not f:
        raise HTTPException(404, "No processing file uploaded")
    return dict(file=f["filename"], date=f["date"], download="/api/processing/workbook")
