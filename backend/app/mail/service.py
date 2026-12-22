"""Company mailbox: IMAP sync into PostgreSQL, reading, replying / composing over SMTP, customer tagging."""
from __future__ import annotations

import html as htmlmod
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import activity
from ..config import CUSTOMERS
from ..rm import db
from . import brain, classify, client, mime, prefs, settings
from . import stock as stockmod
from .client import MailError

log = logging.getLogger("navnidhi.mail")
SENT_BOX = "__sent__"
FETCH_BATCH = 20
FLAG_WINDOW = 1500

_sync_lock = threading.Lock()
_state: dict = {"running": False, "last_ok": None, "last_error": None, "last_run": None, "last_new": 0, "progress": None}


# ------------------------------------------------------------------ helpers
def _cfg(require=True) -> dict:
    cfg = settings.load()
    if require and not cfg["configured"]:
        raise HTTPException(409, {"message": "Email is not set up yet — fill in the .env file.", "missing": cfg["missing"]})
    return cfg


def _account(cfg) -> str:
    return (cfg.get("address") or cfg.get("user") or "").lower()


def _norm_subject(s: str) -> str:
    return re.sub(r"^(?:\s*(?:re|fw|fwd|aw|wg)\s*(?:\[\d+\])?\s*:\s*)+", "", s or "", flags=re.I).strip()


def _thread_key(p: dict) -> str | None:
    refs = re.findall(r"<[^<>\s]+>", p.get("refs") or "")
    return (refs[0] if refs else None) or p.get("in_reply_to") or p.get("message_id")


def _thread_customer(c, p: dict, account: str) -> str | None:
    ids = re.findall(r"<[^<>\s]+>", f"{p.get('refs') or ''} {p.get('in_reply_to') or ''}")
    if not ids:
        return None
    r = c.execute("SELECT customer_code FROM mail_messages WHERE account=%s AND customer_code IS NOT NULL "
                  "AND (message_id = ANY(%s) OR thread_key = ANY(%s)) ORDER BY manual DESC, confidence DESC LIMIT 1",
                  (account, ids, ids)).fetchone()
    return r["customer_code"] if r else None


def _thread_stock(c, p: dict, account: str) -> str | None:
    """Lodha / Job work of the conversation this email replies to (hand-filed first)."""
    ids = re.findall(r"<[^<>\s]+>", f"{p.get('refs') or ''} {p.get('in_reply_to') or ''}")
    if not ids:
        return None
    r = c.execute("SELECT stock FROM mail_messages WHERE account=%s AND stock IS NOT NULL AND message_id <> coalesce(%s, '') "
                  "AND (message_id = ANY(%s) OR thread_key = ANY(%s)) ORDER BY stock_manual DESC, sent_at LIMIT 1",
                  (account, p.get("message_id"), ids, ids)).fetchone()
    return r["stock"] if r else None


def _decide_stock(c, p: dict, atts: list[dict], category, customer, account: str) -> dict:
    try:
        return stockmod.decide(p, atts, category, customer, _thread_stock(c, p, account))
    except Exception:  # noqa: BLE001 - sorting must never stop mail from arriving
        log.exception("mail stock sorting failed")
        return {"stock": None, "why": []}


def _customer_names() -> dict[str, str]:
    return {c["code"]: c["name"] for c in CUSTOMERS}


# ------------------------------------------------------------------ storing one message
SPAM_TRASH = ("trash", "spam")


def _placement(role: str, gm: dict | None, folder: str = "") -> dict:
    """Where a message shows (box), its labels and Important — from the folder role and Gmail labels."""
    out = {"box": "archive", "labels": [], "important": False, "sent": False}
    raw = (gm or {}).get("labels")
    if raw is not None:
        system = {l for l in raw if l.startswith("\\")}
        out["labels"] = [l for l in raw if not l.startswith("\\")][:20]
        out["important"] = "\\Important" in system
        out["sent"] = "\\Sent" in system
        if "\\Draft" in system:
            out["box"] = "drafts"
        elif "\\Inbox" in system:
            out["box"] = "inbox"
    if role in ("trash", "spam", "drafts", "inbox"):
        out["box"] = role
    elif role == "label" and folder:
        out["labels"] = [folder]
    return out


def _store(c, cfg, folder: str, uidvalidity: int, uid: int | None, flags: list[str], size: int | None, raw: bytes,
           direction="in", role: str | None = None, gm: dict | None = None, relink: list[int] | None = None,
           pf: dict | None = None) -> int | None:
    account = _account(cfg)
    pf = pf or prefs.load()
    if role is None:
        role = ("inbox" if folder.upper() == "INBOX" else "sent" if folder in (cfg.get("sent_folder"), SENT_BOX) else "label")
    pl = _placement(role, gm, folder)
    flags = flags or []
    seen, flagged, answered = "\\Seen" in flags, "\\Flagged" in flags, "\\Answered" in flags
    # a message we already have that moved on the server (archive / trash / restore): update its place, keep its tags
    ex = None
    if gm and gm.get("msgid"):
        ex = c.execute("SELECT id, direction FROM mail_messages WHERE account=%s AND gm_msgid=%s ORDER BY id LIMIT 1",
                       (account, gm["msgid"])).fetchone()
    p = None
    if ex is None and uid is not None:
        p = mime.parse(raw)
        if p["message_id"]:
            ex = c.execute("SELECT id, direction FROM mail_messages WHERE account=%s AND message_id=%s AND folder <> %s "
                           "AND ((uid IS NULL AND folder=%s) OR id = ANY(%s)) ORDER BY id LIMIT 1",
                           (account, p["message_id"], SENT_BOX, folder, list(relink or []))).fetchone()
    if ex is not None:
        own_labels = gm is not None or role == "label"      # other servers: labels live in the app — keep them
        c.execute("UPDATE mail_messages SET folder=%s, uidvalidity=%s, uid=%s, box=%s, labels=CASE WHEN %s THEN %s ELSE labels END, "
                  "important=CASE WHEN %s THEN %s ELSE important END, seen=%s, "
                  "flagged=%s, answered=%s, gm_thrid=coalesce(%s, gm_thrid), gm_msgid=coalesce(%s, gm_msgid) WHERE id=%s",
                  (folder, uidvalidity, uid, pl["box"], own_labels, Jsonb(pl["labels"]), gm is not None, pl["important"],
                   seen or ex["direction"] == "out",
                   flagged, answered, (gm or {}).get("thrid"), (gm or {}).get("msgid"), ex["id"]))
        if relink is not None and ex["id"] in relink:
            relink.remove(ex["id"])
        return None
    p = p or mime.parse(raw)
    atts = []
    for a in p["attachments"]:
        kind, info = ("other", {})
        if not a["inline"]:
            kind, info = classify.attachment_kind(a["filename"], a["content"])
        atts.append({**a, "kind": kind, "info": info})
    if pf["auto_sort"]:
        tc = _thread_customer(c, p, account)
        cl = classify.classify(p, [a for a in atts if not a["inline"]], cfg, thread_customer=tc)
    else:
        cl = dict(customer_code=None, category="other", confidence=0, reasons=["Automatic sorting is switched off in Email settings"])
    if direction == "in" and (folder == cfg.get("sent_folder") or role == "sent" or pl["sent"]
                              or (p.get("from_addr") or "").lower() == account):
        direction = "out"
    if uid is not None and p["message_id"] and direction == "out":
        # the server copy of a mail sent from the app replaces the local copy (keeps its customer / type)
        local = c.execute("DELETE FROM mail_messages WHERE account=%s AND folder=%s AND message_id=%s "
                          "RETURNING customer_code, category, manual, thread_key", (account, SENT_BOX, p["message_id"])).fetchone()
    else:
        local = None
    row = c.execute(
        """INSERT INTO mail_messages(account, folder, uidvalidity, uid, direction, message_id, in_reply_to, refs, thread_key,
               subject, from_name, from_addr, to_addrs, cc_addrs, reply_to, sent_at, snippet, body_text, body_html,
               seen, flagged, answered, has_attachments, size, customer_code, category, confidence, reasons,
               box, labels, important, gm_msgid, gm_thrid)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (account, folder, uidvalidity, uid) WHERE uid IS NOT NULL DO NOTHING RETURNING id""",
        (account, folder, uidvalidity, uid, direction, p["message_id"], p["in_reply_to"], p["refs"], _thread_key(p),
         p["subject"], p["from_name"], p["from_addr"], Jsonb(p["to_addrs"]), Jsonb(p["cc_addrs"]), p["reply_to"],
         p["sent_at"] or mime.now_utc(), p["snippet"], p["body_text"], p["body_html"],
         seen or direction == "out", flagged, answered,
         any(not a["inline"] for a in atts), size or len(raw), cl["customer_code"], cl["category"], cl["confidence"],
         Jsonb(cl["reasons"]), pl["box"], Jsonb(pl["labels"]), pl["important"], (gm or {}).get("msgid"), (gm or {}).get("thrid"))).fetchone()
    if not row:
        return None
    mid = row["id"]
    if local and local["customer_code"]:
        c.execute("UPDATE mail_messages SET customer_code=%s, category=%s, manual=%s, thread_key=coalesce(%s, thread_key) WHERE id=%s",
                  (local["customer_code"], local["category"], local["manual"], local["thread_key"], mid))
        cl = dict(cl, customer_code=local["customer_code"], category=local["category"])
    saved = []
    for a in atts:
        r = c.execute("INSERT INTO mail_attachments(message_id, part_no, filename, content_type, size, content_id, inline, kind, info) "
                      "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                      (mid, a["part_no"], a["filename"][:300], a["content_type"], a["size"], a["content_id"], a["inline"],
                       a["kind"], Jsonb(a["info"]) if a["info"] else None)).fetchone()
        saved.append({"id": r["id"], "filename": a["filename"], "kind": a["kind"], "info": a["info"], "inline": a["inline"]})
    st = {"stock": None, "why": []}
    if pf["auto_sort"]:
        st = _decide_stock(c, p, saved, cl["category"], cl["customer_code"], account)
    c.execute("UPDATE mail_messages SET stock=%s, stock_why=%s, stock_v=%s WHERE id=%s",
              (st["stock"], Jsonb(st["why"]), stockmod.VERSION, mid))
    if pf["extract_data"]:
        try:
            x = brain.extract(p, saved, cl["category"], cl["customer_code"], st["stock"])
            c.execute("UPDATE mail_messages SET extracted=%s WHERE id=%s", (Jsonb(x), mid))
        except Exception:  # noqa: BLE001 - the brain must never stop mail from arriving
            log.exception("mail brain: could not extract data from message %s", mid)
    return mid


