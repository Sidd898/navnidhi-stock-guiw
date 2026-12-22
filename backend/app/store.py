"""File-system snapshot store (uploads + parsed JSON + manifest) of the active work session.

Folder: backend/data/sessions/<session id>/{uploads, parsed, manifest.json}
"""
from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime

from . import persist, workspace

_lock = threading.Lock()


def upload_dir():
    return workspace.data_dir() / "uploads"


def parsed_dir():
    return workspace.data_dir() / "parsed"


def manifest_path():
    return workspace.data_dir() / "manifest.json"


def _ensure():
    upload_dir().mkdir(parents=True, exist_ok=True)
    parsed_dir().mkdir(parents=True, exist_ok=True)


def _read() -> dict:
    _ensure()
    mp = manifest_path()
    if mp.exists():
        return json.loads(mp.read_text(encoding="utf-8"))
    return {"version": 0, "files": {}}


def _write(m: dict):
    m["version"] = m.get("version", 0) + 1
    mp = manifest_path()
    tmp = mp.with_suffix(".tmp")
    tmp.write_text(json.dumps(m, indent=1), encoding="utf-8")
    tmp.replace(mp)


def bump_version():
    """Invalidate cached dashboards (e.g. after a workbook was edited in the Excel editor)."""
    with _lock:
        _write(_read())
    try:
        from . import persist
        sess = workspace.current()
        if sess:
            persist.schedule_sync(sess["id"], delay=5.0)
    except Exception:  # noqa: BLE001
        pass


def version() -> int:
    return _read().get("version", 0)


def list_files() -> list[dict]:
    return sorted(_read()["files"].values(), key=lambda f: (f["date"], f["kind"] != "processing", f["customer_code"] or ""))


def files_for_date(d: str) -> list[dict]:
    return [f for f in list_files() if f["date"] == d]


def save(filename: str, content: bytes, meta: dict, parsed: dict) -> tuple[dict, dict | None]:
    """Persist upload; replaces an existing file for the same (date, kind, customer)."""
    with _lock:
        m = _read()
        replaced = None
        for fid, f in list(m["files"].items()):
            if f["date"] == meta["date"] and f["kind"] == meta["kind"] and f["customer_code"] == meta["customer_code"]:
                replaced = f
                _delete_files(f)
                del m["files"][fid]
        fid = uuid.uuid4().hex[:12]
        safe = re.sub(r"[^A-Za-z0-9._ -]", "_", filename)
        day_dir = upload_dir() / meta["date"]
        day_dir.mkdir(parents=True, exist_ok=True)
        (day_dir / f"{fid}__{safe}").write_bytes(content)
        (parsed_dir() / f"{fid}.json").write_text(json.dumps(parsed), encoding="utf-8")
        rec = dict(id=fid, filename=filename, stored=f"{meta['date']}/{fid}__{safe}", size=len(content),
                   uploaded_at=datetime.now().isoformat(timespec="seconds"), **meta,
                   stats=parsed.get("stats", {}), warnings=parsed.get("warnings", []),
                   sheets=parsed.get("sheets"), calc_date=parsed.get("calc_date"))
        m["files"][fid] = rec
        _write(m)
        sid = workspace.require()["id"]
        if replaced:
            persist.delete_backups(sid, persist.relpaths_for_stored(replaced["stored"], replaced["id"]))
        # Persist this uploaded workbook + parsed snapshot into PostgreSQL BEFORE reporting success,
        # so it survives a Render sleep/restart even minutes after the upload.
        persist.backup_file_sync(sid)
        return rec, replaced


def _delete_files(f: dict):
    (parsed_dir() / f"{f['id']}.json").unlink(missing_ok=True)
    (parsed_dir() / f"{f['id']}.live.json").unlink(missing_ok=True)
    (upload_dir() / f["stored"]).unlink(missing_ok=True)


def delete(fid: str) -> bool:
    with _lock:
        m = _read()
        f = m["files"].pop(fid, None)
        if not f:
            return False
        _delete_files(f)
        _write(m)
        sid = workspace.require()["id"]
        persist.delete_backups(sid, persist.relpaths_for_stored(f["stored"], fid))
        persist.sync_session_to_db(sid)   # refresh manifest.json backup so deleted file is never listed again
        return True


def get(fid: str) -> dict | None:
    return _read()["files"].get(fid)


def load_parsed(fid: str, original: bool = False) -> dict:
    """Parsed content of an uploaded file. After a free edit in the Excel editor the live workbook is parsed
    again (<id>.live.json) and that version is used instead, unless original=True."""
    if not original:
        live = parsed_dir() / f"{fid}.live.json"
        if live.exists():
            return json.loads(live.read_text(encoding="utf-8"))
    return json.loads((parsed_dir() / f"{fid}.json").read_text(encoding="utf-8"))


def save_live_parsed(fid: str, parsed: dict):
    p = parsed_dir() / f"{fid}.live.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(parsed), encoding="utf-8")
    tmp.replace(p)


def original_path(f: dict):
    return upload_dir() / f["stored"]


def upgrade_parsed() -> int:
    """Re-read uploads whose parsed JSON comes from an older parser (new fields such as the FG PROCESS column).
    Runs in the background when a session is first used after a server start; returns the number of files re-read."""
    from .parsers import PARSER_VERSION, ParseError, parse_customer, parse_processing
    files = list(_read()["files"].values())
    live_dir = workspace.data_dir() / "rm_workbooks"
    try:
        live_man = json.loads((live_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        live_man = {}
    by_source = {m.get("source_id"): (code, m) for code, m in live_man.items()}
    done = 0
    for f in files:
        parse = parse_processing if f["kind"] == "processing" else parse_customer
        targets = [(parsed_dir() / f"{f['id']}.json", original_path(f))]
        hit = by_source.get(f["id"])
        if hit and hit[1].get("file"):
            targets.append((parsed_dir() / f"{f['id']}.live.json", live_dir / hit[0] / hit[1]["file"]))
        for out, src in targets:
            try:
                if not out.exists() or not src.exists():
                    continue
                if (json.loads(out.read_text(encoding="utf-8")).get("pv") or 1) >= PARSER_VERSION:
                    continue
                parsed = parse(src.read_bytes())
                tmp = out.with_suffix(".tmp")
                tmp.write_text(json.dumps(parsed), encoding="utf-8")
                tmp.replace(out)
                done += 1
            except (OSError, ValueError, ParseError):
                continue
    if done:
        bump_version()
    return done
