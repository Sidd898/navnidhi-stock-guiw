"""Voice / chat operator: RM entry, FG entry, dispatch, reversals, statements, users, navigation.

Every operation collects details in any order (typed or spoken, half at a time), asks only for what is missing,
shows a preview built by the SAME validation code as the forms, and saves only after the person says yes.
State travels in the assistant context: {"id", "key", "slots", "skipped", "asked", "stage", "lang"}.
"""
from __future__ import annotations

import re
import secrets
import uuid
from datetime import date, timedelta

from fastapi import HTTPException

from .. import activity
from .. import auth as app_auth
from ..rm import db
from . import lang as L

# ------------------------------------------------------------------ labels
LABELS = {
    "customer": ("Customer", "ग्राहक", "ग्राहक"), "party": ("J/W customer (party)", "पार्टी", "पार्टी"),
    "grade": ("Grade", "ग्रेड", "ग्रेड"), "thick": ("Thickness (mm)", "मोटाई (mm)", "जाडी (mm)"),
    "width": ("Width (mm)", "चौड़ाई (mm)", "रुंदी (mm)"), "length": ("Length", "लंबाई", "लांबी"),
    "finish": ("Finish", "फिनिश", "फिनिश"), "edge": ("Edge", "एज", "एज"), "nos": ("No. of pieces", "नग", "नग"),
    "net_wt": ("Net weight (MT)", "नेट वजन (MT)", "नेट वजन (MT)"), "challan": ("Challan number", "चालान नंबर", "चलन नंबर"),
    "batch_no": ("Mill batch number", "बैच नंबर", "बॅच नंबर"), "location": ("Unloading point", "अनलोडिंग पॉइंट", "अनलोडिंग पॉइंट"),
    "recv_date": ("Receipt date", "प्राप्ति तारीख", "मिळाल्याची तारीख"), "remarks": ("Remarks", "टिप्पणी", "शेरा"),
    "mother_coil": ("Mother coil", "मदर कॉइल", "मदर कॉइल"), "coil": ("Coil", "कॉइल", "कॉइल"), "coil_no": ("Coil", "कॉइल", "कॉइल"),
    "coils": ("Coils to dispatch", "डिस्पैच की कॉइल", "डिस्पॅचच्या कॉइल"), "invoice_no": ("Invoice number", "इनवॉइस नंबर", "इनव्हॉइस नंबर"),
    "dispatch_date": ("Dispatch date", "डिस्पैच तारीख", "डिस्पॅच तारीख"), "process_date": ("Process date", "प्रोसेस तारीख", "प्रोसेस तारीख"),
    "kind": ("Entry type (RM / FG / dispatch)", "एंट्री का प्रकार (RM / FG / डिस्पैच)", "एंट्रीचा प्रकार (RM / FG / डिस्पॅच)"),
    "target": ("Which entry", "कौन सी एंट्री", "कोणती एंट्री"), "reason": ("Reason", "कारण", "कारण"),
    "format": ("Format (PDF or Excel)", "फॉर्मेट (PDF या Excel)", "फॉरमॅट (PDF किंवा Excel)"),
    "full_name": ("Full name", "पूरा नाम", "पूर्ण नाव"), "username": ("Username", "यूज़रनेम", "युजरनेम"),
    "role": ("Role (user / admin)", "रोल (user / admin)", "रोल (user / admin)"),
}
_LI = {"en": 0, "hi": 1, "mr": 2}


def label(key: str, lang: str, fallback: str | None = None) -> str:
    v = LABELS.get(key)
    return v[_LI.get(lang, 0)] if v else (fallback or key.replace("_", " ").title())


TITLES = {
    "rm_entry": ("RM entry", "RM एंट्री", "RM एंट्री"), "fg_entry": ("FG entry", "FG एंट्री", "FG एंट्री"),
    "dispatch": ("Dispatch", "डिस्पैच", "डिस्पॅच"), "reverse": ("Reverse an entry", "एंट्री रिवर्स", "एंट्री रिव्हर्स"),
    "statement": ("Customer statement", "ग्राहक स्टेटमेंट", "ग्राहक स्टेटमेंट"), "create_user": ("New user", "नया यूज़र", "नवीन युजर"),
}
PERM = {"rm_entry": "rm.create", "fg_entry": "fg.create", "dispatch": "dispatch.create", "reverse": "rm.reverse",
        "statement": "statement.create", "create_user": "users.manage"}
SETTING = {"rm_entry": "rm_entry", "fg_entry": "fg_entry", "dispatch": "dispatch", "reverse": "reverse",
           "statement": "statement", "create_user": "users"}


def title(op_id: str, lang: str) -> str:
    return TITLES.get(op_id, (op_id,) * 3)[_LI.get(lang, 0)]


def r3(x) -> str:
    try:
        return f"{float(x):.3f}"
    except (TypeError, ValueError):
        return str(x)


def _norm(s) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())


# ------------------------------------------------------------------ generic parsing helpers
_DATE_KW = re.compile(r"\b(date|dated|on|received|recd|तारीख|दिनांक|तारिख)\b", re.I)


def parse_date(t: str, force: bool = False) -> str | None:
    low = t.lower()
    today = date.today()
    if re.search(r"\b(today|aaj|aj)\b|आज", low):
        return today.isoformat()
    if re.search(r"\b(yesterday|kal)\b|काल|कल", low):
        return (today - timedelta(days=1)).isoformat()
    if force or _DATE_KW.search(t):
        m = re.search(r"\b(\d{1,2})[./\-](\d{1,2})(?:[./\-](\d{2,4}))?\b", t)
        if m:
            dd, mm = int(m.group(1)), int(m.group(2))
            yy = int(m.group(3)) if m.group(3) else today.year
            yy = yy + 2000 if yy < 100 else yy
            try:
                return date(yy, mm, dd).isoformat()
            except ValueError:
                return None
    return None


def parse_weight(t: str, asked: bool = False) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|kgs|kilo|kilos|किलो)\b", t, re.I)
    if m:
        return round(float(m.group(1)) / 1000, 3)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(mt|m\.t\.?|tons?|tonnes?|t|टन|metric ton\w*)(?![a-z])", t, re.I)
    if m:
        return round(float(m.group(1)), 3)
    m = re.search(r"(?:weight|wt|वजन|vajan|wajan|net)\s*(?:is|=|:|of)?\s*(\d+(?:\.\d+)?)", t, re.I)
    if not m and asked:
        m = re.search(r"(\d+(?:\.\d+)?)", t)
    if m:
        v = float(m.group(1))
        return round(v / 1000, 3) if v >= 100 else round(v, 3)
    return None