def backfill_extracted(limit=300) -> int:
    """Run the brain over emails stored before it existed (or after it was switched on)."""
    if not prefs.load()["extract_data"]:
        return 0
    rows = db.all_("SELECT id, subject, from_name, from_addr, body_text, category, customer_code, stock FROM mail_messages "
                   "WHERE extracted IS NULL OR coalesce((extracted->>'v')::int, 0) < %s ORDER BY sent_at DESC LIMIT %s",
                   (brain.VERSION, limit))
    for r in rows:
        atts = db.all_("SELECT id, filename, kind, info, inline FROM mail_attachments WHERE message_id=%s", (r["id"],))
        try:
            x = brain.extract(r, atts, r["category"], r["customer_code"], r["stock"])
        except Exception:  # noqa: BLE001
            log.exception("mail brain backfill %s", r["id"])
            x = {"v": brain.VERSION, "error": True}          # don't retry a broken email on every sync
        db.one("UPDATE mail_messages SET extracted=%s WHERE id=%s RETURNING id", (Jsonb(x), r["id"]))
    return len(rows)


def _rescan_attachments(rows: list[dict], budget: int = 40) -> int:
    """Workbooks stored before the stock scan existed: fetch them from the server once and read them again."""
    need = db.all_("SELECT a.id, a.message_id, a.part_no, a.filename FROM mail_attachments a WHERE a.message_id = ANY(%s) "
                   "AND NOT a.inline AND a.filename ~* '\\.xls[xm]$' AND (a.info IS NULL OR NOT (a.info ? 'scan')) "
                   "ORDER BY a.message_id DESC LIMIT %s", ([r["id"] for r in rows], budget))
    if not need:
        return 0
    cfg = _cfg(require=False)
    if not cfg.get("password"):
        return 0
    msgs = {m["id"]: m for m in db.all_("SELECT id, folder, uid, uidvalidity, message_id FROM mail_messages WHERE id = ANY(%s) "
                                         "AND uid IS NOT NULL", (list({n["message_id"] for n in need}),))}
    done = 0
    try:
        with client.imap(cfg) as conn:
            selected = None
            for n in need:
                m = msgs.get(n["message_id"])
                if not m:
                    continue
                try:
                    if selected != m["folder"]:
                        _, uv = client.select(conn, m["folder"], readonly=True)
                        selected = m["folder"]
                    else:
                        uv = m["uidvalidity"]
                    if uv != m["uidvalidity"]:
                        continue
                    recs = client.fetch(conn, [m["uid"]], "(UID BODY.PEEK[])")
                    raw = recs[0]["raw"] if recs else None
                    got = mime.attachment_bytes(raw, n["part_no"]) if raw else None
                    if not got:
                        continue
                    kind, info = classify.attachment_kind(n["filename"], got[0])
                    info.setdefault("scan", {"v": stockmod.VERSION})          # read once, even when nothing was found
                    db.one("UPDATE mail_attachments SET kind=%s, info=%s WHERE id=%s RETURNING id", (kind, Jsonb(info), n["id"]))
                    done += 1
                except Exception:  # noqa: BLE001
                    log.exception("mail: could not re-read attachment %s", n["id"])
    except MailError as exc:
        log.warning("mail: attachment re-read skipped: %s", exc)
    return done


def backfill_stock(limit=300, force=False) -> int:
    """Sort stored work-order / billing mail into Lodha / Job work (new rules version, or mail from before it existed)."""
    if not prefs.load()["auto_sort"]:
        return 0
    acc = _account(_cfg(require=False))
    rows = db.all_("SELECT id, subject, from_name, from_addr, body_text, refs, in_reply_to, message_id, category, customer_code, stock "
                   "FROM mail_messages WHERE account=%s AND NOT stock_manual " + ("" if force else "AND stock_v < %s ") +
                   "ORDER BY sent_at ASC LIMIT %s", (acc, limit) if force else (acc, stockmod.VERSION, limit))
    if not rows:
        return 0
    sortable = [r for r in rows if r["category"] in stockmod.SORTED_CATEGORIES]
    _rescan_attachments(sortable)
    changed = []
    for r in rows:                                   # oldest first, so replies can follow their conversation
        atts = db.all_("SELECT id, filename, kind, info, inline FROM mail_attachments WHERE message_id=%s", (r["id"],))
        with db.tx() as c:
            st = _decide_stock(c, r, atts, r["category"], r["customer_code"], acc)
            c.execute("UPDATE mail_messages SET stock=%s, stock_why=%s, stock_v=%s WHERE id=%s",
                      (st["stock"], Jsonb(st["why"]), stockmod.VERSION, r["id"]))
        if st["stock"] != r["stock"]:
            changed.append(r["id"])
    if changed:                                      # the brain's next step depends on the stock
        db.one("UPDATE mail_messages SET extracted = NULL WHERE id = ANY(%s) RETURNING 1", (changed,))
    return len(rows)


