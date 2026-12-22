"""HTTP API of customer stock statements (app/statement.py)."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import activity, auth, statement

router = APIRouter(prefix="/api/statement", tags=["statement"])
FILTER_KEYS = ("grade", "party", "thick", "width", "q", "fg_only", "fg_exclude", "fg_cond")


def parse_columns(text: str) -> dict:
    """'rm:coil,grade,rm|fg:coil,qty' → {'rm': ['coil', 'grade', 'rm'], 'fg': ['coil', 'qty']}"""
    out = {}
    for part in (text or "").split("|"):
        sec, _, keys = part.partition(":")
        if sec.strip() in statement.SECTIONS and keys.strip():
            out[sec.strip()] = [k.strip() for k in keys.split(",") if k.strip()]
    return out


def _wrap(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except statement.StatementError as exc:
        raise HTTPException(exc.status, str(exc)) from None


@router.get("/options")
async def options():
    return await run_in_threadpool(_wrap, statement.options)


class PreviewBody(BaseModel):
    customer: str
    sections: list[str] = Field(default_factory=lambda: list(statement.ORDER))
    filters: dict = Field(default_factory=dict)
    columns: dict = Field(default_factory=dict)
    fg_groups: bool = True


@router.post("/preview")
async def preview(body: PreviewBody):
    flt = {k: v for k, v in (body.filters or {}).items() if k in FILTER_KEYS}
    cols = {k: v for k, v in (body.columns or {}).items() if isinstance(v, list)}
    return await run_in_threadpool(_wrap, statement.build, body.customer, body.sections, flt, cols, body.fg_groups)


@router.get("/download")
async def download(request: Request, customer: str, sections: str = "rm,wip,fg,scrap", format: str = "pdf",  # noqa: A002
                   grade: str = "", party: str = "", thick: str = "", width: str = "", q: str = "", source: str = "statement",
                   fg_only: str = "", fg_exclude: str = "", fg_cond: str = "", columns: str = "", fg_groups: str = "1"):
    fmt = format.lower()
    if fmt not in ("pdf", "xlsx"):
        raise HTTPException(422, "format must be pdf or xlsx")
    secs = [s.strip() for s in sections.split(",") if s.strip() in statement.SECTIONS]
    flt = dict(grade=grade, party=party, thick=thick, width=width, q=q, fg_only=fg_only, fg_exclude=fg_exclude, fg_cond=fg_cond)
    st = await run_in_threadpool(_wrap, statement.build, customer, secs, flt, parse_columns(columns), fg_groups not in ("0", "false", "no"))
    data = await run_in_threadpool(statement.to_pdf if fmt == "pdf" else statement.to_excel, st)
    name = f"{st['filename']}.{fmt}"
    what = ", ".join(statement.SECTIONS[s].split(" (")[0] for s in st["sections"])
    activity.record("statement", "download" if source != "assistant" else "assistant_export",
                    f"Downloaded {fmt.upper()} {'statement' if len(st['sections']) > 1 else 'sheet'} for {st['customer']['name']}: {what}"
                    + (f" ({st['filters_text']})" if st.get("filters_text") else "") + (" · from the AI assistant" if source == "assistant" else ""),
                    customer=st["customer"]["code"], entity="statement", entity_id=name,
                    details=dict(sections=st["sections"], filters=st["filters"], format=fmt, total_stock=st["total_stock"],
                                 columns={k: [c[0] for c in b["columns"]] for k, b in st["blocks"].items()}))
    media = "application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(data, media_type=media, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
                                                     "Cache-Control": "no-store"})


@router.get("/letterhead")
async def get_letterhead():
    return statement.letterhead()


@router.put("/letterhead")
async def put_letterhead(body: dict, request: Request):
    out = await run_in_threadpool(_wrap, statement.save_letterhead, body)
    activity.record("admin", "letterhead", f"Updated the statement letterhead ({out['name']})", user=auth.current_user(request))
    return out