def coil_candidates(t: str) -> list[str]:
    """Coil references the way people say them: 'NG 1532', 'ng-1532', 'L478', '1532'."""
    up = t.upper()
    out = re.findall(r"\b([A-Z]{1,10})[\s\-]?(\d{2,5})\b", up)
    cands = [a + "-" + b for a, b in out if a not in ("NO", "NOS", "MT", "KG", "LINE", "INVOICE", "INV", "ROW", "WO", "NSL")]
    cands += re.findall(r"\b(\d{3,5})\b", up)
    return cands


def match_coils(t: str, coils: list[dict], key: str = "coil_no") -> list[dict]:
    """coils: dicts with coil_no → those the text refers to (serial match first, then bare number)."""
    cands = coil_candidates(t)
    if not cands:
        return []
    found = []
    for c in cands:
        if "-" in c:
            pre, num = c.split("-")
            hits = [x for x in coils if re.match(rf"^{re.escape(pre)}-0*{int(num)}(?:\D|$)", str(x[key]).upper())]
        else:
            hits = [x for x in coils if re.match(rf"^[A-Z]+-0*{int(c)}(?:\D|$)", str(x[key]).upper())]
        if not hits:
            n = _norm(c)
            hits = [x for x in coils if len(n) >= 5 and n in _norm(x[key])]
        for h in hits:
            if h not in found:
                found.append(h)
    return found


def short_coil(c: str) -> str:
    m = re.match(r"^([A-Z]+-\d+)", str(c or "").upper())
    return m.group(1) if m else str(c)


def _customers():
    from ..rm import service
    return service.customers_overview()


def match_customer(t: str) -> dict | None:
    up = " " + re.sub(r"[^A-Z0-9 ]", " ", t.upper()) + " "
    best = None
    for c in _customers():
        names = {c["code"], c["name"].upper()} | {w for w in c["name"].upper().split() if len(w) >= 4 and w not in ("NAVNIDHI", "STEEL", "STEELS", "MANUFACTURING", "STAINLESS", "JOB", "WORK")}
        if c["code"] == "MARKET":
            names |= {"MARKET", "MARKET JOB WORK", "JOB WORK", "JW"}
        for n in names:
            if re.search(rf"(?<![A-Z0-9]){re.escape(n)}(?![A-Z0-9])", up):
                if not best or len(n) > best[1]:
                    best = (c, len(n))
    return best[0] if best else None


def match_option(t: str, options: list[str], loose: bool = False) -> str | None:
    up = t.upper()
    nt = _norm(t)
    for o in sorted(options, key=len, reverse=True):
        ou = o.upper()
        if not ou.strip():
            continue
        if re.search(rf"(?<![A-Z0-9.]){re.escape(ou)}(?![A-Z0-9])", up):
            return o
        no = _norm(o)
        if len(no) >= 4 and no in nt:
            return o
    if loose and nt:
        for o in options:
            if _norm(o).startswith(nt) and len(nt) >= 2:
                return o
    return None


def _clean_value(t: str) -> str:
    t = re.sub(r"^\s*(it'?s|it is|is|the|my|number|no\.?|नंबर|क्रमांक)\s+", "", t.strip(), flags=re.I)
    t = re.sub(r"\s*(है|आहे|hai|ahe)\s*[.!]*$", "", t, flags=re.I)
    return t.strip(" .")


def ask_text(op: dict, slot: str, lang: str, optional: bool = False, examples: list[str] | None = None,
             lab: str | None = None) -> str:
    lb = lab or label(slot, lang)
    if lang == "en" and not re.match(r"^[A-Z]{2,}", lb):
        lb = lb[0].lower() + lb[1:]
    if examples:
        return L.phrase(lang, "pick", label=lb.split(" (")[0].lower() if lang == "en" else lb, examples=", ".join(examples[:3]))
    return L.phrase(lang, "ask_opt" if optional else "ask", label=lb)


def chips(values: list[str], prefix: str = "") -> dict:
    return dict(type="choices", items=[dict(label=str(v), query=f"{prefix}{v}") for v in values if str(v).strip()][:8])


def _require(user, op_id: str):
    if not app_auth.can(user, PERM[op_id]):
        raise HTTPException(403, "no access")


def new_state(op_id: str, lang: str, slots: dict | None = None) -> dict:
    return dict(id=op_id, key=uuid.uuid4().hex, slots=dict(slots or {}), skipped=[], asked=None, stage="fill", lang=lang,
                extra={}, title=TITLES.get(op_id, ("",))[0] if isinstance(TITLES.get(op_id), tuple) else op_id)


# ======================================================================= RM entry
RM_ORDER = ["customer", "party", "grade", "thick", "width", "finish", "net_wt", "length", "nos", "challan", "batch_no",
            "location", "edge", "recv_date"]


def _rm_template(code: str) -> dict:
    from ..rm import service
    with db.conn() as c:
        return service.current_template(c, code)


def _rm_parties(code: str) -> list[dict]:
    from ..rm import service
    return service.template_view(code).get("parties") or []