# ------------------------------------------------------------------ sync
def _plan(conn, cfg, pf) -> tuple[bool, list[tuple[str, str]], dict, list[dict]]:
    """Which server folders to download and what each one is (Gmail: All Mail + Spam + Trash; others: Inbox, Sent …)."""
    folders = client.list_folders(conn)
    roles = client.folder_roles(conn, folders)
    gmail = client.is_gmail(conn) and bool(roles.get("all"))
    plan: dict[str, str] = {}
    if gmail:
        plan[roles["all"]] = "all"
    else:
        plan["INBOX"] = "inbox"
        sent = cfg.get("sent_folder") or roles.get("sent")
        if sent:
            plan.setdefault(sent, "sent")
        if roles.get("archive"):
            plan.setdefault(roles["archive"], "archive")
        for f in cfg["folders"]:
            plan.setdefault("INBOX" if f.upper() == "INBOX" else f, "label")
    if pf["sync_spam_trash"]:
        for r in ("spam", "trash"):
            if roles.get(r):
                plan[roles[r]] = r
    order = {"all": 0, "inbox": 0, "sent": 1, "archive": 2, "label": 3, "spam": 4, "trash": 5}
    return gmail, sorted(plan.items(), key=lambda kv: order.get(kv[1], 9)), roles, folders


def _remember_roles(account: str, gmail: bool, roles: dict, folders: list[dict], plan: list[tuple[str, str]]):
    _state["mode"] = "gmail" if gmail else "imap"
    _state["roles"] = roles
    with db.tx() as c:
        for f, role in plan:
            c.execute("INSERT INTO mail_folders(account, folder, role) VALUES (%s,%s,%s) "
                      "ON CONFLICT (account, folder) DO UPDATE SET role=EXCLUDED.role", (account, f, role))
        if gmail:   # Gmail labels the user made (shown in the sidebar)
            names = [f["name"] for f in folders if f["name"].upper() != "INBOX" and not f["name"].startswith("[Gmail]")
                     and not any(fl.upper() in client.ROLE_FLAGS for fl in f["flags"])]
            c.execute("DELETE FROM mail_folders WHERE account=%s AND role='label' AND NOT (folder = ANY(%s))", (account, names))
            for n in names:
                c.execute("INSERT INTO mail_folders(account, folder, role) VALUES (%s,%s,'label') "
                          "ON CONFLICT (account, folder) DO UPDATE SET role='label'", (account, client.utf7_decode(n)))


def _adopt_gmail(conn, account: str, plan_folders: set[str], all_folder: str) -> list[int]:
    """Mail downloaded by the earlier version (INBOX only) is moved onto All Mail by its Gmail id — nothing is lost
    and nothing is downloaded twice. Returns ids that could not be found (deleted at the end of the sync)."""
    stale = db.all_("SELECT DISTINCT folder, uidvalidity FROM mail_messages WHERE account=%s AND uid IS NOT NULL "
                    "AND folder <> %s AND NOT (folder = ANY(%s)) AND gm_msgid IS NULL", (account, SENT_BOX, list(plan_folders)))
    if not stale:
        return []
    _state["progress"] = "Moving earlier mail onto Gmail folders…"
    for st in stale:
        try:
            _, uv = client.select(conn, st["folder"], readonly=True)
        except MailError:
            continue
        if uv != st["uidvalidity"]:
            continue
        typ, data = conn.uid("FETCH", "1:*", "(UID X-GM-MSGID)")
        if typ != "OK":
            continue
        pairs = []
        for item in data or []:
            meta = item[0] if isinstance(item, tuple) else item
            if isinstance(meta, bytes):
                mu, mg = re.search(rb"UID (\d+)", meta), re.search(rb"X-GM-MSGID (\d+)", meta)
                if mu and mg:
                    pairs.append((int(mu.group(1)), mg.group(1).decode()))
        with db.tx() as c:
            for u, g in pairs:
                c.execute("UPDATE mail_messages SET gm_msgid=%s WHERE account=%s AND folder=%s AND uid=%s", (g, account, st["folder"], u))
    _, uv_all = client.select(conn, all_folder, readonly=True)
    typ, data = conn.uid("FETCH", "1:*", "(UID X-GM-MSGID X-GM-LABELS FLAGS)")
    found = {}
    for item in (data or []) if typ == "OK" else []:
        meta = item[0] if isinstance(item, tuple) else item
        if isinstance(meta, bytes):
            mu = re.search(rb"UID (\d+)", meta)
            gm = client.gm_meta(meta)
            if mu and gm.get("msgid"):
                found[gm["msgid"]] = (int(mu.group(1)), gm, _parse_flags([meta])[0]["flags"] if _parse_flags([meta]) else [])
    lost = []
    rows = db.all_("SELECT id, gm_msgid, folder FROM mail_messages WHERE account=%s AND folder <> %s AND NOT (folder = ANY(%s))",
                   (account, SENT_BOX, list(plan_folders)))
    with db.tx() as c:
        for r in rows:
            hit = found.get(r["gm_msgid"]) if r["gm_msgid"] else None
            if not hit:
                lost.append(r["id"])
                continue
            u, gm, fl = hit
            pl = _placement("all", gm)
            c.execute("UPDATE mail_messages SET folder=%s, uidvalidity=%s, uid=%s, box=%s, labels=%s, important=%s, "
                      "seen=%s, flagged=%s, gm_thrid=%s WHERE id=%s",
                      (all_folder, uv_all, u, pl["box"], Jsonb(pl["labels"]), pl["important"], "\\Seen" in fl, "\\Flagged" in fl,
                       gm.get("thrid"), r["id"]))
    return lost


