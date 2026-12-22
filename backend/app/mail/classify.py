"""Tag each email with a job-work customer and a document category.

Customer evidence (strongest first, scores add up per customer):
  * sender address / domain listed in .env (MAIL_CUSTOMER_ADDRESSES / MAIL_CUSTOMER_DOMAINS)
  * an attached work order whose header names the customer (parsed with the WO parser)
  * an attached stock statement whose file name names the customer (same detection as Data Uploads)
  * coil numbers in the subject / body / file names that exist in the RM register
  * customer names / aliases (config.CUSTOMERS + MAIL_CUSTOMER_KEYWORDS) in sender name, subject, file names, body
  * the thread it belongs to (a reply inherits the customer of the conversation)

Category: plan (work orders / plans), billing, dispatch, stock, other — keyword scoring over the
subject, attachment names and body, plus the type of the attachments.
"""
from __future__ import annotations

import io
import re
from functools import lru_cache

from ..config import CUSTOMERS

CATEGORIES = {
    "plan": "Plans & work orders",
    "billing": "Billing",
    "dispatch": "Dispatch",
    "stock": "Stock & RM",
    "other": "Other",
}
CATEGORY_ORDER = ["plan", "billing", "dispatch", "stock", "other"]

# mail-only aliases on top of config.CUSTOMERS (customer reference prefixes seen on real work orders)
EXTRA_ALIASES = {"NG": ["NGI"], "UB": ["UB STAINLESS"], "LLABDHI": ["LLABDHI MANUFACTURING", "LABDHI"]}
# MARKET is a catch-all for market parties — never inferred from free text, only from .env mappings
TEXT_SKIP = {"MARKET"}

INVOICE_RX = re.compile(r"\bN[SA]\s*/\s*J[WS]\s*/\s*\d{2}-\d{2}\s*/\s*-?\d+\b", re.I)
WO_NO_RX = re.compile(r"\bNSL\s*-?\s*\d{3,5}\b", re.I)

CAT_RULES: dict[str, list[tuple[str, int]]] = {
    "plan": [
        (r"\bjob\s*work\s*orders?\b", 4), (r"\bwork\s*orders?\b", 4), (r"(?-i:(?<![A-Za-z])W\.?\s?O\.?(?![A-Za-z]))", 2),
        (r"\bplan(?:s|ning|ned)?\b", 3), (r"\bprogram(?:me)?s?\b", 2), (r"\bslitting\b", 2),
        (r"\bcut(?:ting)?\s*(?:plan|size|length)s?\b", 2), (r"\bschedule\b", 1), (r"\bprocess(?:ing)?\s+(?:plan|instruction)s?\b", 3),
        (r"\bNSL\s*-?\s*\d{3,5}\b", 2), (r"\bCTL\b", 1),
    ],
    "billing": [
        (r"\btax\s*invoices?\b", 4), (r"\binvoices?\b", 3), (r"\binv\.?\s*no\b", 3), (r"\bbill(?:ing|s)?\b", 3),
        (r"\be-?\s?way\s*bill\b", 2), (r"\b(?:debit|credit)\s*notes?\b", 3), (r"\bpayments?\b", 2),
        (r"\boutstanding\b", 2), (r"\bledger\b", 2), (r"\bGST(?:IN)?\b", 1), (r"\bjob\s*work\s*charges?\b", 3),
        (r"\bN[SA]\s*/\s*J[WS]\s*/", 3), (r"\brate\b", 1),
    ],
    "dispatch": [
        (r"\bdes?patch(?:ed|es|ing)?\b", 4), (r"\bvehicle\b", 2), (r"\btruck\b", 2), (r"\blorry\b", 2),
        (r"(?-i:(?<![A-Za-z])L\.?R\.?(?![A-Za-z]))", 1), (r"\bloading\b", 2), (r"\bdelivery\b", 2), (r"\btransport(?:er)?\b", 2),
        (r"\bdelivery\s*challan\b", 3), (r"\bpacking\s*list\b", 2), (r"\bmaterial\s+(?:sent|ready)\b", 2), (r"\blifting\b", 2),
    ],
    "stock": [
        (r"\bstock\s*(?:statement|report|position|summary|details?)\b", 4), (r"\bstock\b", 2), (r"\binward\b", 2),
        (r"\bmaterial\s*(?:receipt|received|inward)\b", 3), (r"\bcoils?\s+(?:received|sent|arrived)\b", 3),
        (r"\bGRN\b", 2), (r"\breconcil(?:e|iation)\b", 2), (r"\bbalance\s*(?:material|stock)\b", 2), (r"\braw\s*material\b", 2),
        (r"\bscrap\b", 1),
    ],
}
_CAT_RX = {k: [(re.compile(rx, re.I), w) for rx, w in v] for k, v in CAT_RULES.items()}
KIND_CATEGORY = {"work_order": "plan", "billing": "billing", "stock": "stock", "processing": "stock"}