def rm_parse(op: dict, text: str) -> dict:
    """Rule-based slot extraction for RM entry. Returns the slots it found."""
    s = op["slots"]
    t = L.normalize(text)
    asked = op.get("asked")
    got: dict = {}
    if not s.get("customer"):
        c = match_customer(t)
        if c:
            got["customer"] = c["code"]
    code = got.get("customer") or s.get("customer")
    tpl = _rm_template(code) if code else None
    fields = {f["key"]: f for f in (tpl["fields"] if tpl else [])}
    opts = lambda k: [o["value"] for o in (fields.get(k, {}).get("options") or [])]  # noqa: E731
    if code == "MARKET" and not s.get("party"):
        parties = _rm_parties(code)
        nt = _norm(t)
        hit = next((p for p in sorted(parties, key=lambda p: -len(p["name"])) if len(_norm(p["name"])) >= 3 and _norm(p["name"]) in nt), None)
        if hit:
            got["party"] = hit["name"]
        elif asked == "party" and t.strip():
            got["party"] = _clean_value(t).upper()
    # dimensions "0.5 x 1250 (x 2500)"
    m = re.search(r"(\d*\.?\d+)\s*(?:mm)?\s*(?:x|×|\*|by|into)\s*(\d{2,4}(?:\.\d+)?)(?:\s*(?:mm)?\s*(?:x|×|\*|by|into)\s*(\d{3,5}|coil))?", t, re.I)
    if m and float(m.group(1)) < 20:
        got["thick"], got["width"] = float(m.group(1)), float(m.group(2))
        if m.group(3):
            got["length"] = "COIL" if m.group(3).lower() == "coil" else m.group(3)
    m = re.search(r"(?:thick(?:ness)?|thk|जाडी|मोटाई|motai|jadi|jaadi)\s*(?:is|=|:|of)?\s*(\d*\.?\d+)", t, re.I) or \
        re.search(r"(\d*\.?\d+)\s*(?:mm\s*)?(?:thick|thk|जाडी|मोटाई)", t, re.I) or re.search(r"\b(\d*\.\d+)\s*mm\b", t, re.I)
    if m and "thick" not in got:
        got["thick"] = float(m.group(1))
    m = re.search(r"(?:width|widht|wide|रुंदी|चौड़ाई|चौडाई|chaudai|rundi)\s*(?:is|=|:|of)?\s*(\d{2,4}(?:\.\d+)?)", t, re.I) or \
        re.search(r"(\d{2,4}(?:\.\d+)?)\s*(?:mm\s*)?(?:width|wide|रुंदी|चौड़ाई)", t, re.I)
    if m and "width" not in got:
        got["width"] = float(m.group(1))
    w = parse_weight(t, asked == "net_wt")
    if w is not None:
        got["net_wt"] = w
    m = re.search(r"(?:length|lenght|लांबी|लंबाई|lambai|lambi)\s*(?:is|=|:)?\s*(\d{3,5}|coil)", t, re.I) or \
        re.search(r"\bsheets?\s*(?:of)?\s*(\d{3,5})\b", t, re.I)
    if m:
        got["length"] = "COIL" if m.group(1).lower() == "coil" else m.group(1)
    elif re.search(r"\b(in coil form|coil form|full coil|length coil)\b", t, re.I) or (asked == "length" and re.search(r"coil|कॉइल|कॉईल", t, re.I)):
        got["length"] = "COIL"
    m = re.search(r"(\d+)\s*(?:nos|no\.s|pcs|pieces|sheets|नग|nag)\b", t, re.I)
    if m:
        got["nos"] = int(m.group(1))
    m = re.search(r"(?:challan|chalan|चालान|चलन|चलान|dc)\s*(?:no\.?|number|num|नंबर|क्रमांक)?\s*(?:is|=|:)?\s*([A-Za-z0-9][A-Za-z0-9/\-.]{1,40})", t, re.I)
    if m:
        got["challan"] = m.group(1).upper()
    m = re.search(r"(?:batch|heat|बॅच|बैच)\s*(?:no\.?|number|नंबर)?\s*(?:is|=|:)?\s*([A-Za-z0-9][A-Za-z0-9/\-.()]{2,47})", t, re.I)
    if m:
        got["batch_no"] = m.group(1).upper()
    # grade / finish / edge / location against what this customer uses
    if tpl:
        g = opts("grade")
        m = re.search(r"(?:grade|ग्रेड|ss|sus)\s*(?:is|=|:)?\s*([A-Za-z0-9/.]{2,12})", t, re.I) or \
            re.search(r"\b(\d{3}[A-Za-z]?)\s*(?:grade|ग्रेड)", t, re.I)
        if m:
            got["grade"] = match_option(m.group(1), g, loose=True) or m.group(1).upper()
        else:
            hit = match_option(t, [o for o in g if re.search(r"[A-Z]", o.upper())])
            if hit and len(hit) <= 16:
                got["grade"] = hit
            else:
                # a bare numeric grade the customer really uses ("304 2B"), not part of a size like 304 x 1250 / 304 mm
                for mm in re.finditer(r"(?<![\d.x×*])\b(\d{3}[A-Za-z]{0,2})\b(?!\s*(?:mm|x|×|\*|\.\d|mt|ton|kg))", t, re.I):
                    if mm.group(1).upper() in {o.upper() for o in g} and not re.search(r"[x×*]\s*$", t[:mm.start()]):
                        got["grade"] = match_option(mm.group(1), g)
                        break
        f = opts("finish")
        m = re.search(r"(?:finish|फिनिश)\s*(?:is|=|:)?\s*([A-Za-z0-9.+ ]{2,20}?)(?=\s*(?:,|$|and|\d+(?:\.\d+)?\s*(?:mt|ton|kg)|width|thick|grade))", t, re.I)
        if m:
            got["finish"] = match_option(m.group(1), f, loose=True) or m.group(1).strip().upper()
        else:
            hit = match_option(t, [o for o in f if len(o) <= 14 and not re.fullmatch(r"\d+", o)])
            if hit:
                got["finish"] = hit
        if re.search(r"mill\s*edge", t, re.I):
            got["edge"] = "ME"
        elif re.search(r"slit\s*edge", t, re.I):
            got["edge"] = "SE"
        elif re.search(r"trim\w*\s*edge", t, re.I):
            got["edge"] = "TE"
        else:
            m = re.search(r"\b(ME|SE|TE)\b", t.upper())
            if m and "edge" in fields:
                got["edge"] = m.group(1)
        loc = match_option(t, opts("location"))
        if loc:
            got["location"] = loc
    d = parse_date(t, asked == "recv_date")
    if d and (asked == "recv_date" or _DATE_KW.search(t) or re.search(r"today|yesterday|aaj|kal|आज|काल|कल", t, re.I)):
        got["recv_date"] = d
    m = re.search(r"(?:remarks?|note|शेरा|टिप्पणी)\s*(?:is|:|-)?\s*(.+)$", t, re.I)
    if m:
        got["remarks"] = m.group(1).strip().upper()[:120]
    # an answer to the question just asked that matched nothing else
    if asked and not got and t.strip() and not L.is_skip(t):
        v = _clean_value(t)
        f = fields.get(asked) or {}
        if asked in ("thick", "width", "nos"):
            m = re.search(r"\d*\.?\d+", v)
            if m:
                got[asked] = float(m.group(0)) if asked != "nos" else int(float(m.group(0)))
        elif asked == "customer":
            pass
        elif asked in ("grade", "finish", "edge", "location"):
            hit = match_option(v, opts(asked), loose=True)
            # a new value is accepted only if it looks like one (short, has Latin letters/digits) — else leave it to the AI / re-ask
            looks_ok = (re.search(r"[A-Za-z0-9]", v) and len(v) <= 40 and not re.search(r"[\u0900-\u097F]{3,}", v)
                        and not (asked in ("grade", "finish") and re.fullmatch(r"\d*\.\d+", v.strip())))
            if hit or looks_ok:
                got[asked] = hit or v.upper()
        elif asked in ("challan", "batch_no", "remarks", "mother_coil", "party"):
            got[asked] = v.upper()
        elif asked == "length":
            m = re.search(r"\d{3,5}", v)
            if m:
                got["length"] = m.group(0)
        elif f.get("kind") == "text":
            got[asked] = v.upper()
    return got