def sync(trigger="manual", user=None) -> dict:
    cfg = _cfg()
    if not db.available():
        raise HTTPException(503, "Database is not running")
    if not _sync_lock.acquire(timeout=25 if trigger == "manual" else 0.1):
        return {"started": False, "running": True, **status()}
    _state.update(running=True, last_run=datetime.now(timezone.utc).isoformat(), progress="Connecting…")
    new_total, updated, removed, errors = 0, 0, 0, []
    pf = prefs.load()
    try:
        account = _account(cfg)
        missing: list[tuple[int, str, int]] = []
        lost: list[int] = []
        with client.imap(cfg) as conn:
            gmail, plan, roles, folders = _plan(conn, cfg, pf)
            _remember_roles(account, gmail, roles, folders, plan)
            if gmail:
                try:
                    lost = _adopt_gmail(conn, account, {f for f, _ in plan}, roles["all"])
                except Exception as exc:  # noqa: BLE001
                    log.exception("adopting earlier mail failed")
                    errors.append(f"Earlier mail: {exc}")
            pending = [m[0] for m in missing]
            for folder, role in plan:
                try:
                    n, u, gone = _sync_folder(conn, cfg, account, folder, role, gmail, pf, pending)
                    new_total += n
                    updated += u
                    missing += gone
                    pending += [g[0] for g in gone]
                except MailError as exc:
                    errors.append(str(exc))
        # rows that left a folder and did not turn up in another one are gone from the server
        with db.tx() as c:
            for mid, folder, uid in missing:
                r = c.execute("DELETE FROM mail_messages WHERE id=%s AND folder=%s AND uid=%s RETURNING id", (mid, folder, uid)).fetchone()
                removed += 1 if r else 0
            for mid in lost:
                r = c.execute("DELETE FROM mail_messages WHERE id=%s AND NOT (folder = ANY(%s)) RETURNING id",
                              (mid, [f for f, _ in plan])).fetchone()
                removed += 1 if r else 0
            if not errors:
                c.execute("DELETE FROM mail_messages WHERE account=%s AND uid IS NULL AND folder = ANY(%s)", (account, [f for f, _ in plan]))
        _state.update(last_ok=datetime.now(timezone.utc).isoformat(), last_error="; ".join(errors) or None, last_new=new_total)
        if new_total or trigger == "manual":
            activity.record("mail", "sync", f"Mailbox sync ({trigger}): {new_total} new email(s)"
                            + (f", {updated} updated" if updated else "") + (f", {removed} removed" if removed else ""),
                            user=user, details=dict(new=new_total, updated=updated, removed=removed, errors=errors))
        return {"started": True, "new": new_total, "updated": updated, "removed": removed, "errors": errors}
    except MailError as exc:
        _state.update(last_error=str(exc))
        raise HTTPException(502, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        log.exception("mail sync failed")
        _state.update(last_error=f"Sync failed: {exc}")
        raise HTTPException(500, f"Sync failed: {exc}") from exc
    finally:
        _state.update(running=False, progress=None)
        _sync_lock.release()
        try:
            backfill_stock(300)
        except Exception:  # noqa: BLE001
            log.exception("mail stock backfill")
        try:
            backfill_extracted(300)
        except Exception:  # noqa: BLE001
            log.exception("mail brain backfill")


def _sync_folder(conn, cfg, account: str, folder: str, role: str, gmail: bool, pf: dict,
                 relink: list[int]) -> tuple[int, int, list[tuple[int, str, int]]]:
    label = {"all": "All Mail", "inbox": "Inbox"}.get(role, folder)
    _state["progress"] = f"Checking {label}…"
    count, uidvalidity = client.select(conn, folder, readonly=True)
    st = db.one("SELECT uidvalidity, last_uid FROM mail_folders WHERE account=%s AND folder=%s", (account, folder))
    last_uid = 0
    if st and st["uidvalidity"] == uidvalidity:
        last_uid = st["last_uid"]
    elif st and st["uidvalidity"]:
        # mailbox was re-created on the server: UIDs are no longer valid
        with db.tx() as c:
            c.execute("DELETE FROM mail_messages WHERE account=%s AND folder=%s AND uid IS NOT NULL", (account, folder))
    if count == 0:
        uids = []
    elif last_uid:
        uids = [u for u in client.search_uids(conn, "UID", f"{last_uid + 1}:*") if u > last_uid]
    else:
        since = (datetime.now() - timedelta(days=pf["sync_days"])).strftime("%d-%b-%Y")
        uids = client.search_uids(conn, "SINCE", since)
    uids = sorted(uids)[-pf["sync_limit"]:]
    items = "(UID FLAGS RFC822.SIZE X-GM-MSGID X-GM-THRID X-GM-LABELS BODY.PEEK[])" if gmail else "(UID FLAGS RFC822.SIZE BODY.PEEK[])"
    new = 0
    for i in range(0, len(uids), FETCH_BATCH):
        batch = uids[i:i + FETCH_BATCH]
        _state["progress"] = f"Downloading {label}: {min(i + FETCH_BATCH, len(uids))} of {len(uids)}"
        for rec in client.fetch(conn, batch, items):
            if rec["raw"] is None:
                continue
            gm = client.gm_meta(rec.get("meta") or b"") if gmail else None
            try:
                with db.tx() as c:
                    if _store(c, cfg, folder, uidvalidity, rec["uid"], rec["flags"], rec["size"], rec["raw"],
                              role=role, gm=gm, relink=relink, pf=pf):
                        new += 1
            except Exception:  # noqa: BLE001 - one bad message must not stop the sync
                log.exception("could not store message uid %s in %s", rec["uid"], folder)
        with db.tx() as c:
            c.execute("INSERT INTO mail_folders(account, folder, uidvalidity, last_uid, synced_at, role) VALUES (%s,%s,%s,%s,now(),%s) "
                      "ON CONFLICT (account, folder) DO UPDATE SET uidvalidity=EXCLUDED.uidvalidity, "
                      "last_uid=GREATEST(CASE WHEN mail_folders.uidvalidity=EXCLUDED.uidvalidity THEN mail_folders.last_uid ELSE 0 END, "
                      "EXCLUDED.last_uid), synced_at=now(), role=EXCLUDED.role",
                      (account, folder, uidvalidity, max(batch), role))
    # refresh read / star / Gmail labels and notice messages that left this folder (recent window only)
    updated = 0
    gone: list[tuple[int, str, int]] = []
    known = db.all_("SELECT id, uid, seen, flagged, answered, box, labels, important FROM mail_messages WHERE account=%s AND folder=%s "
                    "AND uidvalidity=%s AND uid IS NOT NULL ORDER BY uid DESC LIMIT %s", (account, folder, uidvalidity, FLAG_WINDOW))
    if known:
        lo, hi = min(k["uid"] for k in known), max(k["uid"] for k in known)
        server: dict[int, dict] = {}
        typ, data = conn.uid("FETCH", f"{lo}:{hi}", "(UID FLAGS X-GM-LABELS)" if gmail else "(UID FLAGS)")
        if typ == "OK":
            for rec in _parse_flags(data, gmail):
                server[rec["uid"]] = rec
            with db.tx() as c:
                for k in known:
                    s = server.get(k["uid"])
                    if s is None:
                        if server:            # nothing parsed — never treat that as "everything deleted"
                            gone.append((k["id"], folder, k["uid"]))
                        continue
                    fl = s["flags"]
                    seen, flagged, answered = "\\Seen" in fl, "\\Flagged" in fl, "\\Answered" in fl
                    pl = _placement(role, s.get("gm"), folder) if (gmail or role in ("inbox", "trash", "spam")) else None
                    changes = (seen, flagged, answered) != (k["seen"], k["flagged"], k["answered"])
                    if pl and (pl["box"], pl["labels"], pl["important"]) != (k["box"], k["labels"], k["important"]):
                        if gmail or k["box"] != pl["box"]:
                            changes = True
                    if changes:
                        if pl and gmail:
                            c.execute("UPDATE mail_messages SET seen=%s, flagged=%s, answered=%s, box=%s, labels=%s, important=%s WHERE id=%s",
                                      (seen, flagged, answered, pl["box"], Jsonb(pl["labels"]), pl["important"], k["id"]))
                        else:
                            c.execute("UPDATE mail_messages SET seen=%s, flagged=%s, answered=%s WHERE id=%s",
                                      (seen, flagged, answered, k["id"]))
                        updated += 1
    if not uids:
        with db.tx() as c:
            c.execute("INSERT INTO mail_folders(account, folder, uidvalidity, last_uid, synced_at, role) VALUES (%s,%s,%s,%s,now(),%s) "
                      "ON CONFLICT (account, folder) DO UPDATE SET uidvalidity=EXCLUDED.uidvalidity, synced_at=now(), role=EXCLUDED.role",
                      (account, folder, uidvalidity, last_uid, role))
    return new, updated, gone


def _parse_flags(data, gmail=False) -> list[dict]:
    out = []
    for item in data or []:
        meta = item[0] if isinstance(item, tuple) else item
        if not isinstance(meta, bytes):
            continue
        m_uid = re.search(rb"UID (\d+)", meta)
        m_fl = re.search(rb"FLAGS \(([^)]*)\)", meta)
        if m_uid:
            rec = {"uid": int(m_uid.group(1)), "flags": m_fl.group(1).decode(errors="replace").split() if m_fl else []}
            if gmail:
                rec["gm"] = client.gm_meta(meta)
            out.append(rec)
    return out


# ------------------------------------------------------------------ auto sync
_auto_started = False


def start_auto_sync():
    global _auto_started
    if _auto_started:
        return
    _auto_started = True

    def loop():
        time.sleep(15)
        last = 0.0
        while True:
            try:
                cfg = settings.load()
                every = cfg["sync_minutes"] * 60
                if cfg["configured"] and every and time.time() - last >= every and db.available():
                    last = time.time()
                    try:
                        sync("auto")
                    except HTTPException as exc:
                        log.warning("auto mail sync: %s", exc.detail)
            except Exception:  # noqa: BLE001
                log.exception("auto mail sync loop")
            time.sleep(20)
    threading.Thread(target=loop, daemon=True, name="mail-sync").start()


def status() -> dict:
    cfg = settings.load()
    out = {"settings": settings.public(cfg), "sync": dict(_state)}
    if db.available():
        acc = _account(cfg)
        r = db.one("SELECT count(*) FILTER (WHERE box NOT IN ('trash','spam')) AS total, "
                   "count(*) FILTER (WHERE box='inbox' AND NOT seen) AS unread, "
                   "count(*) FILTER (WHERE customer_code IS NOT NULL AND box NOT IN ('trash','spam')) AS customer, "
                   "count(*) FILTER (WHERE customer_code IS NOT NULL AND box NOT IN ('trash','spam') AND NOT seen) AS customer_unread, "
                   "max(sent_at) AS latest FROM mail_messages WHERE account=%s", (acc,))
        out["counts"] = r
        out["folders"] = db.all_("SELECT folder, role, last_uid, synced_at FROM mail_folders WHERE account=%s ORDER BY folder", (acc,))
    out["mode"] = _state.get("mode")
    out["stocks"] = stockmod.STOCKS
    return out


# ------------------------------------------------------------------ listing / reading
LIST_COLS = ("id, folder, direction, subject, from_name, from_addr, to_addrs, sent_at, snippet, seen, flagged, answered, "
             "has_attachments, customer_code, category, confidence, manual, thread_key, box, labels, important, stock, "
             "extracted->>'headline' AS headline, extracted->'next_step'->>'text' AS next_step")

NOT_JUNK = "box NOT IN ('trash','spam','drafts')"
BOX_SQL = {
    "inbox": "box='inbox'",
    "starred": f"flagged AND {NOT_JUNK}",
    "important": f"important AND {NOT_JUNK}",
    "sent": "direction='out' AND box NOT IN ('trash','spam')",
    "all": NOT_JUNK,
    "spam": "box='spam'",
    "trash": "box='trash'",
    "customers": f"customer_code IS NOT NULL AND {NOT_JUNK}",
    "unassigned": f"customer_code IS NULL AND {NOT_JUNK}",
    "anywhere": "TRUE",
}
TOKEN_RX = re.compile(r'(-?)(\w+):("([^"]*)"|\S+)|"([^"]+)"|(\S+)')


def _date_arg(v: str):
    for fmt in ("%Y/%m/%d", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(v, fmt).replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))
        except ValueError:
            continue
    return None


