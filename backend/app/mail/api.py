"""/api/mail — company mailbox."""
from __future__ import annotations

import json
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from .. import activity
from ..rm import auth
from ..rm.api import user_dep
from . import actions, brain, classify, prefs, service, settings

router = APIRouter(prefix="/api/mail", tags=["mail"])
MAX_UPLOAD = 20 * 1024 * 1024


@router.get("/status")
def mail_status(user=Depends(user_dep)):
    out = service.status()
    p = prefs.load()
    out["categories"] = [{"id": k, "label": v} for k, v in classify.CATEGORIES.items()]
    out["prefs"] = p
    out["rights"] = prefs.rights(user, p)
    out["actions"] = actions.state()
    return out


@router.get("/prefs")
def mail_prefs(user=Depends(user_dep)):
    p = prefs.load()
    return {"prefs": p, "schema": prefs.schema(), "rights": prefs.rights(user, p)}


@router.put("/prefs")
def mail_prefs_save(body: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "settings.manage")
    r = prefs.save(body.get("prefs") if isinstance(body.get("prefs"), dict) else body)
    if r["changed"]:
        labels = {k: prefs.SPEC[k][4] for k in r["changed"]}
        activity.record("mail", "settings", "Changed email settings: " + "; ".join(
            f"{labels[k]}: {v['from']} → {v['to']}" if k != "signature" else "signature" for k, v in r["changed"].items())[:400],
            user=user, details=r["changed"])
    return r | {"rights": prefs.rights(user, r["prefs"])}


@router.get("/counts")
def mail_counts(user=Depends(user_dep)):
    return actions.counts(user)


@router.post("/messages/actions")
def mail_actions(body: dict = Body(...), user=Depends(user_dep)):
    """Gmail-style action on many emails: {ids: [...], action: archive|inbox|delete|trash|untrash|delete_forever|spam|
    not_spam|read|unread|star|unstar|important|not_important|label_add|label_remove, label?, threads?}"""
    return actions.act(body.get("ids") or [], str(body.get("action") or ""), user=user, label=body.get("label"),
                       threads=bool(body.get("threads")))


@router.post("/empty/{box}")
def mail_empty(box: str, user=Depends(user_dep)):
    return actions.empty(box, user=user)


@router.get("/drafts")
def mail_drafts(user=Depends(user_dep)):
    return {"items": actions.drafts(user)}


@router.get("/drafts/{did}")
def mail_draft_get(did: int, user=Depends(user_dep)):
    return actions.draft_get(did)


@router.post("/drafts")
def mail_draft_new(body: dict = Body(...), user=Depends(user_dep)):
    return actions.draft_save(body, user)


@router.put("/drafts/{did}")
def mail_draft_put(did: int, body: dict = Body(...), user=Depends(user_dep)):
    return actions.draft_save(body, user, did)


@router.delete("/drafts/{did}")
def mail_draft_del(did: int, user=Depends(user_dep)):
    return actions.draft_delete(did)


@router.get("/insights")
def mail_insights(days: int = 30, customer: str | None = None, stock: str | None = None, user=Depends(user_dep)):
    return brain.insights(service._account(settings.load()), days, customer or None, stock or None)


@router.post("/messages/{mid}/summary")
def mail_summary(mid: int, refresh: bool = False, user=Depends(user_dep)):
    if not prefs.load()["ai_summary"]:
        raise HTTPException(409, "AI summaries are switched off in Email settings")
    m = service.message(mid)
    if m.get("ai_summary") and not refresh:
        try:
            return json.loads(m["ai_summary"]) | {"cached": True}
        except ValueError:
            pass
    out = brain.summary(m)
    from ..rm import db
    db.one("UPDATE mail_messages SET ai_summary=%s WHERE id=%s RETURNING id", (json.dumps(out, ensure_ascii=False), mid))
    activity.record("mail", "summary", f"AI summary of '{m['subject'][:80]}'", user=user, entity="mail", entity_id=mid)
    return out


@router.post("/test")
def mail_test(user=Depends(user_dep)):
    r = service.test_connection()
    activity.record("mail", "test", "Tested the mailbox connection: " + ("OK" if r["ok"] else "failed"), user=user,
                    details=dict(steps=r["steps"]))
    return r


@router.post("/sync")
def mail_sync(user=Depends(user_dep)):
    return service.sync("manual", user=user)


@router.post("/reclassify")
def mail_reclassify(user=Depends(user_dep)):
    r = service.reclassify(user=user)
    from ..rm import db
    db.one("UPDATE mail_messages SET extracted=NULL WHERE extracted IS NOT NULL RETURNING 1")
    r["extracted"] = service.backfill_extracted(5000)
    return r