def rm_missing(op: dict) -> tuple[str | None, bool, list[str]]:
    """Next slot to ask → (key, optional?, example choices)."""
    s = op["slots"]
    sk = set(op.get("skipped") or [])
    if not s.get("customer"):
        return "customer", False, [c["code"] if c["code"] != "MARKET" else "Market" for c in _customers()][:8]
    tpl = _rm_template(s["customer"])
    fields = {f["key"]: f for f in tpl["fields"] if f["role"] == "input"}
    if s["customer"] == "MARKET" and not s.get("party"):
        return "party", False, [p["name"] for p in sorted(_rm_parties("MARKET"), key=lambda p: p.get("last_recv") or "", reverse=True)][:6]
    # defaults from the template
    s.setdefault("recv_date", date.today().isoformat())
    lf = fields.get("length")
    if lf and "length" not in s and (lf.get("coil_share") or 0) >= 0.8:
        s["length"] = "COIL"
    nf = fields.get("nos")
    if nf and "nos" not in s and str(s.get("length", "")).upper() == "COIL":
        s["nos"] = int(nf.get("default_for_coil") or 1)
    for k in RM_ORDER[2:]:
        f = fields.get(k)
        if k == "batch_no":
            sch = (tpl.get("numbering") or {}).get("scheme") or {}
            if "batch_no" not in s and k not in sk and (sch.get("batch_share") or 0) >= 0.5:
                return k, True, []
            continue
        if not f or k in s or k in sk:
            continue
        if f["required"] or k in ("net_wt",):
            ex = [o["value"] for o in (f.get("options") or [])][:6]
            if k == "length":
                ex = ["COIL"] + [e for e in ex if e != "COIL"][:4]
            return k, False, ex if k in ("grade", "finish", "location", "edge", "length") else []
    return None, False, []


def rm_payload(op: dict) -> dict:
    s = dict(op["slots"])
    code = s.pop("customer")
    vals = {k: v for k, v in s.items() if v not in (None, "")}
    for k in ("thick", "width", "net_wt", "nos"):
        if k in vals:
            vals[k] = float(vals[k]) if k != "nos" else vals[k]
    if "length" in vals:
        vals["length"] = str(vals["length"]).upper()
    out = dict(customer=code, values=vals, coil_mode="auto")
    if op["extra"].get("new_prefix"):
        out["new_prefix"] = op["extra"]["new_prefix"]
    return out


def rm_preview(op: dict, user) -> dict:
    from ..rm import service
    payload = rm_payload(op)
    with db.conn() as c:
        v = service.validate(c, payload)
        if v["errors"].get("new_prefix") and (v.get("next") or {}).get("suggested_prefix"):
            op["extra"]["new_prefix"] = v["next"]["suggested_prefix"]
            payload = rm_payload(op)
            v = service.validate(c, payload)
    s = op["slots"]
    lang = op["lang"]
    fields = [(label("customer", lang), s["customer"] + (f" · {s['party']}" if s.get("party") else "")),
              (label("coil", lang) + " (auto)", (v.get("coil") or {}).get("coil_no") or "—")]
    for k in ("grade", "thick", "width", "length", "finish", "edge", "nos", "net_wt", "challan", "batch_no", "location", "recv_date", "remarks"):
        if s.get(k) not in (None, ""):
            val = s[k]
            if isinstance(val, float) and k != "net_wt":
                val = f"{val:g}"
            if k == "net_wt":
                val = f"{r3(val)} MT"
            elif k == "recv_date":
                val = date.fromisoformat(val).strftime("%d.%m.%Y")
            fields.append((label(k, lang), str(val)))
    if op["extra"].get("new_prefix"):
        fields.append(("New coil prefix", op["extra"]["new_prefix"]))
    errs = {k: m for k, m in v["errors"].items()}
    return dict(ok=v["ok"], errors=errs, warnings=[w["message"] for w in v["warnings"]],
                acks=[w["code"] for w in v["warnings"] if w["ack"]], fields=fields, payload=payload,
                info=[f"Available RM after entry: {r3((v.get('derived') or {}).get('avail_rm'))} MT"] if v.get("derived") else [])


def rm_commit(op: dict, user, pv: dict) -> dict:
    from ..rm import service
    r = service.create(dict(pv["payload"], ack=pv["acks"]), user, op["key"])
    e = r["entry"]
    xl = r.get("excel") or {}
    where = f" · added to {xl.get('sheet')} row {xl.get('row')}" if xl.get("written") else ""
    return dict(text=f"**{e['coil_no']}** saved for {e.get('customer_code', op['slots']['customer'])} — {r3(e.get('net_wt'))} MT{where}.",
                link=dict(label="Open RM register", to=f"/rm?q={e['coil_no']}"), entity=e["coil_no"])