@lru_cache(maxsize=1)
def _base_aliases() -> tuple[tuple[str, tuple[str, ...]], ...]:
    out = []
    for c in CUSTOMERS:
        if c["code"] in TEXT_SKIP:
            continue
        names = {c["code"], c["name"].upper(), *[a.upper() for a in c.get("aliases", [])], *EXTRA_ALIASES.get(c["code"], [])}
        out.append((c["code"], tuple(sorted(names, key=len, reverse=True))))
    return tuple(out)


def _alias_patterns(extra: dict[str, list[str]]):
    pats = []
    seen = set()
    for code, names in _base_aliases():
        for n in (*names, *[w.upper() for w in extra.get(code, [])]):
            if (code, n) in seen:
                continue
            seen.add((code, n))
            words = r"[\s._-]*".join(re.escape(w) for w in n.split())
            # short aliases (NG, UB) only count when written in capitals as a separate word
            flags = 0 if len(n) <= 3 else re.I
            pats.append((code, n, re.compile(rf"(?<![A-Za-z0-9]){words}(?![A-Za-z0-9])", flags)))
    for code, names in extra.items():
        if code in {c for c, _ in _base_aliases()}:
            continue
        for n in names:
            words = r"[\s._-]*".join(re.escape(w) for w in n.upper().split())
            pats.append((code, n.upper(), re.compile(rf"(?<![A-Za-z0-9]){words}(?![A-Za-z0-9])", 0 if len(n) <= 3 else re.I)))
    return pats


def attachment_kind(filename: str, content: bytes | None) -> tuple[str, dict]:
    """(kind, info) for one attachment. Spreadsheets are opened to recognise work orders."""
    from ..filename import detect

    name = filename or ""
    up = name.upper()
    ext = up.rsplit(".", 1)[-1] if "." in up else ""
    info: dict = {}
    if ext in ("XLSX", "XLSM") and content and len(content) < 8 * 1024 * 1024:
        # what decides Lodha vs Job work stock: customer, process centre, WO number, coil / batch numbers
        from .stock import scan_workbook
        scan = scan_workbook(content)
        sc = {"scan": scan} if scan else {}
        if "BILLING" in up:
            return "billing", {"label": "Billing details workbook", **sc}
        try:
            from ..rm.wo_parser import parse as parse_wo
            wo = parse_wo(content, name)
            return "work_order", {"label": f"Work order {wo.get('wo_key')}", "wo_key": wo.get("wo_key"),
                                  "customer": wo.get("customer"), "wo_date": wo.get("wo_date"),
                                  "customer_ref": wo.get("customer_ref"), "coils": len(wo.get("lines") or wo.get("coils") or []), **sc}
        except Exception:  # noqa: BLE001 - not a job-work order the Processing Entry parser can read
            pass
        d = detect(name)
        if d["kind"] == "processing":
            return "processing", {"label": "Job work processing file", "date": d.get("date"), **sc}
        if d.get("date") and d.get("customer_code") in {c["code"] for c in CUSTOMERS}:
            return "stock", {"label": f"{d['customer_code']} stock statement", "customer": d["customer_code"], "date": d["date"], **sc}
        if scan and scan.get("wo_no"):
            lodha = bool(scan.get("lodha_coils")) and not scan.get("customer_code") and not scan.get("jw_batches")
            return "work_order_doc", {"label": f"{'Lodha stock work' if lodha else 'Work'} order {scan['wo_no']}", "wo_key": scan["wo_no"], **sc}
        info.update(sc)
    if re.search(r"\b(?:JOB\s*WORK\s*ORDER|WORK\s*ORDER|W\.?O\.?|PLAN)\b", up):
        info["label"] = "Plan / work order"
        return "work_order_doc", info
    if re.search(r"\b(?:INVOICE|INV|BILL|BILLING)\b", up) or INVOICE_RX.search(name):
        return "billing_doc", {**info, "label": "Invoice / bill"}
    if re.search(r"\b(?:CHALLAN|DISPATCH|DESPATCH|LR|PACKING)\b", up):
        return "dispatch_doc", {"label": "Dispatch document"}
    if re.search(r"\bSTOCK\b", up):
        return "stock_doc", {"label": "Stock statement"}
    return "other", info


def _coil_hits(text: str) -> dict[str, list[str]]:
    """Coil numbers mentioned in the text that exist in the RM register -> {customer: [coil, ...]}."""
    toks = set()
    for t in re.findall(r"[A-Za-z0-9()/_.-]+", text):
        t = t.strip("().,;:-_/").upper()
        if 5 <= len(t) <= 60 and re.search(r"\d", t) and re.search(r"[A-Z]", t) and re.search(r"[-/]", t):
            toks.add(t)
            if t.count("(") != t.count(")"):
                toks.add(t + ")")
    toks = {t for t in toks if not INVOICE_RX.fullmatch(t)}
    if not toks:
        return {}
    try:
        from ..rm import db
        rows = db.all_("SELECT upper(coil_no) AS c, customer_code FROM rm_coils WHERE upper(coil_no) = ANY(%s) LIMIT 50",
                       (list(toks)[:400],))
    except Exception:  # noqa: BLE001 - DB not available
        return {}
    out: dict[str, list[str]] = {}
    for r in rows:
        out.setdefault(r["customer_code"], []).append(r["c"])
    return out


