"""Work orders straight from an email: "Show" (read the work order like Excel) and "Add to processing".

Add to processing runs exactly the same steps as uploading the file by hand in Processing Entry:
  processing.preview_upload()  -> the same checks (coil in the RM register, stock, duplicates, dates…)
  processing.post()            -> the file is saved with the session's work orders, rows are appended to the
                                  processing file and the customer RM sheet gets RM / WIP / 'PLAN dd.mm.yyyy'.
Nothing is posted when a check fails; warnings must be confirmed first (like the tick box in Processing Entry).
"""
from __future__ import annotations

import io
import json
from datetime import date, datetime

from fastapi import HTTPException

from .. import activity
from ..rm import db
from . import service

WO_KINDS = ("work_order", "work_order_doc")
MAX_ROWS, MAX_COLS = 80, 26


# ----------------------------------------------------------------------------------------------- helpers
def _att(att_id: int) -> dict:
    a = db.one("SELECT a.id, a.message_id, a.filename, a.kind, a.info, m.stock, m.subject FROM mail_attachments a "
               "JOIN mail_messages m ON m.id = a.message_id WHERE a.id=%s", (att_id,))
    if not a:
        raise HTTPException(404, "Attachment not found")
    return a


def is_lodha(a: dict) -> bool:
    """Lodha stock work orders are not posted to the job-work processing file."""
    return a.get("kind") == "work_order_doc" or (a.get("stock") == "lodha" and a.get("kind") != "work_order")


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%d.%m.%Y") if (v.hour, v.minute, v.second) == (0, 0, 0) else v.strftime("%d.%m.%Y %H:%M")
    if isinstance(v, date):
        return v.strftime("%d.%m.%Y")
    if isinstance(v, float):
        if v.is_integer():
            return str(int(v))
        return f"{v:.3f}".rstrip("0").rstrip(".")
    return str(v).strip()


def posted_map(keys: list[str]) -> dict[str, dict]:
    """wo_key -> posted work order of the active session (empty when there is no open session)."""
    keys = [k for k in dict.fromkeys(keys) if k]
    if not keys:
        return {}
    try:
        rows = db.all_("SELECT id, wo_key, created_at FROM work_orders WHERE status='posted' AND wo_key = ANY(%s)", (keys,))
    except Exception:  # noqa: BLE001 — no work session / table yet
        return {}
    return {r["wo_key"]: {"id": r["id"], "at": r["created_at"].isoformat() if r["created_at"] else None} for r in rows}


def list_work_orders(rows: list[dict]) -> None:
    """Give every list row its work-order file (from the mail itself or, in a conversation, the latest one in it)."""
    if not rows:
        return
    ids = {r["id"] for r in rows}
    for r in rows:
        ids.update(r.get("thread_ids") or [])
    found: dict[int, dict] = {}
    for a in db.all_("SELECT a.id, a.message_id, a.filename, a.kind, a.info->>'wo_key' AS wo_key FROM mail_attachments a "
                     "JOIN mail_messages m ON m.id=a.message_id WHERE a.message_id = ANY(%s) AND a.kind = ANY(%s) "
                     "AND NOT a.inline ORDER BY m.sent_at DESC, a.part_no", (list(ids), list(WO_KINDS))):
        found.setdefault(a["message_id"], a)
    picks = {}
    for r in rows:
        cands = [r["id"]] + list(reversed(r.get("thread_ids") or []))
        a = next((found[i] for i in cands if i in found), None)
        if a:
            picks[r["id"]] = a
    posted = posted_map([a["wo_key"] for a in picks.values()])
    for r in rows:
        a = picks.get(r["id"])
        if not a:
            continue
        lodha = a["kind"] == "work_order_doc" or (r.get("stock") == "lodha" and a["kind"] != "work_order")
        r["wo"] = {"att_id": a["id"], "message_id": a["message_id"], "filename": a["filename"], "kind": a["kind"],
                   "wo_key": a["wo_key"], "lodha": lodha, "posted": posted.get(a["wo_key"])}