@router.get("/messages")
def mail_messages(box: str = "inbox", q: str | None = None, unread: bool = False, customer: str | None = None,
                  category: str | None = None, folder: str | None = None, limit: int | None = None, offset: int = 0,
                  label: str | None = None, page: int | None = None, conversations: bool | None = None,
                  stock: str | None = None, user=Depends(user_dep)):
    return service.messages(box, q, unread, customer, category, folder, limit, offset, label=label,
                            conversations=conversations, page=page, stock=stock)


@router.post("/messages/{mid}/stock")
def mail_set_stock(mid: int, body: dict = Body(...), user=Depends(user_dep)):
    """File an email (and its conversation) under Lodha stock / Job work stock: {stock: "lodha" | "jobwork" | null}."""
    prefs.require(user, "label")
    return service.set_stock(mid, body.get("stock"), user=user, thread=body.get("thread", True) is not False)


@router.get("/messages/{mid}")
def mail_message(mid: int, mark_read: bool = True, user=Depends(user_dep)):
    return service.message(mid, mark_read=mark_read, user=user)


@router.patch("/messages/{mid}")
def mail_update(mid: int, payload: dict = Body(...), user=Depends(user_dep)):
    if payload.get("seen") is not None:
        actions.act([mid], "read" if payload["seen"] else "unread", user=user)
    if payload.get("flagged") is not None:
        actions.act([mid], "star" if payload["flagged"] else "unstar", user=user)
    if "customer_code" in payload or "category" in payload:
        prefs.require(user, "label")
        service.set_tags(mid, payload.get("customer_code", "__keep__"), payload.get("category"), user=user)
    return {"ok": True}


@router.get("/messages/{mid}/draft")
def mail_draft(mid: int, mode: str = "reply", user=Depends(user_dep)):
    if mode not in ("reply", "reply_all", "forward"):
        raise HTTPException(422, "mode must be reply, reply_all or forward")
    prefs.require(user, "forward" if mode == "forward" else "reply")
    return service.draft(mid, mode)


@router.post("/send")
async def mail_send(payload: str = Form(...), files: list[UploadFile] | None = File(None), user=Depends(user_dep)):
    try:
        data = json.loads(payload)
    except ValueError as exc:
        raise HTTPException(422, "Invalid payload") from exc
    p = prefs.load()
    mode = data.get("mode") or "new"
    prefs.require(user, {"reply": "reply", "reply_all": "reply", "forward": "forward"}.get(mode, "compose"), p)
    limit = p["max_attachment_mb"] * 1024 * 1024
    up = []
    for f in files or []:
        content = await f.read()
        if len(content) > limit:
            raise HTTPException(413, f"{f.filename} is larger than {p['max_attachment_mb']} MB (Email settings)")
        up.append((f.filename or "attachment", content, f.content_type or "application/octet-stream"))
    if sum(len(c) for _, c, _ in up) > limit:
        raise HTTPException(413, f"Attachments together are larger than {p['max_attachment_mb']} MB (Email settings)")
    r = service.send(data, up, user=user)
    if data.get("draft_id"):
        actions.draft_delete(int(data["draft_id"]))
    if data.get("archive") and data.get("reply_to_id") and prefs.can(user, "archive", p):
        try:
            actions.act([int(data["reply_to_id"])], "archive", user=user, threads=True)
            r["archived"] = True
        except HTTPException:
            pass
    return r


def _disposition(name: str, inline: bool) -> str:
    ascii_name = name.encode("ascii", "replace").decode().replace('"', "'")
    return f"{'inline' if inline else 'attachment'}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


@router.get("/attachments/{att_id}")
def mail_attachment(att_id: int, inline: bool = False, user=Depends(user_dep)):
    if not inline:
        prefs.require(user, "download")
    content, name, ctype = service.attachment(att_id)
    if not inline:
        activity.record("mail", "download", f"Downloaded email attachment {name}", user=user, entity="mail_attachment", entity_id=att_id)
    return Response(content, media_type=ctype or "application/octet-stream",
                    headers={"Content-Disposition": _disposition(name, inline), "Cache-Control": "private, max-age=3600"})


@router.post("/attachments/{att_id}/work-order")
def mail_att_work_order(att_id: int, user=Depends(user_dep)):
    """Open a work order attached to an email in Processing Entry (preview only — nothing is posted)."""
    auth.require(user, "rm.create")
    from ..rm import processing
    content, name, _ = service.attachment(att_id)
    if not name.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(415, "Only .xlsx work orders can be opened in Processing Entry")
    pv = processing.preview_upload(content, name)
    activity.record("processing", "preview", f"Checked work order {(pv.get('wo') or {}).get('wo_key') or name} from an email",
                    user=user, details=dict(file=name, ok=pv.get("ok"), errors=(pv.get("errors") or [])[:5], attachment=att_id))
    return {"previews": [pv]}


