"""Which stock an email is about: the company's own **Lodha stock** or the customers' **Job work stock**.

Only work orders / plans and billing mails are sorted (plus replies in such a conversation).

Billing
  * subject "Job Work Billing details for NG"  -> Job work
  * subject "Billing Details for Genie"        -> Lodha   (billing details without "job work")
  * otherwise the coil numbers in the mail decide (see below)

Work orders (both kinds are called "Job Work Order NSL-…", so the attached work order is read)
  * Job work evidence: the work order names a job-work customer (CUSTOMER: NG), batch numbers of a job-work
    customer (NG-1444-…, UB-234-…, …-L-486, BH-…, NEXUS-…), coils that are in the job-work RM register, or the
    customer the email was filed under
  * Lodha evidence: company coil numbers N-5163 / …-N-7589 (an "N-" number that is not a job-work coil) and,
    weakly, "Process Centre: LODHA"
  * job-work evidence wins a tie — some customer coils also carry an N- number (VN…-N-1664 of NG)
"""
from __future__ import annotations

import io
import re
import time

from ..config import CUSTOMERS

VERSION = 1
STOCKS = {"lodha": "Lodha stock", "jobwork": "Job work stock"}
SORTED_CATEGORIES = ("plan", "billing")

# company coil number: N-7570, XY261001100815-03-N-7664, SK2608224R1226-02-N-7443 (capital N, 3-5 digits)
LODHA_COIL_RX = re.compile(r"(?<![A-Za-z0-9])N\s?-\s?(\d{3,5})(?![0-9])")
# job-work batch prefixes (capitals only): NG-1444-…, UB-234-…, XY…-02-05-L-486, …-BH-72, NEXUS-56
JW_PREFIX = {"NG": "NG", "UB": "UB", "L": "LLABDHI", "BH": "BHULNI", "NEXUS": "NEXUS"}
JW_BATCH_RX = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(sorted(JW_PREFIX, key=len, reverse=True)) + r")\s?-\s?(\d{1,5})(?![0-9])")
JOB_WORK_RX = re.compile(r"\bjob\s*-?\s*work\b", re.I)
BILLING_DETAILS_RX = re.compile(r"\bbill(?:ing)?\s*details?\b", re.I)
COIL_TOKEN_RX = re.compile(r"[A-Za-z0-9()/_.-]+")


def _customer_code(name: str | None) -> str | None:
    """'NG', 'N G INDUSTRIES', 'UB STAINLESS LTD' -> customer code (job-work customers only)."""
    if not name:
        return None
    up = re.sub(r"[^A-Z0-9 ]", " ", str(name).upper())
    up = re.sub(r"\s+", " ", up).strip()
    packed = up.replace(" ", "")
    for c in CUSTOMERS:
        if c.get("catch_all"):
            continue
        for n in (c["code"], c["name"], *c.get("aliases", [])):
            n2 = re.sub(r"[^A-Z0-9]", "", n.upper())
            if n2 and (packed == n2 or (len(n2) > 3 and n2 in packed) or packed.startswith(n2 + "INDUSTR")):
                return c["code"]
    return None


def scan_workbook(content: bytes) -> dict | None:
    """Read a work-order workbook for what decides the stock: customer, process centre, WO number, coil numbers."""
    try:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - not a workbook we can read
        return None
    out: dict = {"v": VERSION}
    texts: list[str] = []
    try:
        for ws in wb.worksheets:
            if not hasattr(ws, "iter_rows"):
                continue                                    # chart sheets
            for row in ws.iter_rows(max_row=300, max_col=30, values_only=True):
                cells = [str(v).strip() for v in row if v is not None and str(v).strip() not in ("", ":")]
                if not cells:
                    continue
                texts.extend(cells)
                for i, v in enumerate(cells):
                    up = v.upper()
                    nxt = cells[i + 1] if i + 1 < len(cells) else None
                    if up == "CUSTOMER" and nxt and "customer" not in out:
                        out["customer"] = nxt[:60]
                    elif up.startswith("PROCESS CENTRE") and nxt and "process_centre" not in out:
                        out["process_centre"] = nxt[:40]
                    elif up.startswith("JOB WORK ORDER") and len(up) < 30 and nxt and "wo_no" not in out:
                        m = re.search(r"NSL\s*-?\s*\d{3,5}(?:\s*/\s*\d{2,4}-\d{2})?", nxt, re.I)
                        if m:
                            out["wo_no"] = re.sub(r"\s+", "", m.group(0)).upper()
                    elif "wo_no" not in out and re.fullmatch(r"(?:JOB WORK ORDER\s*)?NSL\s*-?\s*\d{3,5}\s*/\s*\d{2,4}-\d{2}", up):
                        out["wo_no"] = re.sub(r"\s+|JOBWORKORDER", "", up)
    finally:
        try:
            wb.close()
        except Exception:  # noqa: BLE001
            pass
    found = evidence_in_text("\n".join(texts))
    out.update({k: v for k, v in found.items() if v})
    code = _customer_code(out.get("customer"))
    if code:
        out["customer_code"] = code
    return out