# ======================================================================= FG entry
def fg_parse(op: dict, text: str) -> dict:
    from ..rm import fg
    t = L.normalize(text)
    s = op["slots"]
    got: dict = {}
    if not s.get("coil_id"):
        q = fg.queue(None, None)["rows"]
        hits = match_coils(t, [r for r in q if r.get("coil_id")])
        if len(hits) == 1:
            got["coil_id"], got["coil_no"] = hits[0]["coil_id"], hits[0]["coil_no"]
        elif len(hits) > 1:
            op["extra"]["choices"] = [h["coil_no"] for h in hits[:8]]
    d = parse_date(t, op.get("asked") == "process_date")
    if d:
        got["process_date"] = d
    coil_id = got.get("coil_id") or s.get("coil_id")
    if not coil_id:
        return got
    lines = op["extra"].get("lines") or _fg_lines(coil_id)
    op["extra"]["lines"] = lines
    # coil references are never weights: "NG 1532", "L-478", or the bare serial of the coil just picked
    t = re.sub(r"\b(?!line\b)[A-Za-z]{1,10}[\s\-]?\d{2,5}\b", " ", t, flags=re.I)
    if got.get("coil_id"):
        ser = re.search(r"-(\d+)", got["coil_no"])
        if ser:
            t = re.sub(rf"\b0*{int(ser.group(1))}\b", " ", t)
    qty = dict(s.get("qty") or {})
    nos = dict(s.get("nos") or {})
    if re.search(r"\b(as plan\w*|same as plan|full|all|complete|planned|pura|poora|jitna plan)\b|पूर्ण|पूरा|प्लान प्रमाणे|प्लान जितना", t, re.I) and \
            not re.search(r"\d+(?:\.\d+)?\s*(?:mt|ton|kg)", t, re.I):
        for ln in lines:
            qty.setdefault(str(ln["row"]), ln["wip"])
    else:
        # "line 2 0.41 5 nos" / sequential weights for the open lines
        for m in re.finditer(r"(?:line|लाइन|लाईन)\s*(\d+)\D{0,12}?(\d*\.\d+|\d+)\s*(?:mt|ton|t|kg)?(?:\D{0,6}(\d+)\s*(?:nos|pcs|sheets|नग))?", t, re.I):
            i = int(m.group(1)) - 1
            if 0 <= i < len(lines):
                v = float(m.group(2))
                qty[str(lines[i]["row"])] = round(v / 1000, 3) if v >= 50 else v
                if m.group(3):
                    nos[str(lines[i]["row"])] = int(m.group(3))
        if not re.search(r"line|लाइन|लाईन", t, re.I):
            open_rows = [ln for ln in lines if str(ln["row"]) not in qty]
            mnos = re.search(r"(\d+)\s*(?:nos|pcs|sheets|नग|nag)\b", t, re.I)
            t2 = re.sub(r"(\d+)\s*(?:nos|pcs|sheets|नग|nag)\b", " ", t, flags=re.I)
            t2 = re.sub(r"\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b", " ", t2)
            ws = [float(x) for x in re.findall(r"\d*\.\d+|\d+", t2)]
            ws = [round(x / 1000, 3) if x >= 50 else x for x in ws]
            for ln, w in zip(open_rows, ws):
                qty[str(ln["row"])] = w
            if mnos and open_rows and ws:
                nos[str(open_rows[0]["row"])] = int(mnos.group(1))
    if qty != (s.get("qty") or {}):
        got["qty"] = qty
    if nos != (s.get("nos") or {}):
        got["nos"] = nos
    return got


def _fg_lines(coil_id: int) -> list[dict]:
    from ..rm import fg
    v = fg.coil_view(coil_id)
    return [dict(row=r["row"], width=r["width"], length=("COIL" if not r["length"] or str(r["length"]).upper() == "COIL" else r["length"]),
                 wip=round(float(r["wip"]), 3), process=(r.get("condition") or "").upper(), nos=r.get("nos"))
            for r in v["proc"] if (r.get("wip") or 0) > 0.0005]


def fg_missing(op: dict):
    from ..rm import fg
    s = op["slots"]
    lang = op["lang"]
    if not s.get("coil_id"):
        ch = op["extra"].pop("choices", None)
        if not ch:
            q = sorted([r for r in fg.queue(None, None)["rows"] if r.get("coil_id")], key=lambda r: -(r.get("days") or 0))
            ch = [r["coil_no"] for r in q[:6]]
        return "coil", False, [short_coil(c) if len(c) > 18 else c for c in ch]
    lines = op["extra"].get("lines") or _fg_lines(s["coil_id"])
    op["extra"]["lines"] = lines
    s.setdefault("process_date", date.today().isoformat())
    qty = s.get("qty") or {}
    for i, ln in enumerate(lines, 1):
        if str(ln["row"]) not in qty:
            op["extra"]["ask_label"] = {
                "en": f"Line {i} of {len(lines)} — {ln['width']} × {ln['length']}, planned {r3(ln['wip'])} MT. What is the actual weight? (or say 'as planned')",
                "hi": f"लाइन {i}/{len(lines)} — {ln['width']} × {ln['length']}, प्लान {r3(ln['wip'])} MT. असली वजन कितना है? (या 'प्लान जितना' बोलिए)",
                "mr": f"लाईन {i}/{len(lines)} — {ln['width']} × {ln['length']}, प्लान {r3(ln['wip'])} MT. प्रत्यक्ष वजन किती? (किंवा 'प्लान प्रमाणे' म्हणा)",
            }[lang if lang in ("hi", "mr") else "en"]
            return f"line:{ln['row']}", False, ["as planned", r3(ln["wip"])]
    return None, False, []


def fg_payload(op: dict) -> dict:
    s = op["slots"]
    lines = op["extra"].get("lines") or _fg_lines(s["coil_id"])
    qty, nos = s.get("qty") or {}, s.get("nos") or {}
    return dict(coil_id=s["coil_id"], process_date=s.get("process_date") or date.today().isoformat(), finish={},
                lines=[dict(proc_row=ln["row"], width=ln["width"], length=ln["length"], nos=nos.get(str(ln["row"])) or ln.get("nos"),
                            qty=qty.get(str(ln["row"])), process=ln["process"], packing="", remarks="")
                       for ln in lines if qty.get(str(ln["row"])) not in (None, "", 0)])


