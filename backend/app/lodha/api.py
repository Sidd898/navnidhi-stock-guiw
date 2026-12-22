"""HTTP API of the Lodha stock dashboard (/api/lodha/…)."""
from __future__ import annotations

import io
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .. import activity, auth
from . import parser, service, store

router = APIRouter(prefix="/api/lodha")


def _ds(d: str | None):
    d = None if d in (None, "", "latest") else d
    try:
        return service.dataset(d), d
    except LookupError as e:
        raise HTTPException(404, str(e)) from None


@router.get("/status")
def status():
    fl = store.files()
    out = dict(dates=store.dates(), files=fl, kinds=parser.KINDS, latest=None)
    if fl:
        try:
            s = service.summary(None)
            out["latest"] = dict(date=s["date"], totals=s["totals"],
                                 books=[dict(label=b["label"], total=b["total"]) for b in s["books"] if b["active"]])
        except Exception as e:  # noqa: BLE001 — the status must always answer
            out["error"] = str(e)
    return out


@router.get("/{d}/summary")
def summary(d: str, books: str | None = None):
    _ds(d)
    return service.summary(None if d == "latest" else d, books)


@router.get("/{d}/rm")
def rm(d: str, books: str | None = None, status: str = "open", q: str = "", grade: str = "", make: str = "",
       aging: str = "", thick_min: float | None = None, thick_max: float | None = None, stage: str = "",
       limit: int = Query(3000, le=20000)):
    _, dd = _ds(d)
    if stage not in ("", "rm", "wip", "fg"):
        stage = ""
    return service.rm_list(dd, books, status, q, grade, make, aging, thick_min, thick_max, stage, limit)


@router.get("/{d}/fg")
def fg(d: str, books: str | None = None, status: str = "stock", q: str = "", customer: str = "", grade: str = "",
       limit: int = Query(3000, le=20000)):
    _, dd = _ds(d)
    return service.fg_list(dd, books, status, q, customer, grade, limit)


@router.get("/{d}/processing")
def processing(d: str, q: str = "", loc: str = "", process: str = "", wip: bool = False, date_from: str | None = None,
               date_to: str | None = None, limit: int = Query(3000, le=20000)):
    _, dd = _ds(d)
    return service.processing_list(dd, q, loc, process, wip, date_from, date_to, limit)


@router.get("/{d}/coil")
def coil(d: str, no: str):
    _, dd = _ds(d)
    return service.coil(dd, no)


@router.get("/{d}/search")
def search(d: str, q: str, limit: int = 12):
    _, dd = _ds(d)
    return service.search(dd, q, limit)


@router.get("/{d}/checks")
def checks(d: str, books: str | None = None):
    ds, dd = _ds(d)
    c = service.checks(dd)
    sc = ds.scope(books)
    items = [i for i in c["items"] if i["book"] in sc or i["book"] == "*"]
    counts = {}
    for i in items:
        counts[i["type"]] = counts.get(i["type"], 0) + 1
    return dict(date=c["date"], items=items, counts=counts, labels=service.CHECK_LABELS)


# ------------------------------------------------------------------ Excel export of a list
_EXPORT = {
    "rm": [("book_label", "Stock book"), ("coil", "Coil / batch no"), ("recv", "Recv date"), ("age", "Aging (days)"),
           ("make", "Make"), ("invoice", "Invoice"), ("grade", "Grade"), ("thick", "Thick"), ("width", "Width"),
           ("length", "Length"), ("finish", "Finish"), ("net", "Net wt"), ("disp", "Dispatched"), ("rm", "Available RM"),
           ("wip", "WIP"), ("fg", "Available FG"), ("open_qty", "Total open"), ("scrap", "Scrap"), ("loc", "Point / loc"),
           ("remarks", "Remarks")],
    "fg": [("book_label", "Stock book"), ("coil", "Coil no"), ("date", "Process date"), ("age", "Aging (days)"),
           ("grade", "Grade"), ("finish", "Finish"), ("thick", "Thick"), ("width", "Width"), ("length", "Length"),
           ("nos", "Nos"), ("qty", "Qty"), ("customer", "Customer"), ("dispatch", "Dispatch"), ("remark", "PVC remarks")],
    "processing": [("date", "Date"), ("wo", "W/O no"), ("coil", "Coil no"), ("net", "Net wt"), ("grade", "Grade"),
                   ("thick", "Thick"), ("width", "Width"), ("length", "Length"), ("slits", "No of slit"),
                   ("planned", "Planned qty"), ("wip", "WIP"), ("dispatched", "Dispatched"), ("customer", "Customer"),
                   ("loc", "Location"), ("process", "Process"), ("remark", "PVC remarks")],
}