def evidence_in_text(text: str) -> dict:
    """Coil / batch numbers in free text -> {lodha_coils: [...], jw_batches: {code: [...]}, tokens: [...]}."""
    lodha, jw, tokens = [], {}, []
    for tok in COIL_TOKEN_RX.findall(text or ""):
        t = tok.strip("().,;:-_/")
        if not (4 <= len(t) <= 60) or not re.search(r"\d", t) or "-" not in t:
            continue
        b = JW_BATCH_RX.search(t)
        if b:
            code = JW_PREFIX[b.group(1)]
            jw.setdefault(code, [])
            if t not in jw[code] and len(jw[code]) < 20:
                jw[code].append(t)
        elif LODHA_COIL_RX.search(t):
            if t not in lodha and len(lodha) < 40:
                lodha.append(t)
        if len(tokens) < 300 and t.upper() not in tokens:
            tokens.append(t.upper())
    # "N-3831" written on its own in a mail body
    for m in LODHA_COIL_RX.finditer(text or ""):
        n = f"N-{m.group(1)}"
        if not any(x.endswith(n) for x in lodha) and len(lodha) < 40:
            lodha.append(n)
    return {"lodha_coils": lodha, "jw_batches": jw, "tokens": tokens}


# ---- job-work RM register (latest day session that has coils), cached for a few minutes
_reg_cache: dict = {"at": 0.0, "schema": None}


def _register_schema() -> str | None:
    if time.time() - _reg_cache["at"] < 300:
        return _reg_cache["schema"]
    schema = None
    try:
        from ..rm import db
        for s in db.all_("SELECT id FROM work_sessions WHERE status <> 'discarded' ORDER BY day DESC, created_at DESC LIMIT 6"):
            name = "ws_" + s["id"]
            if not re.fullmatch(r"ws_[0-9a-z_]+", name):
                continue
            ok = db.one("SELECT to_regclass(%s) IS NOT NULL AS ok", (f"{name}.rm_coils",))
            if ok and ok["ok"] and db.one(f"SELECT EXISTS (SELECT 1 FROM {name}.rm_coils) AS any")["any"]:
                schema = name
                break
    except Exception:  # noqa: BLE001 - database not available
        schema = None
    _reg_cache.update(at=time.time(), schema=schema)
    return schema


def register_hits(tokens: list[str]) -> dict[str, list[str]]:
    """Which of these coil numbers are job-work coils in the RM register -> {customer: [coil, ...]}."""
    schema = _register_schema()
    if not schema or not tokens:
        return {}
    try:
        from ..rm import db
        rows = db.all_(f"SELECT upper(coil_no) AS c, customer_code FROM {schema}.rm_coils WHERE upper(coil_no) = ANY(%s) LIMIT 60",
                       (list(tokens)[:400],))
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, list[str]] = {}
    for r in rows:
        if r["customer_code"]:
            out.setdefault(r["customer_code"], []).append(r["c"])
    return out


def _short(xs: list[str], n=3) -> str:
    xs = list(dict.fromkeys(xs))
    return ", ".join(xs[:n]) + (f" +{len(xs) - n}" if len(xs) > n else "")