def fg_preview(op: dict, user) -> dict:
    from ..rm import fg
    payload = fg_payload(op)
    v = fg.preview(payload)
    lang = op["lang"]
    t = v.get("totals") or {}
    fields = [(label("coil", lang), (v.get("coil") or {}).get("coil_no") or op["slots"].get("coil_no", "")),
              (label("process_date", lang), date.fromisoformat(payload["process_date"]).strftime("%d.%m.%Y"))]
    rows = [[str(i), f"{ln['width']} × {ln['length']}", r3(ln.get("planned_line")), r3(ln["qty"]), str(int(ln["nos"])) if ln.get("nos") else "—"]
            for i, ln in enumerate(v.get("lines") or [], 1)]
    if t:
        fields.append(("Total", f"planned {r3(t.get('planned'))} MT → actual {r3(t.get('actual'))} MT · scrap {r3(t.get('loss'))} MT"))
    msgs = lambda xs: [x if isinstance(x, str) else (x.get("message") or str(x)) for x in (xs or [])]  # noqa: E731
    return dict(ok=bool(v.get("ok")), errors={str(i): m for i, m in enumerate(msgs(v.get("errors")))}, warnings=msgs(v.get("warnings")),
                info=msgs(v.get("info")), fields=fields, table=dict(head=["#", "Size", "Planned", "Actual", "Nos"], rows=rows),
                payload=payload, acks=[])


def fg_commit(op: dict, user, pv: dict) -> dict:
    from ..rm import fg
    r = fg.post(pv["payload"], user)
    b = r.get("batch") or {}
    xl = (r.get("excel") or {}).get("fg") or {}
    return dict(text=f"FG entered for **{b.get('coil_no', op['slots'].get('coil_no'))}** — {xl.get('count', '')} row(s) added to {xl.get('sheet', 'the FG sheet')}.",
                link=dict(label="Open FG entry", to="/fg"), entity=b.get("coil_no"))


# ======================================================================= Dispatch
def _pending(code: str) -> dict:
    from ..rm import dispatch
    return dispatch.pending(code)


def dispatch_parse(op: dict, text: str) -> dict:
    t = L.normalize(text)
    s = op["slots"]
    got: dict = {}
    if not s.get("customer"):
        c = match_customer(t)
        if c:
            got["customer"] = c["code"]
    code = got.get("customer") or s.get("customer")
    m = re.search(r"(?:invoice|inv|bill|इनवॉइस|इनव्हॉइस|बिल)\s*(?:no\.?|number|नंबर)?\s*(?:is|=|:)?\s*(\d{1,6})\b", t, re.I)
    if m:
        got["invoice_no"] = int(m.group(1))
    d = parse_date(t, op.get("asked") == "dispatch_date")
    if d:
        got["dispatch_date"] = d
    if code:
        pend = _pending(code)
        rows = [r for r in pend["rows"] if r.get("status", "PENDING") == "PENDING" or True]
        tt = re.sub(r"(?:invoice|inv|bill)\s*(?:no\.?|number)?\s*\d+", " ", t, flags=re.I)
        hits = match_coils(tt, rows, key="coil")
        if hits:
            sel = dict(s.get("rows") or {})
            coils = {short_coil(h["coil"]) for h in hits}
            mine = [r for r in rows if short_coil(r["coil"]) in coils]
            w = parse_weight(tt.replace(short_coil(hits[0]["coil"]), " "))
            for r in mine:
                sel[str(r["row"])] = dict(qty=r["qty"], nos=r.get("nos"))
            if w and len(mine) == 1:
                sel[str(mine[0]["row"])]["qty"] = w
            got["rows"] = sel
        op["extra"]["next_invoice"] = pend.get("next_invoice")
    return got


def dispatch_missing(op: dict):
    s = op["slots"]
    if not s.get("customer"):
        return "customer", False, [c["code"] if c["code"] != "MARKET" else "Market" for c in _customers()][:8]
    if not s.get("rows"):
        pend = _pending(s["customer"])
        op["extra"]["next_invoice"] = pend.get("next_invoice")
        seen, ex = set(), []
        for r in sorted(pend["rows"], key=lambda r: -(r.get("days") or 0)):
            k = short_coil(r["coil"])
            if k not in seen:
                seen.add(k)
                ex.append(k)
        return "coils", False, ex[:6]
    return None, False, []


def dispatch_payload(op: dict) -> dict:
    s = op["slots"]
    inv = s.get("invoice_no") or op["extra"].get("next_invoice")
    return dict(customer=s["customer"], invoice_no=str(inv or ""), dispatch_date=s.get("dispatch_date") or date.today().isoformat(),
                note="Entered with the AI assistant",
                lines=[dict(row=int(k), qty=v.get("qty"), nos=v.get("nos")) for k, v in (s.get("rows") or {}).items()], billing=None)


def dispatch_preview(op: dict, user) -> dict:
    from ..rm import dispatch
    payload = dispatch_payload(op)
    v = dispatch.preview(payload)
    lang = op["lang"]
    t = v.get("totals") or {}
    fields = [(label("customer", lang), payload["customer"]), (label("invoice_no", lang), v.get("invoice_text") or payload["invoice_no"]),
              (label("dispatch_date", lang), date.fromisoformat(payload["dispatch_date"]).strftime("%d.%m.%Y")),
              ("Total", f"{r3(t.get('qty'))} MT · {t.get('rows', 0)} FG row(s) · {t.get('coils', 0)} coil(s)")]
    rows = [[short_coil(ln["coil"]), f"{ln['width']} × {ln['length']}", r3(ln["qty"]), str(int(ln["nos"])) if ln.get("nos") else "—",
             "partial" if ln.get("partial") else ("excess " + r3(ln["excess"]) if ln.get("excess") else "")]
            for ln in v.get("lines") or []]
    msgs = lambda xs: [x if isinstance(x, str) else (x.get("message") or str(x)) for x in (xs or [])]  # noqa: E731
    return dict(ok=bool(v.get("ok")), errors={str(i): m for i, m in enumerate(msgs(v.get("errors")))}, warnings=msgs(v.get("warnings")),
                info=msgs(v.get("info")), fields=fields, table=dict(head=["Coil", "Size", "Qty (MT)", "Nos", ""], rows=rows),
                payload=payload, acks=[])


def dispatch_commit(op: dict, user, pv: dict) -> dict:
    from ..rm import dispatch
    r = dispatch.post(pv["payload"], user)
    d = r.get("dispatch") or {}
    t = r.get("totals") or {}
    return dict(text=f"Invoice **{d.get('invoice_text')}** dispatched — {r3(t.get('qty'))} MT, {t.get('rows')} FG row(s).",
                link=dict(label="Open Dispatch", to="/dispatch"), entity=d.get("invoice_text"))


