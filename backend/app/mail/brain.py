"""The mail brain: pulls business data out of each email and gives it back to the user.

* extract()  — rule-based, works without any AI key: work orders, invoices, amounts, weights, vehicles, LR / e-way
               bill numbers, GSTINs, PO numbers, coil numbers (checked against the RM register), coil sizes, phones,
               plus what the attachments are (work order, billing details, stock statement …) and a suggested next step.
* insights() — the extracted data across many emails as tables (work orders received, invoices, dispatches, stock).
* summary()  — optional AI summary of one email in the language the admin set for the AI brain.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from ..config import CUSTOMERS
from . import classify

VERSION = 4                     # bump when extraction changes: older results are redone on the next sync

AMOUNT_RX = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*([0-9][0-9,]*(?:\.\d{1,2})?)(?:\s*(?:/-|lakhs?|lacs?|crores?|cr))?", re.I)
TOTAL_RX = re.compile(r"\b(?:grand\s*total|total\s*(?:amount|value|invoice\s*value)?|net\s*amount|amount\s*payable|balance\s*due)\b", re.I)
WEIGHT_RX = re.compile(r"(?<![\w.])([0-9]{1,6}(?:[.,][0-9]{1,3})?)\s*(MT|M\.T\.?|tonnes?|tons?|kgs?|kilograms?)(?![A-Za-z])", re.I)
VEHICLE_RX = re.compile(r"\b([A-Z]{2})[ -]?(\d{1,2})[ -]?([A-Z]{1,3})[ -]?(\d{4})\b")
LR_RX = re.compile(r"\b(?:L\.?\s?R\.?|lorry\s*receipt)\s*(?:no\.?|number|#)?\s*[:#.-]?\s*([A-Z0-9][A-Z0-9/-]{2,20})\b", re.I)
EWAY_RX = re.compile(r"\b(?:e-?\s?way\s*bill|EWB)\s*(?:no\.?|number|#)?\s*[:#.-]?\s*(\d{4}\s?\d{4}\s?\d{4})\b", re.I)
GSTIN_RX = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
PO_RX = re.compile(r"\b(?:P\.?\s?O\.?|purchase\s*order)\s*(?:no\.?|number|#)\s*[:#.-]?\s*([A-Z0-9][A-Z0-9/-]{2,24})\b", re.I)
INV_NO_RX = re.compile(r"\b(?:tax\s*)?invoice\s*(?:no\.?|number|#)\s*[:#.-]?\s*([A-Z0-9][A-Z0-9/-]{2,24})\b", re.I)
PHONE_RX = re.compile(r"(?<!\d)(?:\+91[\s-]?|0)?([6-9]\d{4})[\s-]?(\d{5})(?!\d)")
SIZE_RX = re.compile(r"(?<![\w.])(\d{1,2}(?:\.\d{1,2})?)\s*(?:mm)?\s*[xX×*]\s*(\d{2,4})(?:\s*(?:mm)?\s*[xX×*]\s*(\d{2,5}|C|COIL))?(?!\w|\.\d)")
DUE_RX = re.compile(r"\b(?:due|deliver(?:y)?|dispatch|required)\s*(?:by|on|date)?\s*[:-]?\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{1,2}\s+[A-Z][a-z]{2,8}\s*\d{0,4})", re.I)


def _num(s: str) -> float | None:
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def _uniq(xs, limit=12):
    out, seen = [], set()
    for x in xs:
        k = x if isinstance(x, str) else repr(sorted(x.items())) if isinstance(x, dict) else repr(x)
        if k not in seen:
            seen.add(k)
            out.append(x)
        if len(out) >= limit:
            break
    return out


def _new_text(body: str) -> str:
    """The part of the message that is new (quoted history and forwarded headers dropped)."""
    lines = []
    for l in (body or "").splitlines():
        s = l.lstrip()
        if s.startswith(">"):
            continue
        if re.match(r"On .{6,80} wrote:$", s):
            break
        lines.append(l)
    return "\n".join(lines)[:20000]


def extract(msg: dict, atts: list[dict] | None = None, category: str | None = None, customer: str | None = None,
            stock: str | None = None) -> dict:
    atts = [a for a in (atts or []) if not a.get("inline")]
    subject = msg.get("subject") or ""
    body = _new_text(msg.get("body_text") or "")
    names = " | ".join(a.get("filename") or "" for a in atts)
    text = f"{subject}\n{names}\n{body}"
    out: dict = {"v": VERSION}

    # work orders / plans
    wos = [re.sub(r"\s+", "", m.group(0)).upper().replace("NSL", "NSL-").replace("--", "-") for m in classify.WO_NO_RX.finditer(text)]
    wo_atts = []
    for a in atts:
        inf = a.get("info") or {}
        if a.get("kind") == "work_order":
            wo_atts.append({k: inf.get(k) for k in ("wo_key", "customer", "wo_date", "customer_ref", "coils") if inf.get(k) is not None}
                           | {"file": a.get("filename"), "attachment_id": a.get("id")})
            if inf.get("wo_key"):
                wos.append(str(inf["wo_key"]))
        elif (inf.get("scan") or {}).get("wo_no"):               # work orders the Processing Entry parser does not read (Lodha)
            wos.append(str(inf["scan"]["wo_no"]))
    if wos:
        wos = _uniq(wos)
        # "NSL-7592" from the subject and "NSL-7592/2026-27" from the file are the same work order
        out["work_orders"] = [w for w in wos if not any(o != w and o.startswith(w + "/") for o in wos)]
    if wo_atts:
        out["work_order_files"] = wo_atts[:6]

    # invoices / money
    inv = [re.sub(r"\s+", "", m.group(0)).upper() for m in classify.INVOICE_RX.finditer(text)]
    inv += [m.group(1).upper() for m in INV_NO_RX.finditer(text) if re.search(r"\d", m.group(1))]
    if inv:
        out["invoices"] = _uniq(inv)
    amounts = []
    for line in text.splitlines():
        for m in AMOUNT_RX.finditer(line):
            v = _num(m.group(1))
            if v is None or v <= 0:
                continue
            tail = line[m.end():m.end() + 12].lower()
            if re.match(r"\s*(?:lakhs?|lacs?)", tail) or re.search(r"lakhs?|lacs?", m.group(0), re.I):
                v *= 100000
            elif re.match(r"\s*(?:crores?|cr)\b", tail) or re.search(r"crores?|\bcr\b", m.group(0), re.I):
                v *= 10000000
            amounts.append({"value": round(v, 2), "total": bool(TOTAL_RX.search(line)), "text": line.strip()[:120]})
    if amounts:
        amounts.sort(key=lambda a: (not a["total"], -a["value"]))
        out["amounts"] = _uniq(amounts, 8)
        out["amount"] = out["amounts"][0]["value"]

    # dispatch
    veh = [f"{a} {b.zfill(2)} {c} {d}" for a, b, c, d in VEHICLE_RX.findall(text.upper())
           if a in _STATE_CODES]
    if veh:
        out["vehicles"] = _uniq(veh)
    lr = [m.group(1).upper() for m in LR_RX.finditer(text) if re.search(r"\d", m.group(1))]
    if lr:
        out["lr_numbers"] = _uniq(lr)
    ew = [re.sub(r"\s", "", m.group(1)) for m in EWAY_RX.finditer(text)]
    if ew:
        out["eway_bills"] = _uniq(ew)

    # stock / material
    weights = []
    for m in WEIGHT_RX.finditer(text):
        v = _num(m.group(1).replace(",", "."))  if m.group(1).count(",") == 1 and len(m.group(1).split(",")[1]) != 3 else _num(m.group(1))
        if v is None or v <= 0:
            continue
        unit = m.group(2).lower()
        mt = v / 1000 if unit.startswith("k") else v
        weights.append({"mt": round(mt, 3), "text": m.group(0)})
    if weights:
        out["weights"] = _uniq(weights, 8)
    try:
        coil_map = classify._coil_hits(text)
    except Exception:  # noqa: BLE001
        coil_map = {}
    if coil_map:
        out["coils"] = _uniq(sorted({c for cs in coil_map.values() for c in cs}), 25)
    if stock:
        out["stock"] = stock
    if stock == "lodha":                                         # company coil numbers (N-7570) for the Lodha stock book
        from . import stock as stockmod
        full = [c for a in atts for c in ((a.get("info") or {}).get("scan") or {}).get("lodha_coils", [])]
        full += stockmod.evidence_in_text(text)["lodha_coils"]
        if full:
            out["coils"] = _uniq((out.get("coils") or []) + full, 25)
            short = [f"N-{m.group(1)}" for c in full for m in [stockmod.LODHA_COIL_RX.search(c)] if m]
            out["lodha_coils"] = _uniq(short, 25)
    sizes = []
    for a, b, c in SIZE_RX.findall(text):
        t, w = _num(a), _num(b)
        if t and w and 0.1 <= t <= 25 and 20 <= w <= 2500:
            sizes.append(f"{a} x {b}" + (f" x {c}" if c else ""))
    if sizes:
        out["sizes"] = _uniq(sizes, 10)

    # parties
    gst = GSTIN_RX.findall(text.upper())
    if gst:
        out["gstin"] = _uniq(gst, 6)
    po = [m.group(1).upper() for m in PO_RX.finditer(text) if re.search(r"\d", m.group(1))]
    if po:
        out["po_numbers"] = _uniq(po)
    ph = [f"{a}{b}" for a, b in PHONE_RX.findall(body)]
    if ph:
        out["phones"] = _uniq(ph, 5)
    due = [m.group(1) for m in DUE_RX.finditer(body)]
    if due:
        out["dates"] = _uniq(due, 4)

    # attachments the app can use
    useful = []
    for a in atts:
        k = a.get("kind") or "other"
        if k != "other":
            useful.append({"id": a.get("id"), "file": a.get("filename"), "kind": k, "label": (a.get("info") or {}).get("label")})
    if useful:
        out["documents"] = useful[:10]

    out["next_step"] = next_step(out, category, customer, stock)
    out["headline"] = headline(out, category, customer)
    return out


_STATE_CODES = {"AN", "AP", "AR", "AS", "BR", "CG", "CH", "DD", "DL", "DN", "GA", "GJ", "HP", "HR", "JH", "JK", "KA", "KL",
                "LA", "LD", "MH", "ML", "MN", "MP", "MZ", "NL", "OD", "OR", "PB", "PY", "RJ", "SK", "TN", "TR", "TS", "UK",
                "UP", "WB", "BH"}


def _inr(v: float) -> str:
    s = f"{v:,.2f}" if v % 1 else f"{int(v):,}"
    # Indian grouping (12,34,567)
    whole, _, frac = s.replace(",", "").partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        whole = f"{head},{tail}"
    return f"₹{whole}" + (f".{frac}" if frac else "")


def next_step(x: dict, category: str | None, customer: str | None, stock: str | None = None) -> dict | None:
    if stock == "lodha" and category in ("plan", "billing"):
        coils = x.get("lodha_coils") or []
        what = "work order " + x["work_orders"][0] if category == "plan" and x.get("work_orders") else \
            "work order" if category == "plan" else "billing details"
        if coils:
            more = f" (+{len(coils) - 1} more)" if len(coils) > 1 else ""
            return {"action": "lodha_coil", "coil": coils[0], "coils": coils[:10],
                    "text": f"Lodha stock {what} — open coil {coils[0]}{more} in the Lodha stock book"}
        return {"action": "lodha", "text": f"Lodha stock {what} — open the Lodha stock book"}
    wf = x.get("work_order_files") or []
    docs = x.get("documents") or []
    if wf:
        w = wf[0]
        return {"action": "work_order", "attachment_id": w.get("attachment_id"),
                "text": f"Check work order {w.get('wo_key') or w.get('file')} in Processing Entry"
                        + (f" ({w['coils']} coil{'s' if w['coils'] != 1 else ''})" if w.get("coils") else "")}
    bill = next((d for d in docs if d["kind"] == "billing"), None)
    if bill:
        return {"action": "billing", "attachment_id": bill["id"], "text": f"Use {bill['file']} as the billing details for Dispatch"}
    stock = next((d for d in docs if d["kind"] in ("stock", "processing")), None)
    if stock:
        return {"action": "stock", "attachment_id": stock["id"], "text": f"Compare {stock['file']} with the stock register (Data Uploads)"}
    if category == "dispatch" and x.get("vehicles"):
        return {"action": "dispatch", "text": f"Vehicle {x['vehicles'][0]} — prepare the dispatch" + (f" for {customer}" if customer else "")}
    if category == "billing" and x.get("invoices"):
        return {"action": "billing_check", "text": f"Check invoice {x['invoices'][0]}" + (f" ({_inr(x['amount'])})" if x.get("amount") else "")}
    if category == "plan":
        return {"action": "plan", "text": "Plan / work order mail — open Processing Entry when the work order file arrives"}
    return None


def headline(x: dict, category: str | None, customer: str | None) -> str:
    bits = []
    if x.get("work_orders"):
        bits.append(f"WO {', '.join(x['work_orders'][:2])}")
    if x.get("invoices"):
        bits.append(f"Invoice {', '.join(x['invoices'][:2])}")
    if x.get("amount") and (x.get("invoices") or category == "billing" or any(a.get("total") for a in x.get("amounts") or [])):
        bits.append(_inr(x["amount"]))
    if x.get("vehicles"):
        bits.append(f"Vehicle {x['vehicles'][0]}")
    if x.get("weights"):
        bits.append(f"{x['weights'][0]['mt']:g} MT")
    if x.get("coils"):
        bits.append(f"{len(x['coils'])} coil{'s' if len(x['coils']) > 1 else ''}")
    return " · ".join(bits)


# ------------------------------------------------------------------ across emails
TYPES = {
    "work_orders": "Work orders received",
    "invoices": "Invoices & bills",
    "dispatch": "Dispatch (vehicles, LR, e-way bills)",
    "stock": "Stock statements & material",
}


def insights(account: str, days: int = 30, customer: str | None = None, stock: str | None = None) -> dict:
    from ..rm import db
    since = datetime.now(timezone.utc) - timedelta(days=max(1, min(int(days), 3650)))
    w, a = ["account=%s", "box NOT IN ('trash','spam')", "sent_at >= %s"], [account, since]
    if customer:
        w.append("customer_code=%s")
        a.append(customer)
    if stock in ("lodha", "jobwork"):
        w.append("stock=%s")
        a.append(stock)
    rows = db.all_(f"SELECT id, subject, from_name, from_addr, sent_at, customer_code, category, seen, extracted, has_attachments, stock "
                   f"FROM mail_messages WHERE {' AND '.join(w)} ORDER BY sent_at DESC LIMIT 3000", tuple(a))
    names = {c["code"]: c["name"] for c in CUSTOMERS}
    tables: dict[str, list] = {k: [] for k in TYPES}
    by_cust: dict = {}
    by_cat: dict = {}
    by_stock: dict = {}
    amount_total = 0.0
    weight_total = 0.0
    for r in rows:
        x = r["extracted"] or {}
        base = {"id": r["id"], "date": r["sent_at"], "customer": r["customer_code"], "from": r["from_name"] or r["from_addr"],
                "subject": r["subject"], "seen": r["seen"], "stock": r["stock"]}
        if r["stock"]:
            by_stock[r["stock"]] = by_stock.get(r["stock"], 0) + 1
        key = r["customer_code"] or "—"
        bc = by_cust.setdefault(key, {"customer": r["customer_code"], "name": names.get(r["customer_code"], "Not matched"),
                                      "emails": 0, "work_orders": 0, "invoices": 0, "dispatch": 0, "stock": 0, "amount": 0.0})
        bc["emails"] += 1
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
        if x.get("work_orders") or x.get("work_order_files") or r["category"] == "plan":
            for wf in (x.get("work_order_files") or [{}]):
                tables["work_orders"].append(base | {"wo": wf.get("wo_key") or ", ".join((x.get("work_orders") or [])[:3]) or None,
                                                     "coils": wf.get("coils") or (", ".join((x.get("lodha_coils") or [])[:4]) or None),
                                                     "file": wf.get("file") or next((d["file"] for d in x.get("documents") or []
                                                                                     if d["kind"] in ("work_order", "work_order_doc")), None),
                                                     "attachment_id": wf.get("attachment_id"), "wo_date": wf.get("wo_date"),
                                                     "sizes": ", ".join((x.get("sizes") or [])[:3]) or None})
            bc["work_orders"] += 1
        if x.get("invoices") or r["category"] == "billing":
            tables["invoices"].append(base | {"invoice": ", ".join((x.get("invoices") or [])[:3]) or None, "amount": x.get("amount"),
                                              "gstin": (x.get("gstin") or [None])[0],
                                              "file": next((d["file"] for d in x.get("documents") or [] if d["kind"] in ("billing", "billing_doc")), None)})
            bc["invoices"] += 1
            if x.get("amount") and r["category"] == "billing":
                amount_total += x["amount"]
                bc["amount"] += x["amount"]
        if x.get("vehicles") or x.get("lr_numbers") or x.get("eway_bills") or r["category"] == "dispatch":
            tables["dispatch"].append(base | {"vehicle": ", ".join((x.get("vehicles") or [])[:2]) or None,
                                              "lr": ", ".join((x.get("lr_numbers") or [])[:2]) or None,
                                              "eway": ", ".join((x.get("eway_bills") or [])[:2]) or None,
                                              "weight_mt": (x.get("weights") or [{}])[0].get("mt")})
            bc["dispatch"] += 1
        if r["category"] == "stock" or any(d["kind"] in ("stock", "processing", "stock_doc") for d in x.get("documents") or []):
            mt = (x.get("weights") or [{}])[0].get("mt")
            tables["stock"].append(base | {"file": next((d["file"] for d in x.get("documents") or [] if d["kind"] in ("stock", "processing", "stock_doc")), None),
                                           "coils": len(x.get("coils") or []) or None, "weight_mt": mt})
            bc["stock"] += 1
            weight_total += mt or 0
    for t in tables.values():
        del t[200:]
    custs = sorted(by_cust.values(), key=lambda d: (-d["emails"]))
    return {"days": days, "customer": customer, "stock": stock, "by_stock": by_stock, "emails": len(rows), "unread": sum(1 for r in rows if not r["seen"]),
            "by_category": by_cat, "by_customer": custs, "tables": tables, "labels": TYPES,
            "billing_amount": round(amount_total, 2), "stock_weight_mt": round(weight_total, 3)}


# ------------------------------------------------------------------ AI summary (optional)
def summary(m: dict) -> dict:
    from ..brain import llm
    s = llm.load()
    if not llm.available(s):
        raise HTTPException(409, "No AI brain is set up — add an AI key in AI brain settings. The data chips work without it.")
    lang = llm.language(s)
    lang_name = {"en": "English", "hi": "Hindi", "mr": "Marathi"}.get(lang, "English")
    body = _new_text(m.get("body_text") or "")[:6000]
    atts = ", ".join(f"{a['filename']} ({(a.get('info') or {}).get('label') or a.get('kind') or 'file'})" for a in m.get("attachments") or [])
    x = m.get("extracted") or {}
    system = (f"You are the email assistant inside Navnidhi Steels' stock management app (steel coil job work: work orders, "
              f"RM coils, processing, FG, dispatch, billing). Summarise ONE business email for the staff in {lang_name} only. "
              f"Use only facts in the email — never invent numbers, names or dates. Reply as JSON: "
              f'{{"summary": "2-3 short sentences", "points": ["key fact", ...max 5], "action": "what the staff should do next, or empty"}}')
    user = (f"From: {m.get('from_name') or ''} <{m.get('from_addr') or ''}>\nDate: {m.get('sent_at')}\nSubject: {m.get('subject')}\n"
            f"Attachments: {atts or 'none'}\nData found by rules: {x.get('headline') or 'none'}\n\n{body}")
    try:
        out = llm.chat_json(system, [{"role": "user", "content": user}], s=s)
    except llm.LLMError as exc:
        raise HTTPException(502, llm.friendly(exc, s.get("provider", ""))) from exc
    if not isinstance(out, dict) or not out.get("summary"):
        raise HTTPException(502, "The AI did not return a summary — try again")
    return {"summary": str(out.get("summary"))[:1200], "points": [str(p)[:200] for p in (out.get("points") or [])][:5],
            "action": str(out.get("action") or "")[:300], "language": lang}