# ----------------------------------------------------------------------------------------------- Show
def sheet_view(att_id: int) -> dict:
    """The work order as a grid (the COIL sheet, or the first real worksheet) — like opening it in Excel."""
    a = _att(att_id)
    content, name = _content(att_id)
    if not name.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(415, "Only .xlsx work orders can be shown here — download the file instead")
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, f"{name} could not be opened: {exc}") from exc
    try:
        sheets = [ws for ws in wb.worksheets if hasattr(ws, "iter_rows")]   # Lodha files start with a chart sheet
        if not sheets:
            raise HTTPException(422, f"{name} has no worksheet")
        ws = next((s for s in sheets if s.title.strip().upper() == "COIL"), sheets[0])
        grid = []
        for row in ws.iter_rows(min_row=1, max_row=MAX_ROWS + 40, max_col=MAX_COLS, values_only=True):
            grid.append([_fmt(v) for v in row])
    finally:
        wb.close()
    while grid and not any(grid[-1]):
        grid.pop()
    # drop leading blank rows (keep the row numbers), trailing blank columns
    first = next((i for i, r in enumerate(grid) if any(r)), 0)
    width = max((max((j + 1 for j, v in enumerate(r) if v), default=0) for r in grid), default=0)
    rows = [{"n": first + i + 1, "cells": (r + [""] * width)[:width]} for i, r in enumerate(grid[first:first + MAX_ROWS])]
    info = a["info"] or {}
    if isinstance(info, str):
        info = json.loads(info)
    return {"attachment_id": att_id, "message_id": a["message_id"], "filename": name, "sheet": ws.title,
            "sheets": [s.title for s in sheets], "rows": rows, "cols": width, "more": len(grid) - first > MAX_ROWS,
            "kind": a["kind"], "lodha": is_lodha(a), "wo_key": info.get("wo_key") or (info.get("scan") or {}).get("wo_no"),
            "label": info.get("label"), "posted": posted_map([info.get("wo_key")]).get(info.get("wo_key"))}


# ----------------------------------------------------------------------------------------------- Add to processing
def _warn_count(pv: dict) -> int:
    return len(pv.get("warnings") or []) + sum(len(c.get("warnings") or []) for c in pv.get("coils") or [])


def add_to_processing(att_id: int, user: dict, confirm: bool = False) -> dict:
    a = _att(att_id)
    if a["kind"] not in WO_KINDS:
        raise HTTPException(422, f"{a['filename']} is not a work order")
    if is_lodha(a):
        raise HTTPException(409, "This is a Lodha stock work order. It is not added to the job-work processing file — "
                                 "Lodha processing comes from the Lodha stock files (Lodha dashboard → Upload).")
    from ..rm import processing
    content, name = _content(att_id)
    pv = processing.preview_upload(content, name)          # same checks as a manual upload
    key = (pv.get("wo") or {}).get("wo_key") or name
    if not pv.get("ok"):
        activity.record("processing", "preview", f"Work order {key} from an email could not be added to processing",
                        user=user, details=dict(file=name, attachment=att_id, errors=(pv.get("errors") or [])[:8]))
        return {"status": "blocked", "preview": pv}
    if _warn_count(pv) and not confirm:
        return {"status": "check", "preview": pv}
    res = processing.post(pv["token"], user, {})            # same posting as Processing Entry → Post work order
    w = res.get("work_order") or {}
    ex = res.get("excel") or {}
    info = a["info"] or {}
    if isinstance(info, str):
        info = json.loads(info)
    info["posted"] = {"work_order_id": w.get("id"), "wo_key": w.get("wo_key"), "at": datetime.now().isoformat(timespec="seconds"),
                      "by": user.get("username")}
    db.one("UPDATE mail_attachments SET info=%s::jsonb WHERE id=%s RETURNING id", (json.dumps(info, default=str), att_id))
    proc = ex.get("processing") or {}
    activity.record("processing", "post", f"Added work order {w.get('wo_key') or key} to processing from an email · "
                    f"{proc.get('count', 0)} line(s) in {proc.get('file', 'the processing file')}", user=user,
                    entity="work_order", entity_id=w.get("id"),
                    details=dict(file=name, attachment=att_id, message=a["message_id"], confirmed_warnings=_warn_count(pv)))
    return {"status": "posted", "result": res, "warnings": _warn_count(pv)}