# ======================================================================= Reverse
def reverse_parse(op: dict, text: str) -> dict:
    t = L.normalize(text)
    s = op["slots"]
    got: dict = {}
    low = t.lower()
    if not s.get("kind"):
        if re.search(r"dispatch|invoice|डिस्पॅच|डिस्पैच|इनवॉइस", low):
            got["kind"] = "dispatch"
        elif re.search(r"\bfg\b|finished|एफजी", low):
            got["kind"] = "fg"
        elif re.search(r"\brm\b|raw|inward|आरएम|receipt", low):
            got["kind"] = "rm"
    kind = got.get("kind") or s.get("kind")
    if kind and not s.get("target"):
        tgt = None
        with db.conn() as c:
            if re.search(r"\b(last|latest|previous|recent|pichl\w*|magil|mageel)\b|मागील|पिछल|शेवटच|आखिरी", low) or op.get("asked") == "target" and L.is_yes(t):
                mine = "AND created_by=%s" if user_id(op) else ""
                args = (user_id(op),) if mine else ()
                if kind == "rm":
                    tgt = c.execute(f"SELECT id, coil_no AS label FROM rm_coils WHERE source='entry' AND status='active' {mine} ORDER BY id DESC LIMIT 1", args).fetchone()
                elif kind == "fg":
                    tgt = c.execute(f"SELECT id, coil_no AS label FROM fg_batches WHERE status='posted' {mine} ORDER BY id DESC LIMIT 1", args).fetchone()
                else:
                    tgt = c.execute(f"SELECT id, invoice_text AS label FROM dispatches WHERE status='posted' {mine} ORDER BY id DESC LIMIT 1", args).fetchone()
            else:
                m = re.search(r"(?:invoice|inv)\s*(?:no\.?)?\s*(\d+)", t, re.I)
                if kind == "dispatch" and m:
                    tgt = c.execute("SELECT id, invoice_text AS label FROM dispatches WHERE status='posted' AND invoice_no=%s ORDER BY id DESC LIMIT 1", (int(m.group(1)),)).fetchone()
                else:
                    for cand in coil_candidates(t):
                        pat = cand.replace("-", "%") + "%"
                        if kind == "rm":
                            tgt = c.execute("SELECT id, coil_no AS label FROM rm_coils WHERE source='entry' AND status='active' AND coil_no ILIKE %s ORDER BY id DESC LIMIT 1", (pat,)).fetchone()
                        elif kind == "fg":
                            tgt = c.execute("SELECT id, coil_no AS label FROM fg_batches WHERE status='posted' AND coil_no ILIKE %s ORDER BY id DESC LIMIT 1", (pat,)).fetchone()
                        if tgt:
                            break
        if tgt:
            got["target"] = dict(id=tgt["id"], label=tgt["label"])
    m = re.search(r"(?:because|reason|kyunki|karan|कारण|क्योंकि|कारण की)\s*(?:is|:)?\s*(.{4,})$", t, re.I)
    if m:
        got["reason"] = m.group(1).strip()
    elif op.get("asked") == "reason" and len(t.strip()) >= 4 and not L.is_skip(t):
        got["reason"] = t.strip()
    return got


def user_id(op):
    return op["extra"].get("uid")


def reverse_missing(op: dict):
    s = op["slots"]
    if not s.get("kind"):
        return "kind", False, ["RM entry", "FG entry", "Dispatch"]
    if not s.get("target"):
        return "target", False, ["last one"]
    if not s.get("reason") or len(s["reason"]) < 4:
        return "reason", False, ["Wrong weight entered", "Duplicate entry", "Wrong coil selected"]
    return None, False, []


def reverse_preview(op: dict, user) -> dict:
    s = op["slots"]
    kind = {"rm": "RM entry", "fg": "FG entry", "dispatch": "Dispatch invoice"}[s["kind"]]
    return dict(ok=True, errors={}, warnings=[f"This deletes the {kind.lower()} rows written to the Excel sheets and restores the stock."],
                info=[], fields=[("Reverse", f"{kind} {s['target']['label']}"), (label("reason", op["lang"]), s["reason"])], payload=None, acks=[])


def reverse_commit(op: dict, user, pv: dict) -> dict:
    from ..rm import dispatch, fg, service
    s = op["slots"]
    tid = s["target"]["id"]
    if s["kind"] == "rm":
        service.reverse(tid, s["reason"], user)
    elif s["kind"] == "fg":
        fg.reverse(tid, s["reason"], user)
    else:
        dispatch.reverse(tid, s["reason"], user)
    return dict(text=f"Reversed **{s['target']['label']}**. The Excel rows were removed and the stock restored.", link=None, entity=s["target"]["label"])


# ======================================================================= Statement (no confirmation: it only downloads)
def statement_parse(op: dict, text: str) -> dict:
    t = L.normalize(text)
    got = {}
    if not op["slots"].get("customer"):
        c = match_customer(t)
        if c:
            got["customer"] = c["code"]
    if re.search(r"excel|xlsx|sheet|एक्सेल", t, re.I):
        got["format"] = "xlsx"
    elif re.search(r"\bpdf\b|पीडीएफ", t, re.I):
        got["format"] = "pdf"
    return got


def statement_missing(op: dict):
    if not op["slots"].get("customer"):
        return "customer", False, [c["code"] if c["code"] != "MARKET" else "Market" for c in _customers()][:8]
    op["slots"].setdefault("format", "pdf")
    return None, False, []


# ======================================================================= Create user (admin)
def user_parse(op: dict, text: str) -> dict:
    t = text.strip()
    got = {}
    s = op["slots"]
    m = re.search(r"(?:named|name is|name|called|नाम|नाव)\s*(?:is|:)?\s*([A-Za-z\u0900-\u097F][A-Za-z\u0900-\u097F .]{1,60}?)(?=\s*(?:,|$| as | role| username| with))", t, re.I)
    if m and not s.get("full_name"):
        got["full_name"] = m.group(1).strip().title()
    elif op.get("asked") == "full_name" and t:
        got["full_name"] = _clean_value(t).title()
    m = re.search(r"username\s*(?:is|:)?\s*([a-z0-9._-]{3,30})", t, re.I)
    if m:
        got["username"] = m.group(1).lower()
    elif op.get("asked") == "username" and re.fullmatch(r"[A-Za-z0-9._ -]{3,30}", t):
        got["username"] = re.sub(r"\s+", ".", t.strip().lower())
    if re.search(r"\badmin\b|एडमिन|ॲडमिन", t, re.I):
        got["role"] = "admin"
    elif re.search(r"\b(as|role)\s*(a\s*)?user\b|\bnormal\b|\bstaff\b", t, re.I):
        got["role"] = "user"
    return got


