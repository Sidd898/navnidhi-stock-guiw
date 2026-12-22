"""HTTP API of the in-app Excel editor (app/sheets.py)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import auth, sheets

router = APIRouter(prefix="/api/sheets", tags=["sheets"])


def _wrap(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except sheets.SheetError as exc:
        raise HTTPException(exc.status, detail=dict(message=str(exc), **exc.extra) if exc.extra else str(exc)) from None


@router.get("")
async def list_workbooks():
    return dict(workbooks=await run_in_threadpool(_wrap, sheets.workbooks))


@router.get("/coil/{key}")
async def coil(key: str):
    return await run_in_threadpool(_wrap, sheets.coil_row, key)


@router.get("/{code}/meta")
async def meta(code: str, sheet: str = ""):
    return await run_in_threadpool(_wrap, sheets.sheet_meta, code, sheet)


@router.get("/{code}/rows")
async def rows(code: str, sheet: str, start: int = 1, count: int = 200):
    return await run_in_threadpool(_wrap, sheets.rows, code, sheet, start, count)


@router.get("/{code}/find")
async def find(code: str, sheet: str, q: str):
    return dict(matches=await run_in_threadpool(_wrap, sheets.find, code, sheet, q))


@router.get("/{code}/history")
async def history(code: str, limit: int = 100):
    return dict(edits=await run_in_threadpool(_wrap, sheets.history, code, min(max(limit, 1), 500)))


@router.get("/{code}/download")
async def download(code: str):
    p = await run_in_threadpool(_wrap, sheets._path_of, code)
    from datetime import date

    from . import workspace
    return FileResponse(p, filename=workspace.dated_name(p.name, date.fromisoformat(workspace.require()["day"])),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


class Change(BaseModel):
    ref: str
    input: str | None = ""
    old: str | None = None


class SaveBody(BaseModel):
    sheet: str
    changes: list[Change] = Field(default_factory=list)
    force: bool = False


@router.post("/{code}/cells")
async def save(code: str, body: SaveBody, request: Request):
    user = auth.current_user(request)
    try:
        return await run_in_threadpool(sheets.apply_changes, code, body.sheet, [c.model_dump() for c in body.changes], user, body.force)
    except sheets.SheetError as exc:
        return JSONResponse(status_code=exc.status, content=dict(detail=str(exc), **exc.extra))


class FilterBody(BaseModel):
    sheet: str
    start: int = 2
    filters: list[dict] = Field(default_factory=list)
    values_for: str | None = None


@router.post("/{code}/filter")
async def filter_rows(code: str, body: FilterBody):
    return await run_in_threadpool(_wrap, sheets.filter_rows, code, body.sheet, body.start, body.filters[:40], body.values_for)


class DeleteBody(BaseModel):
    sheet: str
    rows: list[int]


@router.post("/{code}/delete-rows")
async def delete_rows(code: str, body: DeleteBody, request: Request):
    user = auth.current_user(request)
    try:
        return await run_in_threadpool(sheets.delete_rows, code, body.sheet, body.rows, user)
    except sheets.SheetError as exc:
        return JSONResponse(status_code=exc.status, content=dict(detail=str(exc), **exc.extra))
