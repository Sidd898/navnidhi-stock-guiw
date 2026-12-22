"""Coil-name fix (Reconciliation): preview, then write the accepted renames."""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from . import auth, coilnames
from .sheets import SheetError
from .rm.workbook import WorkbookError

router = APIRouter(prefix="/api/coil-names", tags=["coil names"])


def _wrap(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except coilnames.FixError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    except (SheetError, WorkbookError) as exc:
        raise HTTPException(getattr(exc, "status", 400), str(exc)) from None


@router.get("")
async def summary():
    """Customers whose FG sheet / processing file write coil names differently from the RM sheet."""
    return await run_in_threadpool(_wrap, coilnames.plan)


@router.get("/{code}/preview")
async def preview(code: str):
    """Every rename the fix would make for one customer — nothing is written."""
    return await run_in_threadpool(_wrap, coilnames.plan, code)


@router.post("/{code}/apply")
async def apply(code: str, request: Request, payload: dict = Body(...)):
    user = auth.current_user(request)
    return await run_in_threadpool(_wrap, coilnames.apply, code, payload.get("keys") or [], user)
