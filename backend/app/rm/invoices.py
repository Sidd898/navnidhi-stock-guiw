"""Invoices (PDF) → billing details → dispatch.

The user uploads up to 10 tax-invoice PDFs (NAVNIDHI STEEL LLP e-invoices: "Invoice No : NS/JW/26-27/0573", the receiver
"Name : NG INDUSTRIES (LABOUR)", one item per billed group with its coils "NG-1337 / NG-1340", size "1.00 X 61.7 X COIL
...10PCS" and quantity in MT). For every invoice the app

1. reads the invoice (number, date, customer, vehicle, items: coils · size · pcs · qty);
2. looks for its billing details — the "Job Work Billing details" emails and the uploaded BILLING DETAILS tables —
   by invoice number, total quantity and coil numbers (one request per invoice, so the screen shows real progress);
3. checks every invoice item against the billing lines (coils, pcs, qty);
4. exports everything customer-wise to Excel, and opens the dispatch form pre-filled from the billing details with the
   invoice number and date of the PDF (nothing is posted until the user confirms in Dispatch).

When no billing details are found the invoice items themselves can be used as the billing lines.
"""
from __future__ import annotations

import io
import json
import re
import secrets
import shutil
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import HTTPException

from ..config import CUSTOMERS, DATA_DIR
from ..utils import norm
from . import billing as bill
from . import db
from . import fgsheet as fs

INV_DIR = DATA_DIR / "invoices"
MAX_FILES = 10
MAX_BYTES = 15 * 1024 * 1024
KEEP_BATCHES = 40
_lock = threading.Lock()

_INV_RX = re.compile(r"Invoice\s*No\.?\s*:?\s*([A-Z]{1,4}\s*/\s*[A-Z]{1,4}\s*/\s*(\d{2})\s*-\s*(\d{2})\s*/\s*(\d{1,6}))"
                     r"\s*(\d{1,2}[-./]\d{1,2}[-./]\d{2,4})?", re.I)
_DATE_RX = re.compile(r"(\d{1,2})[-./](\d{1,2})[-./](\d{2,4})")
_ITEM_RX = re.compile(r"^(\d{1,3})\s+(.+?)\s+(-?[\d,]+\.\d{2})([\d,]+\.\d{2})\s*(MT|KGS?|NOS|PCS|TON)\s*(\d+\.\d{3})(\d{4,8})\s*$",
                      re.I)
_ITEM_RX2 = re.compile(r"^(\d{1,3})\s+(.+?)\s+(-?[\d,]+\.\d{2})([\d,]+\.\d{2})\s*(MT|KGS?|NOS|PCS|TON)\s*(\d+(?:\.\d{1,3})?)(\d{6,8})\s*$",
                       re.I)
_SIZE_RX = re.compile(r"(\d+(?:\.\d+)?)\s*(?:MM)?\s*X\s*(\d+(?:\.\d+)?)\s*(?:MM)?\s*X\s*(COILS?|\d+(?:\.\d+)?)\s*[.\s]*?(\d+)\s*(?:PCS|PC|NOS|COILS?)\b",
                      re.I)
_COIL_TOK = re.compile(r"\b([A-Z]{1,4})\s*-\s*(\d{2,6})(?:\s*-?\s*([A-Z])\b)?")
_TOTAL_RX = re.compile(r"^Total\s+([\d,]+\.\d{2})\s*(\d+\.\d{3})\s*$", re.I)


# =========================================================================== storage
def _bdir(bid: str) -> Path:
    if not re.fullmatch(r"\d{8}_\d{6}_[0-9a-f]{6}", bid or ""):
        raise HTTPException(404, "Invoice batch not found")
    return INV_DIR / bid


def _load(bid: str) -> dict:
    p = _bdir(bid) / "batch.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise HTTPException(404, "Invoice batch not found") from None