# ----------------------------------------------------------------------------------------------- queue (bulk add)
_BYTES: dict[int, tuple[float, bytes, str]] = {}      # att_id -> (time, content, filename) — WO files are small
_BYTES_MAX = 80


def _content(att_id: int) -> tuple[bytes, str]:
    import time
    hit = _BYTES.get(att_id)
    if hit and time.time() - hit[0] < 1800:
        return hit[1], hit[2]
    content, name, _ = service.attachment(att_id)
    if len(content) < 3 * 1024 * 1024:
        if len(_BYTES) >= _BYTES_MAX:
            _BYTES.pop(min(_BYTES, key=lambda k: _BYTES[k][0]), None)
        _BYTES[att_id] = (time.time(), content, name)
    return content, name


def queue(days: int = 120, show: str = "open") -> dict:
    """Job-work work orders that arrived by email, newest version of each WO only.

    show: open (not posted, not dismissed) · done (posted) · dismissed · all
    """
    acc = service._account(service._cfg(require=False))
    rows = db.all_(
        "SELECT a.id AS att_id, a.message_id, a.filename, a.kind, a.info, m.subject, m.from_name, m.from_addr, m.sent_at, "
        "m.customer_code, m.stock, m.seen FROM mail_attachments a JOIN mail_messages m ON m.id=a.message_id "
        "WHERE m.account=%s AND a.kind = ANY(%s) AND NOT a.inline AND m.box NOT IN ('trash','spam','drafts') "
        "AND m.sent_at > now() - make_interval(days => %s) ORDER BY m.sent_at DESC, a.id DESC",
        (acc, list(WO_KINDS), max(1, min(int(days), 3650))))
    seen_key: dict[str, dict] = {}
    items, lodha = [], 0
    for r in rows:
        info = r["info"] or {}
        if r["kind"] == "work_order_doc" or (r["stock"] == "lodha" and r["kind"] != "work_order"):
            lodha += 1
            continue
        key = info.get("wo_key") or (info.get("scan") or {}).get("wo_no") or r["filename"]
        if key in seen_key:                      # an older copy / earlier revision of the same WO
            seen_key[key]["versions"] += 1
            continue
        it = {"att_id": r["att_id"], "message_id": r["message_id"], "filename": r["filename"], "wo_key": key,
              "subject": r["subject"], "from": r["from_name"] or r["from_addr"], "sent_at": r["sent_at"].isoformat() if r["sent_at"] else None,
              "customer_code": r["customer_code"] or info.get("customer"), "seen": r["seen"], "versions": 1,
              "dismissed": bool(info.get("queue_dismissed")), "kind": r["kind"], "lodha": False}
        seen_key[key] = it
        items.append(it)
    posted = posted_map([i["wo_key"] for i in items])
    for i in items:
        i["posted"] = posted.get(i["wo_key"])
    counts = {"open": sum(1 for i in items if not i["posted"] and not i["dismissed"]),
              "done": sum(1 for i in items if i["posted"]), "dismissed": sum(1 for i in items if i["dismissed"] and not i["posted"])}
    pick = {"open": lambda i: not i["posted"] and not i["dismissed"], "done": lambda i: bool(i["posted"]),
            "dismissed": lambda i: i["dismissed"] and not i["posted"], "all": lambda i: True}.get(show) or (lambda i: True)
    return {"items": [i for i in items if pick(i)], "counts": counts, "lodha_skipped": lodha, "days": days}


def open_count() -> int:
    try:
        return queue(show="open")["counts"]["open"]
    except Exception:  # noqa: BLE001
        return 0