@router.get("/{d}/export/{view}")
def export(d: str, view: str, request: Request, books: str | None = None, status: str = "", q: str = "",
           grade: str = "", make: str = "", aging: str = "", customer: str = "", loc: str = "", process: str = "",
           wip: bool = False, stage: str = "", thick_min: float | None = None, thick_max: float | None = None,
           date_from: str | None = None, date_to: str | None = None):
    if view not in _EXPORT:
        raise HTTPException(404, "Unknown list")
    _, dd = _ds(d)
    if view == "rm":
        res = service.rm_list(dd, books, status or "open", q, grade, make, aging, thick_min, thick_max,
                              stage if stage in ("rm", "wip", "fg") else "", 100000)
    elif view == "fg":
        res = service.fg_list(dd, books, status or "stock", q, customer, grade, 200000)
    else:
        res = service.processing_list(dd, q, loc, process, wip, date_from, date_to, 100000)
    cols = _EXPORT[view]
    wb = Workbook()
    ws = wb.active
    ws.title = {"rm": "RM stock", "fg": "FG stock", "processing": "Processing"}[view]
    ws.append([h for _, h in cols])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1D4F88")
        c.alignment = Alignment(vertical="center")
    for r in res["rows"]:
        ws.append([r.get(k) for k, _ in cols])
    for i, (k, h) in enumerate(cols, start=1):
        ws.column_dimensions[get_column_letter(i)].width = max(9, min(38, len(h) + 4 if k not in ("remarks", "remark", "dispatch", "coil", "book_label", "customer") else 24))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    name = f"Lodha {ws.title} {res['date']}.xlsx"
    activity.record("lodha", "export", f"Exported Lodha {ws.title.lower()} ({len(res['rows'])} rows)", user=auth.current_user(request))
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


# ------------------------------------------------------------------ files
@router.post("/upload")
async def upload(request: Request, files: list[UploadFile] = File(...), override_date: str | None = Form(None)):
    user = auth.current_user(request)
    if override_date:
        try:
            date.fromisoformat(override_date)
        except ValueError:
            raise HTTPException(422, "Stock date must look like 2026-12-04") from None
    results = []
    for uf in files:
        name = Path(uf.filename or "file.xlsx").name
        if not name.lower().endswith((".xlsx", ".xlsm")):
            results.append(dict(name=name, ok=False, error="Only Excel files (.xlsx) can be read"))
            continue
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            while chunk := await uf.read(1 << 20):
                tmp.write(chunk)
            tmp_path = Path(tmp.name)
        try:
            meta = await run_in_threadpool(store.add, tmp_path, name, user, override_date)
            results.append(dict(name=name, ok=True, **meta))
            activity.record("lodha", "upload", f"Uploaded Lodha stock file {name} ({meta['kind_label']}, {meta['date']})",
                            user=user)
        except parser.LodhaParseError as e:
            results.append(dict(name=name, ok=False, error=str(e)))
        except Exception as e:  # noqa: BLE001
            results.append(dict(name=name, ok=False, error=f"Could not read the workbook: {e}"))
        finally:
            tmp_path.unlink(missing_ok=True)
    service.clear_cache()
    return dict(results=results, dates=store.dates())


@router.get("/files")
def list_files():
    return dict(files=store.files(), kinds=parser.KINDS)


@router.get("/files/{fid}/download")
def download(fid: str):
    f = next((x for x in store.files() if x["id"] == fid), None)
    p = store.original(fid) if f else None
    if not p:
        raise HTTPException(404, "The original file is not kept on this computer")
    return FileResponse(p, filename=f["name"], media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.delete("/files/{fid}")
def delete(fid: str, request: Request):
    hit = store.delete(fid)
    if not hit:
        raise HTTPException(404, "File not found")
    service.clear_cache()
    activity.record("lodha", "delete", f"Deleted Lodha stock file {hit['name']} ({hit['date']})", user=auth.current_user(request))
    return dict(ok=True, dates=store.dates())