@router.get("/attachments/{att_id}/sheet")
def mail_att_sheet(att_id: int, user=Depends(user_dep)):
    """"Show": the work order as a grid, like opening it in Excel."""
    from . import wo_actions
    return wo_actions.sheet_view(att_id)


@router.post("/attachments/{att_id}/add-to-processing")
def mail_att_add_to_processing(att_id: int, payload: dict = Body(default={}), user=Depends(user_dep)):
    """Download the work order from the email and post it to processing — same checks and writes as a manual upload."""
    auth.require(user, "rm.create")
    from . import wo_actions
    return wo_actions.add_to_processing(att_id, user, bool((payload or {}).get("confirm")))


@router.get("/wo-queue")
def mail_wo_queue(days: int = 120, show: str = "open", user=Depends(user_dep)):
    """Work order queue: job-work work orders received by email (latest version of each)."""
    from . import wo_actions
    return wo_actions.queue(days, show)


@router.post("/wo-queue/check")
def mail_wo_queue_check(payload: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "rm.create")
    from . import wo_actions
    return wo_actions.check(payload.get("att_ids") or [])


@router.post("/wo-queue/add")
def mail_wo_queue_add(payload: dict = Body(...), user=Depends(user_dep)):
    auth.require(user, "rm.create")
    from . import wo_actions
    return wo_actions.bulk_add(payload.get("att_ids") or [], user, bool(payload.get("confirm_warnings")))


@router.post("/wo-queue/{att_id}/dismiss")
def mail_wo_queue_dismiss(att_id: int, payload: dict = Body(default={}), user=Depends(user_dep)):
    auth.require(user, "rm.create")
    from . import wo_actions
    return wo_actions.dismiss(att_id, bool((payload or {}).get("on", True)), user)


@router.get("/bill-queue")
def mail_bill_queue(days: int = 120, show: str = "open", user=Depends(user_dep)):
    """Job-work billing mails → dispatch entries to make (each opens Dispatch pre-filled; the user posts)."""
    from . import bill_actions
    return bill_actions.queue(days, show)


@router.get("/messages/{mid}/billing-dispatch")
def mail_bill_view(mid: int, user=Depends(user_dep)):
    """The billing table in this email matched to the customer's pending FG rows (nothing is posted)."""
    from . import bill_actions
    return bill_actions.view(mid)


@router.post("/bill-queue/{mid}/dismiss")
def mail_bill_dismiss(mid: int, payload: dict = Body(default={}), user=Depends(user_dep)):
    auth.require(user, "rm.create")
    from . import bill_actions
    return bill_actions.dismiss(mid, bool((payload or {}).get("on", True)), user)


@router.post("/attachments/{att_id}/billing")
def mail_att_billing(att_id: int, user=Depends(user_dep)):
    """Use a BILLING DETAILS workbook attached to an email as the Dispatch billing tables."""
    auth.require(user, "rm.create")
    from ..rm import billing
    content, name, _ = service.attachment(att_id)
    m = billing.store(content, name)
    activity.record("dispatch", "billing_upload", f"Loaded billing details {name} from an email · {m['tables']} billing tables "
                    f"({', '.join(m['sheets'])})", user=user, details=m)
    return m


@router.get("/customers")
def mail_customers(user=Depends(user_dep)):
    return service.customers_summary()


@router.get("/settings")
def mail_settings(user=Depends(user_dep)):
    return settings.public()


@router.post("/connect")
def mail_connect(body: dict = Body(...), user=Depends(user_dep)):
    """Connect the mailbox from the app: test the address + (app) password first, save to .env only if sign-in works."""
    address = str(body.get("address") or "").strip()
    if "@" not in address:
        raise HTTPException(422, "Enter the full email address, e.g. office@gmail.com")
    password = str(body.get("password") or "")
    keep = not password.strip()
    if keep:                                          # re-test / change server with the saved password
        password = settings.load().get("password") or ""
        if not password:
            raise HTTPException(422, "Enter the App Password")
    cfg = settings.candidate(address, password, body.get("provider"), str(body.get("imap_host") or ""), str(body.get("smtp_host") or ""))
    r = service.test_connection(cfg)
    imap_ok = any(s["name"].startswith("IMAP") and s["ok"] for s in r["steps"])
    saved = False
    if imap_ok or body.get("save_anyway"):
        settings.save(cfg)
        saved = True
    activity.record("mail", "connect", f"Connected the mailbox {address}: " + ("OK" if r["ok"] else "sign-in failed"),
                    user=user, details=dict(steps=r["steps"], saved=saved))
    return r | {"saved": saved, "settings": settings.public()}


@router.post("/disconnect")
def mail_disconnect(user=Depends(user_dep)):
    settings.forget_password()
    activity.record("mail", "disconnect", "Removed the mailbox password from this computer", user=user)
    return {"ok": True, "settings": settings.public()}