def _save(b: dict) -> None:
    d = _bdir(b["id"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "batch.json.tmp"
    tmp.write_text(json.dumps(b, ensure_ascii=False, default=str, indent=1), encoding="utf-8")
    tmp.replace(d / "batch.json")


def _prune() -> None:
    if not INV_DIR.exists():
        return
    dirs = sorted((p for p in INV_DIR.iterdir() if p.is_dir()), key=lambda p: p.name)
    for p in dirs[:-KEEP_BATCHES]:
        shutil.rmtree(p, ignore_errors=True)


def batches(limit: int = 15) -> list[dict]:
    if not INV_DIR.exists():
        return []
    out = []
    for p in sorted((p for p in INV_DIR.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)[:limit]:
        try:
            b = json.loads((p / "batch.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append(dict(id=b["id"], created_at=b["created_at"], created_by=b.get("created_by"), count=len(b["invoices"]),
                        searched=sum(1 for x in b["invoices"] if x.get("result")),
                        found=sum(1 for x in b["invoices"] if (x.get("result") or {}).get("status") in ("found", "dispatched")),
                        customers=sorted({x.get("customer_label") or "?" for x in b["invoices"]})))
    return out


# =========================================================================== reading the PDF
def _num(s) -> float | None:
    try:
        return float(str(s).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _iso(s: str | None) -> str | None:
    m = _DATE_RX.search(s or "")
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    y = y + 2000 if y < 100 else y
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def _field(text: str, label: str) -> str | None:
    m = re.search(rf"{label}\s*:\s*(.+)", text, re.I)
    return m.group(1).strip() if m else None


def detect_customer(name: str | None, coils: list[str] | None = None) -> str | None:
    """'NG INDUSTRIES (LABOUR)' → NG · 'Llabdhi Manufacturing LLP (Labour)' → LLABDHI."""
    t = re.sub(r"\((?:LABOU?R|JOB\s*WORK|JW)\)", " ", (name or "").upper())
    t = re.sub(r"[^A-Z0-9& ]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if t:
        short = re.sub(r"\b(LTD|LIMITED|PVT|PRIVATE|LLP|INDUSTRIES|INDUSTRY|MANUFACTURING|MFG|STEELS?|STAINLESS|METALS?|"
                       r"CO|COMPANY|CORPORATION|ENTERPRISES?|AND|THE|INDIA|M S)\b", " ", t)
        short = re.sub(r"\s+", " ", short).strip()
        legal = re.sub(r"\s+", " ", re.sub(r"\b(LTD|LIMITED|PVT|PRIVATE|LLP|M S|INDIA|CO|COMPANY)\b", " ", t)).strip()
        for cand in (t, legal, legal.replace(" ", ""), short, short.replace(" ", "")):
            code = bill.block_customer(cand) if cand else None
            if code:
                return code
        tn = norm(t)
        for c in CUSTOMERS:
            names = [c["code"], c.get("name") or "", *c.get("aliases", [])]
            for n in names:
                nn = norm(n)
                if len(nn) >= 4 and (tn.startswith(nn) or nn == norm(short)):
                    return c["code"]
    pre = [m.group(1) for c in (coils or []) for m in [_COIL_TOK.search(c.upper())] if m]
    if pre:
        return bill.block_customer(max(set(pre), key=pre.count))
    return None


def _label(code: str | None, name: str | None) -> str:
    if code:
        return code
    t = re.sub(r"\((?:LABOU?R|JOB\s*WORK|JW)\)", "", (name or "").upper()).strip()
    t = re.sub(r"\b(PVT|PRIVATE|LTD|LIMITED|LLP)\b\.?", "", t).strip(" .,-")
    return t[:28] or "Unknown customer"


def _items(lines: list[str]) -> list[dict]:
    start = next((i for i, ln in enumerate(lines) if re.search(r"No\.\s*of\s*Goods|Description\s+of\s+Goods", ln, re.I)), None)
    if start is None:
        start = next((i for i, ln in enumerate(lines) if re.match(r"^Sr\.?\s", ln, re.I)), -1)
    items, cur = [], None
    for ln in lines[start + 1:]:
        s = ln.strip()
        if not s:
            continue
        if re.match(r"^Total\b", s, re.I) or re.match(r"^Total Invoice Value", s, re.I):
            break
        m = _ITEM_RX.match(s) or _ITEM_RX2.match(s)
        if m:
            cur = dict(sr=int(m.group(1)), head=m.group(2).strip(), amount=_num(m.group(3)), rate=_num(m.group(4)),
                       unit=m.group(5).upper(), qty=_num(m.group(6)), hsn=m.group(7), text=[])
            if cur["unit"].startswith("KG") and cur["qty"] and cur["qty"] > 50:
                cur["qty"], cur["unit"] = round(cur["qty"] / 1000, 3), "MT"
            items.append(cur)
            continue
        if cur is not None:
            cur["text"].append(s)
    out = []
    for it in items:
        body = " ".join(it["text"])
        coils, seen, coil_lines = [], set(), []
        for ln in it["text"]:
            toks = _COIL_TOK.findall(ln.upper())
            rest = _COIL_TOK.sub("", ln.upper())
            if toks and not re.search(r"[A-Z]{3,}", re.sub(r"\b(AND|PART|PARTS)\b", "", rest)):
                coil_lines.append(ln.strip())
                for pre, num, sfx in toks:
                    k = f"{pre}-{int(num)}" + (f" {sfx}" if sfx else "")
                    if k not in seen:
                        seen.add(k)
                        coils.append(k)
        size = _SIZE_RX.search(body.upper())
        scrap = bool(re.search(r"\bSCRAP\b", body.upper())) and not size
        thick_list = sorted({float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*MM", body.upper())}) if scrap else []
        desc = [ln for ln in it["text"] if ln.strip() not in coil_lines and not _SIZE_RX.search(ln.upper())]
        coil_line = " / ".join(coil_lines) or None
        out.append(dict(sr=it["sr"], head=it["head"], desc=re.sub(r"\s+", " ", " ".join(desc)).strip(),
                        coils=coils, coil_text=(coil_line or "").strip() or None,
                        thick=_num(size.group(1)) if size else (thick_list[0] if len(thick_list) == 1 else None),
                        thick_list=thick_list,
                        width=size.group(2) if size else None,
                        length=("COIL" if size and size.group(3).upper().startswith("COIL") else size.group(3)) if size else None,
                        pcs=int(size.group(4)) if size else None,
                        qty=it["qty"], unit=it["unit"], rate=it["rate"], amount=it["amount"], hsn=it["hsn"], scrap=scrap))
    return out


def parse_pdf(data: bytes) -> dict:
    try:
        import pypdf
    except ImportError as exc:                     # pragma: no cover
        raise HTTPException(500, "PDF reader missing — run setup again (pip install pypdf)") from exc
    try:
        rd = pypdf.PdfReader(io.BytesIO(data))
        pages = [(p.extract_text() or "") for p in rd.pages[:6]]
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"not a readable PDF ({exc.__class__.__name__})") from exc
    text = next((t for t in pages if re.search(r"Invoice\s*No", t, re.I)), pages[0] if pages else "")
    if len(text.strip()) < 40:
        raise ValueError("the PDF has no text layer (scanned image?) — export the invoice as PDF from the billing software")
    m = _INV_RX.search(text)
    if not m:
        raise ValueError("no invoice number (Invoice No : NS/JW/yy-yy/nnnn) found in the PDF")
    fy, no = f"{m.group(2)}-{m.group(3)}", int(m.group(4))
    inv_date = _iso(m.group(5)) or _iso(_field(text, r"Invoice\s*Date") or "")
    lines = [ln.rstrip() for ln in text.splitlines()]
    name = None
    rx = re.search(r"Details of Receiver[^\n]*\n\s*Name\s*:\s*([^\n]+)", text, re.I)
    if rx:
        name = rx.group(1).strip()
    name = name or _field(text, "Name")
    challan = re.search(r"Challan\s*No\s*:\s*(\S+)\s+(\d{1,2}-\d{1,2}-\d{4})?", text, re.I)
    order = re.search(r"Order\s*No\s*:\s*(.+?)\s+(\d{1,2}-\d{1,2}-\d{4})", text, re.I)
    gst = re.search(r"GSTIN/Unique ID\s*:\s*([0-9A-Z]{15})", text, re.I)
    items = _items(lines)
    tot_qty = tot_amt = None
    for ln in lines:
        t = _TOTAL_RX.match(ln.strip())
        if t:
            tot_amt, tot_qty = _num(t.group(1)), _num(t.group(2))
            break
    if tot_qty is None and items:
        tot_qty = round(sum(i["qty"] or 0 for i in items), 3)
    final = re.search(r"Final Amount\s+([\d,]+\.\d{2})", text, re.I)
    coils = [c for i in items for c in i["coils"]]
    code = detect_customer(name, coils)
    warn = []
    if items and tot_qty is not None and abs(sum(i["qty"] or 0 for i in items) - tot_qty) > 0.0015:
        warn.append(f"Item quantities add up to {sum(i['qty'] or 0 for i in items):.3f}, the invoice total is {tot_qty:.3f}")
    if not items:
        warn.append("No item lines could be read from the invoice")
    return dict(invoice_text=re.sub(r"\s+", "", m.group(1)).upper(), fy=fy, invoice_no=no, date=inv_date,
                customer=code, customer_name=name, customer_label=_label(code, name), gstin=gst.group(1) if gst else None,
                vehicle=(_field(text, r"Vehicle\s*No") or "").split()[0] if _field(text, r"Vehicle\s*No") else None,
                payment_terms=_field(text, r"Payment\s*Terms"),
                challan=challan.group(1) if challan else None, order=(order.group(1).strip() if order else None),
                items=items, total_qty=tot_qty, total_amount=tot_amt, final_amount=_num(final.group(1)) if final else None,
                scrap_only=bool(items) and all(i["scrap"] for i in items), coils=coils, warnings=warn)


# =========================================================================== upload
def upload(files: list[tuple[str, bytes]], user: dict) -> dict:
    if not files:
        raise HTTPException(422, "Choose the invoice PDFs to upload")
    if len(files) > MAX_FILES:
        raise HTTPException(422, f"Up to {MAX_FILES} invoices at a time — {len(files)} were chosen")
    bid = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + secrets.token_hex(3)
    d = _bdir(bid)
    d.mkdir(parents=True, exist_ok=True)
    out = []
    seen = {}
    for i, (fname, data) in enumerate(files):
        safe = re.sub(r"[^A-Za-z0-9._ -]+", "_", Path(fname or f"invoice{i + 1}.pdf").name).strip() or f"invoice{i + 1}.pdf"
        item = dict(idx=i, file=safe, stored=f"{i + 1:02d}_{safe}", size=len(data), result=None)
        if len(data) > MAX_BYTES:
            item.update(status="error", error="File is larger than 15 MB")
        elif not (safe.lower().endswith(".pdf") or data[:5] == b"%PDF-"):
            item.update(status="error", error="Not a PDF file")
        else:
            (d / item["stored"]).write_bytes(data)
            try:
                item.update(status="parsed", **parse_pdf(data))
                key = (item["fy"], item["invoice_no"])
                if key in seen:
                    item["warnings"] = item["warnings"] + [f"Same invoice as file {seen[key]}"]
                seen.setdefault(key, item["file"])
            except ValueError as exc:
                item.update(status="error", error=str(exc))
        item.setdefault("customer_label", "Unreadable")
        out.append(item)
    b = dict(id=bid, created_at=datetime.now().isoformat(timespec="seconds"), created_by=user.get("username"), invoices=out)
    with _lock:
        _save(b)
        _prune()
    return b


def remove_batch(bid: str) -> dict:
    """Delete one upload (its PDFs and results)."""
    b = _load(bid)
    with _lock:
        shutil.rmtree(_bdir(bid), ignore_errors=True)
    return dict(removed=bid, count=len(b["invoices"]), files=[x["file"] for x in b["invoices"]])


def remove_invoice(bid: str, idx: int) -> dict:
    """Delete one invoice PDF from an upload; the upload goes too when it was the last one."""
    with _lock:
        b = _load(bid)
        inv = next((x for x in b["invoices"] if x["idx"] == idx), None)
        if not inv:
            raise HTTPException(404, "Invoice not found")
        (_bdir(bid) / inv["stored"]).unlink(missing_ok=True)
        b["invoices"] = [x for x in b["invoices"] if x["idx"] != idx]
        if not b["invoices"]:
            shutil.rmtree(_bdir(bid), ignore_errors=True)
            return dict(removed=inv["file"], batch=None)
        _save(b)
    return dict(removed=inv["file"], batch=b)


def get(bid: str) -> dict:
    return _load(bid)


def pdf_path(bid: str, idx: int) -> tuple[Path, str]:
    b = _load(bid)
    inv = next((x for x in b["invoices"] if x["idx"] == idx), None)
    if not inv:
        raise HTTPException(404, "Invoice not found")
    p = _bdir(bid) / inv["stored"]
    if not p.exists():
        raise HTTPException(404, "The PDF is no longer stored")
    return p, inv["file"]


# =========================================================================== finding the billing details
def _serials(texts, prefix: str | None) -> set[str]:
    out = set()
    for t in texts:
        for s, _b, _sfx in bill._ids(t or "", prefix):
            if s:
                out.add(s)
    return out


def _item_check(inv: dict, blk: dict, prefix: str | None) -> list[dict]:
    """Every invoice item against the billing lines of the same coils (or, for scrap items, the same thickness)."""
    lines = [ln for ln in blk["lines"] if ln["qty"] is not None]
    used: set[int] = set()
    out = []
    for it in inv["items"]:
        if it["scrap"]:
            th = set(it["thick_list"] or ([it["thick"]] if it["thick"] else []))
            ls = [ln for ln in lines if ln.get("scrap") and ln["r"] not in used and (not th or (ln["thick"] in th))]
        else:
            S = _serials(it["coils"] or [it["coil_text"] or ""], prefix)
            ls = [ln for ln in lines if not ln.get("scrap") and ln["r"] not in used and S & _serials([ln["coil"]], prefix)]
        used.update(ln["r"] for ln in ls)
        pcs_b = sum(bill._line_nos(ln) or 0 for ln in ls) if ls and all(bill._line_nos(ln) for ln in ls) else None
        qty_b = round(sum(ln["qty"] for ln in ls), 3) if ls else 0.0
        dq = round(qty_b - (it["qty"] or 0), 3)
        pcs_ok = it["pcs"] is None or pcs_b is None or abs(pcs_b - it["pcs"]) < 0.01
        state = "missing" if not ls else ("ok" if abs(dq) <= 0.0015 and pcs_ok else "mismatch")
        out.append(dict(sr=it["sr"], coils=it["coils"], scrap=it["scrap"], size=_size_txt(it), inv_pcs=it["pcs"],
                        inv_qty=it["qty"], bill_pcs=pcs_b, bill_qty=qty_b, diff=dq, lines=[ln["r"] for ln in ls],
                        state=state, pcs_ok=pcs_ok))
    extra = [ln for ln in lines if ln["r"] not in used]
    if extra:
        out.append(dict(sr=None, coils=sorted({ln["coil"] for ln in extra if ln["coil"]})[:8], scrap=False,
                        size="not on the invoice", inv_pcs=None, inv_qty=0.0, bill_pcs=None,
                        bill_qty=round(sum(ln["qty"] for ln in extra), 3), diff=round(sum(ln["qty"] for ln in extra), 3),
                        lines=[ln["r"] for ln in extra], state="extra", pcs_ok=True))
    return out


def _size_txt(it: dict) -> str:
    if it["scrap"]:
        return (", ".join(f"{t:g}" for t in it["thick_list"]) + " mm " if it["thick_list"] else "") + "scrap"
    if it["width"]:
        return f"{it['thick']:g} × {it['width']} × {it['length'] or 'COIL'}" + (f" · {it['pcs']} pcs" if it["pcs"] else "")
    return it["head"][:40]


def _candidates(inv: dict) -> list[dict]:
    """Billing details that may belong to the invoice: billing emails + the uploaded billing tables."""
    from ..mail import bill_actions as ba
    from ..mail import service
    out = []
    d0 = date.fromisoformat(inv["date"]) if inv.get("date") else date.today()
    try:
        acc = service._account(service._cfg(require=False))
    except Exception:  # noqa: BLE001
        acc = None
    if acc:
        rows = db.all_("SELECT id, subject, from_name, from_addr, sent_at, stock, customer_code, category, body_html, body_text, "
                       "extra, box FROM mail_messages WHERE account=%s AND (category='billing' OR subject ILIKE '%%billing%%') "
                       "AND box NOT IN ('trash','spam','drafts','sent') AND direction IS DISTINCT FROM 'out' "
                       "AND sent_at BETWEEN %s AND %s AND body_html ILIKE '%%<table%%' ORDER BY sent_at DESC LIMIT 400",
                       (acc, datetime.combine(d0 - timedelta(days=150), datetime.min.time()),
                        datetime.combine(d0 + timedelta(days=10), datetime.max.time())))
        for m in rows:
            try:
                p = ba._parse(m)
            except Exception:  # noqa: BLE001
                continue
            if not p["blocks"]:
                continue
            blk = p["blocks"][0]
            code = ba._customer(m, p["header"], blk)
            fy_no = ba._invoice(m)
            out.append(dict(kind="mail", id=f"mail:{m['id']}", mail_id=m["id"], code=code, block=blk, header=p["header"],
                            invoice_no=fy_no[1], invoice_fy=fy_no[0], label=(m["subject"] or "").strip()[:120],
                            sent_at=m["sent_at"].isoformat() if m["sent_at"] else None,
                            sent_date=m["sent_at"].date() if m["sent_at"] else None,
                            bill_to=p["header"].get("bill_to") or p["header"].get("name"), subject=m["subject"] or ""))
    b = bill.current()
    if b:
        for blk in bill.parse(b["path"]):
            out.append(dict(kind="billing", id=blk["id"], code=bill.block_customer(blk["sheet"]), block=blk, header={},
                            invoice_no=blk["invoice"], invoice_fy=None, label=f"{b['original']} · sheet {blk['sheet']} row {blk['row']}",
                            sent_at=None, sent_date=None, bill_to=None, subject=""))
    return out


def _score(inv: dict, c: dict, prefix: str | None) -> tuple[int, list[str]]:
    why = []
    if inv["customer"] and c["code"] and inv["customer"] != c["code"]:
        return -100, ["other customer"]
    s = 0
    if not inv["customer"]:
        words = [w for w in re.findall(r"[A-Z]{3,}", _label(None, inv["customer_name"])) if w not in ("THE", "AND")]
        hay = (c["subject"] + " " + (c["bill_to"] or "") + " " + c["block"].get("sheet", "")).upper()
        if words and all(w in hay for w in words[:2]):
            s += 20
            why.append("customer name")
        elif c["code"]:
            return -100, ["other customer"]
    blk = c["block"]
    if c["invoice_no"] and c["invoice_no"] == inv["invoice_no"] and (not c["invoice_fy"] or c["invoice_fy"] == inv["fy"]):
        s += 60
        why.append(f"invoice {inv['invoice_no']}")
    tq = inv["total_qty"]
    if tq is not None and blk["qty"] is not None:
        dq = abs(blk["qty"] - tq)
        if dq <= 0.0015:
            s += 30
            why.append(f"total {tq:.3f} MT")
        elif dq <= 0.05:
            s += 10
            why.append(f"total {blk['qty']:.3f} ≈ {tq:.3f}")
        elif dq > max(0.5, tq * 0.25):
            s -= 15
    inv_s = _serials([x for it in inv["items"] for x in (it["coils"] or [it["coil_text"] or ""])], prefix)
    blk_s = _serials([ln["coil"] for ln in blk["lines"] if not ln.get("scrap")], prefix)
    if inv_s and blk_s:
        ov = len(inv_s & blk_s) / len(inv_s)
        if ov:
            s += round(25 * ov)
            why.append(f"{len(inv_s & blk_s)}/{len(inv_s)} coils")
        else:
            s -= 25
    elif inv["scrap_only"] and blk["lines"] and all(ln.get("scrap") for ln in blk["lines"] if ln["qty"] is not None):
        s += 10
        why.append("scrap lines")
    elif bool(inv_s) != bool(blk_s):
        s -= 10
    chk = _item_check(inv, blk, prefix)
    if chk and all(x["state"] == "ok" for x in chk):
        s += 15
        why.append("every item matches")
    if c["sent_date"] and inv.get("date"):
        gap = (date.fromisoformat(inv["date"]) - c["sent_date"]).days
        if -2 <= gap <= 15:
            s += 5
    return s, why


def search(bid: str, idx: int) -> dict:
    """Find the billing details of invoice `idx` of the batch (one invoice per call — the client shows the progress)."""
    from . import dispatch as dsp
    b = _load(bid)
    inv = next((x for x in b["invoices"] if x["idx"] == idx), None)
    if not inv:
        raise HTTPException(404, "Invoice not found")
    if inv["status"] == "error":
        res = dict(status="error", message=inv.get("error"))
    else:
        prefix = None
        pre = [re.match(r"([A-Z]+)-", c) for c in inv["coils"]]
        pre = [p.group(1) for p in pre if p]
        if pre:
            prefix = max(set(pre), key=pre.count)
        cands = []
        for c in _candidates(inv):
            sc, why = _score(inv, c, prefix)
            if sc >= 50:
                cands.append((sc, why, c))
        cands.sort(key=lambda t: (-t[0], t[2]["kind"] != "mail"))
        with db.tx() as cx:
            idx_all = dsp.invoice_index(cx)
            used = [x for x in idx_all.get((inv["fy"], inv["invoice_no"]), [])]
            links = {}
            mids = [c["mail_id"] for _s, _w, c in cands if c["kind"] == "mail"]
            if mids:
                from ..mail import bill_actions as ba
                links = ba._linked(cx, mids)
        res = dict(status="not_found", candidates=[], used_in_fg=dict(rows=len(used), qty=fs.r3(sum(x["qty"] for x in used)),
                                                                     customers=sorted({x["customer"] for x in used})) if used else None)
        for sc, why, c in cands[:4]:
            blk = c["block"]
            link = links.get(c.get("mail_id")) if c["kind"] == "mail" else None
            res["candidates"].append(dict(kind=c["kind"], id=c["id"], mail_id=c.get("mail_id"), label=c["label"],
                                          sent_at=c["sent_at"], score=sc, why=why, qty=blk["qty"], lines=len(blk["lines"]),
                                          vehicle=(c["header"] or {}).get("vehicle"), dispatch=link,
                                          check=_item_check(inv, blk, prefix),
                                          billing_lines=[dict(r=ln["r"], coil=ln["coil"], desc=ln["desc"], thick=ln["thick"],
                                                              width=ln["width"], length=ln["length"], nos=bill._line_nos(ln),
                                                              qty=ln["qty"], scrap=bool(ln.get("scrap")), challan=ln["challan"],
                                                              challan_date=ln["challan_date"]) for ln in blk["lines"]]))
        if res["candidates"]:
            best = res["candidates"][0]
            res.update(status="found", source=best)
        if used:
            res["status"] = "dispatched"
        if inv.get("scrap_only") and res["status"] == "found":
            res["note"] = "Scrap only — no FG rows to dispatch; the billing details are exported for the record"
    res["searched_at"] = datetime.now().isoformat(timespec="seconds")
    with _lock:
        b = _load(bid)
        for x in b["invoices"]:
            if x["idx"] == idx:
                x["result"] = res
        _save(b)
    return dict(idx=idx, customer_label=inv.get("customer_label"), result=res)


# =========================================================================== dispatch from an invoice
def _invoice_block(bid: str, inv: dict) -> dict:
    lines = []
    for it in inv["items"]:
        lines.append(dict(r=it["sr"], coil=it["coil_text"] or " / ".join(it["coils"]) or None, desc=it["desc"] or it["head"],
                          grade=None, thick=it["thick"], width="SCRAP" if it["scrap"] else (it["width"] or ""),
                          length=it["length"] or "", nos=float(it["pcs"]) if it["pcs"] else None, packets=None, qty=it["qty"],
                          inherited=False, scrap=it["scrap"], price=str(it["rate"]) if it["rate"] else None, challan=None,
                          challan_date=None))
    return dict(id=f"inv:{bid}:{inv['idx']}", sheet="Invoice", row=0, invoice=inv["invoice_no"], invoice_raw=None,
                lines=lines, total=inv["total_qty"], header=[], unit="MT", qty=fs.r3(sum(ln["qty"] or 0 for ln in lines)),
                challan_date=None, fy=inv["fy"], challans=[], descs=sorted({ln["desc"] for ln in lines if ln["desc"]}))


def dispatch_view(bid: str, idx: int, source: str | None = None) -> dict:
    """The dispatch form contents for invoice `idx`: its billing details (or its own items) matched to the pending FG."""
    from . import dispatch as dsp
    b = _load(bid)
    inv = next((x for x in b["invoices"] if x["idx"] == idx), None)
    if not inv or inv["status"] == "error":
        raise HTTPException(404, "Invoice not found or not readable")
    res = inv.get("result") or {}
    src = source or ((res.get("source") or {}).get("id")) or "invoice"
    if src != "invoice" and src not in {c["id"] for c in res.get("candidates") or []}:
        raise HTTPException(422, "That billing source was not found for this invoice — search again")
    if src.startswith("mail:"):
        from ..mail import bill_actions as ba
        v = ba.view(int(src.split(":", 1)[1]))
        if v.get("kind") != "jobwork":
            raise HTTPException(422, "That email is a Lodha bill — not a job-work dispatch")
    elif src == "invoice":
        code = inv["customer"]
        if not code:
            raise HTTPException(422, f"Customer '{inv.get('customer_name')}' is not set up in the app")
        blk = _invoice_block(bid, inv)
        with db.tx() as c:
            fgv = fs.read_customer_fg(c, code)
            pend = [dict(r) for r in (fgv["rows"] if fgv else []) if r["status"] == "PENDING" and r["qty"] > dsp.TOL]
            pre = dsp._series_prefix(pend)
            prop = bill.match(blk, pend, pre, dsp.tolerance_rules(c)["pcs_spread"])
            wip = dsp._wip_rows(c) if prop["unmatched"] else []
            for u in prop["unmatched"]:
                u["in_wip"] = dsp._in_wip(u, wip, pre)
        v = dict(block=dict(blk, customer=code), proposal=prop, already=[])
    else:
        v = dsp.billing_block(src)
    blk = v["block"]
    if v["block"].get("customer") and inv["customer"] and v["block"]["customer"] != inv["customer"]:
        raise HTTPException(422, f"The billing details are for {v['block']['customer']}, the invoice for {inv['customer']}")
    blk.update(invoice=inv["invoice_no"], invoice_fy=inv["fy"], dispatch_date=inv.get("date"),
               customer=blk.get("customer") or inv["customer"])
    v["invoice_doc"] = dict(batch=bid, idx=idx, file=inv["file"], invoice_text=inv["invoice_text"], invoice_no=inv["invoice_no"],
                            fy=inv["fy"], date=inv.get("date"), vehicle=inv.get("vehicle"), total_qty=inv["total_qty"],
                            customer_name=inv.get("customer_name"), source=src,
                            check=next((c["check"] for c in res.get("candidates") or [] if c["id"] == src), None),
                            items=[dict(sr=it["sr"], coils=it["coils"], size=_size_txt(it), pcs=it["pcs"], qty=it["qty"],
                                        scrap=it["scrap"]) for it in inv["items"]])
    if inv.get("vehicle"):
        v["note"] = " · ".join(x for x in [f"Vehicle {inv['vehicle']}", f"invoice PDF {inv['file']}"] if x)
    else:
        v["note"] = f"invoice PDF {inv['file']}"
    return v


# =========================================================================== Excel (customer-wise)
def excel(bid: str) -> tuple[bytes, str]:
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    b = _load(bid)
    wb = openpyxl.Workbook()
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="1E3A8A")
    head_font = Font(bold=True, color="FFFFFF")
    inv_fill = PatternFill("solid", fgColor="DBEAFE")
    st_fill = {"ok": "DCFCE7", "mismatch": "FEF3C7", "missing": "FEE2E2", "extra": "FEF3C7"}
    thin = Side(style="thin", color="CBD5E1")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Invoices → billing details", f"batch {bid}", f"exported {datetime.now():%d.%m.%Y %H:%M}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([])
    hdr = ["Customer", "Invoice", "Date", "Invoice qty (MT)", "Items", "Status", "Billing details found in", "Billing qty (MT)",
           "Check", "Vehicle", "File"]
    ws.append(hdr)
    for i in range(1, len(hdr) + 1):
        c = ws.cell(row=3, column=i)
        c.fill, c.font, c.border = head_fill, head_font, box
    groups: dict[str, list] = {}
    for inv in b["invoices"]:
        groups.setdefault(inv.get("customer_label") or "Unreadable", []).append(inv)
    for label in sorted(groups):
        for inv in groups[label]:
            res = inv.get("result") or {}
            src = res.get("source") or {}
            chk = src.get("check") or []
            ok = sum(1 for x in chk if x["state"] == "ok")
            ws.append([label, inv.get("invoice_text") or inv["file"], fs.dmy(date.fromisoformat(inv["date"])) if inv.get("date") else "",
                       inv.get("total_qty"), len(inv.get("items") or []),
                       {"found": "Found", "not_found": "Not found", "dispatched": "Already dispatched", "error": "Error"}.get(
                           res.get("status"), "Not searched") if inv["status"] != "error" else f"Error: {inv.get('error')}",
                       ("Email: " if src.get("kind") == "mail" else "Billing table: " if src.get("kind") == "billing" else "")
                       + (src.get("label") or ""), src.get("qty"),
                       f"{ok}/{len(chk)} items match" if chk else "", inv.get("vehicle"), inv["file"]])
            for i in range(1, len(hdr) + 1):
                ws.cell(row=ws.max_row, column=i).border = box
    for i, w in enumerate([16, 22, 11, 15, 7, 18, 60, 15, 16, 13, 30], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A4"
    for label in sorted(groups):
        title = re.sub(r"[\[\]:*?/\\]", " ", label)[:31] or "Customer"
        if title in wb.sheetnames:
            title = (title[:27] + f" {len(wb.sheetnames)}")[:31]
        sh = wb.create_sheet(title)
        sh.append([f"{label} — billing details by invoice"])
        sh["A1"].font = Font(bold=True, size=13)
        for inv in groups[label]:
            res = inv.get("result") or {}
            src = res.get("source") or {}
            sh.append([])
            r0 = sh.max_row + 1
            sh.append([f"Invoice {inv.get('invoice_text') or inv['file']}",
                       f"Date {fs.dmy(date.fromisoformat(inv['date']))}" if inv.get("date") else "",
                       f"Qty {inv.get('total_qty') or 0:.3f} MT", f"Vehicle {inv.get('vehicle') or '—'}",
                       f"Billed to {inv.get('customer_name') or '—'}"])
            for i in range(1, 6):
                c = sh.cell(row=r0, column=i)
                c.fill, c.font = inv_fill, bold
            if inv["status"] == "error":
                sh.append([f"Could not read: {inv.get('error')}"])
                continue
            sh.append(["Status: " + {"found": "billing details found", "not_found": "billing details NOT found",
                                     "dispatched": "already dispatched in the FG sheet"}.get(res.get("status"), "not searched")
                       + (f" — {'email' if src.get('kind') == 'mail' else 'billing table'}: {src.get('label')}" if src else "")])
            # invoice items vs billing
            sh.append(["Item", "Coils", "Size", "Invoice pcs", "Invoice qty", "Billing pcs", "Billing qty", "Difference", "Check"])
            rh = sh.max_row
            for i in range(1, 10):
                c = sh.cell(row=rh, column=i)
                c.fill, c.font, c.border = head_fill, head_font, box
            chk = src.get("check")
            if chk:
                for x in chk:
                    sh.append([x["sr"] or "—", ", ".join(x["coils"]), x["size"], x["inv_pcs"], x["inv_qty"], x["bill_pcs"],
                               x["bill_qty"], x["diff"], {"ok": "OK", "mismatch": "Check pcs / qty", "missing": "Not in billing",
                                                          "extra": "Billed, not on invoice"}[x["state"]]])
                    fill = PatternFill("solid", fgColor=st_fill[x["state"]])
                    for i in range(1, 10):
                        c = sh.cell(row=sh.max_row, column=i)
                        c.border = box
                        if i == 9:
                            c.fill = fill
            else:
                for it in inv.get("items") or []:
                    sh.append([it["sr"], ", ".join(it["coils"]), _size_txt(it), it["pcs"], it["qty"], None, None, None,
                               "No billing details"])
                    for i in range(1, 10):
                        sh.cell(row=sh.max_row, column=i).border = box
            if src.get("billing_lines"):
                sh.append([])
                sh.append(["Billing lines", "Batch / coil", "Description", "Thick", "Width", "Length", "Nos", "QTY", "Challan",
                           "Challan date"])
                rh = sh.max_row
                for i in range(1, 11):
                    c = sh.cell(row=rh, column=i)
                    c.fill, c.font, c.border = PatternFill("solid", fgColor="334155"), head_font, box
                for ln in src["billing_lines"]:
                    sh.append([("scrap" if ln["scrap"] else ""), ln["coil"], ln["desc"], ln["thick"],
                               "" if ln["width"] == "SCRAP" else ln["width"], ln["length"], ln["nos"], ln["qty"], ln["challan"],
                               fs.dmy(date.fromisoformat(ln["challan_date"])) if ln.get("challan_date") and
                               re.match(r"\d{4}-\d{2}-\d{2}$", str(ln["challan_date"])) else (ln.get("challan_date") or "")])
                    for i in range(1, 11):
                        sh.cell(row=sh.max_row, column=i).border = box
                sh.append(["Total", "", "", "", "", "", "", round(sum(ln["qty"] or 0 for ln in src["billing_lines"]), 3)])
                sh.cell(row=sh.max_row, column=1).font = bold
                sh.cell(row=sh.max_row, column=8).font = bold
        for i, w in enumerate([16, 26, 34, 11, 12, 12, 12, 12, 18, 13], start=1):
            sh.column_dimensions[get_column_letter(i)].width = w
        for row in sh.iter_rows(min_row=1, max_row=sh.max_row):
            for c in row:
                if isinstance(c.value, float):
                    c.number_format = "0.000"
                    c.alignment = Alignment(horizontal="right")
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue(), f"Invoice billing details {bid[:8]}.xlsx"
