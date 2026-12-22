"""Billing emails → pre-filled dispatch entries.

"Job Work Billing details for NG / UB …" mails carry the billing table in the mail body (same layout as BILLING DETAILS.xlsx:
Batch no / COIL · Description · Thick · Width · Length · Nos · Packets · QTY · price · Challan), with bill-to, vehicle,
payment terms and charges above it. Here such a mail is turned into the same proposal Dispatch → Billing tables makes
(its lines matched to the customer's pending FG rows), so the Dispatch form opens pre-filled. Nothing is posted here:
the user checks the rows, the invoice number and the date, and presses Post in Dispatch.

"Billing Details for …" (no "Job Work") mails are Lodha stock sales (N- coils): those are shown read-only with links to
the Lodha coils — the Dispatch module books job-work FG sheets only.

A posted dispatch made from a mail carries billing.mail_id, which is how a mail is known to be done.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from ..rm import billing as bill
from ..rm import db
from . import service

IST = ZoneInfo("Asia/Kolkata")
INV_RX = re.compile(r"NS\s*/\s*JW\s*/\s*(\d{2})\s*-\s*(\d{2})\s*/\s*(\d{1,5})", re.I)
INV_NO_RX = re.compile(r"\binv(?:oice)?\.?\s*(?:no\.?|number|#)?\s*[:\-]?\s*(\d{2,5})\b", re.I)
LODHA_COIL_RX = re.compile(r"(?<![A-Z0-9])N\s*-\s*(\d{3,5})(?!\d)")
_parsed: dict = {}


# =========================================================================== helpers
def _msg(mid: int) -> dict:
    acc = service._account(service._cfg(require=False))
    m = db.one("SELECT id, subject, from_name, from_addr, sent_at, stock, customer_code, category, body_html, body_text, "
               "extra, box FROM mail_messages WHERE id=%s AND account=%s", (mid, acc))
    if not m:
        raise HTTPException(404, "Email not found")
    return m


def _parse(m: dict) -> dict:
    html = m.get("body_html") or ""
    key = (m["id"], len(html), hash(html[:2000]))
    hit = _parsed.get(m["id"])
    if hit and hit[0] == key:
        return hit[1]
    r = bill.parse_html(html, title="Email") if "<table" in html.lower() else dict(blocks=[], header={"charges": []})
    if len(r["blocks"]) > 1:                         # one mail = one invoice: tables split by subtotal rows are joined
        first = dict(r["blocks"][0])
        first["lines"] = [ln for b in r["blocks"] for ln in b["lines"]]
        first["qty"] = round(sum(b["qty"] for b in r["blocks"]), 3)
        first["total"] = round(sum(b["total"] or 0 for b in r["blocks"]), 3)
        first["challans"] = sorted({c for b in r["blocks"] for c in b["challans"]})
        first["descs"] = sorted({c for b in r["blocks"] for c in b["descs"]})
        r = dict(blocks=[first], header=r["header"])
    while len(_parsed) >= 40:
        del _parsed[next(iter(_parsed))]
    _parsed[m["id"]] = (key, r)
    return r


def _invoice(m: dict) -> tuple[str | None, int | None]:
    """Invoice number written in the mail (subject / text), if any: ('26-27', 507)."""
    text = f"{m.get('subject') or ''}\n{(m.get('body_text') or '')[:20000]}"
    x = INV_RX.search(text)
    if x:
        return f"{x.group(1)}-{x.group(2)}", int(x.group(3))
    x = INV_NO_RX.search(m.get("subject") or "")
    return (None, int(x.group(1))) if x else (None, None)


def _customer(m: dict, header: dict, block: dict | None) -> str | None:
    from ..config import CUSTOMERS
    codes = {c["code"] for c in CUSTOMERS}
    if m.get("customer_code") in codes:
        return m["customer_code"]
    for t in (header.get("bill_to"), header.get("name")):
        if t:
            code = bill.block_customer(t) or bill.block_customer(re.sub(r"\b(LTD|LIMITED|PVT|PRIVATE|LLP|INDUSTRIES)\b\.?", "", t.upper()).strip())
            if code:
                return code
    if block:                                       # coil prefix NG- / UB- …
        pre = [re.match(r"\s*([A-Z]+)[\s-]*\d", ln["coil"] or "") for ln in block["lines"]]
        pre = [p.group(1) for p in pre if p]
        if pre:
            return bill.block_customer(max(set(pre), key=pre.count))
    return None


def _is_lodha(m: dict, block: dict | None, code: str | None) -> bool:
    if m.get("stock") == "lodha":
        return True
    if m.get("stock") == "jobwork" or code:
        return False
    coils = [ln["coil"] or "" for ln in (block or {}).get("lines", [])]
    return bool(coils) and all(LODHA_COIL_RX.search(c.upper()) for c in coils)


def _local_date(ts) -> str | None:
    if not ts:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(IST).date().isoformat()


def _linked(c, mail_ids: list[int]) -> dict[int, dict]:
    """Dispatches made from these mails (posted one first, else the latest reversed one)."""
    if not mail_ids:
        return {}
    rows = c.execute("SELECT id, invoice_text, invoice_no, fy, dispatch_date, status, created_at, (billing->>'mail_id')::bigint AS mid, "
                     "totals FROM dispatches WHERE billing ? 'mail_id' AND (billing->>'mail_id')::bigint = ANY(%s) "
                     "ORDER BY (status='posted') DESC, id DESC", (list(mail_ids),)).fetchall()
    out: dict[int, dict] = {}
    for r in rows:
        out.setdefault(int(r["mid"]), dict(id=r["id"], invoice_text=r["invoice_text"], invoice_no=r["invoice_no"], fy=r["fy"],
                                           dispatch_date=r["dispatch_date"].isoformat() if r["dispatch_date"] else None,
                                           status=r["status"], qty=(r["totals"] or {}).get("qty")))
    return out


def _mail_info(m: dict) -> dict:
    return dict(id=m["id"], subject=m["subject"], from_=m["from_name"] or m["from_addr"],
                sent_at=m["sent_at"].isoformat() if m["sent_at"] else None, stock=m["stock"], customer_code=m["customer_code"],
                dismissed=(m.get("extra") or {}).get("bill_dismissed"))


def _block_out(blk: dict, mid: int, code: str | None, inv: tuple, ddate: str | None, fy: str) -> dict:
    return dict(id=f"mail:{mid}", sheet="Email", customer=code, invoice=inv[1], invoice_fy=inv[0], fy=fy, row=blk["row"],
                unit=blk["unit"], qty=blk["qty"], total=blk["total"], header=blk["header"], lines=blk["lines"],
                challans=[x for x in blk["challans"] if x and x != "-"], challan_date=blk["challan_date"], dispatch_date=ddate,
                mail_id=mid)


def _status(m: dict, link: dict | None, prop: dict | None, has_fg: bool, code: str | None, wip_all: bool) -> str:
    if link and link["status"] == "posted":
        return "dispatched"
    if not code:
        return "no_customer"
    if not has_fg:
        return "no_fg"
    if not prop["lines"] and not prop["unmatched"] and prop.get("scrap"):
        return "scrap_only"
    if prop["lines"] and not prop["unmatched"]:
        return "ready"
    if prop["unmatched"] and wip_all:
        return "awaiting_fg"
    return "partial" if prop["lines"] else "unmatched"


# =========================================================================== one mail
def view(mid: int) -> dict:
    """A billing mail as a dispatch proposal (job work) or a read-only Lodha bill."""
    from ..rm import dispatch as dsp
    from ..rm import fgsheet as fs
    m = _msg(mid)
    p = _parse(m)
    if not p["blocks"]:
        raise HTTPException(422, "No billing table (Batch no / COIL … QTY) found in this email")
    blk = p["blocks"][0]
    header = p["header"]
    code = _customer(m, header, blk)
    ddate = _local_date(m["sent_at"])
    fy = fs.fy_of(datetime.fromisoformat(ddate).date()) if ddate else blk["fy"]
    no_qty = [dict(r=ln["r"], coil=ln["coil"], width=ln["width"], length=ln["length"], nos=ln["nos"])
              for ln in blk["lines"] if ln["qty"] is None]
    base = dict(mail=_mail_info(m), header=header, no_qty=no_qty)
    if _is_lodha(m, blk, code):
        coils: dict[str, dict] = {}
        for ln in blk["lines"]:
            k = LODHA_COIL_RX.search((ln["coil"] or "").upper())
            key = f"N-{k.group(1)}" if k else (ln["coil"] or "?")
            x = coils.setdefault(key, dict(coil=key, lodha=bool(k), lines=0, qty=0.0, nos=0.0, grades=set(), sizes=set()))
            x["lines"] += 1
            x["qty"] += ln["qty"] or 0
            x["nos"] += ln["nos"] or 0
            if ln["grade"]:
                x["grades"].add(str(ln["grade"]))
            x["sizes"].add(f"{ln['thick'] or ''} × {ln['width'] or ''}" + (f" × {ln['length']}" if ln["length"] and ln["length"] != "COIL" else ""))
        cl = [dict(x, qty=round(x["qty"], 3), grades=sorted(x["grades"]), sizes=sorted(x["sizes"])) for x in coils.values()]
        return dict(base, kind="lodha", customer=None, status="lodha",
                    block=_block_out(blk, mid, None, (None, None), ddate, fy), coils=cl)
    inv = _invoice(m)
    with db.tx() as c:
        v = fs.read_customer_fg(c, code) if code else None
        pend = [dict(r) for r in (v["rows"] if v else []) if r["status"] == "PENDING" and r["qty"] > dsp.TOL]
        pre = dsp._series_prefix(pend)
        prop = bill.match(blk, pend, pre, dsp.tolerance_rules(c)["pcs_spread"]) if code else dict(lines=[], groups=[], unmatched=[dict(r=ln["r"], coil=ln["coil"], width=ln["width"],
                                                                                    length=ln["length"], qty=ln["qty"], desc=ln["desc"])
                                                                               for ln in blk["lines"] if ln["qty"] is not None],
                                                            scrap=[], scrap_qty=0, billed=blk["qty"], billed_fg=blk["qty"],
                                                            matched_fg=0, billed_matched=0)
        wip = dsp._wip_rows(c) if prop["unmatched"] and v else []
        for u in prop["unmatched"]:
            u["in_wip"] = dsp._in_wip(u, wip, pre) if wip else None
        idx = dsp.invoice_index(c)
        nxt = dsp.next_invoice(c, inv[0] or fy, idx)
        already = [x for x in idx.get((inv[0] or fy, inv[1]), [])] if inv[1] else []
        link = _linked(c, [mid]).get(mid)
    wip_all = bool(prop["unmatched"]) and all(u.get("in_wip") for u in prop["unmatched"])
    status = _status(m, link, prop, bool(v and v.get("sheet")), code, wip_all)
    veh = header.get("vehicle")
    note = " · ".join(x for x in [f"Vehicle {veh}" if veh else None, f"from email “{(m['subject'] or '').strip()[:80]}”"] if x)
    return dict(base, kind="jobwork", customer=code, status=status, has_fg=bool(v and v.get("sheet")),
                block=_block_out(blk, mid, code, inv, ddate, fy), proposal=prop, already=already, dispatch=link,
                suggested_invoice=nxt, note=note)


# =========================================================================== queue
def _rows(days: int) -> list[dict]:
    acc = service._account(service._cfg(require=False))
    return db.all_("SELECT id, subject, from_name, from_addr, sent_at, stock, customer_code, category, body_html, body_text, extra, "
                   "seen FROM mail_messages WHERE account=%s AND category='billing' AND box NOT IN ('trash','spam','drafts','sent') "
                   "AND direction IS DISTINCT FROM 'out' AND sent_at > now() - make_interval(days => %s) AND body_html ILIKE '%%<table%%' "
                   "ORDER BY sent_at DESC, id DESC", (acc, max(1, min(int(days), 3650))))


def queue(days: int = 120, show: str = "open") -> dict:
    """Job-work billing mails with what loading each one into Dispatch would do.

    show: open (not dispatched, not dismissed) · done (dispatched) · dismissed · all
    """
    from ..rm import dispatch as dsp
    from ..rm import fgsheet as fs
    rows = _rows(days)
    items, lodha = [], 0
    with db.tx() as c:
        links = _linked(c, [r["id"] for r in rows])
        pend_cache: dict[str, tuple] = {}
        wip = None
        spread = None
        for m in rows:
            p = _parse(m)
            if not p["blocks"]:
                continue
            blk = p["blocks"][0]
            code = _customer(m, p["header"], blk)
            if _is_lodha(m, blk, code):
                lodha += 1
                continue
            link = links.get(m["id"])
            prop, has_fg, wip_all = None, False, False
            if code:
                if code not in pend_cache:
                    v = fs.read_customer_fg(c, code)
                    pend = [dict(r) for r in (v["rows"] if v else []) if r["status"] == "PENDING" and r["qty"] > dsp.TOL]
                    pend_cache[code] = (pend, dsp._series_prefix(pend), bool(v and v.get("sheet")))
                pend, pre, has_fg = pend_cache[code]
                if spread is None:
                    spread = dsp.tolerance_rules(c)["pcs_spread"]
                prop = bill.match(blk, [dict(r) for r in pend], pre, spread)
                if prop["unmatched"] and has_fg:
                    wip = dsp._wip_rows(c) if wip is None else wip
                    wip_all = all(dsp._in_wip(u, wip, pre) for u in prop["unmatched"])
            status = _status(m, link, prop, has_fg, code, wip_all)
            dismissed = (m.get("extra") or {}).get("bill_dismissed")
            group = "done" if status == "dispatched" else ("dismissed" if dismissed else "open")
            items.append(dict(message_id=m["id"], subject=m["subject"], from_=m["from_name"] or m["from_addr"],
                              sent_at=m["sent_at"].isoformat() if m["sent_at"] else None, seen=m["seen"], customer=code,
                              vehicle=p["header"].get("vehicle"), lines=len(blk["lines"]), qty=blk["qty"],
                              coils=sorted({ln["coil"] for ln in blk["lines"] if ln["coil"]})[:8],
                              coil_count=len({ln["coil"] for ln in blk["lines"] if ln["coil"]}),
                              no_qty=sum(1 for ln in blk["lines"] if ln["qty"] is None),
                              status=status, group=group, dismissed=dismissed, dispatch=link,
                              matched_rows=len(prop["lines"]) if prop else 0, matched_qty=prop["matched_fg"] if prop else 0,
                              unmatched=len(prop["unmatched"]) if prop else len(blk["lines"])))
    counts = {k: sum(1 for x in items if x["group"] == k) for k in ("open", "done", "dismissed")}
    if show != "all":
        items = [x for x in items if x["group"] == show]
    return dict(items=items, counts=counts, lodha_skipped=lodha, days=days)


def open_count() -> int:
    """Sidebar count: job-work billing mails not dispatched and not dismissed (no FG matching — cheap)."""
    try:
        rows = _rows(120)
        keep = []
        for m in rows:
            if (m.get("extra") or {}).get("bill_dismissed"):
                continue
            p = _parse(m)
            if not p["blocks"]:
                continue
            blk = p["blocks"][0]
            if _is_lodha(m, blk, _customer(m, p["header"], blk)):
                continue
            keep.append(m["id"])
        with db.tx() as c:
            links = _linked(c, keep)
        return sum(1 for i in keep if not (links.get(i) and links[i]["status"] == "posted"))
    except Exception:  # noqa: BLE001
        return 0


def dismiss(mid: int, on: bool, user: dict) -> dict:
    _msg(mid)
    if on:
        val = {"by": user.get("username"), "at": datetime.now().isoformat(timespec="seconds")}
        db.one("UPDATE mail_messages SET extra = coalesce(extra, '{}'::jsonb) || jsonb_build_object('bill_dismissed', %s::jsonb) "
               "WHERE id=%s RETURNING id", (Jsonb(val), mid))
    else:
        db.one("UPDATE mail_messages SET extra = coalesce(extra, '{}'::jsonb) - 'bill_dismissed' WHERE id=%s RETURNING id", (mid,))
    return {"ok": True, "message_id": mid, "dismissed": on}