def _age_arg(v: str):
    m = re.fullmatch(r"(\d+)([dmy])", v.lower())
    if not m:
        return None
    n = int(m.group(1))
    return datetime.now(timezone.utc) - timedelta(days=n * {"d": 1, "m": 30, "y": 365}[m.group(2)])


def _size_arg(v: str):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([kmg]?)b?", v.lower())
    if not m:
        return None
    return int(float(m.group(1)) * {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[m.group(2)])


def parse_query(q: str) -> tuple[list[str], list, str | None, list[str]]:
    """Gmail search operators -> (SQL conditions, params, box override, words understood)."""
    w, a, box, used = [], [], None, []
    for m in TOKEN_RX.finditer(q or ""):
        neg, op, val = m.group(1), (m.group(2) or "").lower(), m.group(4) if m.group(4) is not None else m.group(3)
        word = m.group(5) or m.group(6)
        cond, args = None, []
        if op:
            like = f"%{val}%"
            if op == "from":
                cond, args = "(from_addr ILIKE %s OR from_name ILIKE %s)", [like, like]
            elif op == "to":
                cond, args = "to_addrs::text ILIKE %s", [like]
            elif op == "cc":
                cond, args = "cc_addrs::text ILIKE %s", [like]
            elif op == "subject":
                cond, args = "subject ILIKE %s", [like]
            elif op == "has" and val.lower() in ("attachment", "attachments"):
                cond = "has_attachments"
            elif op == "has" and val.lower() in ("data", "wo", "invoice", "vehicle"):
                key = {"data": None, "wo": "work_orders", "invoice": "invoices", "vehicle": "vehicles"}[val.lower()]
                cond = "coalesce(extracted->>'headline','') <> ''" if key is None else f"extracted ? '{key}'"
            elif op == "filename":
                cond, args = "EXISTS (SELECT 1 FROM mail_attachments t WHERE t.message_id=mail_messages.id AND t.filename ILIKE %s)", [like]
            elif op == "is":
                cond = {"unread": "NOT seen", "read": "seen", "starred": "flagged", "important": "important",
                        "answered": "answered", "replied": "answered"}.get(val.lower())
            elif op == "in" and not neg:
                v = val.lower()
                if v in BOX_SQL:
                    box = v
                    used.append(f"in:{v}")
                continue
            elif op == "label":
                cond, args = "(labels ? %s OR labels::text ILIKE %s)", [val, like]
            elif op in ("customer", "cust"):
                cond, args = ("customer_code IS NULL", []) if val.lower() in ("none", "unmatched") else ("customer_code ILIKE %s", [val])
            elif op == "stock":
                v = val.lower().replace(" ", "").replace("-", "")
                v = {"jw": "jobwork", "job": "jobwork", "jobworkstock": "jobwork", "lodhastock": "lodha", "company": "lodha"}.get(v, v)
                cond, args = ("stock IS NULL", []) if v in ("none", "other", "unsorted") else ("stock=%s", [v])
            elif op in ("category", "type"):
                v = {"wo": "plan", "workorder": "plan", "work-order": "plan", "plans": "plan", "bill": "billing", "invoice": "billing"}.get(val.lower(), val.lower())
                cond, args = "category=%s", [v]
            elif op in ("after", "since", "before"):
                d = _date_arg(val)
                if d:
                    cond, args = ("sent_at < %s", [d]) if op == "before" else ("sent_at >= %s", [d])
            elif op in ("newer_than", "older_than"):
                d = _age_arg(val)
                if d:
                    cond, args = ("sent_at >= %s", [d]) if op == "newer_than" else ("sent_at < %s", [d])
            elif op in ("larger", "smaller"):
                n = _size_arg(val)
                if n:
                    cond, args = ("size > %s", [n]) if op == "larger" else ("size < %s", [n])
            elif op in ("wo", "invoice", "vehicle", "coil", "lr", "gstin"):
                key = {"wo": "work_orders", "invoice": "invoices", "vehicle": "vehicles", "coil": "coils", "lr": "lr_numbers",
                       "gstin": "gstin"}[op]
                packed = re.sub(r"[\s\-/.]", "", val)
                cond = (f"(regexp_replace(coalesce((extracted->'{key}')::text, ''), '[[:space:]/.-]', '', 'g') ILIKE %s "
                        "OR subject ILIKE %s OR body_text ILIKE %s "
                        "OR EXISTS (SELECT 1 FROM mail_attachments t WHERE t.message_id=mail_messages.id AND t.filename ILIKE %s))")
                args = [f"%{packed}%", f"%{val}%", f"%{val}%", f"%{val}%"]
            if cond is None:            # unknown operator: search it as text
                word = m.group(0).lstrip("-")
            else:
                used.append(m.group(0))
        if word is not None and cond is None:
            like = f"%{word.strip()}%"
            cond = ("(subject ILIKE %s OR from_name ILIKE %s OR from_addr ILIKE %s OR snippet ILIKE %s OR body_text ILIKE %s "
                    "OR to_addrs::text ILIKE %s OR coalesce(extracted::text,'') ILIKE %s "
                    "OR EXISTS (SELECT 1 FROM mail_attachments t WHERE t.message_id=mail_messages.id AND t.filename ILIKE %s))")
            args = [like] * 8
        if cond:
            w.append(f"NOT ({cond})" if neg else cond)
            a += args
    return w, a, box, used


def messages(box="inbox", q=None, unread=False, customer=None, category=None, folder=None, limit=None, offset=0,
             label=None, conversations=None, page=None, stock=None) -> dict:
    cfg = _cfg(require=False)
    pf = prefs.load()
    acc = _account(cfg)
    limit = min(int(limit or pf["page_size"]), 200)
    if page:
        offset = (max(1, int(page)) - 1) * limit
    qw, qa, qbox, used = parse_query(q or "")
    box = qbox or box or "inbox"
    if box.startswith("label:"):
        label, box = box[6:], "all"
    if box.startswith("category:"):
        category, box = box[9:], "all"
    if box.startswith("stock:"):
        stock, box = box[6:], "all"
    w, a = ["account=%s"], [acc]
    w.append(BOX_SQL.get(box, NOT_JUNK))
    if folder:
        w.append("folder=%s")
        a.append(folder)
    if label:
        w.append("labels ? %s")
        a.append(label)
    if unread:
        w.append("NOT seen")
    if customer:
        w.append("customer_code=%s")
        a.append(customer)
    if category and category != "all":
        w.append("category=%s")
        a.append(category)
    if stock and stock != "all":
        if stock == "none":
            w.append("stock IS NULL")
        else:
            w.append("stock=%s")
            a.append(stock)
    w += qw
    a += qa
    where = " AND ".join(w)
    conv = pf["conversation_view"] if conversations is None else bool(conversations)
    if box in ("spam", "trash", "sent"):
        conv = conv and box == "sent"
    tk = "coalesce(thread_key, 'id:' || id::text)"
    if conv:
        total = db.one(f"SELECT count(DISTINCT {tk}) AS n, count(DISTINCT {tk}) FILTER (WHERE NOT seen) AS unread "
                       f"FROM mail_messages WHERE {where}", tuple(a))
        rows = db.all_(f"SELECT * FROM (SELECT DISTINCT ON (tk) * FROM (SELECT {LIST_COLS}, {tk} AS tk FROM mail_messages "
                       f"WHERE {where}) f ORDER BY tk, sent_at DESC, id DESC) x ORDER BY sent_at DESC, id DESC LIMIT %s OFFSET %s",
                       (*a, limit, max(int(offset), 0)))
    else:
        total = db.one(f"SELECT count(*) AS n, count(*) FILTER (WHERE NOT seen) AS unread FROM mail_messages WHERE {where}", tuple(a))
        rows = db.all_(f"SELECT {LIST_COLS}, {tk} AS tk FROM mail_messages WHERE {where} ORDER BY sent_at DESC, id DESC LIMIT %s OFFSET %s",
                       (*a, limit, max(int(offset), 0)))
    ids = [r["id"] for r in rows]
    att = {}
    if ids:
        for r in db.all_("SELECT message_id, id, filename, kind FROM mail_attachments WHERE message_id = ANY(%s) AND NOT inline ORDER BY part_no",
                         (ids,)):
            att.setdefault(r["message_id"], []).append({"id": r["id"], "filename": r["filename"], "kind": r["kind"]})
    threads = {}
    if conv and rows:
        junk = "TRUE" if box in ("trash", "spam") else "box NOT IN ('trash','spam')"
        for t in db.all_(f"SELECT {tk} AS tk, count(*) AS n, bool_or(NOT seen) AS unread, array_agg(id ORDER BY sent_at, id) AS ids, "
                         f"array_agg(CASE WHEN direction='out' THEN 'me' ELSE coalesce(nullif(from_name,''), from_addr) END ORDER BY sent_at, id) AS people "
                         f"FROM mail_messages WHERE account=%s AND {tk} = ANY(%s) AND {junk} GROUP BY 1",
                         (acc, [r["tk"] for r in rows])):
            threads[t["tk"]] = t
    names = _customer_names()
    for r in rows:
        r["attachments"] = att.get(r["id"], [])
        r["customer_name"] = names.get(r["customer_code"])
        t = threads.get(r.pop("tk"))
        if t and t["n"] > 1:
            people = list(dict.fromkeys(t["people"]))
            r["thread_count"] = t["n"]
            r["thread_ids"] = t["ids"]
            r["thread_unread"] = t["unread"]
            r["people"] = people[-3:]
    try:
        from . import wo_actions
        wo_actions.list_work_orders(rows)       # hover buttons: Show / Add to processing
    except Exception:  # noqa: BLE001 — never break the mail list for this
        log.exception("work-order lookup for the mail list failed")
    return {"total": total["n"], "unread": total["unread"], "items": rows, "limit": limit, "offset": offset,
            "box": box, "conversations": conv, "search": used}


def _att_rows(mid: int) -> list[dict]:
    return db.all_("SELECT id, part_no, filename, content_type, size, content_id, inline, kind, info FROM mail_attachments "
                   "WHERE message_id=%s ORDER BY part_no", (mid,))


def message(mid: int, mark_read=False, user=None) -> dict:
    m = db.one("SELECT * FROM mail_messages WHERE id=%s", (mid,))
    if not m:
        raise HTTPException(404, "Email not found")
    atts = _att_rows(mid)
    html = m["body_html"]
    if html:
        for a in atts:
            if a["content_id"]:
                html = html.replace(f"cid:{a['content_id']}", f"/api/mail/attachments/{a['id']}?inline=1")
    m["body_html"] = html
    m["attachments"] = [a for a in atts if not a["inline"]]
    try:
        from . import wo_actions
        wo = [x for x in m["attachments"] if x["kind"] in wo_actions.WO_KINDS]
        if wo:
            pm = wo_actions.posted_map([(x["info"] or {}).get("wo_key") for x in wo])
            for x in wo:
                x["posted"] = pm.get((x["info"] or {}).get("wo_key"))
                x["lodha"] = wo_actions.is_lodha({"kind": x["kind"], "stock": m.get("stock")})
    except Exception:  # noqa: BLE001
        log.exception("work-order lookup for the reader failed")
    m["customer_name"] = _customer_names().get(m["customer_code"])
    thread = []
    if m["thread_key"]:
        thread = db.all_(f"SELECT {LIST_COLS} FROM mail_messages WHERE account=%s AND thread_key=%s ORDER BY sent_at, id",
                         (m["account"], m["thread_key"]))
    m["thread"] = thread
    m.pop("extra", None)
    m.pop("body_text_search", None)
    if mark_read and not m["seen"]:
        set_flags(mid, seen=True, user=user, log=False)
        m["seen"] = True
    return m


def _imap_flag(m: dict, flag: str, on: bool):
    if m["uid"] is None:
        return
    cfg = settings.load()
    if not cfg["configured"]:
        return
    try:
        with client.imap(cfg) as conn:
            _, uv = client.select(conn, m["folder"], readonly=False)
            if uv != m["uidvalidity"]:
                return
            conn.uid("STORE", str(m["uid"]), "+FLAGS" if on else "-FLAGS", f"({flag})")
    except Exception:  # noqa: BLE001 - local state is still updated; the next sync reconciles
        log.warning("could not set %s on uid %s", flag, m["uid"], exc_info=True)


def set_flags(mid: int, seen=None, flagged=None, user=None, log=True) -> dict:
    m = db.one("SELECT id, folder, uid, uidvalidity, subject, seen, flagged FROM mail_messages WHERE id=%s", (mid,))
    if not m:
        raise HTTPException(404, "Email not found")
    jobs = []
    with db.tx() as c:
        if seen is not None and seen != m["seen"]:
            c.execute("UPDATE mail_messages SET seen=%s WHERE id=%s", (seen, mid))
            jobs.append(("\\Seen", seen))
        if flagged is not None and flagged != m["flagged"]:
            c.execute("UPDATE mail_messages SET flagged=%s WHERE id=%s", (flagged, mid))
            jobs.append(("\\Flagged", flagged))
    if jobs:
        threading.Thread(target=lambda: [_imap_flag(m, f, on) for f, on in jobs], daemon=True).start()
        if log:
            what = ", ".join(("read" if on else "unread") if f == "\\Seen" else ("starred" if on else "unstarred") for f, on in jobs)
            activity.record("mail", "flag", f"Marked email '{m['subject'][:80]}' as {what}", user=user, entity="mail", entity_id=mid)
    return {"ok": True}


def set_tags(mid: int, customer_code, category, user=None) -> dict:
    m = db.one("SELECT id, subject, customer_code, category, thread_key FROM mail_messages WHERE id=%s", (mid,))
    if not m:
        raise HTTPException(404, "Email not found")
    codes = {c["code"] for c in CUSTOMERS}
    cust = (customer_code or None) if customer_code != "__keep__" else m["customer_code"]
    if cust and cust not in codes:
        raise HTTPException(422, f"Unknown customer {cust}")
    cat = category or m["category"]
    if cat not in classify.CATEGORIES:
        raise HTTPException(422, f"Unknown category {cat}")
    db.one("UPDATE mail_messages SET customer_code=%s, category=%s, manual=true, confidence=100, "
           "reasons=%s WHERE id=%s RETURNING id", (cust, cat, Jsonb(["Set by a user"]), mid))
    activity.record("mail", "tag", f"Filed email '{m['subject'][:80]}' under {cust or 'no customer'} · {classify.CATEGORIES[cat]}"
                    + (f" (was {m['customer_code'] or 'no customer'} · {classify.CATEGORIES.get(m['category'], m['category'])})"), user=user,
                    customer=cust, entity="mail", entity_id=mid,
                    details=dict(before=dict(customer=m["customer_code"], category=m["category"]), after=dict(customer=cust, category=cat)))
    return {"ok": True}


def set_stock(mid: int, stock, user=None, thread=True) -> dict:
    """File an email (and its conversation) under Lodha stock / Job work stock by hand — never re-sorted afterwards."""
    if stock not in (None, "", "lodha", "jobwork"):
        raise HTTPException(422, "Stock must be lodha, jobwork or empty")
    stock = stock or None
    m = db.one("SELECT id, account, subject, stock, thread_key FROM mail_messages WHERE id=%s", (mid,))
    if not m:
        raise HTTPException(404, "Email not found")
    ids = [mid]
    if thread and m["thread_key"]:
        ids = [r["id"] for r in db.all_("SELECT id FROM mail_messages WHERE account=%s AND thread_key=%s", (m["account"], m["thread_key"]))] or [mid]
    label = stockmod.STOCKS.get(stock, "no stock")
    db.one("UPDATE mail_messages SET stock=%s, stock_manual=true, stock_why=%s, extracted=NULL WHERE id = ANY(%s) RETURNING 1",
           (stock, Jsonb([f"Filed under {label} by {(user or {}).get('display_name') or (user or {}).get('username') or 'a user'}"]), ids))
    activity.record("mail", "stock", f"Filed email '{(m['subject'] or '')[:80]}' under {label}"
                    + (f" (was {stockmod.STOCKS.get(m['stock'], 'no stock')})" if m["stock"] != stock else ""),
                    user=user, entity="mail", entity_id=mid, details=dict(before=m["stock"], after=stock, ids=ids))
    try:
        backfill_extracted(50)
    except Exception:  # noqa: BLE001
        log.exception("mail brain after stock change")
    return {"ok": True, "ids": ids, "stock": stock}


def reclassify(user=None) -> dict:
    cfg = _cfg(require=False)
    acc = _account(cfg)
    rows = db.all_("SELECT id, subject, from_name, from_addr, body_text, refs, in_reply_to, message_id, customer_code, category "
                   "FROM mail_messages WHERE account=%s AND NOT manual ORDER BY sent_at", (acc,))
    changed = 0
    for r in rows:
        atts = db.all_("SELECT filename, kind, info FROM mail_attachments WHERE message_id=%s AND NOT inline", (r["id"],))
        with db.tx() as c:
            tc = _thread_customer(c, r, acc)
            cl = classify.classify(r, atts, cfg, thread_customer=tc if tc != r["customer_code"] else None)
            if (cl["customer_code"], cl["category"]) != (r["customer_code"], r["category"]):
                changed += 1
            c.execute("UPDATE mail_messages SET customer_code=%s, category=%s, confidence=%s, reasons=%s WHERE id=%s",
                      (cl["customer_code"], cl["category"], cl["confidence"], Jsonb(cl["reasons"]), r["id"]))
    try:
        backfill_stock(5000, force=True)
    except Exception:  # noqa: BLE001
        log.exception("mail stock re-sort")
    activity.record("mail", "reclassify", f"Re-sorted {len(rows)} email(s) by customer, type and stock · {changed} changed", user=user)
    return {"checked": len(rows), "changed": changed}


def customers_summary() -> dict:
    cfg = _cfg(require=False)
    acc = _account(cfg)
    rows = db.all_("SELECT customer_code, category, count(*) AS n, count(*) FILTER (WHERE NOT seen) AS unread, max(sent_at) AS latest "
                   "FROM mail_messages WHERE account=%s GROUP BY 1, 2", (acc,))
    by: dict = {}
    for r in rows:
        key = r["customer_code"] or "__none__"
        d = by.setdefault(key, {"code": r["customer_code"], "total": 0, "unread": 0, "latest": None, "categories": {}})
        d["total"] += r["n"]
        d["unread"] += r["unread"]
        d["categories"][r["category"]] = {"n": r["n"], "unread": r["unread"]}
        if r["latest"] and (d["latest"] is None or r["latest"] > d["latest"]):
            d["latest"] = r["latest"]
    out = []
    for c in CUSTOMERS:
        d = by.get(c["code"]) or {"code": c["code"], "total": 0, "unread": 0, "latest": None, "categories": {}}
        out.append({**d, "name": c["name"]})
    out.sort(key=lambda d: (-(d["total"] > 0), -(d["latest"].timestamp() if d["latest"] else 0)))
    none = by.get("__none__") or {"total": 0, "unread": 0, "latest": None, "categories": {}}
    return {"customers": out, "unassigned": {**none, "code": None, "name": "Not matched"},
            "categories": [{"id": k, "label": v} for k, v in classify.CATEGORIES.items()]}


# ------------------------------------------------------------------ attachments
def _raw_from_server(m: dict) -> bytes:
    cfg = _cfg()
    with client.imap(cfg) as conn:
        _, uv = client.select(conn, m["folder"], readonly=True)
        uid = m["uid"] if uv == m["uidvalidity"] else None
        if uid is None and m["message_id"]:
            found = client.search_uids(conn, "HEADER", "Message-ID", m["message_id"])
            uid = found[-1] if found else None
        if uid is None:
            raise HTTPException(410, "This email is no longer on the mail server")
        recs = client.fetch(conn, [uid], "(UID BODY.PEEK[])")
        if not recs or recs[0]["raw"] is None:
            raise HTTPException(410, "This email is no longer on the mail server")
        return recs[0]["raw"]


def attachment(att_id: int) -> tuple[bytes, str, str]:
    a = db.one("SELECT a.*, m.folder, m.uid, m.uidvalidity, m.message_id AS msgid, m.direction, m.extra "
               "FROM mail_attachments a JOIN mail_messages m ON m.id=a.message_id WHERE a.id=%s", (att_id,))
    if not a:
        raise HTTPException(404, "Attachment not found")
    if a["uid"] is None:
        raise HTTPException(410, "Attachments of emails sent from the app are not kept — open the copy in your Sent folder")
    try:
        raw = _raw_from_server({"folder": a["folder"], "uid": a["uid"], "uidvalidity": a["uidvalidity"], "message_id": a["msgid"]})
    except MailError as exc:
        raise HTTPException(502, str(exc)) from exc
    got = mime.attachment_bytes(raw, a["part_no"])
    if not got:
        raise HTTPException(410, "Attachment not found in the email")
    return got[0], a["filename"], a["content_type"] or got[2]


# ------------------------------------------------------------------ reply / compose / send
def _quote(m: dict) -> str:
    when = m["sent_at"].astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%a, %d %b %Y at %I:%M %p") if m["sent_at"] else ""
    who = formataddr((m["from_name"] or "", m["from_addr"] or "")) if m["from_addr"] else (m["from_name"] or "")
    body = (m["body_text"] or "").strip()
    return f"On {when}, {who} wrote:\n" + "\n".join("> " + l if l else ">" for l in body.splitlines()[:400])


def draft(mid: int, mode: str) -> dict:
    cfg = _cfg(require=False)
    me = _account(cfg)
    m = db.one("SELECT * FROM mail_messages WHERE id=%s", (mid,))
    if not m:
        raise HTTPException(404, "Email not found")
    base = _norm_subject(m["subject"])
    sig = f"\n\n{cfg['signature']}" if cfg.get("signature") else ""
    if mode == "forward":
        fwd = (f"---------- Forwarded message ---------\nFrom: {formataddr((m['from_name'] or '', m['from_addr'] or ''))}\n"
               f"Date: {m['sent_at'].strftime('%d %b %Y %H:%M') if m['sent_at'] else ''}\nSubject: {m['subject']}\n"
               f"To: {', '.join(a['addr'] for a in m['to_addrs'])}\n\n{(m['body_text'] or '').strip()}")
        atts = [a for a in _att_rows(mid) if not a["inline"]]
        return dict(mode=mode, to=[], cc=[], subject=f"Fwd: {base}", body=f"{sig}\n\n{fwd}", reply_to_id=mid,
                    forward_attachments=[{"id": a["id"], "filename": a["filename"], "size": a["size"]} for a in atts])
    if m["direction"] == "out":
        to = [a["addr"] for a in m["to_addrs"]]
    else:
        to = [m["reply_to"] or m["from_addr"]]
    cc = []
    if mode == "reply_all":
        everyone = [a["addr"] for a in m["to_addrs"] + m["cc_addrs"]]
        cc = [a for a in dict.fromkeys(everyone) if a and a != me and a not in to]
    return dict(mode=mode, to=[t for t in to if t], cc=cc, subject=f"Re: {base}", body=f"{sig}\n\n{_quote(m)}", reply_to_id=mid,
                forward_attachments=[])


def _addr_list(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, str):
        v = re.split(r"[,;]\s*", v)
    out = []
    for a in v:
        a = (a or "").strip()
        if not a:
            continue
        m = re.search(r"[^\s<>\"']+@[^\s<>\"']+\.[^\s<>\"']+", a)
        if not m:
            raise HTTPException(422, f"'{a}' is not a valid email address")
        out.append(a)
    return out


def _html_body(text: str) -> str:
    lines, out, depth = text.splitlines(), [], 0
    for l in lines:
        d = len(re.match(r"^(?:>\s?)*", l).group(0).replace(" ", ""))
        while depth < d:
            out.append('<blockquote style="margin:0 0 0 .6em;padding-left:.8em;border-left:2px solid #cbd5e1;color:#475569">')
            depth += 1
        while depth > d:
            out.append("</blockquote>")
            depth -= 1
        content = re.sub(r"^(?:>\s?)*", "", l)
        out.append(htmlmod.escape(content) + "<br>")
    out += ["</blockquote>"] * depth
    return ('<div style="font-family:Segoe UI,Arial,sans-serif;font-size:14px;line-height:1.5;color:#0f172a">' + "".join(out) + "</div>")


def send(payload: dict, files: list[tuple[str, bytes, str]], user=None) -> dict:
    cfg = _cfg()
    me = _account(cfg)
    to = _addr_list(payload.get("to"))
    cc = _addr_list(payload.get("cc"))
    bcc = _addr_list(payload.get("bcc"))
    if not (to or cc or bcc):
        raise HTTPException(422, "Add at least one recipient")
    subject = (payload.get("subject") or "").strip()
    body = (payload.get("body") or "").replace("\r\n", "\n")
    orig = None
    if payload.get("reply_to_id"):
        orig = db.one("SELECT * FROM mail_messages WHERE id=%s", (int(payload["reply_to_id"]),))
    mode = payload.get("mode") or "new"
    msg = EmailMessage()
    msg["From"] = formataddr((cfg["from_name"], cfg["address"])) if cfg["from_name"] else cfg["address"]
    if to:
        msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject or "(no subject)"
    msg["Date"] = formatdate(localtime=True)
    domain = cfg["address"].split("@")[-1] if "@" in cfg["address"] else None
    msg["Message-ID"] = make_msgid(domain=domain)
    refs = ""
    if orig and mode in ("reply", "reply_all") and orig["message_id"]:
        msg["In-Reply-To"] = orig["message_id"]
        refs = " ".join(dict.fromkeys(re.findall(r"<[^<>\s]+>", f"{orig['refs'] or ''} {orig['message_id']}")))
        msg["References"] = refs
    msg["X-Mailer"] = "Navnidhi Stock Management"
    msg.set_content(body or " ")
    msg.add_alternative(_html_body(body), subtype="html")
    names = []
    for fname, content, ctype in files:
        mt, _, st = (ctype or "application/octet-stream").partition("/")
        msg.add_attachment(content, maintype=mt or "application", subtype=st or "octet-stream", filename=fname)
        names.append(fname)
    for att_id in payload.get("forward_attachments") or []:
        content, fname, ctype = attachment(int(att_id))
        mt, _, st = (ctype or "application/octet-stream").partition("/")
        msg.add_attachment(content, maintype=mt or "application", subtype=st or "octet-stream", filename=fname)
        names.append(fname)
    total = sum(len(c) for _, c, _ in files)
    limit_mb = prefs.load()["max_attachment_mb"]
    if total > limit_mb * 1024 * 1024:
        raise HTTPException(413, f"Attachments are larger than {limit_mb} MB")
    try:
        with client.smtp(cfg) as s:
            s.send_message(msg, from_addr=cfg["address"], to_addrs=to + cc + bcc)
    except MailError as exc:
        raise HTTPException(502, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"SMTP: could not send — {exc}") from exc
    raw = msg.as_bytes()
    saved_to_server = False
    if cfg["sent_folder"]:
        try:
            with client.imap(cfg) as conn:
                conn.append(client.q(cfg["sent_folder"]), "(\\Seen)", None, raw)
                saved_to_server = True
        except Exception:  # noqa: BLE001
            log.warning("could not save a copy to %s", cfg["sent_folder"], exc_info=True)
    # local copy (shows in Sent and in the conversation)
    with db.tx() as c:
        mid = _store(c, cfg, SENT_BOX, 0, None, ["\\Seen"], len(raw), raw, direction="out")
        if orig and mid:
            c.execute("UPDATE mail_messages SET customer_code=coalesce(%s, customer_code), category=CASE WHEN %s THEN %s ELSE category END, "
                      "thread_key=coalesce(%s, thread_key) WHERE id=%s",
                      (orig["customer_code"], orig["category"] != "other", orig["category"],
                       orig["thread_key"] if mode in ("reply", "reply_all") else None, mid))
        if orig and mode in ("reply", "reply_all"):
            c.execute("UPDATE mail_messages SET answered=true WHERE id=%s", (orig["id"],))
    if orig and mode in ("reply", "reply_all") and orig["uid"] is not None:
        threading.Thread(target=_imap_flag, args=(orig, "\\Answered", True), daemon=True).start()
    verb = {"reply": "Replied to", "reply_all": "Replied to all on", "forward": "Forwarded"}.get(mode)
    summary = (f"{verb} '{orig['subject'][:80]}'" if orig and verb else f"Sent email '{subject[:80]}'") + f" → {', '.join(to + cc)[:160]}"
    if names:
        summary += f" · {len(names)} attachment(s)"
    activity.record("mail", "send", summary, user=user, customer=(orig or {}).get("customer_code"), entity="mail", entity_id=mid,
                    details=dict(to=to, cc=cc, bcc=bcc, subject=subject, attachments=names, mode=mode))
    return {"ok": True, "id": mid, "message_id": msg["Message-ID"], "saved_to_server": saved_to_server, "me": me}


# ------------------------------------------------------------------ connection test
def test_connection(cfg: dict | None = None) -> dict:
    cfg = cfg or settings.load()
    steps = []
    if not cfg["configured"]:
        return {"ok": False, "steps": [{"name": "Settings", "ok": False, "message": f"Missing in .env: {', '.join(cfg['missing'])}"}]}
    folders = []
    try:
        with client.imap(cfg) as conn:
            folders = client.list_folders(conn)
            steps.append({"name": "IMAP (receive)", "ok": True, "message": f"Signed in to {cfg['imap_host']} · {len(folders)} folders"})
            names = {f["name"] for f in folders}
            for f in cfg["folders"] + ([cfg["sent_folder"]] if cfg["sent_folder"] else []):
                if f not in names and f.upper() != "INBOX":
                    steps.append({"name": f"Folder {f}", "ok": False, "message": "Not found on the server"})
    except MailError as exc:
        steps.append({"name": "IMAP (receive)", "ok": False, "message": str(exc)})
    try:
        with client.smtp(cfg):
            steps.append({"name": "SMTP (send)", "ok": True, "message": f"Signed in to {cfg['smtp_host']}:{cfg['smtp_port']}"})
    except MailError as exc:
        steps.append({"name": "SMTP (send)", "ok": False, "message": str(exc)})
    sent_guess = next((f["name"] for f in folders if "\\Sent" in f["flags"]), None)
    return {"ok": all(s["ok"] for s in steps), "steps": steps, "folders": [f["name"] for f in folders], "sent_folder_hint": sent_guess}