def classify(msg: dict, atts: list[dict], cfg: dict, thread_customer: str | None = None) -> dict:
    """msg: subject, from_name, from_addr, body_text; atts: [{filename, kind, info}] -> customer, category, confidence, reasons."""
    subject = msg.get("subject") or ""
    body = (msg.get("body_text") or "")[:20000]
    # drop quoted history ("> ...") so a reply is classified by what is new in it
    body_new = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith(">"))
    names = " | ".join(a.get("filename") or "" for a in atts)
    sender = (msg.get("from_addr") or "").lower()
    domain = sender.rsplit("@", 1)[-1] if "@" in sender else ""
    score: dict[str, int] = {}
    reasons: dict[str, list[str]] = {}

    def add(code, pts, why):
        if not code:
            return
        score[code] = score.get(code, 0) + pts
        reasons.setdefault(code, []).append(why)

    if sender and sender in cfg.get("customer_addresses", {}):
        add(cfg["customer_addresses"][sender], 120, f"Sender {sender} is mapped to this customer in .env")
    elif domain:
        dmap = cfg.get("customer_domains", {})
        hit = next((d for d in dmap if domain == d or domain.endswith("." + d)), None)
        if hit:
            add(dmap[hit], 100, f"Sender domain @{hit} is mapped to this customer in .env")
    for a in atts:
        inf = a.get("info") or {}
        if a.get("kind") == "work_order" and inf.get("customer"):
            add(inf["customer"], 90, f"Attachment {a['filename']} is work order {inf.get('wo_key')} for {inf['customer']}")
        if a.get("kind") == "stock" and inf.get("customer"):
            add(inf["customer"], 70, f"Attachment {a['filename']} is the {inf['customer']} stock statement")
    for code, coils in _coil_hits(f"{subject}\n{names}\n{body_new}").items():
        add(code, min(60, 30 + 10 * len(coils)), f"Mentions coil{'s' if len(coils) > 1 else ''} {', '.join(sorted(set(coils))[:4])} from the RM register")
    pats = _alias_patterns(cfg.get("customer_keywords") or {})
    for where, text, pts in (("sender name", msg.get("from_name") or "", 55), ("sender address", sender.split("@")[0].upper(), 35),
                             ("subject", subject, 50), ("attachment name", names, 40), ("message", body_new[:6000], 20)):
        if not text:
            continue
        found = set()
        for code, alias, rx in pats:
            if code not in found and rx.search(text):
                found.add(code)
                add(code, pts, f"'{alias}' in the {where}")
    if thread_customer:
        add(thread_customer, 45, "Same conversation as earlier mail for this customer")

    customer, conf = None, 0
    if score:
        ranked = sorted(score.items(), key=lambda kv: kv[1], reverse=True)
        top, s1 = ranked[0]
        s2 = ranked[1][1] if len(ranked) > 1 else 0
        if s1 >= 20 and (s1 - s2 >= 15 or s1 >= 2 * s2):
            customer, conf = top, min(100, s1)

    # ---- category
    cs: dict[str, int] = {k: 0 for k in CAT_RULES}
    cwhy: dict[str, list[str]] = {k: [] for k in CAT_RULES}
    for a in atts:
        k = a.get("kind") or ""
        cat = KIND_CATEGORY.get(k) or {"work_order_doc": "plan", "billing_doc": "billing", "dispatch_doc": "dispatch",
                                       "stock_doc": "stock"}.get(k)
        if cat:
            cs[cat] += 10 if k in KIND_CATEGORY else 5
            cwhy[cat].append(f"Attachment {a['filename']}: {(a.get('info') or {}).get('label') or k}")
    if INVOICE_RX.search(f"{subject} {names} {body_new[:4000]}"):
        cs["billing"] += 4
        cwhy["billing"].append("Contains an invoice number (NS/JW/…)")
    for cat, rules in _CAT_RX.items():
        matched: list[str] = []
        for rx, w in rules:
            m0 = rx.search(subject) or rx.search(names) or rx.search(body_new[:6000])
            if m0 and any(m0.group(0).strip().lower() in x for x in matched):
                continue        # 'work order' already counted as part of 'job work order'
            if m0:
                matched.append(m0.group(0).strip().lower())
            hit = None
            if rx.search(subject):
                cs[cat] += w * 3
                hit = "subject"
            elif rx.search(names):
                cs[cat] += w * 2
                hit = "attachment name"
            elif rx.search(body_new[:6000]):
                cs[cat] += w
                hit = "message"
            if hit and len(cwhy[cat]) < 4:
                m = rx.search(subject) or rx.search(names) or rx.search(body_new[:6000])
                cwhy[cat].append(f"'{m.group(0).strip()}' in the {hit}")
    best = max(CATEGORY_ORDER[:-1], key=lambda k: (cs[k], -CATEGORY_ORDER.index(k)))
    category = best if cs[best] >= 3 else "other"
    out_reasons = (reasons.get(customer, []) if customer else []) + (cwhy.get(category, []) if category != "other" else [])
    return dict(customer_code=customer, category=category, confidence=conf, reasons=out_reasons[:8],
                scores=dict(customers=score, categories=cs))