def user_missing(op: dict):
    s = op["slots"]
    if not s.get("full_name"):
        return "full_name", False, []
    if not s.get("username"):
        parts = re.sub(r"[^a-z ]", "", s["full_name"].lower()).split()
        sug = ".".join(parts[:2]) if parts else ""
        return "username", False, [sug] if sug else []
    s.setdefault("role", "user")
    op["extra"].setdefault("password", "Nv-" + secrets.token_urlsafe(6).replace("-", "x").replace("_", "y"))
    return None, False, []


def user_preview(op: dict, user) -> dict:
    s = op["slots"]
    return dict(ok=True, errors={}, warnings=[], info=["They must choose their own password at first sign-in."],
                fields=[(label("full_name", op["lang"]), s["full_name"]), (label("username", op["lang"]), s["username"]),
                        (label("role", op["lang"]), s["role"].title()), ("Temporary password", op["extra"]["password"])],
                payload=None, acks=[])


def user_commit(op: dict, user, pv: dict) -> dict:
    s = op["slots"]
    u = app_auth.create_user(user, dict(username=s["username"], full_name=s["full_name"], role=s["role"],
                                        password=op["extra"]["password"], must_change=True))
    activity.record("access", "user_create", f"Created {u['role_label'].lower()} account “{u['username']}” with the AI assistant",
                    entity="user", entity_id=u["id"])
    return dict(text=f"User **{u['username']}** created ({u['role_label']}). Temporary password: `{op['extra']['password']}`",
                speech=f"User {s['full_name']} created. The temporary password is shown on screen.",
                link=dict(label="Open Users", to="/admin/users"), entity=u["username"])


# ======================================================================= registry
OPS = {
    "rm_entry": dict(parse=rm_parse, missing=rm_missing, preview=rm_preview, commit=rm_commit),
    "fg_entry": dict(parse=fg_parse, missing=fg_missing, preview=fg_preview, commit=fg_commit),
    "dispatch": dict(parse=dispatch_parse, missing=dispatch_missing, preview=dispatch_preview, commit=dispatch_commit),
    "reverse": dict(parse=reverse_parse, missing=reverse_missing, preview=reverse_preview, commit=reverse_commit),
    "statement": dict(parse=statement_parse, missing=statement_missing, preview=None, commit=None),
    "create_user": dict(parse=user_parse, missing=user_missing, preview=user_preview, commit=user_commit),
}

# what the slots mean — given to the AI brain so it can extract them from free speech in any language
SCHEMA = {
    "rm_entry": "customer (code: one of {customers}), party (Market J/W customer name, only for MARKET), grade, thick (mm, number), "
                "width (mm, number), length ('COIL' or sheet length mm), finish, edge (ME/SE/TE), nos (pieces, integer), "
                "net_wt (metric tons, number; convert kg to MT), challan, batch_no, location (unloading point), "
                "recv_date (YYYY-MM-DD), remarks",
    "fg_entry": "coil (coil number text as said), qty_all ('planned' when the person says as planned / full), "
                "line_qty (list of actual weights in MT in line order), process_date (YYYY-MM-DD)",
    "dispatch": "customer (code: one of {customers}), coils (list of coil numbers as said), invoice_no (integer), dispatch_date (YYYY-MM-DD)",
    "reverse": "kind (rm|fg|dispatch), which ('last' or a coil number or invoice number), reason (text)",
    "statement": "customer (code: one of {customers}), format (pdf|xlsx)",
    "create_user": "full_name, username (lowercase), role (user|admin)",
}


def apply_ai_slots(op: dict, slots: dict) -> str:
    """Turn the AI's extracted slots into text the rule parsers understand (keeps one validation path)."""
    bits = []
    for k, v in (slots or {}).items():
        if v in (None, "", []):
            continue
        if op["id"] == "rm_entry":
            if k == "customer":
                c = match_customer(str(v))
                if c:
                    op["slots"]["customer"] = c["code"]
            elif k in ("thick", "width", "net_wt", "nos"):
                try:
                    op["slots"][k] = float(v) if k != "nos" else int(float(v))
                except (TypeError, ValueError):
                    pass
            elif k in ("grade", "finish", "edge", "location", "challan", "batch_no", "remarks", "party", "length", "mother_coil"):
                op["slots"][k] = str(v).upper().strip()
            elif k == "recv_date" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)):
                op["slots"][k] = str(v)
        elif op["id"] == "fg_entry":
            if k == "coil":
                bits.append(f"coil {v}")
            elif k == "qty_all" and str(v).lower().startswith("plan"):
                bits.append("as planned")
            elif k == "line_qty" and isinstance(v, list):
                bits.append(" ".join(f"line {i} {q}" for i, q in enumerate(v, 1)))
            elif k == "process_date":
                bits.append(f"date {v}")
        elif op["id"] == "dispatch":
            if k == "customer":
                c = match_customer(str(v))
                if c:
                    op["slots"]["customer"] = c["code"]
            elif k == "coils":
                bits.append(" ".join(f"coil {x}" for x in (v if isinstance(v, list) else [v])))
            elif k == "invoice_no":
                bits.append(f"invoice {v}")
            elif k == "dispatch_date":
                bits.append(f"date {v}")
        elif op["id"] == "reverse":
            if k == "kind" and v in ("rm", "fg", "dispatch"):
                op["slots"]["kind"] = v
            elif k == "which":
                bits.append(str(v))
            elif k == "reason" and len(str(v)) >= 4:
                op["slots"]["reason"] = str(v)
        elif op["id"] == "statement":
            if k == "customer":
                c = match_customer(str(v))
                if c:
                    op["slots"]["customer"] = c["code"]
            elif k == "format" and v in ("pdf", "xlsx"):
                op["slots"]["format"] = v
        elif op["id"] == "create_user":
            if k in ("full_name", "username", "role"):
                op["slots"][k] = str(v).strip() if k != "username" else str(v).strip().lower()
    return " ".join(bits)