def decide(msg: dict, atts: list[dict], category: str | None, customer_code: str | None = None,
           thread_stock: str | None = None) -> dict:
    """-> {stock: lodha|jobwork|None, why: [...], scores: {...}}"""
    subject = msg.get("subject") or ""
    if category not in SORTED_CATEGORIES and not thread_stock:
        return {"stock": None, "why": [], "scores": {}}      # only work orders / billing (and their conversations)
    why = {"lodha": [], "jobwork": []}
    score = {"lodha": 0, "jobwork": 0}

    def add(stock, pts, text):
        score[stock] += pts
        if text and len(why[stock]) < 6:
            why[stock].append(text)

    # 1) billing: the subject decides
    if category == "billing" or (category is None and BILLING_DETAILS_RX.search(subject)):
        if JOB_WORK_RX.search(subject):
            return {"stock": "jobwork", "why": [f"Subject says “{JOB_WORK_RX.search(subject).group(0)}” billing → Job work billing details"],
                    "scores": {"jobwork": 1000}}
        if BILLING_DETAILS_RX.search(subject):
            return {"stock": "lodha", "why": ["Subject is “Billing Details” without “Job Work” → Lodha billing details"],
                    "scores": {"lodha": 1000}}

    # 2) the attached work orders / workbooks
    tokens: list[str] = []
    for a in atts:
        if a.get("inline"):
            continue
        inf = a.get("info") or {}
        sc = inf.get("scan") or {}
        name = a.get("filename") or "attachment"
        cust = inf.get("customer") if a.get("kind") == "work_order" else None
        code = sc.get("customer_code") or _customer_code(cust) or (cust if cust in {c["code"] for c in CUSTOMERS} else None)
        if code:
            add("jobwork", 100, f"{name}: work order for customer {code}")
        for code2, batches in (sc.get("jw_batches") or {}).items():
            add("jobwork", min(80, 50 + 5 * len(batches)), f"{name}: {code2} batch numbers {_short(batches)}")
        if sc.get("lodha_coils"):
            lc = sc["lodha_coils"]
            add("lodha", min(90, 55 + 5 * len(lc)), f"{name}: company coil numbers {_short(lc)}")
        pc = (sc.get("process_centre") or "").upper()
        if "LODHA" in pc and not code:
            add("lodha", 15, f"{name}: Process Centre LODHA")
        tokens += sc.get("tokens") or []

    # 3) the mail text (subject, file names, new part of the body)
    body = "\n".join(l for l in (msg.get("body_text") or "")[:20000].splitlines() if not l.lstrip().startswith(">"))
    names = " | ".join(a.get("filename") or "" for a in atts)
    ev = evidence_in_text(f"{subject}\n{names}\n{body}")
    for code2, batches in ev["jw_batches"].items():
        add("jobwork", min(70, 40 + 5 * len(batches)), f"Mail mentions {code2} batch numbers {_short(batches)}")
    if ev["lodha_coils"]:
        add("lodha", min(70, 40 + 5 * len(ev["lodha_coils"])), f"Mail mentions company coil numbers {_short(ev['lodha_coils'])}")
    tokens += ev["tokens"]

    # 4) coils that are job-work coils in the RM register
    for code2, coils in register_hits(list(dict.fromkeys(tokens))).items():
        add("jobwork", min(90, 60 + 5 * len(coils)), f"Coils {_short(coils)} are {code2} coils in the job-work RM register")

    # 5) the customer the mail is filed under, and the conversation
    if customer_code and customer_code != "MARKET":
        add("jobwork", 30, f"Filed under job-work customer {customer_code}")
    if thread_stock in STOCKS:
        add(thread_stock, 40, f"Same conversation as earlier {STOCKS[thread_stock]} mail")

    best = "jobwork" if score["jobwork"] >= score["lodha"] else "lodha"
    if score[best] < 30:
        return {"stock": None, "why": [], "scores": score}
    other = "lodha" if best == "jobwork" else "jobwork"
    reasons = why[best] + ([f"(also seen: {why[other][0]} — outweighed)"] if why[other] else [])
    return {"stock": best, "why": reasons[:6], "scores": score}
