"""Gmail-style actions: archive, move to Inbox, delete (Trash), delete forever, spam, read / unread, star, important,
labels — on one email, a whole conversation or many selected emails at once.

The app's copy changes at once (the screen never waits for the mail server); the same change is then made on the
server by one background worker, in order. Gmail: archive = remove the Inbox label, delete = move to Trash,
labels = Gmail labels. Other mail servers: archive = move to the Archive folder, labels stay inside the app.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from datetime import datetime, timezone

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import activity
from ..rm import db
from . import client, prefs, service, settings
from .client import MailError

log = logging.getLogger("navnidhi.mail.actions")

# action -> (permission, what the activity log says)
ACTIONS = {
    "archive": ("archive", "Archived"),
    "inbox": ("archive", "Moved to Inbox"),
    "trash": ("delete", "Deleted (moved to Trash)"),
    "untrash": ("archive", "Restored from Trash"),
    "delete_forever": ("delete_forever", "Deleted forever"),
    "spam": ("delete", "Reported as spam"),
    "not_spam": ("archive", "Marked as not spam"),
    "read": ("label", "Marked as read"),
    "unread": ("label", "Marked as unread"),
    "star": ("label", "Starred"),
    "unstar": ("label", "Removed the star from"),
    "important": ("label", "Marked as important"),
    "not_important": ("label", "Marked as not important"),
    "label_add": ("label", "Added a label to"),
    "label_remove": ("label", "Removed a label from"),
}

_q: queue.Queue = queue.Queue()
_worker_started = False
_state = {"pending": 0, "last_error": None, "last_error_at": None, "last_done": None}


def state() -> dict:
    return dict(_state, pending=_q.qsize() + (_state["pending"] and 1 or 0))


def _rows(ids: list[int]) -> list[dict]:
    return db.all_("SELECT id, folder, uid, uidvalidity, message_id, gm_msgid, box, seen, flagged, important, labels, subject, "
                   "thread_key, direction FROM mail_messages WHERE id = ANY(%s)", (ids,))


def expand_threads(ids: list[int], action: str) -> list[int]:
    """Conversation view: an action on a conversation applies to its emails (like Gmail)."""
    if not ids:
        return []
    rows = db.all_("SELECT DISTINCT coalesce(thread_key, 'id:' || id::text) AS tk, account FROM mail_messages WHERE id = ANY(%s)", (ids,))
    if not rows:
        return []
    where = {"archive": "box='inbox'", "trash": "box NOT IN ('trash')", "spam": "box NOT IN ('spam','trash')",
             "untrash": "box='trash'", "not_spam": "box='spam'", "delete_forever": "box IN ('trash','spam')"}.get(action, "TRUE")
    got = db.all_(f"SELECT id FROM mail_messages WHERE account=%s AND coalesce(thread_key, 'id:' || id::text) = ANY(%s) AND {where}",
                  (rows[0]["account"], [r["tk"] for r in rows]))
    return sorted({r["id"] for r in got} | set(ids))


def act(ids: list[int], action: str, user=None, label: str | None = None, threads: bool = False) -> dict:
    if action == "delete":
        action = "delete_forever" if prefs.load()["delete_action"] == "forever" else "trash"
    if action not in ACTIONS:
        raise HTTPException(422, f"Unknown action {action}")
    prefs.require(user, ACTIONS[action][0])
    ids = [int(i) for i in ids or []][:2000]
    if not ids:
        raise HTTPException(422, "Select at least one email")
    if action in ("label_add", "label_remove"):
        label = (label or "").strip()
        if not label or len(label) > 100 or label.startswith("\\"):
            raise HTTPException(422, "Type a label name (up to 100 characters)")
    if threads and action not in ("star", "unstar"):
        ids = expand_threads(ids, action)
    rows = _rows(ids)
    if not rows:
        raise HTTPException(404, "Email not found")
    ids = [r["id"] for r in rows]
    _apply_local(ids, action, label)
    jobs = [r for r in rows if r["uid"] is not None and r["folder"] != service.SENT_BOX]
    if jobs:
        _enqueue(action, jobs, label)
    if action not in ("read", "unread") or len(ids) > 1:
        what = ACTIONS[action][1]
        subj = rows[0]["subject"][:70] if len(rows) == 1 else f"{len(rows)} emails"
        activity.record("mail", action, f"{what} '{subj}'" + (f" · label {label}" if label else ""), user=user, entity="mail",
                        entity_id=rows[0]["id"] if len(rows) == 1 else None, details=dict(ids=ids[:200], action=action, label=label))
    return {"ok": True, "action": action, "ids": ids, "count": len(ids), "server": bool(jobs)}


def _apply_local(ids: list[int], action: str, label: str | None):
    sql = {
        "archive": "UPDATE mail_messages SET box='archive' WHERE id = ANY(%s) AND box='inbox'",
        "inbox": "UPDATE mail_messages SET box='inbox' WHERE id = ANY(%s)",
        "untrash": "UPDATE mail_messages SET box='inbox' WHERE id = ANY(%s)",
        "not_spam": "UPDATE mail_messages SET box='inbox' WHERE id = ANY(%s)",
        "trash": "UPDATE mail_messages SET box='trash' WHERE id = ANY(%s)",
        "spam": "UPDATE mail_messages SET box='spam' WHERE id = ANY(%s)",
        "delete_forever": "DELETE FROM mail_messages WHERE id = ANY(%s)",
        "read": "UPDATE mail_messages SET seen=true WHERE id = ANY(%s)",
        "unread": "UPDATE mail_messages SET seen=false WHERE id = ANY(%s)",
        "star": "UPDATE mail_messages SET flagged=true WHERE id = ANY(%s)",
        "unstar": "UPDATE mail_messages SET flagged=false WHERE id = ANY(%s)",
        "important": "UPDATE mail_messages SET important=true WHERE id = ANY(%s)",
        "not_important": "UPDATE mail_messages SET important=false WHERE id = ANY(%s)",
    }.get(action)
    with db.tx() as c:
        if sql:
            c.execute(sql, (ids,))
        elif action == "label_add":
            c.execute("UPDATE mail_messages SET labels = labels || %s WHERE id = ANY(%s) AND NOT labels ? %s", (Jsonb([label]), ids, label))
        elif action == "label_remove":
            c.execute("UPDATE mail_messages SET labels = labels - %s WHERE id = ANY(%s)", (label, ids))


# ------------------------------------------------------------------ server side (background, in order)
def _enqueue(action: str, rows: list[dict], label: str | None):
    global _worker_started
    _q.put((action, rows, label))
    if not _worker_started:
        _worker_started = True
        threading.Thread(target=_worker, daemon=True, name="mail-actions").start()


def _worker():
    while True:
        action, rows, label = _q.get()
        _state["pending"] = 1
        try:
            with service._sync_lock:            # never at the same time as a sync
                _server(action, rows, label)
            _state["last_done"] = datetime.now(timezone.utc).isoformat()
        except Exception as exc:  # noqa: BLE001
            log.warning("mail action %s failed on the server", action, exc_info=True)
            _state.update(last_error=f"{ACTIONS[action][1]}: the mail server did not accept it ({exc}). The app shows the change; "
                                     f"the next sync puts back what the server has.", last_error_at=datetime.now(timezone.utc).isoformat())
        finally:
            _state["pending"] = 0
            _q.task_done()


FLAG_OPS = {"read": ("\\Seen", True), "unread": ("\\Seen", False), "star": ("\\Flagged", True), "unstar": ("\\Flagged", False)}


def _server(action: str, rows: list[dict], label: str | None):
    cfg = settings.load()
    if not cfg["configured"]:
        return
    resync = False
    with client.imap(cfg) as conn:
        gmail = client.is_gmail(conn)
        roles = client.folder_roles(conn)
        by_folder: dict[tuple, list[dict]] = {}
        for r in rows:
            by_folder.setdefault((r["folder"], r["uidvalidity"]), []).append(r)
        for (folder, uv), group in by_folder.items():
            _, cur_uv = client.select(conn, folder, readonly=False)
            if cur_uv != uv:
                resync = True
                continue
            uids = [r["uid"] for r in group]
            role = next((k for k, v in roles.items() if v == folder), "inbox" if folder.upper() == "INBOX" else "label")
            resync |= _one(conn, gmail, roles, folder, role, group, uids, action, label)
    if resync:
        threading.Thread(target=_quiet_sync, daemon=True).start()


def _moved(group: list[dict], dest: str, mapping: tuple, box: str | None = None):
    uv, m = mapping
    with db.tx() as c:
        for r in group:
            c.execute("UPDATE mail_messages SET folder=%s, uid=%s, uidvalidity=%s WHERE id=%s",
                      (dest, m.get(r["uid"]), uv if m.get(r["uid"]) else None, r["id"]))
    return not all(m.get(r["uid"]) for r in group)       # some new UIDs unknown -> a sync finds them


def _one(conn, gmail, roles, folder, role, group, uids, action, label) -> bool:
    """Do `action` for `uids` in the selected `folder`. Returns True when a sync should follow."""
    if action in FLAG_OPS:
        flag, on = FLAG_OPS[action]
        conn.uid("STORE", client._uidset(uids), "+FLAGS.SILENT" if on else "-FLAGS.SILENT", f"({flag})")
        return False
    trash, spam, all_ = roles.get("trash"), roles.get("spam"), roles.get("all")
    if gmail:
        if action in ("important", "not_important"):
            client.gm_labels(conn, uids, ["\\Important"], action == "important")
        elif action in ("label_add", "label_remove"):
            if role in ("trash", "spam"):
                return False
            if action == "label_add":
                client.ensure_folder(conn, client.utf7_encode(label))
            client.gm_labels(conn, uids, [label], action == "label_add")
        elif action == "archive":
            client.gm_labels(conn, uids, ["\\Inbox"], False)   # Gmail: archive = take the Inbox label off
        elif action in ("inbox", "untrash", "not_spam"):
            if role in ("trash", "spam"):
                client.move(conn, uids, "INBOX")
                with db.tx() as c:   # it comes back into All Mail with a new UID: the next sync links it by its Gmail id
                    for r in group:
                        c.execute("UPDATE mail_messages SET folder=%s, uid=NULL WHERE id=%s", (all_ or "INBOX", r["id"]))
                return True
            client.gm_labels(conn, uids, ["\\Inbox"], True)
        elif action == "trash" and trash and role != "trash":
            return _moved(group, trash, client.move(conn, uids, trash))
        elif action == "spam" and spam and role != "spam":
            return _moved(group, spam, client.move(conn, uids, spam))
        elif action == "delete_forever":
            if role in ("trash", "spam") or not trash:
                client.delete_forever(conn, uids)
            else:                                    # Gmail: forever = move to Trash, then delete there
                uv, m = client.move(conn, uids, trash)
                if m:
                    client.select(conn, trash, readonly=False)
                    client.delete_forever(conn, list(m.values()))
                else:
                    return True
        return False
    # other IMAP servers
    if action == "archive" and role == "inbox":
        dest = roles.get("archive") or "Archive"
        if not roles.get("archive"):
            client.ensure_folder(conn, dest)
        return _moved(group, dest, client.move(conn, uids, dest))
    if action in ("inbox", "untrash", "not_spam") and role != "inbox":
        return _moved(group, "INBOX", client.move(conn, uids, "INBOX"))
    if action == "trash" and role != "trash":
        if trash:
            return _moved(group, trash, client.move(conn, uids, trash))
        client.delete_forever(conn, uids)
        db.one("DELETE FROM mail_messages WHERE id = ANY(%s) RETURNING 1", ([r["id"] for r in group],))
        return False
    if action == "spam" and role != "spam" and spam:
        return _moved(group, spam, client.move(conn, uids, spam))
    if action == "delete_forever":
        client.delete_forever(conn, uids)
    return False                                   # labels / important stay inside the app on non-Gmail servers


def _quiet_sync():
    time.sleep(1.5)
    try:
        service.sync("auto")
    except HTTPException as exc:
        log.info("follow-up sync: %s", exc.detail)
    except Exception:  # noqa: BLE001
        log.exception("follow-up sync")


def empty(box: str, user=None) -> dict:
    if box not in ("trash", "spam"):
        raise HTTPException(422, "Only Trash or Spam can be emptied")
    prefs.require(user, "delete_forever")
    acc = service._account(settings.load())
    ids = [r["id"] for r in db.all_("SELECT id FROM mail_messages WHERE account=%s AND box=%s", (acc, box))]
    if not ids:
        return {"ok": True, "count": 0}
    return act(ids, "delete_forever", user=user)


# ------------------------------------------------------------------ sidebar
def _bill_queue_count() -> int:
    from . import bill_actions
    return bill_actions.open_count()


def _wo_queue_count() -> int:
    from . import wo_actions
    return wo_actions.open_count()


def counts(user=None) -> dict:
    cfg = settings.load()
    acc = service._account(cfg)
    r = db.one("SELECT count(*) FILTER (WHERE box='inbox' AND NOT seen) AS inbox, "
               "count(*) FILTER (WHERE box='inbox') AS inbox_total, "
               "count(*) FILTER (WHERE flagged AND box NOT IN ('trash','spam','drafts')) AS starred, "
               "count(*) FILTER (WHERE important AND NOT seen AND box NOT IN ('trash','spam','drafts')) AS important, "
               "count(*) FILTER (WHERE box='spam' AND NOT seen) AS spam, count(*) FILTER (WHERE box='spam') AS spam_total, "
               "count(*) FILTER (WHERE box='trash') AS trash, "
               "count(*) FILTER (WHERE direction='out' AND box NOT IN ('trash','spam')) AS sent, "
               "count(*) FILTER (WHERE box NOT IN ('trash','spam','drafts')) AS all_mail "
               "FROM mail_messages WHERE account=%s", (acc,))
    drafts = db.one("SELECT count(*) AS n FROM mail_drafts WHERE account=%s", (acc,))["n"]
    cats = db.all_("SELECT category, count(*) AS n, count(*) FILTER (WHERE NOT seen) AS unread FROM mail_messages "
                   "WHERE account=%s AND box NOT IN ('trash','spam','drafts') GROUP BY 1", (acc,))
    custs = db.all_("SELECT customer_code AS code, count(*) AS n, count(*) FILTER (WHERE NOT seen) AS unread FROM mail_messages "
                    "WHERE account=%s AND customer_code IS NOT NULL AND box NOT IN ('trash','spam','drafts') GROUP BY 1 ORDER BY 1", (acc,))
    used = db.all_("SELECT l AS name, count(*) AS n, count(*) FILTER (WHERE NOT seen) AS unread FROM mail_messages, "
                   "jsonb_array_elements_text(labels) l WHERE account=%s AND box NOT IN ('trash','spam') GROUP BY 1", (acc,))
    known = [x["folder"] for x in db.all_("SELECT folder FROM mail_folders WHERE account=%s AND role='label' ORDER BY folder", (acc,))]
    by = {u["name"]: u for u in used}
    labels = [{"name": n, "n": by.get(n, {}).get("n", 0), "unread": by.get(n, {}).get("unread", 0)} for n in known]
    labels += [u for u in used if u["name"] not in known]
    labels.sort(key=lambda x: x["name"].lower())
    stocks = db.all_("SELECT stock, count(*) AS n, count(*) FILTER (WHERE NOT seen) AS unread FROM mail_messages "
                     "WHERE account=%s AND stock IS NOT NULL AND box NOT IN ('trash','spam','drafts') GROUP BY 1", (acc,))
    from ..config import CUSTOMERS
    names = {c["code"]: c["name"] for c in CUSTOMERS}
    return {"boxes": {**r, "drafts": drafts}, "categories": {c["category"]: {"n": c["n"], "unread": c["unread"]} for c in cats},
            "customers": [{**c, "name": names.get(c["code"], c["code"])} for c in custs], "labels": labels[:200],
            "stocks": {x["stock"]: {"n": x["n"], "unread": x["unread"]} for x in stocks},
            "wo_queue": _wo_queue_count(), "bill_queue": _bill_queue_count(),
            "mode": service._state.get("mode") or ("gmail" if "gmail" in (cfg.get("imap_host") or "") else "imap"),
            "actions": state()}


# ------------------------------------------------------------------ drafts (kept in the app until sent)
DRAFT_COLS = "id, mode, reply_to_id, to_addrs, cc_addrs, bcc_addrs, subject, body, forward_attachments, created_at, updated_at, user_id"


def drafts(user=None) -> list[dict]:
    acc = service._account(settings.load())
    return db.all_(f"SELECT {DRAFT_COLS} FROM mail_drafts WHERE account=%s ORDER BY updated_at DESC LIMIT 200", (acc,))


def draft_get(did: int) -> dict:
    d = db.one(f"SELECT {DRAFT_COLS} FROM mail_drafts WHERE id=%s", (did,))
    if not d:
        raise HTTPException(404, "Draft not found (it may have been sent or discarded)")
    ids = [int(x) for x in d.get("forward_attachments") or []]
    names = {r["id"]: r for r in db.all_("SELECT id, filename, size FROM mail_attachments WHERE id = ANY(%s)", (ids,))} if ids else {}
    d["fwd"] = [names.get(i) or {"id": i, "filename": f"Attachment {i}", "size": None} for i in ids]
    return d


def draft_save(body: dict, user=None, did: int | None = None) -> dict:
    acc = service._account(settings.load())
    vals = (str(body.get("mode") or "new")[:20], body.get("reply_to_id"), str(body.get("to") or "")[:4000],
            str(body.get("cc") or "")[:4000], str(body.get("bcc") or "")[:4000], str(body.get("subject") or "")[:998],
            str(body.get("body") or "")[:200000], Jsonb([int(x) for x in body.get("forward_attachments") or []][:50]))
    if did:
        r = db.one("UPDATE mail_drafts SET mode=%s, reply_to_id=%s, to_addrs=%s, cc_addrs=%s, bcc_addrs=%s, subject=%s, body=%s, "
                   "forward_attachments=%s, updated_at=now() WHERE id=%s RETURNING id, updated_at", (*vals, did))
        if r:
            return r
    return db.one("INSERT INTO mail_drafts(mode, reply_to_id, to_addrs, cc_addrs, bcc_addrs, subject, body, forward_attachments, "
                  "account, user_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id, updated_at",
                  (*vals, acc, (user or {}).get("id")))


def draft_delete(did: int) -> dict:
    db.one("DELETE FROM mail_drafts WHERE id=%s RETURNING id", (did,))
    return {"ok": True}