def _summary(pv: dict) -> dict:
    w = pv.get("wo") or {}
    warns = list(pv.get("warnings") or []) + [f"{c['coil']}: {t}" for c in pv.get("coils") or [] for t in c.get("warnings") or []]
    errs = list(pv.get("errors") or [])
    return {"status": "blocked" if errs or not pv.get("ok") else ("check" if warns else "ready"),
            "errors": errs[:12], "warnings": warns[:20], "customer_code": pv.get("customer_code") or w.get("customer"),
            "party": pv.get("party"), "wo_key": w.get("wo_key"), "wo_date": w.get("wo_date"), "totals": pv.get("totals"),
            "coils": [{"coil": c.get("coil"), "register": (c.get("register") or {}).get("coil_no"), "take_rm": c.get("take_rm"),
                       "wip": c.get("outputs_total"), "lines": len(c.get("lines") or []), "ok": not c.get("errors")} for c in pv.get("coils") or []],
            "processing_file": (pv.get("processing_file") or {}).get("filename")}


def check(att_ids: list[int]) -> dict:
    """Run Processing Entry's checks for each work order (nothing is posted)."""
    from ..rm import processing
    out = {}
    for att_id in list(dict.fromkeys(int(x) for x in att_ids))[:60]:
        try:
            a = _att(att_id)
            if is_lodha(a):
                out[att_id] = {"status": "lodha", "errors": [], "warnings": []}
                continue
            content, name = _content(att_id)
            out[att_id] = _summary(processing.preview_upload(content, name))
        except HTTPException as exc:
            out[att_id] = {"status": "blocked", "errors": [str(exc.detail)], "warnings": []}
        except Exception as exc:  # noqa: BLE001
            service.log.exception("work-order check failed for attachment %s", att_id)
            out[att_id] = {"status": "blocked", "errors": [f"Could not read the work order: {exc}"], "warnings": []}
    return {"results": out}


def bulk_add(att_ids: list[int], user: dict, confirm_warnings: bool = False) -> dict:
    """Add several work orders one after another (each sees the stock left by the previous one)."""
    results = []
    for att_id in list(dict.fromkeys(int(x) for x in att_ids))[:40]:
        try:
            r = add_to_processing(att_id, user, confirm_warnings)
            if r["status"] == "posted":
                res = r["result"]
                p = (res.get("excel") or {}).get("processing") or {}
                results.append({"att_id": att_id, "status": "posted", "work_order": res.get("work_order"),
                                "lines": p.get("count"), "rows": p.get("rows"), "file": p.get("file")})
            else:
                results.append({"att_id": att_id, **_summary(r["preview"])})
        except HTTPException as exc:
            d = exc.detail
            msg = d.get("errors", [d.get("message")])[0] if isinstance(d, dict) else str(d)
            results.append({"att_id": att_id, "status": "blocked", "errors": [msg], "warnings": []})
        except Exception as exc:  # noqa: BLE001
            service.log.exception("bulk add failed for attachment %s", att_id)
            results.append({"att_id": att_id, "status": "blocked", "errors": [str(exc)], "warnings": []})
    n = {s: sum(1 for x in results if x["status"] == s) for s in ("posted", "check", "blocked")}
    if len(results) > 1:
        activity.record("processing", "bulk_post", f"Work order queue: {n['posted']} added to processing, "
                        f"{n['check']} need checking, {n['blocked']} blocked", user=user,
                        details=dict(results=[{k: x.get(k) for k in ("att_id", "status")} for x in results]))
    return {"results": results, "counts": n}


def dismiss(att_id: int, on: bool, user: dict) -> dict:
    a = _att(att_id)
    info = a["info"] or {}
    if on:
        info["queue_dismissed"] = {"by": user.get("username"), "at": datetime.now().isoformat(timespec="seconds")}
    else:
        info.pop("queue_dismissed", None)
    db.one("UPDATE mail_attachments SET info=%s::jsonb WHERE id=%s RETURNING id", (json.dumps(info, default=str), att_id))
    return {"ok": True, "att_id": att_id, "dismissed": on}
