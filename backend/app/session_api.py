"""Work-session endpoints: today's session, start fresh, copy the previous session, end-of-day downloads."""
from __future__ import annotations

from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse, Response

from . import activity, auth, workspace

router = APIRouter()


def _user(request: Request) -> dict:
    return auth.current_user(request)


def _attach(name: str) -> dict:
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"}


def _view(user: dict, s: dict) -> dict:
    out = workspace.public(s)
    srcs = workspace.copy_sources(user)
    own = [x for x in srcs if x["user_id"] == user["id"]]
    out["copy_default"] = own[0] if own else None
    out["copy_sources"] = srcs[:20]
    out["files_today"] = [dict(code=f["code"], file=f["file"], name=workspace.dated_name(f["file"], date.fromisoformat(s["day"])),
                               size=f["size"], modified=f["modified"], writes=f["writes"], last_write=f["last_write"])
                          for f in workspace.live_files(s["id"])]
    out["today"] = workspace.today().isoformat()
    out["keep_days"] = workspace.keep_days()
    return out


@router.get("/api/session")
def current(request: Request):
    user = _user(request)
    s = request.state.session
    workspace.touch(s["id"])
    return _view(user, workspace.get(s["id"]) or s)


@router.post("/api/session/new")
def start_new(request: Request):
    """Close the current session and begin an empty one for today."""
    user = _user(request)
    old = request.state.session
    s = workspace.start_new(user)
    activity.record("session", "session_start", f"Started a fresh work session for {s['day']}", user=user,
                    entity="session", entity_id=s["id"], details=dict(previous=old["id"]))
    return _view(user, workspace.get(s["id"]))


@router.post("/api/session/copy")
def copy_previous(request: Request, payload: dict = Body(default={})):
    """Today's session continues from an earlier one: every upload, entry and workbook change is copied."""
    user = _user(request)
    try:
        res = workspace.copy_into_today(user, payload.get("source_id") or None)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    src = res["source"]
    who = "" if src["user_id"] == user["id"] else f" of {src.get('username')}"
    st = src.get("stats") or {}
    activity.record("session", "session_copy",
                    f"Copied the session of {src['day']}{who} into today's session "
                    f"({st.get('files', 0)} files, {st.get('changes', 0)} entries / edits)",
                    user=user, entity="session", entity_id=res["session"]["id"],
                    details=dict(source=src["id"], replaced=res.get("replaced")))
    return _view(user, workspace.get(res["session"]["id"]))


@router.get("/api/session/download")
def download_all(request: Request):
    """All updated workbooks of the current session as one zip, named with the session date."""
    user = _user(request)
    s = request.state.session
    data, names = workspace.zip_live(s["id"])
    if not names:
        raise HTTPException(404, "No workbooks in this session yet — upload the stock files first")
    activity.record("files", "download_all", f"Downloaded all {len(names)} updated workbooks of the session ({s['day']})",
                    user=user, entity="session", entity_id=s["id"], details=dict(files=names))
    day = date.fromisoformat(s["day"])
    return Response(data, media_type="application/zip", headers=_attach(f"Navnidhi stock files {day:%d.%m.%Y}.zip"))


@router.get("/api/session/files/{code}/download")
def download_one(request: Request, code: str):
    s = request.state.session
    f = next((x for x in workspace.live_files(s["id"]) if x["code"] == code), None)
    if not f:
        raise HTTPException(404, "Workbook not found in this session")
    name = workspace.dated_name(f["file"], date.fromisoformat(s["day"]))
    activity.record("files", "download", f"Downloaded updated workbook {name}", customer=None if code.startswith("_") else code,
                    entity="session", entity_id=s["id"])
    return FileResponse(f["path"], filename=name)


@router.get("/api/sessions")
def sessions(request: Request, everyone: bool = False):
    user = _user(request)
    allowed = everyone and auth.can(user, "sessions.all")
    return dict(sessions=workspace.list_for(user, everyone=allowed, limit=120), current=request.state.session["id"],
                everyone=allowed, keep_days=workspace.keep_days())


def _own_or_admin(user: dict, sid: str) -> dict:
    s = workspace.get(sid)
    if not s:
        raise HTTPException(404, "Session not found")
    if s["user_id"] != user["id"] and not auth.can(user, "sessions.all"):
        raise HTTPException(403, "That session belongs to another user")
    if s["status"] in ("archived", "discarded"):
        raise HTTPException(410, "The files of this session were removed (older than the keep period)")
    return s


@router.get("/api/sessions/{sid}/download")
def download_session(request: Request, sid: str):
    user = _user(request)
    s = _own_or_admin(user, sid)
    data, names = workspace.zip_live(sid)
    if not names:
        raise HTTPException(404, "This session has no workbooks")
    activity.record("files", "download_all", f"Downloaded the workbooks of the session of {s['day']} ({s['username']})",
                    user=user, entity="session", entity_id=sid, details=dict(files=names))
    return Response(data, media_type="application/zip",
                    headers=_attach(f"Navnidhi stock files {date.fromisoformat(s['day']):%d.%m.%Y} {s['username']}.zip"))


@router.delete("/api/sessions/{sid}")
def delete_session(request: Request, sid: str):
    user = _user(request)
    try:
        s = workspace.get(sid)
        workspace.delete(sid)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except PermissionError as exc:
        raise HTTPException(400, str(exc)) from None
    activity.record("session", "session_delete", f"Deleted the data of the session of {s['day']} ({s['username']})",
                    user=user, entity="session", entity_id=sid)
    return dict(deleted=sid)
