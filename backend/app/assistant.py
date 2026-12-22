"""Navnidhi Assist: rule-based conversational intent engine.

Pipeline for one question
  1. entity extraction : coil · customer · market party · period · metric · severity · number
  2. masking          : entity spans become placeholders ({coil} …) so intent matching is entity-agnostic
  3. intent scoring   : weighted token cosine against the admin-defined training phrases + keyword and slot bonuses
  4. slot filling     : missing required slots come from the conversation context, else a clarifying question
  5. action           : a built-in handler queries the snapshot and returns variables + UI blocks
  6. response         : the admin's template (or the action default) is rendered with the variables

Intents live in data/intents.json and are managed from the Assistant Admin page.
"""
from __future__ import annotations

import calendar
import copy
import difflib
import json
import math
import re
import string
import threading
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from . import engine
from . import market as market_mod
from . import search
from .config import CUSTOMERS, DATA_DIR, RM_AGING_WARN_DAYS
from .intents_default import DEFAULT_INTENTS, NEW_DEFAULT_IDS
from .utils import norm, r3

INTENTS_FILE = DATA_DIR / "intents.json"


def _name() -> str:
    """Assistant name set by the admin on the Voice & sounds page."""
    try:
        from . import voice
        return voice.load()["assistant_name"]
    except Exception:  # noqa: BLE001
        return "Navnidhi Assist"
LOG_FILE = DATA_DIR / "assistant_log.jsonl"
THRESHOLD = 0.34
_lock = threading.Lock()

# =========================================================================== language
_SYNONYMS = {
    "dispatch": ["dispatched", "dispatches", "dispatching", "despatch", "sent out", "sent", "shipped", "shipment",
                 "delivered", "delivery", "deliveries", "outward", "lifted", "gone out"],
    "wip": ["work in progress", "work-in-progress", "in process", "in-process", "under process"],
    "running": ["on the line", "on line", "on the floor", "on floor", "running now", "currently running", "lines"],
    "fg": ["finished goods", "finished good", "finish goods", "finished", "ready material", "ready goods", "f g"],
    "rm": ["raw material", "raw materials", "raw", "unprocessed", "un processed"],
    "stock": ["inventory", "balance", "holding", "available", "lying", "material in hand", "in hand", "stocks"],
    "receive": ["received", "receipt", "receipts", "inward", "inwards", "came", "arrived", "arrival", "incoming",
                "unloaded", "receiving"],
    "scrap": ["wastage", "waste", "loss", "burning"],
    "yield": ["recovery", "efficiency"],
    "aging": ["aged", "ageing", "old", "oldest", "older", "slow moving", "long pending", "since long", "lying since",
              "not moving", "non moving", "age"],
    "issue": ["issues", "error", "errors", "mismatch", "mismatches", "problem", "problems", "exception", "exceptions",
              "alert", "alerts", "wrong", "flagged", "discrepancy", "difference", "variance"],
    "history": ["journey", "timeline", "track", "trace", "tracking", "life cycle", "lifecycle", "movement"],
    "plan": ["planned", "planning", "plans", "schedule", "scheduled", "slitting", "cutting", "production"],
    "processing": ["processed", "process"],
    "pending": ["not dispatched", "undispatched", "awaiting", "waiting", "due", "remaining", "left"],
    "reconcile": ["reconciliation", "reconciled", "matching", "health", "tally", "tallied"],
    "match": ["matched", "matches", "same"],
    "market": ["walk in", "walk-in", "occasional", "outside parties", "market job work"],
    "party": ["parties", "partys"],
    "customer": ["customers", "client", "clients", "buyer", "buyers"],
    "top": ["biggest", "largest", "highest", "most", "best", "major", "leading"],
    "dormant": ["inactive", "not coming", "stopped", "lost", "quiet"],
    "new": ["first time", "recent", "fresh", "newly"],
    "summary": ["overview", "status", "report", "position", "details", "detail", "info", "information", "kpi", "kpis"],
    "where": ["location", "located", "whereabouts"],
    "help": ["commands", "guide", "how to use", "what can you do", "what can i ask"],
    "hello": ["hi", "hey", "hii", "hiii", "namaste", "good morning", "good afternoon", "good evening", "who are you"],
    "thanks": ["thank you", "thankyou", "thx", "ok thanks", "great"],
    "file": ["files", "uploaded", "loaded", "data date", "last update", "updated"],
    "invoice": ["bill", "challan out", "invoices"],
    "total": ["overall", "all", "entire", "complete", "sum"],
    "today": ["todays", "today's", "aaj"],
}
_STOP = set("""a an the of for to in on at by is are was were be been am do does did done has have had me my i we our us
you your it its this that these those what which who whom how much many show give tell list display get find please kindly
can could would will shall should may with from and or as about there their them then than so any some all no not number
nos no. coil coils mt ton tons tonne qty quantity details""".split()) - {"all", "no"}
_PLACEHOLDERS = {"coil", "customer", "party", "period", "metric", "number", "severity", "grade"}
_PH_WEIGHT = 1.4

_variant_rx: list[tuple[re.Pattern, str]] = []
for canon, variants in _SYNONYMS.items():
    for v in variants:
        _variant_rx.append((re.compile(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])"), canon))
_variant_rx.sort(key=lambda x: -len(x[0].pattern))


def _stem(w: str) -> str:
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf) and not w.endswith("ss"):
            return w[: -len(suf)]
    return w


_CANON = set(_SYNONYMS)


def tokens(text: str) -> list[str]:
    t = " " + text.lower() + " "
    t = re.sub(r"\{(\w+)\}", lambda m: f" ph{m.group(1)} ", t)
    for rx, canon in _variant_rx:
        t = rx.sub(f" {canon} ", t)
    out = []
    for w in re.split(r"[^a-z0-9]+", t):
        if not w or w in _STOP:
            continue
        if w.startswith("ph") and w[2:] in _PLACEHOLDERS:
            out.append("{" + w[2:] + "}")
            continue
        s = w if w in _CANON else _stem(w)
        out.append(s)
    return out


def _weights(toks: list[str]) -> dict[str, float]:
    w: dict[str, float] = {}
    for t in toks:
        w[t] = _PH_WEIGHT if t.startswith("{") else (1.0 if t in _CANON else 0.7)
    return w


def _cos(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    num = sum(a[t] * b[t] for t in a.keys() & b.keys())
    return num / math.sqrt(sum(v * v for v in a.values()) * sum(v * v for v in b.values()))


# =========================================================================== periods
_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
_MONTHS["sept"] = 9


def _period(start: date, end: date, label: str) -> dict:
    return dict(start=start.isoformat(), end=end.isoformat(), label=label)


def _extract_period(text: str, snap: date) -> tuple[dict | None, list[tuple[int, int]]]:
    t = text.lower()
    rules = [
        (r"\b(today|todays|today's|aaj)\b", lambda m: _period(snap, snap, "today")),
        (r"\byesterday\b", lambda m: _period(snap - timedelta(1), snap - timedelta(1), "yesterday")),
        (r"\bthis week\b", lambda m: _period(snap - timedelta(snap.weekday()), snap, "this week")),
        (r"\blast week\b", lambda m: _period(snap - timedelta(snap.weekday() + 7), snap - timedelta(snap.weekday() + 1), "last week")),
        (r"\b(this|current) month\b", lambda m: _period(snap.replace(day=1), snap, f"{snap:%B %Y}")),
        (r"\b(last|previous) month\b", lambda m: _lastmonth(snap)),
        (r"\b(this|current) year\b", lambda m: _period(snap.replace(month=1, day=1), snap, f"{snap.year}")),
        (r"\b(last|past|previous)\s+(\d{1,3})\s*(day|days|d)\b", lambda m: _period(snap - timedelta(int(m.group(2)) - 1), snap, f"last {m.group(2)} days")),
        (r"\b(last|past|previous)\s+(\d{1,2})\s*(week|weeks)\b", lambda m: _period(snap - timedelta(7 * int(m.group(2)) - 1), snap, f"last {m.group(2)} weeks")),
        (r"\b(last|past|previous)\s+(\d{1,2})\s*(month|months)\b", lambda m: _period(_add_months(snap, -int(m.group(2))) + timedelta(1), snap, f"last {m.group(2)} months")),
        (r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\s*(?:to|-|till|until|and)\s*(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b", lambda m: _range2(m)),
        (r"\bsince\s+(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b", lambda m: _since(m, snap)),
        (r"\b(?:on\s+)?(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b", lambda m: _day(m)),
        (r"\b(?:in\s+|for\s+|of\s+)?(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?(?:\s*[-']?\s*(\d{4}|\d{2}))?\b", lambda m: _month(m, snap)),
    ]
    for rx, fn in rules:
        m = re.search(rx, t)
        if m:
            try:
                p = fn(m)
            except (ValueError, OverflowError):
                continue
            if p:
                return p, [m.span()]
    return None, []


def _add_months(d: date, n: int) -> date:
    y, mth = divmod(d.month - 1 + n, 12)
    y += d.year
    mth += 1
    return d.replace(year=y, month=mth, day=min(d.day, calendar.monthrange(y, mth)[1]))


def _lastmonth(snap: date) -> dict:
    end = snap.replace(day=1) - timedelta(1)
    return _period(end.replace(day=1), end, f"{end:%B %Y}")


def _yr(y: str) -> int:
    y = int(y)
    return y + 2000 if y < 100 else y


def _day(m) -> dict:
    d = date(_yr(m.group(3)), int(m.group(2)), int(m.group(1)))
    return _period(d, d, f"{d:%d.%m.%Y}")


def _range2(m) -> dict:
    a = date(_yr(m.group(3)), int(m.group(2)), int(m.group(1)))
    b = date(_yr(m.group(6)), int(m.group(5)), int(m.group(4)))
    a, b = min(a, b), max(a, b)
    return _period(a, b, f"{a:%d.%m.%Y} – {b:%d.%m.%Y}")


def _since(m, snap) -> dict:
    a = date(_yr(m.group(3)), int(m.group(2)), int(m.group(1)))
    return _period(a, snap, f"since {a:%d.%m.%Y}")


def _month(m, snap: date) -> dict | None:
    word = m.group(1)
    if word in ("may",) and not m.group(2) and not re.search(r"\b(in|for|of)\s+may\b", m.group(0)):
        return None                                   # 'may' as a verb
    mth = _MONTHS[word]
    y = _yr(m.group(2)) if m.group(2) else (snap.year if mth <= snap.month else snap.year - 1)
    start = date(y, mth, 1)
    end = date(y, mth, calendar.monthrange(y, mth)[1])
    return _period(start, min(end, snap) if end > snap and start <= snap else end, f"{start:%B %Y}")


# =========================================================================== entities
_GENERIC_PARTY = {"STEEL", "STEELS", "METAL", "METALS", "PIPE", "PIPES", "TUBE", "TUBES", "ALLOYS", "ALLOY",
                  "INDUSTRIAL", "INDUSTRIES", "IMPEX", "ENGINEERING", "ENTERPRISE", "ENTERPRISES", "OVERSEAS",
                  "STAINLESS", "INOX", "TO", "TRANS", "AND", "AGANCY", "AGENCY", "&", "DEEPAK", "SP", "THE"}
_COMMON_WORDS = {"LINE", "ALL", "INDIA", "PRIME", "GOLDEN", "BOMBAY", "MOONLIGHT", "YARD", "ONE", "NEW", "STAR", "SHREE",
                 "SHRI", "JAY", "TOP", "BEST", "SOLITAIRE", "FAMOUS", "MARKET", "STOCK", "TO"}
_METRIC_WORDS = {"rm": "rm", "wip": "wip", "fg": "fg", "dispatch": "disp", "stock": "stock", "receive": "received",
                 "scrap": "scrap", "yield": "scrap"}


_grade_cache: dict = {}


def _grades(snap: dict) -> set[str]:
    key = (snap["date"], snap.get("generated_at"))
    if key not in _grade_cache:
        out = set()
        for det in snap["details"].values():
            for x in (det.get("coils") or []) + (det.get("fg_pending") or []):
                g = str(x.get("grade") or "").strip().upper()
                if re.fullmatch(r"[0-9]{3}[A-Z]{0,2}|[A-Z]{1,2}[0-9]{1,3}", g):
                    out.add(g)
        _grade_cache.clear()
        _grade_cache[key] = out
    return _grade_cache[key]


def _customer_names() -> list[tuple[str, str]]:
    out = []
    for c in CUSTOMERS:
        names = {c["code"], c["name"], *c.get("aliases", []), *c.get("proc_names", [])}
        for n in names:
            n = n.strip()
            if n and n.upper() not in {"MARKET"} or c["code"] == "MARKET":
                out.append((n.lower(), c["code"]))
    out.append(("market", "MARKET"))
    return sorted(set(out), key=lambda x: -len(x[0]))


def extract_entities(q: str, snap: dict) -> tuple[dict, str]:
    """Returns (entities, masked text)."""
    snap_d = date.fromisoformat(snap["date"])
    text = " ".join(q.replace("\n", " ").split())
    low = text.lower()
    spans: list[tuple[int, int, str]] = []
    ent: dict = {}

    def free(a, b):
        return all(b <= s or a >= e for s, e, _ in spans)

    # period
    per, psp = _extract_period(low, snap_d)
    if per:
        ent["period"] = per
        spans += [(a, b, "{period}") for a, b in psp]

    # threshold days ('older than 90 days', '90+ days')
    m = re.search(r"\b(?:more than|over|above|older than|greater than|beyond|>\s*)\s*(\d{1,4})\s*\+?\s*(?:days?|d)\b|\b(\d{1,4})\s*\+\s*days?\b", low)
    if m and free(*m.span()):
        ent["days"] = int(m.group(1) or m.group(2))
        spans.append((*m.span(), "older {number} days"))
    m = re.search(r"\btop\s+(\d{1,2})\b", low)
    if m and free(*m.span()):
        ent["number"] = int(m.group(1))
        spans.append((m.start(1), m.end(1), "{number}"))

    # steel grade ('439 fg', 'grade 304L rm') — only grades that exist in the data, and only with a stock word
    grades = _grades(snap)
    stockish = re.search(r"\b(fg|finished|rm|raw|wip|scrap|stock|grade|material|statement|packets?|available|excel)\b", low)
    for mm in re.finditer(r"(?<![A-Za-z0-9\-])(?:grade\s*[:\-]?\s*)?([0-9]{3}[A-Za-z]{0,2}|[A-Za-z]{1,2}[0-9]{1,3})(?![A-Za-z0-9\-])", text):
        g = mm.group(1).upper()
        if g in grades and free(*mm.span()) and (stockish or low[max(0, mm.start() - 6):mm.start()].strip().endswith("grade")):
            if re.search(r"\bcoil\s*(no\.?|number|#)?\s*$", low[:mm.start()]):
                continue
            ent["grade"] = g
            spans.append((*mm.span(), "{grade}"))
            break

    # coil
    idx = search._index(snap)
    prefixes = {p for p in idx["prefixes"] if " " not in p}
    coil_found = None
    for mm in re.finditer(r"(?<![A-Za-z0-9])([A-Za-z0-9][A-Za-z0-9\-/().]{6,60})(?![A-Za-z0-9])", text):
        tok = mm.group(1)
        if re.search(r"\d", tok) and re.search(r"[A-Za-z]", tok) and len(norm(tok)) >= 7 and free(*mm.span()):
            res = search.search(snap, tok, limit=6)
            hits = [r for r in res["results"] if r["score"] >= 90]
            if hits:
                coil_found = (mm.span(), hits, tok)
                break
    if not coil_found:
        rx = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,8})[\s\-_]?0*(\d{1,5})(?:[\s\-]?([A-Za-z]))?(?![A-Za-z0-9])")
        for mm in rx.finditer(text):
            pre = mm.group(1).upper()
            if pre not in prefixes or not free(*mm.span()):
                continue
            suf = mm.group(3) or ""
            span = mm.span()
            if suf and len(suf) == 1 and re.match(r"\s", text[mm.end(2):mm.end(2) + 1] or ""):
                suf, span = "", (mm.start(), mm.end(2))      # 'NG 456 a' -> ignore trailing word letter
            cand = f"{pre}-{int(mm.group(2))}" + (f"-{suf}" if suf else "")
            res = search.search(snap, cand, limit=6)
            hits = [r for r in res["results"] if r["score"] >= 90]
            if hits:
                coil_found = (span, hits, cand)
                break
    if not coil_found:
        mm = re.search(r"\bcoil\s*(?:no\.?|number|#)?\s*[:\-]?\s*0*(\d{1,5})\b", low)
        if not mm:   # 'dispatch of 478' — a bare number after a coil-ish verb, not a quantity / duration
            mm = re.search(r"\b(?:dispatch|history|journey|status|fg|processing|issues?|track|where is)\s+(?:of|for)?\s*0*(\d{2,5})\b(?!\s*(?:days?|d\b|mt|tons?|kg|months?|weeks?))", low)
        if mm and free(*mm.span()):
            res = search.search(snap, mm.group(1), limit=8)
            hits = [r for r in res["results"] if r["score"] >= 70]
            if hits:
                coil_found = ((mm.start(1), mm.end(1)), hits, mm.group(1))
    if coil_found:
        span, hits, raw = coil_found
        exact = [h for h in hits if h["score"] >= 99] or hits
        if len(exact) == 1 or exact[0]["score"] > exact[1]["score"]:
            ent["coil"] = _coil_ref(exact[0])
        else:
            ent["coil_candidates"] = [_coil_ref(h) for h in exact[:6]]
            ent["coil_query"] = raw
        spans.append((*span, "{coil}"))

    # customer
    for name, code in _customer_names():
        for mm in re.finditer(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])", low):
            if free(*mm.span()):
                if code in snap["details"]:
                    ent.setdefault("customer", dict(code=code, name=next(c["name"] for c in CUSTOMERS if c["code"] == code)))
                    spans.append((*mm.span(), "{customer}"))
                break
        if "customer" in ent:
            break

    # market party
    m = market_mod.build_market(snap)
    if m:
        qtok = [(w.group(0).upper(), w.span()) for w in re.finditer(r"[A-Za-z]{3,}", text) if free(*w.span())]
        best = None
        for p in m["parties"]:
            if p["name"] == market_mod.UNASSIGNED:
                continue
            ptoks = re.findall(r"[A-Z]{2,}", p["name"].upper())
            sig = [w for w in ptoks if w not in _GENERIC_PARTY] or ptoks
            used, m_all, m_sig, distinctive = [], 0, 0, False
            for w in ptoks:
                hit = next((sp for qt, sp in qtok if qt == w or (len(w) >= 5 and difflib.SequenceMatcher(None, qt, w).ratio() >= 0.86)), None)
                if hit:
                    used.append(hit)
                    m_all += 1
                    if w in sig:
                        m_sig += 1
                        distinctive |= w not in _COMMON_WORDS and len(w) >= 3
            if not m_sig or not (distinctive or m_all == len(ptoks)):
                continue
            rank = (m_sig / len(sig), m_all, -len(ptoks))
            if best is None or rank > best[0]:
                best = (rank, p["name"], used)
        if best:
            ent["party"] = dict(name=best[1])
            for sp in best[2]:
                spans.append((*sp, "{party}"))
            if ent.get("customer", {}).get("code") == m["code"]:
                ent.pop("customer")

    # severity
    mm = re.search(r"\b(critical|warning|warnings|info)\b", low)
    if mm and free(*mm.span()):
        ent["severity"] = {"warnings": "warning"}.get(mm.group(1), mm.group(1))
        spans.append((*mm.span(), "{severity}"))

    # metric (keyword based, not masked)
    toks = tokens(low)
    for t in toks:
        if t in _METRIC_WORDS:
            ent.setdefault("metric", _METRIC_WORDS[t])

    # masked text
    masked = text
    for a, b, ph in sorted(spans, key=lambda x: -x[0]):
        masked = masked[:a] + f" {ph} " + masked[b:]
    return ent, " ".join(masked.split())


def _coil_ref(r: dict) -> dict:
    return dict(key=r["key"], id=r["id"] or r["display"], display=r["display"], customer=r["customer_name"],
                kind=r["kind"])


# =========================================================================== intent store
def _seed() -> list[dict]:
    out = []
    for it in copy.deepcopy(DEFAULT_INTENTS):
        it["builtin"] = True
        out.append(it)
    return out


SEEN_FILE = DATA_DIR / "intents_seen.json"


def load_intents() -> list[dict]:
    with _lock:
        if not INTENTS_FILE.exists():
            INTENTS_FILE.parent.mkdir(parents=True, exist_ok=True)
            INTENTS_FILE.write_text(json.dumps(_seed(), indent=2, ensure_ascii=False), encoding="utf-8")
            SEEN_FILE.write_text(json.dumps(sorted(it["id"] for it in DEFAULT_INTENTS)), encoding="utf-8")
        lst = json.loads(INTENTS_FILE.read_text(encoding="utf-8"))
        # factory intents added in an app update appear once; ones an admin deleted later stay deleted
        try:
            seen = set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            seen = {it["id"] for it in lst} | (set(it["id"] for it in DEFAULT_INTENTS) - set(NEW_DEFAULT_IDS))
        have = {it["id"] for it in lst}
        new = [dict(copy.deepcopy(it), builtin=True) for it in DEFAULT_INTENTS if it["id"] not in seen and it["id"] not in have]
        if new or not SEEN_FILE.exists():
            lst += new
            INTENTS_FILE.write_text(json.dumps(lst, indent=2, ensure_ascii=False), encoding="utf-8")
            SEEN_FILE.write_text(json.dumps(sorted(seen | {it["id"] for it in DEFAULT_INTENTS})), encoding="utf-8")
        return lst


def save_intents(lst: list[dict]) -> None:
    with _lock:
        tmp = INTENTS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(lst, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(INTENTS_FILE)
    _compiled.clear()


def validate_intent(it: dict) -> dict:
    if it.get("action") not in ACTIONS:
        raise ValueError(f"Unknown action '{it.get('action')}'.")
    name = (it.get("name") or "").strip()
    if not name:
        raise ValueError("Intent name is required.")
    iid = (it.get("id") or "").strip() or re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if not re.fullmatch(r"[a-z0-9_]{2,60}", iid):
        raise ValueError("Intent id may contain only lowercase letters, digits and underscores.")
    examples = [e.strip() for e in it.get("examples", []) if e and e.strip()]
    if not examples:
        raise ValueError("Add at least one training phrase.")
    spec = ACTIONS[it["action"]]
    params = {}
    for p in spec["params"]:
        v = (it.get("params") or {}).get(p["name"], p.get("default"))
        if p["type"] == "number" and v not in (None, ""):
            v = float(v) if "." in str(v) else int(v)
        if p["type"] == "select" and v not in [o["value"] for o in p["options"]]:
            v = p.get("default")
        params[p["name"]] = v
    return dict(id=iid, name=name, description=(it.get("description") or "").strip(), action=it["action"],
                params=params, examples=examples,
                keywords=[k.strip().lower() for k in it.get("keywords", []) if k and k.strip()],
                response=(it.get("response") or "").strip(), priority=int(it.get("priority") or 5),
                enabled=bool(it.get("enabled", True)), builtin=bool(it.get("builtin", False)))


def upsert_intent(it: dict, original_id: str | None = None) -> dict:
    clean = validate_intent(it)
    lst = load_intents()
    target = original_id or clean["id"]
    pos = next((i for i, x in enumerate(lst) if x["id"] == target), None)
    if any(x["id"] == clean["id"] for i, x in enumerate(lst) if i != pos):
        raise ValueError(f"Another intent already uses id '{clean['id']}'.")
    if pos is None:
        clean["builtin"] = False
        lst.append(clean)
    else:
        clean["builtin"] = lst[pos].get("builtin", False)
        lst[pos] = clean
    save_intents(lst)
    return clean


def delete_intent(iid: str) -> bool:
    lst = load_intents()
    new = [x for x in lst if x["id"] != iid]
    if len(new) == len(lst):
        return False
    save_intents(new)
    return True


def reset_intents() -> list[dict]:
    save_intents(_seed())
    return load_intents()


_compiled: dict = {}


def _compiled_intents() -> list[dict]:
    if "list" not in _compiled:
        out = []
        for it in load_intents():
            if not it.get("enabled", True) or it["action"] not in ACTIONS:
                continue
            exs = [_weights(tokens(e)) for e in it["examples"]]
            kws = {t for k in it.get("keywords", []) for t in tokens(k)}
            out.append(dict(it, _ex=exs, _kw=kws, _slots=set(ACTIONS[it["action"]]["slots"])))
        _compiled["list"] = out
    return _compiled["list"]


# =========================================================================== scoring
_SLOT_OF = {"coil": "coil", "customer": "customer", "party": "party", "period": "period", "coil_candidates": "coil", "grade": "grade"}


def rank_intents(masked: str, ent: dict) -> list[dict]:
    qt = tokens(masked)
    qw = _weights(qt)
    present0 = {_SLOT_OF[k] for k in ent if k in _SLOT_OF}
    is_market_cust = ent.get("customer", {}).get("code") == "MARKET"
    qw_mkt = _weights(["market" if t == "{customer}" else t for t in qt]) if is_market_cust else None
    out = []
    for it in _compiled_intents():
        mk = is_market_cust and it["action"].startswith("market")
        present = present0 - ({"customer"} if mk else set())
        cos = max((_cos(qw_mkt if mk else qw, e) for e in it["_ex"]), default=0.0)
        kw_hits = len(it["_kw"] & set(qt))
        kw = min(1.0, kw_hits / max(1, min(2, len(it["_kw"])))) if it["_kw"] else 0.0
        score = 0.78 * cos + 0.22 * kw
        uses = it["_slots"] & present
        score += 0.08 * len(uses)
        foreign = present - it["_slots"] - {"period"}
        score -= 0.12 * len(foreign)
        req = ACTIONS[it["action"]]["required"]
        if req and req not in present:
            score -= 0.06
        # metric affinity: an intent pinned to a metric agrees / disagrees with the metric the user named
        pm, em = (it.get("params") or {}).get("metric"), ent.get("metric")
        if pm and em and "coil" not in present:
            score += 0.1 if pm == em else -0.08
        if cos >= 0.99:          # the admin wrote this exact phrasing as an example — trust it
            score += 0.15
        if "coil" in present and ACTIONS[it["action"]]["required"] == "coil":
            score += 0.1
        if is_market_cust and it["action"] == "customer_overview" and not em:
            score -= 0.1
        if "days" in ent and it["action"] == "aging_report":
            score += 0.12
        if is_market_cust and it["action"].startswith("market") and not ent.get("party"):
            score += 0.1
        if "customer" in qt and it["action"] == "market_list" and "party" not in qt:
            score -= 0.1
        score += it.get("priority", 5) * 0.002
        out.append(dict(id=it["id"], name=it["name"], action=it["action"], score=round(max(0.0, min(score, 1.0)), 3),
                        cosine=round(cos, 3), keywords=kw_hits, _raw=score))
    out.sort(key=lambda x: -x["_raw"])
    for x in out:
        x.pop("_raw")
    return out


# =========================================================================== actions
def _mt(v) -> str:
    return "—" if v is None else f"{v:,.3f}"


def _dmy(s: str | None) -> str:
    return date.fromisoformat(s).strftime("%d.%m.%Y") if s else "—"


def _coil_link(key: str) -> str:
    from urllib.parse import quote
    return "/coils/" + quote(key, safe="")


def _party_link(name: str) -> str:
    from urllib.parse import quote
    return "/market/" + quote(name, safe="")


def _cust_link(code: str) -> str:
    from urllib.parse import quote
    return "/customers/" + quote(code, safe="")


def _coil_block(d: dict) -> dict:
    s = d.get("summary") or {}
    return dict(type="coil", key=d["key"], link=_coil_link(d["key"]), id=d["identity"]["id"] or d["identity"]["display"],
                batch=d["identity"]["batch"], customer=(d.get("customer") or {}).get("name"), status=d["status"],
                kind=d["kind"], net=s.get("net"), disp=s.get("disp"), rm=s.get("rm"), wip=s.get("wip"), fg=s.get("fg"),
                scrap=s.get("scrap"), recv_date=s.get("recv_date"), age=s.get("age"), grade=s.get("grade"),
                issues=len(d["issues"]))


def _coil_detail(ctx) -> dict:
    return search.coil_detail(ctx["snap"], ctx["ent"]["coil"]["key"])


def act_coil_overview(ctx):
    d = _coil_detail(ctx)
    s = d.get("summary") or {}
    cust = (d.get("customer") or {}).get("name") or "—"
    cid = d["identity"]["id"] or d["identity"]["display"]
    if d["kind"] != "coil":
        line = f"**{cid}** appears only in the {'processing file' if d['kind'] == 'processing' else 'FG register'} of {cust} — it is not in the customer's RM sheet."
        return dict(vars=dict(id=cid, customer=cust, status=d["status"], summary_line=line), text=line,
                    blocks=[_coil_block(d)], suggestions=[f"history of {cid}"])
    stock = (s.get("rm") or 0) + (s.get("wip") or 0) + (s.get("fg") or 0)
    parts = [f"{lbl} {_mt(v)}" for lbl, v in (("RM", s.get("rm")), ("WIP", s.get("wip")), ("FG", s.get("fg"))) if v and v > 0.0005]
    where = (f"still holds **{_mt(stock)} MT** ({', '.join(parts)})" if stock > 0.0005 else "is **fully closed**")
    crit = [i for i in d["issues"] if i["severity"] == "critical"]
    line = (f"Coil **{cid}** of **{cust}** was received on {_dmy(s.get('recv_date'))} ({_mt(s.get('net'))} MT) and {where}. "
            f"Dispatched {_mt(s.get('disp'))} MT, scrap {_mt(s.get('scrap'))} MT."
            + (f" ⚠ {len(crit)} critical mismatch{'es' if len(crit) > 1 else ''}." if crit else ""))
    checks = [dict(check=c["label"], customer=c["customer"], compared=c["other"], variance=c["variance"], status=c["status"]) for c in d["checks"]]
    return dict(
        vars=dict(id=cid, batch=d["identity"]["batch"], customer=cust, status=d["status"], net=_mt(s.get("net")),
                  disp=_mt(s.get("disp")), rm=_mt(s.get("rm")), wip=_mt(s.get("wip")), fg=_mt(s.get("fg")),
                  scrap=_mt(s.get("scrap")), stock=_mt(stock), recv_date=_dmy(s.get("recv_date")), age=s.get("age"),
                  issues=len(d["issues"]), summary_line=line),
        text=line,
        blocks=[_coil_block(d), dict(type="table", title="Reconciliation checks", columns=[
            dict(key="check", label="Check"), dict(key="customer", label="Customer file", format="mt", align="right"),
            dict(key="compared", label="Compared", format="mt", align="right"),
            dict(key="variance", label="Variance", format="signed", align="right"),
            dict(key="status", label="Status", format="status")], rows=checks)],
        suggestions=[f"dispatch of {cid}", f"history of {cid}", f"processing of {cid}"])


def act_coil_dispatch(ctx):
    d = _coil_detail(ctx)
    s = d.get("summary") or {}
    cid = d["identity"]["id"] or d["identity"]["display"]
    cust = (d.get("customer") or {}).get("name") or "—"
    rows = [f for f in d["fg_rows"] if f["status"] == "DISPATCHED"]
    pend = [f for f in d["fg_rows"] if f["status"] == "PENDING"]
    by_date = defaultdict(lambda: dict(qty=0.0, pieces=0, invoices=set()))
    for f in rows:
        b = by_date[f["dispatch_date"]]
        b["qty"] += f["qty"]
        b["pieces"] += 1
        if f["invoice"]:
            b["invoices"].add(f["invoice"])
    table = [dict(date=k, qty=r3(v["qty"]), pieces=v["pieces"], invoice=", ".join(sorted(v["invoices"])) or "—")
             for k, v in sorted(by_date.items())]
    disp = s.get("disp") if s else sum(f["qty"] for f in rows)
    fg_disp = sum(f["qty"] for f in rows)
    pending = sum(f["qty"] for f in pend)
    direct = (disp or 0) - fg_disp
    if not table and (disp or 0) <= 0.0005:
        line = f"Coil **{cid}** ({cust}) has **not been dispatched** yet."
    else:
        last = table[-1] if table else None
        line = (f"Coil **{cid}** ({cust}): **{_mt(disp)} MT dispatched**"
                + (f" in {len(table)} dispatch{'es' if len(table) != 1 else ''}, last on {_dmy(last['date'])}"
                   + (f" (invoice {last['invoice']})" if last and last['invoice'] != '—' else "") if table else "")
                + ".")
        if direct > 0.01:
            line += f" {_mt(direct)} MT left as direct coil dispatch / transfer without FG rows."
    if pending > 0.0005:
        line += f" **{_mt(pending)} MT FG** is still waiting for dispatch."
    blocks = [_coil_block(d)]
    if table:
        blocks.append(dict(type="table", title="Dispatches", columns=[
            dict(key="date", label="Dispatch date", format="date"), dict(key="pieces", label="Pieces", align="right"),
            dict(key="qty", label="Qty (MT)", format="mt", align="right"), dict(key="invoice", label="Invoice")],
            rows=table, total=dict(qty=r3(fg_disp), pieces=sum(r["pieces"] for r in table))))
    if pend:
        blocks.append(dict(type="table", title="FG still pending", columns=[
            dict(key="process_date", label="Processed", format="date"), dict(key="size", label="Size"),
            dict(key="qty", label="Qty (MT)", format="mt", align="right"), dict(key="age", label="Waiting (d)", align="right")],
            rows=[dict(process_date=f["process_date"], size=f["size"], qty=f["qty"], age=f["age"]) for f in pend]))
    return dict(vars=dict(id=cid, customer=cust, disp=_mt(disp), dispatch_count=len(table),
                          last_dispatch=_dmy(table[-1]["date"]) if table else "—", pending=_mt(pending), summary_line=line),
                text=line, blocks=blocks, suggestions=[f"history of {cid}", f"status of {cid}", f"fg of {cid}"])


def act_coil_history(ctx):
    d = _coil_detail(ctx)
    cid = d["identity"]["id"] or d["identity"]["display"]
    ev = d["timeline"]
    line = (f"Here is the journey of **{cid}** — {len(ev)} events from {_dmy(ev[0]['date'])} to {_dmy(ev[-1]['date'])}."
            if ev else f"No dated events found for **{cid}**.")
    return dict(vars=dict(id=cid, events=len(ev), summary_line=line), text=line,
                blocks=[_coil_block(d), dict(type="timeline", events=ev)],
                suggestions=[f"dispatch of {cid}", f"processing of {cid}"])


def act_coil_processing(ctx):
    d = _coil_detail(ctx)
    cid = d["identity"]["id"] or d["identity"]["display"]
    lines = d["proc_lines"]
    t = d.get("proc_totals") or {}
    line = (f"**{cid}** has **{len(lines)} processing line{'s' if len(lines) != 1 else ''}** — planned {_mt(t.get('planned'))} MT, "
            f"WIP {_mt(t.get('wip'))} MT, dispatched {_mt(t.get('disp'))} MT." if lines else f"**{cid}** has no lines in the processing file.")
    return dict(vars=dict(id=cid, lines=len(lines), planned=_mt(t.get("planned")), wip=_mt(t.get("wip")), summary_line=line),
                text=line, blocks=[_coil_block(d), dict(type="table", title="Processing lines", columns=[
                    dict(key="date", label="Plan date", format="date"), dict(key="size", label="Size"),
                    dict(key="planned", label="Planned", format="mt", align="right"),
                    dict(key="wip", label="WIP", format="mt", align="right"),
                    dict(key="disp", label="Dispatched", format="mt", align="right"), dict(key="status", label="Status", format="tag")],
                    rows=[dict(date=x["date"], size=f"{x['thick']} × {x['width']}" + (f" × {x['length']}" if x["length"] and x["length"] != "COIL" else ""),
                               planned=x["planned"], wip=x["wip"], disp=x["disp"], status=x["status"]) for x in lines])] if lines else [_coil_block(d)],
                suggestions=[f"dispatch of {cid}", f"history of {cid}"])


def act_coil_fg(ctx):
    d = _coil_detail(ctx)
    cid = d["identity"]["id"] or d["identity"]["display"]
    t = d.get("fg_totals") or {}
    line = (f"**{cid}** has {t.get('rows', 0)} FG rows — **{_mt(t.get('pending'))} MT pending**, {_mt(t.get('dispatched'))} MT dispatched."
            if t.get("rows") else f"No FG rows are linked to **{cid}**.")
    return dict(vars=dict(id=cid, pending=_mt(t.get("pending")), dispatched=_mt(t.get("dispatched")), summary_line=line), text=line,
                blocks=[_coil_block(d)] + ([dict(type="table", title="FG register", columns=[
                    dict(key="process_date", label="Processed", format="date"), dict(key="size", label="Size"),
                    dict(key="qty", label="Qty", format="mt", align="right"), dict(key="status", label="Status", format="tag"),
                    dict(key="dispatch_date", label="Dispatch", format="date"), dict(key="invoice", label="Invoice")],
                    rows=d["fg_rows"])] if d["fg_rows"] else []),
                suggestions=[f"dispatch of {cid}"])


def act_coil_issues(ctx):
    d = _coil_detail(ctx)
    cid = d["identity"]["id"] or d["identity"]["display"]
    iss = d["issues"]
    line = (f"**{cid}** has **{len(iss)} exception{'s' if len(iss) != 1 else ''}**: " + "; ".join(i["title"] for i in iss[:3]) + "."
            if iss else f"**{cid}** passed every validation rule ✓")
    return dict(vars=dict(id=cid, issues=len(iss), summary_line=line), text=line,
                blocks=[_coil_block(d)] + ([dict(type="issues", items=iss)] if iss else []),
                suggestions=[f"status of {cid}", f"history of {cid}"])


_METRIC_LABEL = dict(stock="Stock in hand", rm="Raw material", wip="WIP", fg="Finished goods", disp="Dispatched",
                     received="Received", scrap="Scrap")


def act_customer_overview(ctx):
    snap = ctx["snap"]
    c = ctx["ent"].get("customer")
    if c:
        cu = next(x for x in snap["customers"] if x["code"] == c["code"])
        k = cu["kpi"]
        line = (f"**{cu['name']}** holds **{_mt(k['stock'])} MT** in stock — RM {_mt(k['rm'])}, WIP {_mt(k['wip'])}, FG {_mt(k['fg'])} "
                f"across {k['open_coils']} open coils. Received {_mt(k['received'])} MT to date, dispatched {_mt(k['disp'])} MT, yield {k['yield_pct']:.2f}%.")
        crit = cu["issues"]["critical"]
        if crit:
            line += f" ⚠ {crit} critical exception{'s' if crit > 1 else ''}."
        return dict(vars=dict(customer=cu["name"], stock=_mt(k["stock"]), rm=_mt(k["rm"]), wip=_mt(k["wip"]), fg=_mt(k["fg"]),
                              received=_mt(k["received"]), disp=_mt(k["disp"]), open_coils=k["open_coils"], summary_line=line),
                    text=line, blocks=[dict(type="kpis", items=[
                        dict(label="Stock", value=k["stock"], unit="MT", color="#1d4f88"),
                        dict(label="RM", value=k["rm"], unit="MT", color="#6366f1"),
                        dict(label="WIP", value=k["wip"], unit="MT", color="#f59e0b"),
                        dict(label="FG", value=k["fg"], unit="MT", color="#10b981"),
                        dict(label="Dispatched", value=k["disp"], unit="MT", color="#0ea5e9"),
                        dict(label="Yield", value=k["yield_pct"], unit="%", color="#f43f5e", decimals=2)]),
                        dict(type="compare", rows=cu["compare"]),
                        dict(type="links", items=[dict(label=f"Open {cu['name']} dashboard", to=_cust_link(cu["code"]))])],
                    suggestions=[f"wip of {cu['name']}", f"dispatch of {cu['name']} this month", f"issues of {cu['name']}"])
    rows = [dict(customer=x["name"], code=x["code"], stock=x["kpi"]["stock"], rm=x["kpi"]["rm"], wip=x["kpi"]["wip"],
                 fg=x["kpi"]["fg"], disp=x["kpi"]["disp"], link=_cust_link(x["code"])) for x in snap["customers"]]
    t = snap["totals"]
    line = f"We hold **{_mt(t['stock'])} MT** for {t['customers']} customers — RM {_mt(t['rm'])}, WIP {_mt(t['wip'])}, FG {_mt(t['fg'])}."
    return dict(vars=dict(stock=_mt(t["stock"]), customers=t["customers"], summary_line=line), text=line,
                blocks=[dict(type="table", title="Customer-wise stock", columns=[
                    dict(key="customer", label="Customer"), dict(key="rm", label="RM", format="mt", align="right"),
                    dict(key="wip", label="WIP", format="mt", align="right"), dict(key="fg", label="FG", format="mt", align="right"),
                    dict(key="stock", label="Stock", format="mt", align="right", strong=True),
                    dict(key="disp", label="Dispatched", format="mt", align="right")], rows=rows,
                    total=dict(rm=t["rm"], wip=t["wip"], fg=t["fg"], stock=t["stock"], disp=t["disp"]))],
                suggestions=["aged stock", "fg pending dispatch", "reconciliation status"])


def act_metric_report(ctx):
    snap = ctx["snap"]
    metric = ctx["params"].get("metric") or ctx["ent"].get("metric") or "stock"
    if metric == "disp" and ctx["ent"].get("period"):
        return act_dispatch_report(ctx)
    label = _METRIC_LABEL.get(metric, metric)
    c = ctx["ent"].get("customer")
    if metric == "scrap":
        rows = [dict(customer=x["name"], scrap=x["kpi"]["scrap"], yield_pct=x["kpi"]["yield_pct"], scrap_pct=x["kpi"]["scrap_pct"],
                     link=_cust_link(x["code"])) for x in snap["customers"] if not c or x["code"] == c["code"]]
        rows.sort(key=lambda r: -r["scrap"])
        tot = sum(r["scrap"] for r in rows)
        if c and rows:
            r = rows[0]
            line = f"**{r['customer']}**: scrap **{_mt(r['scrap'])} MT**, yield **{r['yield_pct']:.2f}%** on closed coils."
        else:
            recv = sum(x["kpi"]["received"] for x in snap["customers"])
            line = f"Total scrap is **{_mt(tot)} MT** ({tot / recv * 100 if recv else 0:.2f}% of material received). Highest: {rows[0]['customer']} ({_mt(rows[0]['scrap'])} MT)."
        return dict(vars=dict(metric=label, value=_mt(tot), summary_line=line), text=line,
                    blocks=[dict(type="table", title="Scrap & yield", columns=[
                        dict(key="customer", label="Customer"), dict(key="scrap", label="Scrap (MT)", format="mt", align="right"),
                        dict(key="scrap_pct", label="Scrap %", format="pct", align="right"),
                        dict(key="yield_pct", label="Yield %", format="pct", align="right")], rows=rows)],
                    suggestions=["total stock", "aged stock"])
    key = metric
    rows = [dict(customer=x["name"], code=x["code"], value=x["kpi"].get(key, 0.0),
                 coils=x["kpi"].get({"rm": "rm_coils", "wip": "wip_coils", "fg": "fg_coils", "stock": "open_coils"}.get(key, "coils"), None),
                 link=_cust_link(x["code"])) for x in snap["customers"]]
    rows.sort(key=lambda r: -r["value"])
    total = sum(r["value"] for r in rows)
    if c:
        r = next((x for x in rows if x["code"] == c["code"]), None)
        cu = next(x for x in snap["customers"] if x["code"] == c["code"])
        det = snap["details"][c["code"]]["coils"]
        fld = {"stock": None, "rm": "rm", "wip": "wip", "fg": "fg", "disp": "disp", "received": "net"}.get(key)
        coil_rows = [x for x in det if (x["rm"] + x["wip"] + x["fg"] if fld is None else x[fld]) > 0.0005]
        coil_rows.sort(key=lambda x: -(x["rm"] + x["wip"] + x["fg"] if fld is None else x[fld]))
        line = f"**{cu['name']}** — {label}: **{_mt(r['value'])} MT**" + (f" across {r['coils']} coils" if r["coils"] else "") + f" ({r['value'] / total * 100 if total else 0:.1f}% of all customers)."
        blocks = [dict(type="kpis", items=[dict(label=label, value=r["value"], unit="MT", color="#1d4f88"),
                                           dict(label="Share", value=r["value"] / total * 100 if total else 0, unit="%", color="#64748b", decimals=1)])]
        if key in ("stock", "rm", "wip", "fg") and coil_rows:
            blocks.append(dict(type="table", title=f"Top coils · {label}", columns=[
                dict(key="coil", label="Coil", format="coil"), dict(key="recv_date", label="Received", format="date"),
                dict(key="age", label="Age (d)", align="right"), dict(key="rm", label="RM", format="mt", align="right"),
                dict(key="wip", label="WIP", format="mt", align="right"), dict(key="fg", label="FG", format="mt", align="right")],
                rows=[dict(coil=x["coil"], recv_date=x["recv_date"], age=x["age"], rm=x["rm"], wip=x["wip"], fg=x["fg"],
                           link=_coil_link(f"c:{c['code']}:{x['idx']}")) for x in coil_rows[:15]], more=max(0, len(coil_rows) - 15)))
        blocks.append(dict(type="links", items=[dict(label=f"Open {cu['name']}", to=_cust_link(cu["code"]))]))
        return dict(vars=dict(metric=label, customer=cu["name"], value=_mt(r["value"]), summary_line=line), text=line, blocks=blocks,
                    suggestions=[f"{label.lower()} of all customers", f"aging of {cu['name']}"])
    top = rows[0] if rows else None
    line = f"Total {label.lower()} is **{_mt(total)} MT**." + (f" Highest: **{top['customer']}** with {_mt(top['value'])} MT ({top['value'] / total * 100 if total else 0:.0f}%)." if top and total else "")
    if metric == "wip" and snap.get("processing"):
        line += f" Processing file WIP: {_mt(snap['processing']['wip'])} MT on {snap['processing']['wip_lines']} lines."
    return dict(vars=dict(metric=label, value=_mt(total), top_customer=top["customer"] if top else "—", summary_line=line), text=line,
                blocks=[dict(type="bar", title=f"{label} by customer (MT)", x="customer",
                             series=[dict(key="value", label=label, color={"rm": "#6366f1", "wip": "#f59e0b", "fg": "#10b981", "disp": "#0ea5e9"}.get(key, "#1d4f88"))],
                             data=[r for r in rows if r["value"] > 0.0005]),
                        dict(type="table", columns=[dict(key="customer", label="Customer"),
                                                    dict(key="value", label=f"{label} (MT)", format="mt", align="right", strong=True),
                                                    dict(key="coils", label="Coils", align="right")],
                             rows=[r for r in rows if r["value"] > 0.0005], total=dict(value=r3(total)))],
                suggestions=[f"{label.lower()} of {top['customer']}" if top else "total stock", "aged stock"])


def _period_or_default(ctx) -> dict:
    p = ctx["ent"].get("period")
    if p:
        return p
    snap_d = date.fromisoformat(ctx["snap"]["date"])
    return _period(snap_d.replace(day=1), snap_d, f"{snap_d:%B %Y} (to date)")


def _fg_coil_map(snap) -> dict:
    out = {}
    for (code, i), js in snap["_coil"]["fg_links"].items():
        for j in js:
            out[(code, j)] = i
    return out


def _party_scope(ctx):
    """When a market party is named, scope a report to that party's coils (MARKET customer)."""
    p = ctx["ent"].get("party")
    if not p:
        return ctx["ent"].get("customer"), None
    det = market_mod.party_detail(ctx["snap"], p["name"])
    return dict(code="MARKET", name=p["name"]), {x["idx"] for x in det["coils"]}


def act_dispatch_report(ctx):
    snap = ctx["snap"]
    per = _period_or_default(ctx)
    c, pidx = _party_scope(ctx)
    fmap = _fg_coil_map(snap)
    rows, by_c, by_day = [], defaultdict(float), defaultdict(float)
    for code, cu in snap["_coil"]["custs"].items():
        if c and code != c["code"]:
            continue
        for j, f in enumerate(cu["fg"]):
            dd = f["dispatch_date"]
            if f["status"] == "DISPATCHED" and dd and per["start"] <= dd <= per["end"]:
                i = fmap.get((code, j))
                if pidx is not None and i not in pidx:
                    continue
                by_c[cu["entry"]["name"]] += f["qty"]
                by_day[dd] += f["qty"]
                rows.append(dict(date=dd, customer=c["name"] if pidx is not None else cu["entry"]["name"], coil=f["coil"], qty=r3(f["qty"]), invoice=f.get("invoice") or "—",
                                 link=_coil_link(f"c:{code}:{i}") if i is not None else None))
    total = sum(by_c.values())
    who = f" for **{c['name']}**" if c else ""
    if not rows:
        line = f"No FG dispatches{who} recorded for **{per['label']}**."
        return dict(vars=dict(period=per["label"], total=_mt(0), count=0, summary_line=line), text=line, blocks=[],
                    suggestions=["dispatch last month", "dispatch last 30 days"])
    invoices = {r["invoice"] for r in rows if r["invoice"] != "—"}
    line = (f"**{_mt(total)} MT** dispatched{who} in **{per['label']}** — {len(rows)} FG pieces"
            + (f", {len(invoices)} invoices" if invoices else "") + ".")
    if not c and by_c:
        topc = max(by_c.items(), key=lambda kv: kv[1])
        line += f" Biggest: {topc[0]} ({_mt(topc[1])} MT)."
    days = (date.fromisoformat(per["end"]) - date.fromisoformat(per["start"])).days
    if days > 62:
        agg = defaultdict(float)
        for k, v in by_day.items():
            agg[k[:7]] += v
        chart = [dict(label=date.fromisoformat(k + "-01").strftime("%b %y"), qty=r3(v)) for k, v in sorted(agg.items())]
    else:
        chart = [dict(label=date.fromisoformat(k).strftime("%d %b"), qty=r3(v)) for k, v in sorted(by_day.items())]
    rows.sort(key=lambda r: (r["date"], r["qty"]), reverse=True)
    blocks = [dict(type="kpis", items=[dict(label="Dispatched", value=total, unit="MT", color="#0ea5e9"),
                                       dict(label="FG pieces", value=len(rows), unit="", color="#1d4f88", decimals=0),
                                       dict(label="Invoices", value=len(invoices), unit="", color="#6366f1", decimals=0)]),
              dict(type="bar", title=f"Dispatch · {per['label']}", x="label", series=[dict(key="qty", label="Dispatched MT", color="#0ea5e9")], data=chart)]
    if not c:
        blocks.append(dict(type="table", title="By customer", columns=[dict(key="customer", label="Customer"),
                                                                       dict(key="qty", label="Dispatched (MT)", format="mt", align="right", strong=True)],
                           rows=[dict(customer=k, qty=r3(v)) for k, v in sorted(by_c.items(), key=lambda kv: -kv[1])], total=dict(qty=r3(total))))
    blocks.append(dict(type="table", title="Latest dispatches", columns=[
        dict(key="date", label="Date", format="date"), dict(key="customer", label="Customer"), dict(key="coil", label="Coil", format="coil"),
        dict(key="qty", label="Qty", format="mt", align="right"), dict(key="invoice", label="Invoice")],
        rows=rows if ctx.get("full") else rows[:20], more=0 if ctx.get("full") else max(0, len(rows) - 20)))
    blocks.append(dict(type="note", text="Only FG-register dispatches carry a date. Direct coil dispatches without FG rows are not included."))
    res = dict(vars=dict(period=per["label"], total=_mt(total), count=len(rows), customer=(c or {}).get("name", "all customers"), summary_line=line),
               text=line, blocks=blocks, suggestions=["dispatch last month", "fg pending dispatch", "inward this month"])
    if (ctx.get("params") or {}).get("offer_excel", True) not in (False, "false", "no", 0) and not ctx.get("full"):
        p = ctx["ent"].get("party")
        res["offer"] = dict(kind="dispatch", customer=(c or {}).get("code") if not p else "MARKET", party=p["name"] if p else None,
                            start=per["start"], end=per["end"], label=f"Dispatch {(c or {}).get('name', 'all customers')} · {per['label']}")
        res["text"] = line + "\n\nDo you want the dispatch list as an **Excel sheet**?"
        res["blocks"] = blocks + _excel_offer_blocks()
    return res


def act_inward_report(ctx):
    snap = ctx["snap"]
    per = _period_or_default(ctx)
    c, pidx = _party_scope(ctx)
    rows, by_c = [], defaultdict(lambda: [0.0, 0])
    for code, cu in snap["_coil"]["custs"].items():
        if c and code != c["code"]:
            continue
        for i, r in enumerate(cu["rm"]):
            if pidx is not None and i not in pidx:
                continue
            if r["recv_date"] and per["start"] <= r["recv_date"] <= per["end"]:
                b = by_c[cu["entry"]["name"]]
                b[0] += r["net"]
                b[1] += 1
                rows.append(dict(date=r["recv_date"], customer=cu["entry"]["name"], coil=r["coil"], net=r3(r["net"]),
                                 grade=r["grade"], sub=r.get("sub") or "", link=_coil_link(f"c:{code}:{i}")))
    total = sum(v[0] for v in by_c.values())
    who = f" for **{c['name']}**" if c else ""
    if not rows:
        line = f"No coils received{who} in **{per['label']}**."
        return dict(vars=dict(period=per["label"], total=_mt(0), coils=0, summary_line=line), text=line, blocks=[], suggestions=["inward last month"])
    line = f"**{len(rows)} coils · {_mt(total)} MT** received{who} in **{per['label']}**."
    rows.sort(key=lambda r: r["date"], reverse=True)
    blocks = [dict(type="kpis", items=[dict(label="Received", value=total, unit="MT", color="#1d4f88"),
                                       dict(label="Coils", value=len(rows), unit="", color="#6366f1", decimals=0)])]
    if not c:
        blocks.append(dict(type="table", title="By customer", columns=[dict(key="customer", label="Customer"), dict(key="coils", label="Coils", align="right"),
                                                                       dict(key="net", label="MT", format="mt", align="right", strong=True)],
                           rows=[dict(customer=k, coils=v[1], net=r3(v[0])) for k, v in sorted(by_c.items(), key=lambda kv: -kv[1][0])]))
    blocks.append(dict(type="table", title="Coils received", columns=[dict(key="date", label="Date", format="date"), dict(key="customer", label="Customer"),
                                                                     dict(key="coil", label="Coil", format="coil"), dict(key="grade", label="Grade"),
                                                                     dict(key="net", label="Net", format="mt", align="right")], rows=rows[:20], more=max(0, len(rows) - 20)))
    return dict(vars=dict(period=per["label"], total=_mt(total), coils=len(rows), summary_line=line), text=line, blocks=blocks,
                suggestions=["dispatch this month", "aged stock"])


def act_aging_report(ctx):
    snap = ctx["snap"]
    days = int(ctx["ent"].get("days") or ctx["params"].get("days") or RM_AGING_WARN_DAYS)
    kind = ctx["params"].get("kind") or "any"
    if ctx["ent"].get("metric") in ("rm", "fg", "wip"):
        kind = ctx["ent"]["metric"]
    c = ctx["ent"].get("customer")
    rows = []
    for code, det in snap["details"].items():
        if c and code != c["code"]:
            continue
        name = next(x["name"] for x in snap["customers"] if x["code"] == code)
        for x in det["coils"]:
            if x["status"] != "OPEN" or x["age"] is None or x["age"] <= days:
                continue
            q = x["rm"] + x["wip"] + x["fg"] if kind == "any" else x[kind]
            if q <= 0.0005:
                continue
            rows.append(dict(customer=name, coil=x["coil"], sub=x["sub"] or "", age=x["age"], recv_date=x["recv_date"],
                             rm=x["rm"], wip=x["wip"], fg=x["fg"], qty=r3(q), link=_coil_link(f"c:{code}:{x['idx']}")))
    rows.sort(key=lambda r: -r["age"])
    total = sum(r["qty"] for r in rows)
    what = {"any": "stock", "rm": "raw material", "fg": "FG", "wip": "WIP"}[kind]
    who = f" of **{c['name']}**" if c else ""
    if not rows:
        line = f"No {what}{who} older than {days} days 🎉"
        return dict(vars=dict(days=days, total=_mt(0), coils=0, summary_line=line), text=line, blocks=[], suggestions=["fg pending dispatch"])
    line = (f"**{len(rows)} coils · {_mt(total)} MT** of {what}{who} lying more than **{days} days**. "
            f"Oldest: {rows[0]['coil']} ({rows[0]['customer']}{' · ' + rows[0]['sub'] if rows[0]['sub'] else ''}) — {rows[0]['age']} days.")
    by_c = defaultdict(float)
    for r in rows:
        by_c[r["customer"]] += r["qty"]
    return dict(vars=dict(days=days, total=_mt(total), coils=len(rows), oldest=rows[0]["coil"], summary_line=line), text=line,
                blocks=[dict(type="bar", title=f"Aged {what} by customer (MT)", x="customer", series=[dict(key="qty", label="MT", color="#dc2626")],
                             data=[dict(customer=k, qty=r3(v)) for k, v in sorted(by_c.items(), key=lambda kv: -kv[1])]),
                        dict(type="table", title=f"Coils older than {days} days", columns=[
                            dict(key="customer", label="Customer"), dict(key="coil", label="Coil", format="coil"), dict(key="sub", label="Party"),
                            dict(key="recv_date", label="Received", format="date"), dict(key="age", label="Age (d)", align="right", format="age"),
                            dict(key="qty", label="Qty (MT)", format="mt", align="right", strong=True)], rows=rows[:25], more=max(0, len(rows) - 25))],
                suggestions=["coils older than 180 days", "fg pending dispatch", "market summary"])


def act_fg_pending_report(ctx):
    snap = ctx["snap"]
    c = ctx["ent"].get("customer")
    snap_d = date.fromisoformat(snap["date"])
    rows, by_c = [], defaultdict(float)
    fmap = _fg_coil_map(snap)
    for code, cu in snap["_coil"]["custs"].items():
        if c and code != c["code"]:
            continue
        for j, f in enumerate(cu["fg"]):
            if f["status"] != "PENDING":
                continue
            age = (snap_d - date.fromisoformat(f["process_date"])).days if f["process_date"] else None
            by_c[cu["entry"]["name"]] += f["qty"]
            i = fmap.get((code, j))
            rows.append(dict(customer=cu["entry"]["name"], coil=f["coil"], process_date=f["process_date"], age=age, qty=r3(f["qty"]),
                             size=f"{f['thick']} × {f['width']}", link=_coil_link(f"c:{code}:{i}") if i is not None else None))
    rows.sort(key=lambda r: -(r["age"] or 0))
    total = sum(by_c.values())
    who = f" for **{c['name']}**" if c else ""
    old = [r for r in rows if (r["age"] or 0) > 30]
    line = (f"**{_mt(total)} MT** FG ({len(rows)} pieces) is waiting for dispatch{who}. "
            f"{len(old)} pieces ({_mt(sum(r['qty'] for r in old))} MT) are older than 30 days.") if rows else f"No FG pending dispatch{who} ✓"
    blocks = []
    if rows and not c:
        blocks.append(dict(type="bar", title="FG pending by customer (MT)", x="customer", series=[dict(key="qty", label="MT", color="#10b981")],
                           data=[dict(customer=k, qty=r3(v)) for k, v in sorted(by_c.items(), key=lambda kv: -kv[1])]))
    if rows:
        blocks.append(dict(type="table", title="Oldest FG pieces", columns=[
            dict(key="customer", label="Customer"), dict(key="coil", label="Coil", format="coil"), dict(key="size", label="Size"),
            dict(key="process_date", label="Processed", format="date"), dict(key="age", label="Waiting (d)", align="right", format="age"),
            dict(key="qty", label="Qty", format="mt", align="right")], rows=rows[:20], more=max(0, len(rows) - 20)))
    return dict(vars=dict(total=_mt(total), pieces=len(rows), summary_line=line), text=line, blocks=blocks,
                suggestions=["dispatch this month", "aged stock"])


def act_wip_report(ctx):
    snap = ctx["snap"]
    p = snap.get("processing")
    if not p:
        return dict(vars={}, text="No processing file is loaded for this snapshot.", blocks=[], suggestions=["which files are loaded"])
    c = ctx["ent"].get("customer")
    lines = [x for x in p["wip_list"] if not c or x["customer"] == c["code"]]
    total = sum(x["wip"] for x in lines)
    who = f" for **{c['name']}**" if c else ""
    line = f"**{len(lines)} lines · {_mt(total)} MT** are in WIP on the floor{who} ({len({x['coil'] for x in lines})} coils)."
    by_c = defaultdict(float)
    for x in lines:
        by_c[x["customer"]] += x["wip"]
    names = {x["code"]: x["name"] for x in snap["customers"]}
    blocks = []
    if not c and by_c:
        blocks.append(dict(type="bar", title="WIP by customer (MT)", x="customer", series=[dict(key="wip", label="WIP", color="#f59e0b")],
                           data=[dict(customer=names.get(k, k), wip=r3(v)) for k, v in sorted(by_c.items(), key=lambda kv: -kv[1])]))
    lines = sorted(lines, key=lambda x: x["date"] or "")
    blocks.append(dict(type="table", title="WIP lines", columns=[
        dict(key="date", label="Plan date", format="date"), dict(key="customer", label="Customer"), dict(key="coil", label="Coil", format="coil"),
        dict(key="planned", label="Planned", format="mt", align="right"), dict(key="wip", label="WIP", format="mt", align="right", strong=True),
        dict(key="condition", label="Condition")],
        rows=[dict(date=x["date"], customer=names.get(x["customer"], x["customer"]), coil=x["coil"], planned=x["planned"], wip=x["wip"],
                   condition=x["condition"], link=None) for x in lines[:25]], more=max(0, len(lines) - 25)))
    return dict(vars=dict(lines=len(lines), total=_mt(total), summary_line=line), text=line, blocks=blocks,
                suggestions=["today's plan", "total wip"])


def act_plan_report(ctx):
    snap = ctx["snap"]
    rows_all = snap["_coil"]["proc_rows"]
    per = ctx["ent"].get("period") or _period(date.fromisoformat(snap["date"]), date.fromisoformat(snap["date"]), "today")
    c = ctx["ent"].get("customer")
    names = {x["code"]: x["name"] for x in snap["customers"]}
    rows = [x for x in rows_all if x["date"] and per["start"] <= x["date"] <= per["end"] and (not c or x["customer"] == c["code"])]
    total = sum(x["planned"] for x in rows)
    label = per["label"] if per["label"] != "today" else f"today ({_dmy(per['start'])})"
    line = (f"**{len(rows)} plan lines · {_mt(total)} MT** planned {label}" + (f" for {c['name']}" if c else "") + "."
            if rows else f"No plans in the processing file for {label}.")
    return dict(vars=dict(lines=len(rows), total=_mt(total), period=label, summary_line=line), text=line,
                blocks=[dict(type="table", title="Plan lines", columns=[
                    dict(key="date", label="Date", format="date"), dict(key="customer", label="Customer"), dict(key="coil", label="Coil", format="coil"),
                    dict(key="size", label="Size"), dict(key="planned", label="Planned", format="mt", align="right", strong=True),
                    dict(key="wip", label="WIP", format="mt", align="right"), dict(key="condition", label="Condition")],
                    rows=[dict(date=x["date"], customer=names.get(x["customer"], x["customer"].replace("MISSING:", "")), coil=x["coil"],
                               size=f"{x['thick']} × {x['width']}", planned=r3(x["planned"]), wip=r3(x["wip"]), condition=x["condition"])
                          for x in sorted(rows, key=lambda x: x["row"], reverse=True)[:30]], more=max(0, len(rows) - 30))] if rows else [],
                suggestions=["wip lines", "plans last 7 days", "dispatch today"])


def act_issues_report(ctx):
    snap = ctx["snap"]
    sev = ctx["ent"].get("severity")
    c = ctx["ent"].get("customer")
    iss = [x for x in snap["issues"] if (not sev or x["severity"] == sev) and (not c or x["customer"] == c["code"])]
    cnt = Counter(x["severity"] for x in iss)
    by_rule = Counter(x["title"] for x in iss)
    who = f" for **{c['name']}**" if c else ""
    line = (f"**{len(iss)} {sev + ' ' if sev else ''}exceptions**{who}"
            + ("" if sev else f" — {cnt['critical']} critical, {cnt['warning']} warnings, {cnt['info']} info") + "."
            + (f" Most common: {by_rule.most_common(1)[0][0]} ({by_rule.most_common(1)[0][1]})." if by_rule else ""))
    return dict(vars=dict(count=len(iss), critical=cnt["critical"], warning=cnt["warning"], summary_line=line), text=line,
                blocks=[dict(type="table", title="By rule", columns=[dict(key="rule", label="Rule"), dict(key="count", label="Count", align="right", strong=True)],
                             rows=[dict(rule=k, count=v) for k, v in by_rule.most_common(10)]),
                        dict(type="issues", items=iss[:12], more=max(0, len(iss) - 12)),
                        dict(type="links", items=[dict(label="Open reconciliation", to="/reconciliation" + (f"?severity={sev}" if sev else ""))])],
                suggestions=["critical issues", "reconciliation status"])


def act_health_report(ctx):
    snap = ctx["snap"]
    h = snap["health"]
    bad = [c for c in snap["customers"] if c["compare"][1]["status"] == "mismatch"]
    line = (f"WIP matches the processing file for **{h['wip_matched']}/{h['customers']}** customers and the FG ledger balances for "
            f"**{h['fg_matched']}/{h['customers']}**. Coil-level accuracy is **{h['coil_accuracy']}%** ({h['critical_coils']} coils with critical variance).")
    if bad:
        line += " FG mismatches: " + ", ".join(f"{c['name']} ({c['compare'][1]['variance']:+.3f})" for c in bad) + "."
    return dict(vars=dict(wip_matched=h["wip_matched"], fg_matched=h["fg_matched"], accuracy=h["coil_accuracy"], summary_line=line), text=line,
                blocks=[dict(type="kpis", items=[dict(label="WIP matched", value=h["wip_matched"], unit=f"/ {h['customers']}", color="#10b981", decimals=0),
                                                 dict(label="FG ledger matched", value=h["fg_matched"], unit=f"/ {h['customers']}", color="#f59e0b", decimals=0),
                                                 dict(label="Coil accuracy", value=h["coil_accuracy"], unit="%", color="#1d4f88", decimals=1),
                                                 dict(label="Critical", value=h["issues"]["critical"], unit="", color="#dc2626", decimals=0)]),
                        dict(type="links", items=[dict(label="Open reconciliation", to="/reconciliation")])],
                suggestions=["critical issues", "issues of nexus"])


def act_market_overview(ctx):
    m = market_mod.build_market(ctx["snap"])
    if not m:
        return dict(vars={}, text="No market job-work file is loaded.", blocks=[], suggestions=[])
    s = m["summary"]
    line = (f"The market ledger has **{s['parties']} parties** — {s['holding']} holding stock, {s['recent']} recently active, {s['dormant']} dormant; "
            f"{s['one_time']} came only once. Stock in hand **{_mt(s['stock'])} MT**, of which **{_mt(s['aged_stock'])} MT** is older than {m['aging_days']} days.")
    holders = [p for p in m["parties"] if p["status"] == "holding"]
    return dict(vars=dict(parties=s["parties"], stock=_mt(s["stock"]), aged=_mt(s["aged_stock"]), summary_line=line), text=line,
                blocks=[dict(type="kpis", items=[dict(label="Parties", value=s["parties"], unit="", color="#1d4f88", decimals=0),
                                                 dict(label="Holding stock", value=s["holding"], unit="", color="#6366f1", decimals=0),
                                                 dict(label="Stock", value=s["stock"], unit="MT", color="#10b981"),
                                                 dict(label="Aged stock", value=s["aged_stock"], unit="MT", color="#dc2626")]),
                        dict(type="table", title="Parties holding stock", columns=[
                            dict(key="name", label="Party"), dict(key="stock", label="Stock", format="mt", align="right", strong=True),
                            dict(key="oldest_open_age", label="Oldest (d)", align="right", format="age"), dict(key="last_activity", label="Last activity", format="date")],
                            rows=[dict(p, link=_party_link(p["name"])) for p in holders]),
                        dict(type="links", items=[dict(label="Open market dashboard", to="/market")])],
                suggestions=["dormant parties", "top parties", "new parties"])


def act_market_party(ctx):
    name = ctx["ent"]["party"]["name"]
    d = market_mod.party_detail(ctx["snap"], name)
    p = d["party"]
    st = {"holding": "holding stock", "recent": "recently active", "dormant": "dormant"}[p["status"]]
    line = (f"**{p['name']}** — {st}, {p['frequency']} customer ({p['lots']} inward lot{'s' if p['lots'] != 1 else ''} since {_dmy(p['first_inward'])}). "
            f"Received {_mt(p['received'])} MT, dispatched {_mt(p['disp'])} MT"
            + (f", **{_mt(p['stock'])} MT still with us** (oldest {p['oldest_open_age']} days)" if p["stock"] > 0.0005 else ", nothing in stock")
            + f". Last activity {_dmy(p['last_activity'])}.")
    open_coils = [c for c in d["coils"] if c["status"] == "OPEN"]
    blocks = [dict(type="kpis", items=[dict(label="Received", value=p["received"], unit="MT", color="#1d4f88"),
                                       dict(label="Dispatched", value=p["disp"], unit="MT", color="#0ea5e9"),
                                       dict(label="Stock", value=p["stock"], unit="MT", color="#6366f1"),
                                       dict(label="FG pending", value=p["fg"], unit="MT", color="#10b981")])]
    if open_coils:
        blocks.append(dict(type="table", title="Open coils", columns=[dict(key="coil", label="Coil", format="coil"), dict(key="recv_date", label="Received", format="date"),
                                                                     dict(key="age", label="Age (d)", align="right", format="age"),
                                                                     dict(key="rm", label="RM", format="mt", align="right"), dict(key="fg", label="FG", format="mt", align="right")],
                           rows=[dict(coil=c["coil"], recv_date=c["recv_date"], age=c["age"], rm=c["rm"], fg=c["fg"], link=_coil_link(c["key"])) for c in open_coils]))
    blocks.append(dict(type="links", items=[dict(label=f"Open {p['name']}", to=_party_link(p["name"]))]))
    return dict(vars=dict(party=p["name"], status=st, stock=_mt(p["stock"]), received=_mt(p["received"]), summary_line=line), text=line,
                blocks=blocks, suggestions=["market summary", "dormant parties"])


def act_market_list(ctx):
    m = market_mod.build_market(ctx["snap"])
    if not m:
        return dict(vars={}, text="No market job-work file is loaded.", blocks=[], suggestions=[])
    kind = ctx["params"].get("kind") or "holding"
    parties = [p for p in m["parties"] if p["name"] != market_mod.UNASSIGNED]
    snap_d = date.fromisoformat(m["date"])
    n = int(ctx["ent"].get("number") or 10)
    if kind == "dormant":
        sel = sorted([p for p in parties if p["status"] == "dormant"], key=lambda p: p["idle_days"] or 0)
        line = f"**{len(sel)} parties are dormant** — no stock and no activity in the last {m['recent_days']} days. Most recently lost: {sel[0]['name']} ({sel[0]['idle_days']} days idle)." if sel else "No dormant parties."
    elif kind == "new":
        sel = sorted([p for p in parties if p["first_inward"] and (snap_d - date.fromisoformat(p["first_inward"])).days <= m["recent_days"]],
                     key=lambda p: p["first_inward"], reverse=True)
        line = f"**{len(sel)} new parties** sent material for the first time in the last {m['recent_days']} days." if sel else "No new parties recently."
    elif kind == "top":
        conc = [x for x in m["concentration"] if x["name"] != "Others"][:n]
        sel = [dict(next(p for p in parties if p["name"] == x["name"]), received_12m=x["received"]) for x in conc]
        line = f"Top {len(sel)} market parties by material received in the last 12 months — led by **{sel[0]['name']}** ({_mt(sel[0]['received_12m'])} MT)." if sel else "No data."
    else:
        sel = [p for p in parties if p["status"] == "holding"]
        line = f"**{len(sel)} parties** have material with us — {_mt(sum(p['stock'] for p in sel))} MT in total."
    cols = [dict(key="name", label="Party"), dict(key="frequency", label="Visits"), dict(key="last_activity", label="Last activity", format="date")]
    cols += ([dict(key="received_12m", label="Received 12 mo", format="mt", align="right", strong=True)] if kind == "top"
             else [dict(key="stock", label="Stock", format="mt", align="right", strong=True)] if kind == "holding"
             else [dict(key="received", label="Received", format="mt", align="right")])
    return dict(vars=dict(count=len(sel), summary_line=line), text=line,
                blocks=[dict(type="table", columns=cols, rows=[dict(p, link=_party_link(p["name"])) for p in sel[:25]], more=max(0, len(sel) - 25)),
                        dict(type="links", items=[dict(label="Open market dashboard", to="/market")])],
                suggestions=["market summary", "new parties", "top 5 parties"])


def act_snapshot_info(ctx):
    snap = ctx["snap"]
    files = snap["files"]
    line = (f"Answers are based on the snapshot of **{_dmy(snap['date'])}** — {len(files)} files: "
            f"{'processing file + ' if snap['has_processing'] else '⚠ no processing file, '}{sum(1 for f in files if f['kind'] == 'customer')} customer stock files.")
    return dict(vars=dict(date=_dmy(snap["date"]), files=len(files), summary_line=line), text=line,
                blocks=[dict(type="table", columns=[dict(key="name", label="File"), dict(key="kind", label="Type"), dict(key="uploaded", label="Uploaded")],
                             rows=[dict(name=f["filename"], kind="Processing" if f["kind"] == "processing" else f["customer_name"],
                                        uploaded=(f.get("uploaded_at") or "").replace("T", " ")) for f in files]),
                        dict(type="links", items=[dict(label="Manage uploads", to="/uploads")])],
                suggestions=["reconciliation status", "total stock"])


def act_help(ctx):
    groups = defaultdict(list)
    for it in _compiled_intents():
        if it["action"] in ("help", "greeting"):
            continue
        ex = next((e for e in it["examples"] if "{" not in e), None) or it["examples"][0]
        ex = (ex.replace("{coil}", "L-478").replace("{customer}", "NG").replace("{party}", "Kingston Alloys")
              .replace("{period}", "last month").replace("{number}", "5").replace("{severity}", "critical").replace("{grade}", "439"))
        groups[ACTIONS[it["action"]]["group"]].append(dict(intent=it["name"], example=ex))
    line = f"I'm **{_name()}**. Ask me about coils, stock, dispatch, aging, reconciliation or market parties — in plain words. A few things you can try:"
    return dict(vars=dict(summary_line=line), text=line,
                blocks=[dict(type="help", groups=[dict(name=k, items=v) for k, v in groups.items()])],
                suggestions=["show me dispatch of coil L-478", "aged stock", "dispatch last month"])


def act_greeting(ctx):
    q = ctx["query"].lower()
    if any(w in q for w in ("thank", "thx", "great")):
        line = "You're welcome! Anything else you'd like to check?"
    elif "who are you" in q:
        line = f"I'm **{_name()}** — I read the latest stock and processing files and answer questions about coils, stock, dispatch and reconciliation."
    else:
        h = datetime.now().hour
        line = f"Good {'morning' if h < 12 else 'afternoon' if h < 17 else 'evening'}! I'm **{_name()}**. Ask me anything about today's stock — e.g. *dispatch of coil L-478*."
    return dict(vars=dict(summary_line=line), text=line, blocks=[], suggestions=["what can you do", "total stock", "aged stock"])


# ------------------------------------------------------------------ stock details, statements & Excel export
_METRIC_LABEL = {"fg": "FG", "rm": "RM", "wip": "WIP", "scrap": "scrap"}
_YES_RX = re.compile(r"^\s*(yes|yes please|yes pls|yeah|yep|y|ok|okay|ok send|sure|haan|ha|han|hn|please|pls|send it|send|"
                     r"download|download it|give|give me|go ahead|do it|excel|excel please|yes excel|yes send excel|send excel|"
                     r"give me excel|download excel|yes download)\s*[.!]*\s*$", re.I)
_NO_RX = re.compile(r"^\s*(no|nope|nah|no thanks|no thank you|not now|later|nahi|na|cancel|skip)\s*[.!]*\s*$", re.I)


def _excel_offer_blocks():
    return [dict(type="choices", items=[dict(label="Yes, give me the Excel sheet", query="yes"), dict(label="No, thanks", query="no")])]


def _download_url(offer: dict, fmt: str) -> str:
    from urllib.parse import urlencode
    if offer["kind"] == "dispatch":
        q = {k: offer.get(k) or "" for k in ("customer", "party", "start", "end", "label")}
        return "/api/assistant/export/dispatch?" + urlencode(q)
    q = dict(customer=offer["customer"], sections=",".join(offer["sections"]), format=fmt, source="assistant",
             **{k: v for k, v in (offer.get("filters") or {}).items() if v})
    return "/api/statement/download?" + urlencode(q)


def act_stock_detail(ctx):  # noqa: C901
    from . import statement
    metric = (ctx["params"] or {}).get("metric") or ctx["ent"].get("metric") or "fg"
    if metric not in _METRIC_LABEL:
        metric = "fg"
    offer_excel = (ctx["params"] or {}).get("offer_excel", True) not in (False, "false", "no", 0)
    grade = (ctx["ent"].get("grade") or "").upper()
    c, _ = _party_scope(ctx)
    party = (ctx["ent"].get("party") or {}).get("name")
    lab = _METRIC_LABEL[metric]
    gtxt = f" of grade **{grade}**" if grade else ""
    if not c:
        rows = []
        for cu in ctx["snap"]["customers"]:
            try:
                st = statement.build(cu["code"], [metric], dict(grade=grade) if grade else {})
            except statement.StatementError:
                continue
            sm = st["summary"][0] if st["summary"] else None
            if sm and sm["qty"] > 0.0005:
                rows.append(dict(customer=cu["name"], code=cu["code"], qty=sm["qty"], count=sm["count"], unit=sm["unit"]))
        rows.sort(key=lambda r: -r["qty"])
        total = sum(r["qty"] for r in rows)
        if not rows:
            line = f"No {lab} stock{gtxt} with any customer right now."
            return dict(vars=dict(metric=lab, total=_mt(0), customer="all customers", grade=grade, summary_line=line), text=line, blocks=[],
                        suggestions=[f"{metric} stock", "total stock"])
        line = (f"**{_mt(total)} MT** {lab}{gtxt} across **{len(rows)}** customer{'s' if len(rows) != 1 else ''}. "
                f"Tell me the customer for the full list" + (" and an Excel sheet." if offer_excel else "."))
        blocks = [dict(type="table", title=f"{lab}{(' · ' + grade) if grade else ''} by customer",
                       columns=[dict(key="customer", label="Customer"), dict(key="count", label="Lines", align="right"),
                                dict(key="qty", label="Qty (MT)", format="mt", align="right", strong=True)],
                       rows=[dict(r, link=_cust_link(r["code"])) for r in rows], total=dict(qty=r3(total)))]
        return dict(vars=dict(metric=lab, total=_mt(total), customer="all customers", grade=grade, summary_line=line), text=line, blocks=blocks,
                    suggestions=[f"{grade + ' ' if grade else ''}{metric} details for {r['customer'].split()[0]}" for r in rows[:3]])
    flt = dict(grade=grade) if grade else {}
    if party:
        flt["party"] = party
    try:
        st = statement.build(c["code"], [metric], flt)
    except statement.StatementError as exc:
        return dict(vars=dict(summary_line=str(exc)), text=str(exc), blocks=[], suggestions=[])
    b = st["blocks"][metric]
    sm = st["summary"][0]
    who = f"**{party.title()}**" if party else f"**{st['customer']['name']}**"
    if not b["rows"] and metric != "scrap":
        line = f"{who} has no {lab}{gtxt} in stock right now."
        return dict(vars=dict(metric=lab, total=_mt(0), customer=st["customer"]["name"], grade=grade, summary_line=line), text=line, blocks=[],
                    suggestions=[f"{metric} details for {st['customer']['name'].split()[0]}", f"stock statement for {st['customer']['name'].split()[0]}"])
    if metric == "scrap":
        facts = {f["label"]: f["qty"] for f in b["facts"]}
        line = (f"{who} scrap: generated **{_mt(facts['Scrap generated in processing'])} MT**, dispatched **{_mt(facts['Scrap dispatched (invoiced)'])} MT**, "
                f"balance **{_mt(facts['Scrap balance'])} MT**.")
    else:
        line = f"{who} has **{_mt(sm['qty'])} MT** {lab}{gtxt} — {sm['count']} {sm['unit']}."
    blocks = []
    if b.get("groups") and b["groups"]["rows"]:
        g = b["groups"]
        blocks.append(dict(type="table", title=g["title"], columns=[dict(key=k, label=lbl, format="mt" if kind == "mt" else None,
                                                                          align="right" if kind in ("mt", "int") else None) for k, lbl, kind in g["columns"]],
                           rows=g["rows"][:15], more=max(0, len(g["rows"]) - 15)))
    cols = [(k, lbl, kind) for k, lbl, kind in b["columns"] if k not in ("sr", "process", "age")]
    if len(cols) > 7:                          # chat tables stay narrow, but the quantity columns always stay
        n_mt = sum(1 for c in cols if c[2] == "mt")
        keep = {c[0] for c in [c for c in cols if c[2] != "mt"][:max(1, 7 - n_mt)]}
        cols = [c for c in cols if c[2] == "mt" or c[0] in keep]
    fmt = {"mt": "mt", "date": "date", "int": None, "text": None}
    if b["rows"]:
        blocks.append(dict(type="table", title=b.get("rows_title") or b["title"],
                           columns=[dict(key=k, label=lbl, format=("coil" if k == "coil" else fmt[kind]), align="right" if kind == "mt" else None)
                                    for k, lbl, kind in cols], rows=b["rows"][:25], more=max(0, len(b["rows"]) - 25)))
    out_vars = dict(metric=lab, total=_mt(sm["qty"]), count=sm["count"], customer=st["customer"]["name"], grade=grade or "all grades", summary_line=line)
    res = dict(vars=out_vars, text=line, blocks=blocks, suggestions=[f"stock statement for {st['customer']['name'].split()[0]}"])
    if offer_excel:
        res["offer"] = dict(kind="statement", customer=st["customer"]["code"], sections=[metric], filters=flt,
                            label=f"{st['customer']['name']} {lab}{(' ' + grade) if grade else ''}")
        res["text"] = line + "\n\nDo you want this as an **Excel sheet**?"
        out_vars["excel_question"] = "Do you want this as an Excel sheet?"
        res["blocks"] = blocks + _excel_offer_blocks()
    return res


def act_customer_statement(ctx):
    from . import statement
    c, _ = _party_scope(ctx)
    party = (ctx["ent"].get("party") or {}).get("name")
    if not c:
        line = "Which customer is the statement for?"
        return dict(vars=dict(summary_line=line), text=line, suggestions=[],
                    blocks=[dict(type="choices", items=[dict(label=x["name"], query=f"stock statement for {x['name']}") for x in ctx["snap"]["customers"]])])
    flt = dict(party=party) if party else {}
    if ctx["ent"].get("grade"):
        flt["grade"] = ctx["ent"]["grade"]
    st = statement.build(c["code"], None, flt)
    parts = ", ".join(f"{s['label']} **{_mt(s['qty'])} MT**" for s in st["summary"])
    line = f"Stock statement for **{party.title() if party else st['customer']['name']}** as on {_dmy(st['as_on'])}: {parts}. Total stock **{_mt(st['total_stock'])} MT**."
    offer = dict(kind="statement", customer=c["code"], sections=list(statement.ORDER), filters=flt, label=f"{st['customer']['name']} stock statement")
    from urllib.parse import urlencode
    blocks = [dict(type="kpis", items=[dict(label=s["label"], value=s["qty"], unit="MT", color=col) for s, col in
                                       zip(st["summary"], ("#1d4f88", "#f59e0b", "#10b981", "#64748b"))]),
              dict(type="download", title="Download the statement (letterhead)", items=[
                  dict(label="PDF", format="pdf", url=_download_url(offer, "pdf"), filename=f"{st['filename']}.pdf"),
                  dict(label="Excel", format="xlsx", url=_download_url(offer, "xlsx"), filename=f"{st['filename']}.xlsx")],
                   link=dict(label="Choose sections & preview", href="/statement?" + urlencode(dict(customer=c["code"], **flt))))]
    return dict(vars=dict(customer=st["customer"]["name"], total=_mt(st["total_stock"]), summary_line=line), text=line, blocks=blocks,
                suggestions=[f"fg details for {st['customer']['name'].split()[0]}", f"rm details for {st['customer']['name'].split()[0]}"])


def act_export_excel(ctx):
    offer = (ctx.get("context") or {}).get("offer")
    if not offer:
        line = "There is nothing to export yet. Ask for details first — e.g. *439 fg details for NG* — and I'll offer an Excel sheet."
        return dict(vars=dict(summary_line=line), text=line, blocks=[], suggestions=["fg details for NG", "stock statement for NG"])
    line = f"Here is your Excel sheet — **{offer.get('label') or 'export'}**."
    items = [dict(label="Excel", format="xlsx", url=_download_url(offer, "xlsx"))]
    if offer["kind"] == "statement":
        items.append(dict(label="PDF", format="pdf", url=_download_url(offer, "pdf")))
    return dict(vars=dict(summary_line=line), text=line, blocks=[dict(type="download", title="Download", items=items)],
                suggestions=["stock statement for " + offer["customer"]] if offer.get("customer") and offer["kind"] == "statement" else [],
                clear_offer=True)


def act_export_decline(ctx):
    line = "Okay — no Excel sheet. Anything else?" if (ctx.get("context") or {}).get("offer") else "Okay. What would you like to check?"
    return dict(vars=dict(summary_line=line), text=line, blocks=[], suggestions=["total stock", "fg pending dispatch"], clear_offer=True)


def dispatch_rows(d: str, customer: str | None, party: str | None, start: str, end: str) -> tuple[list[dict], str]:
    """All dispatch rows of the dispatch report (for the Excel export)."""
    snap = engine.get_snapshot(d)
    ent = {}
    if party:
        ent["party"] = dict(name=party)
    elif customer:
        cc = next((c for c in CUSTOMERS if c["code"] == customer), None)
        if cc:
            ent["customer"] = dict(code=cc["code"], name=cc["name"])
    ent["period"] = dict(start=start, end=end, label=f"{_dmy(start)} – {_dmy(end)}")
    res = act_dispatch_report(dict(snap=snap, ent=ent, params=dict(offer_excel=False), query="", full=True))
    t = next((b for b in res["blocks"] if b.get("type") == "table" and b.get("title") == "Latest dispatches"), None)
    return (t["rows"] if t else []), ent["period"]["label"]


# ------------------------------------------------------------------ invoices, billing details, dispatch (brain/dispatch_kb.py)
def _dkb_cust(ctx):
    return (ctx["ent"].get("customer") or {}).get("code")


def act_invoice_lookup(ctx):
    from .brain import dispatch_kb as dkb
    no, fy = dkb.invoice_no(ctx["query"])
    if not no:
        r = dkb.answer_billing(_dkb_cust(ctx))
        r["text"] = "Which invoice number? Meanwhile, here are the billing details waiting for dispatch:\n\n" + r["text"]
    else:
        r = dkb.answer_lookup(no, fy, _dkb_cust(ctx))
    return dict(text=r["text"], blocks=r["blocks"], suggestions=r.get("suggestions", []),
                vars=dict(invoice=no, summary_line=r["text"].split("\n")[0]))


def act_billing_pending(ctx):
    from .brain import dispatch_kb as dkb
    low = ctx["query"].lower()
    st = "dispatched" if re.search(r"\b(dispatched|done|completed|posted)\b", low) and not re.search(r"\bnot\b|pending|waiting", low) \
        else ("all" if re.search(r"\ball\b", low) else "open")
    r = dkb.answer_billing(_dkb_cust(ctx), st)
    return dict(text=r["text"], blocks=r["blocks"], suggestions=r.get("suggestions", []), vars=dict(summary_line=r["text"]))


def act_dispatch_register(ctx):
    from .brain import dispatch_kb as dkb
    per = ctx["ent"].get("period") or {}
    r = dkb.answer_register(_dkb_cust(ctx), None, per.get("start"), per.get("end"))
    return dict(text=r["text"], blocks=r["blocks"], suggestions=r.get("suggestions", []), vars=dict(summary_line=r["text"]))


def act_dispatch_help(ctx):
    from .brain import dispatch_kb as dkb
    r = dkb.answer_howto(ctx["query"]) or dkb.answer_howto("how to make a dispatch entry billing details upload invoices")
    return dict(text=r["text"], blocks=[], suggestions=r.get("suggestions", []), vars=dict(summary_line=r["text"].split("\n")[0]))


def _p(name, label, type_, default=None, options=None, help_=""):
    out = dict(name=name, label=label, type=type_, default=default, help=help_)
    if options:
        out["options"] = [dict(value=v, label=lb) for v, lb in options]
    return out


_COIL_VARS = ["id", "customer", "summary_line"]
ACTIONS = {
    "coil_overview": dict(fn=act_coil_overview, label="Coil status", group="Coils", required="coil", slots=["coil"], params=[],
                          vars=_COIL_VARS + ["batch", "status", "net", "disp", "rm", "wip", "fg", "scrap", "stock", "recv_date", "age", "issues"],
                          description="Balances, status and reconciliation checks of one coil."),
    "coil_dispatch": dict(fn=act_coil_dispatch, label="Coil dispatch", group="Coils", required="coil", slots=["coil"], params=[],
                          vars=_COIL_VARS + ["disp", "dispatch_count", "last_dispatch", "pending"],
                          description="Dispatch quantity, dates and invoices of one coil."),
    "coil_history": dict(fn=act_coil_history, label="Coil timeline", group="Coils", required="coil", slots=["coil"], params=[],
                         vars=["id", "events", "summary_line"], description="Receipt → plan → FG → dispatch timeline."),
    "coil_processing": dict(fn=act_coil_processing, label="Coil processing lines", group="Coils", required="coil", slots=["coil"], params=[],
                            vars=["id", "lines", "planned", "wip", "summary_line"], description="Processing-file lines of one coil."),
    "coil_fg": dict(fn=act_coil_fg, label="Coil FG rows", group="Coils", required="coil", slots=["coil"], params=[],
                    vars=["id", "pending", "dispatched", "summary_line"], description="FG register rows of one coil."),
    "coil_issues": dict(fn=act_coil_issues, label="Coil exceptions", group="Coils", required="coil", slots=["coil"], params=[],
                        vars=["id", "issues", "summary_line"], description="Validation exceptions of one coil."),
    "customer_overview": dict(fn=act_customer_overview, label="Customer summary", group="Stock", required=None, slots=["customer"], params=[],
                              vars=["customer", "stock", "rm", "wip", "fg", "received", "disp", "open_coils", "summary_line"],
                              description="KPIs of one customer, or the customer-wise table."),
    "metric_report": dict(fn=act_metric_report, label="Metric by customer", group="Stock", required=None, slots=["customer"],
                          params=[_p("metric", "Metric", "select", "stock", [("stock", "Stock in hand"), ("rm", "Raw material"), ("wip", "WIP"),
                                                                            ("fg", "Finished goods"), ("disp", "Dispatched (to date)"),
                                                                            ("received", "Received (to date)"), ("scrap", "Scrap & yield")])],
                          vars=["metric", "value", "customer", "top_customer", "summary_line"],
                          description="One stock metric overall (ranked by customer) or for one customer."),
    "dispatch_report": dict(fn=act_dispatch_report, label="Dispatch in period", group="Movements", required=None, slots=["customer", "party", "period"],
                            params=[_p("offer_excel", "Offer an Excel sheet", "select", "yes", [("yes", "Yes — ask 'Do you want an Excel sheet?'"), ("no", "No")])],
                            vars=["period", "total", "count", "customer", "summary_line"], description="FG dispatched in a period."),
    "inward_report": dict(fn=act_inward_report, label="Inward in period", group="Movements", required=None, slots=["customer", "party", "period"], params=[],
                          vars=["period", "total", "coils", "summary_line"], description="Coils received in a period."),
    "aging_report": dict(fn=act_aging_report, label="Aged stock", group="Movements", required=None, slots=["customer"],
                         params=[_p("kind", "Stock type", "select", "any", [("any", "Any (RM+WIP+FG)"), ("rm", "Raw material"), ("fg", "FG"), ("wip", "WIP")]),
                                 _p("days", "Older than (days)", "number", 60, help_="Overridden when the user says e.g. 'older than 90 days'.")],
                         vars=["days", "total", "coils", "oldest", "summary_line"], description="Open coils older than a threshold."),
    "fg_pending_report": dict(fn=act_fg_pending_report, label="FG pending dispatch", group="Movements", required=None, slots=["customer"], params=[],
                              vars=["total", "pieces", "summary_line"], description="FG rows without dispatch date."),
    "wip_report": dict(fn=act_wip_report, label="WIP lines", group="Processing", required=None, slots=["customer"], params=[],
                       vars=["lines", "total", "summary_line"], description="Processing lines carrying WIP."),
    "plan_report": dict(fn=act_plan_report, label="Plans on a date", group="Processing", required=None, slots=["customer", "period"], params=[],
                        vars=["lines", "total", "period", "summary_line"], description="Processing plans for a date / period."),
    "issues_report": dict(fn=act_issues_report, label="Exceptions", group="Reconciliation", required=None, slots=["customer"], params=[],
                          vars=["count", "critical", "warning", "summary_line"], description="Validation exceptions summary."),
    "health_report": dict(fn=act_health_report, label="Reconciliation health", group="Reconciliation", required=None, slots=[], params=[],
                          vars=["wip_matched", "fg_matched", "accuracy", "summary_line"], description="Overall match status."),
    "market_overview": dict(fn=act_market_overview, label="Market overview", group="Market", required=None, slots=[], params=[],
                            vars=["parties", "stock", "aged", "summary_line"], description="Market job-work summary."),
    "market_party": dict(fn=act_market_party, label="Market party", group="Market", required="party", slots=["party"], params=[],
                         vars=["party", "status", "stock", "received", "summary_line"], description="One market party."),
    "market_list": dict(fn=act_market_list, label="Market party list", group="Market", required=None, slots=[],
                        params=[_p("kind", "List", "select", "holding", [("holding", "Holding stock"), ("dormant", "Dormant"), ("new", "New parties"), ("top", "Top by quantity")])],
                        vars=["count", "summary_line"], description="Lists of market parties."),
    "stock_detail": dict(fn=act_stock_detail, label="Stock details (FG / RM / WIP / scrap)", group="Stock", required=None,
                         slots=["customer", "party", "grade"],
                         params=[_p("metric", "Stock type", "select", "fg", [("fg", "Finished goods"), ("rm", "Raw material"), ("wip", "WIP"), ("scrap", "Scrap")]),
                                 _p("offer_excel", "Offer an Excel sheet", "select", "yes", [("yes", "Yes — ask 'Do you want an Excel sheet?'"), ("no", "No")])],
                         vars=["metric", "total", "count", "customer", "grade", "summary_line", "excel_question"],
                         description="Line-by-line stock of one customer (optionally one grade or market party), with an optional Excel download."),
    "customer_statement": dict(fn=act_customer_statement, label="Customer stock statement", group="Stock", required=None, slots=["customer", "party", "grade"],
                               params=[], vars=["customer", "total", "summary_line"],
                               description="RM + WIP + FG + scrap statement on the letterhead, as PDF or Excel."),
    "export_excel": dict(fn=act_export_excel, label="Excel download (yes)", group="General", required=None, slots=[], params=[], vars=["summary_line"],
                         description="The user accepts the Excel sheet offered in the previous answer."),
    "export_decline": dict(fn=act_export_decline, label="Excel declined (no)", group="General", required=None, slots=[], params=[], vars=["summary_line"],
                           description="The user does not want the offered Excel sheet."),
    "invoice_lookup": dict(fn=act_invoice_lookup, label="Invoice / billing details", group="Dispatch", required=None, slots=["customer"],
                           params=[], vars=["invoice", "summary_line"],
                           description="Billing details of one invoice number: billed coils / pcs / qty, match to FG, leftover, status."),
    "billing_pending": dict(fn=act_billing_pending, label="Billing details waiting", group="Dispatch", required=None, slots=["customer"],
                            params=[], vars=["summary_line"], description="Billing tables and billing emails waiting for dispatch."),
    "dispatch_register": dict(fn=act_dispatch_register, label="Dispatch register", group="Dispatch", required=None,
                              slots=["customer", "period"], params=[], vars=["summary_line"],
                              description="Dispatches posted in the app."),
    "dispatch_help": dict(fn=act_dispatch_help, label="Dispatch how-to", group="Dispatch", required=None, slots=[], params=[],
                          vars=["summary_line"], description="How invoice upload, billing details, pcs matching, tolerance and reversing work."),
    "snapshot_info": dict(fn=act_snapshot_info, label="Snapshot info", group="General", required=None, slots=[], params=[],
                          vars=["date", "files", "summary_line"], description="Files behind the answers."),
    "help": dict(fn=act_help, label="Help", group="General", required=None, slots=[], params=[], vars=["summary_line"], description="Capabilities."),
    "greeting": dict(fn=act_greeting, label="Greeting", group="General", required=None, slots=[], params=[], vars=["summary_line"], description="Small talk."),
}


def action_catalog() -> list[dict]:
    return [dict(id=k, label=v["label"], group=v["group"], description=v["description"], required=v["required"], slots=v["slots"],
                 params=v["params"], vars=v["vars"]) for k, v in ACTIONS.items()]


# =========================================================================== answer
class _SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def _render(template: str, vars_: dict) -> str:
    try:
        return string.Formatter().vformat(template, (), _SafeDict({k: ("—" if v is None else v) for k, v in vars_.items()}))
    except (ValueError, IndexError):
        return template


_REF_WORDS = re.compile(r"\b(it|its|this|that|same|the coil|this coil|that coil|him|them|they|their)\b", re.I)


def ask(q: str, d: str, context: dict | None = None, log: bool = True) -> dict:
    snap = engine.get_snapshot(d)
    q = (q or "").strip()
    if not q:
        return dict(answer="Ask me something like *dispatch of coil L-478*.", blocks=[], suggestions=["help"], intent=None, confidence=0)
    ent, masked = extract_entities(q, snap)
    ctx_used = []
    context = context or {}
    # pronoun follow-up about the coil in context ("its fg", "history of it")
    if context.get("coil") and _REF_WORDS.search(q) and not ({"coil", "coil_candidates", "customer", "party"} & set(ent)):
        ent["coil"] = context["coil"]
        ctx_used.append("coil")
        masked = _REF_WORDS.sub("{coil}", masked, count=1)
    ranking = rank_intents(masked, ent)
    best = ranking[0] if ranking else None
    intent = next((it for it in _compiled_intents() if best and it["id"] == best["id"]), None)
    # a plain "yes" / "no" right after an Excel offer
    if (context or {}).get("offer") and (_YES_RX.match(q) or _NO_RX.match(q)):
        want = "export_excel" if _YES_RX.match(q) else "export_decline"
        intent = next((it for it in _compiled_intents() if it["action"] == want), None) or \
            dict(id=want, name=ACTIONS[want]["label"], action=want, params={}, response="")
        best = dict(id=intent["id"], score=1.0)

    # follow-ups: fill missing slots from context
    context = context or {}
    def fill(slot):
        if slot not in ent and context.get(slot):
            ent[slot] = context[slot]
            ctx_used.append(slot)
    if intent:
        req = ACTIONS[intent["action"]]["required"]
        if req and req not in ent and "coil_candidates" not in ent:
            if context.get(req) and (_REF_WORDS.search(q) or len(tokens(q)) <= 4):
                fill(req)
    # fallbacks when no intent is confident
    if not intent or best["score"] < THRESHOLD:
        fb = None
        if "coil" in ent or "coil_candidates" in ent:
            fb = "coil_overview"
        elif "party" in ent:
            fb = "market_party"
        elif "customer" in ent:
            fb = "customer_overview"
        elif context.get("coil") and _REF_WORDS.search(q) and any(t in tokens(q) for t in ("dispatch", "history", "fg", "wip", "plan", "issue")):
            fill("coil")
            fb = {"dispatch": "coil_dispatch", "history": "coil_history", "fg": "coil_fg", "wip": "coil_processing", "plan": "coil_processing",
                  "issue": "coil_issues"}[next(t for t in tokens(q) if t in ("dispatch", "history", "fg", "wip", "plan", "issue"))]
        if fb:
            intent = next((it for it in _compiled_intents() if it["action"] == fb), None) or dict(id=fb, name=ACTIONS[fb]["label"], action=fb, params={}, response="")
        else:
            res = search.search(snap, q, limit=8)
            if res["results"]:
                out = dict(answer=f"I couldn't match that to a question I know, but I found **{res['total']}** matching coil{'s' if res['total'] != 1 else ''}:",
                           blocks=[dict(type="coils", items=res["results"])], suggestions=["help"], intent=None, confidence=round(best["score"], 2) if best else 0,
                           entities=ent, matched=False)
            else:
                out = dict(answer="Sorry, I didn't understand that yet. Try asking about a coil, a customer, dispatch, stock or aging — or type **help**.",
                           blocks=[], suggestions=["help", "total stock", "show me dispatch of coil L-478"], intent=None,
                           confidence=round(best["score"], 2) if best else 0, entities=ent, matched=False)
            _log(q, d, None, best["score"] if best else 0, False, log)
            return out
    action = ACTIONS[intent["action"]]
    req = action["required"]
    # clarification
    if req == "coil" and "coil" not in ent:
        if ent.get("coil_candidates"):
            cands = ent["coil_candidates"]
            verb = {"coil_dispatch": "dispatch of", "coil_history": "history of", "coil_processing": "processing of", "coil_fg": "fg of",
                    "coil_issues": "issues of"}.get(intent["action"], "status of")
            out = dict(answer=f"I found **{len(cands)} coils** matching *{ent['coil_query']}*. Which one do you mean?",
                       blocks=[dict(type="choices", items=[dict(label=f"{c['id']} · {c['customer']}", query=f"{verb} {c['display']}") for c in cands])],
                       suggestions=[], intent=dict(id=intent["id"], name=intent["name"]), confidence=best["score"], entities=ent, clarify=True)
        else:
            out = dict(answer=f"Which coil should I check for **{intent['name'].lower()}**? Type it the way you say it — e.g. *L478*, *NG 456* or a batch number.",
                       blocks=[], suggestions=[f"{e.replace('{coil}', 'L-478')}" for e in intent["examples"][:1]],
                       intent=dict(id=intent["id"], name=intent["name"]), confidence=best["score"], entities=ent, clarify=True)
        _log(q, d, intent["id"], best["score"], True, log)
        return out
    if req == "party" and "party" not in ent:
        out = dict(answer="Which market party do you mean? Type part of the name, e.g. *Kingston* or *Navratan*.", blocks=[], suggestions=["market summary"],
                   intent=dict(id=intent["id"], name=intent["name"]), confidence=best["score"], entities=ent, clarify=True)
        _log(q, d, intent["id"], best["score"], True, log)
        return out
    ctx = dict(snap=snap, ent=ent, params=intent.get("params") or {}, query=q, context=context)
    res = action["fn"](ctx)
    answer = _render(intent["response"], res["vars"]) if intent.get("response") else res["text"]
    if intent.get("response") and res.get("offer") and "excel" not in intent["response"].lower():
        answer += "\n\nDo you want this as an **Excel sheet**?"
    new_ctx = {k: ent[k] for k in ("coil", "customer", "party", "grade") if k in ent}
    if res.get("offer"):
        new_ctx["offer"] = res["offer"]         # any other answer drops an earlier offer
    out = dict(answer=answer, blocks=res["blocks"], suggestions=res.get("suggestions", []),
               intent=dict(id=intent["id"], name=intent["name"], action=intent["action"]),
               confidence=round(best["score"], 2) if best and best["id"] == intent.get("id") else None,
               entities=ent, context=new_ctx, context_used=ctx_used, matched=True)
    _log(q, d, intent["id"], best["score"] if best else 0, True, log)
    return out


def explain(q: str, d: str, context: dict | None = None) -> dict:
    """Admin test console: full NLU trace + the answer that would be returned."""
    snap = engine.get_snapshot(d)
    ent, masked = extract_entities(q, snap)
    return dict(query=q, masked=masked, tokens=tokens(masked), entities=ent, ranking=rank_intents(masked, ent)[:8], threshold=THRESHOLD,
                response=ask(q, d, context, log=False))


# =========================================================================== log & suggestions
def _log(q, d, intent, score, matched, enabled=True):
    if not enabled:
        return
    try:
        with _lock, LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(ts=datetime.now().isoformat(timespec="seconds"), date=d, q=q, intent=intent,
                                     score=round(score, 3), matched=matched), ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_log(limit: int = 2000) -> list[dict]:
    if not LOG_FILE.exists():
        return []
    lines = LOG_FILE.read_text(encoding="utf-8").splitlines()[-limit:]
    out = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    return out


def stats() -> dict:
    log = read_log()
    hits = Counter(x["intent"] for x in log if x["intent"])
    taught = {" ".join(e.lower().split()) for it in load_intents() for e in it["examples"]}
    un = defaultdict(lambda: dict(count=0, last=None))
    for x in log:
        if not x["matched"]:
            k = " ".join(x["q"].lower().split())
            if k in taught:
                continue
            un[k]["count"] += 1
            un[k]["last"] = x["ts"]
    return dict(total=len(log), matched=sum(1 for x in log if x["matched"]), hits=dict(hits),
                unanswered=sorted(({"q": k, **v} for k, v in un.items()), key=lambda x: x["last"] or "", reverse=True)[:100],
                recent=log[-30:][::-1])


def clear_log() -> None:
    if LOG_FILE.exists():
        LOG_FILE.unlink()


def suggest(q: str, d: str) -> dict:
    """Instant suggestions for the floating bar while the user types."""
    snap = engine.get_snapshot(d)
    q = (q or "").strip()
    out = dict(coils=[], customers=[], parties=[], prompts=[])
    if not q:
        return out
    if len(q) >= 2:
        out["coils"] = [_coil_ref(r) | dict(status=r["status"], stock=r["stock"]) for r in search.search(snap, q, limit=4)["results"] if r["score"] >= 50]
    low = q.lower()
    wstart = re.compile(r"(?<![a-z0-9])" + re.escape(low))
    out["customers"] = [dict(code=c["code"], name=c["name"]) for c in snap["customers"]
                        if wstart.search(c["name"].lower()) or wstart.search(c["code"].lower())][:3] if len(low) >= 2 else []
    m = market_mod.build_market(snap)
    if m and len(low) >= 3:
        out["parties"] = [dict(name=p["name"], stock=p["stock"]) for p in m["parties"] if wstart.search(p["name"].lower())][:3]
    ent, _ = extract_entities(q, snap)
    if ent.get("coil") and not out["coils"]:
        out["coils"] = [dict(ent["coil"])]
    fill = dict(coil="L-478", customer="NG", party="Kingston Alloys", period="this month", number="5", severity="critical", grade="439")
    if ent.get("coil"):
        fill["coil"] = ent["coil"]["id"]
    if ent.get("customer"):
        fill["customer"] = ent["customer"]["name"].split()[0] if ent["customer"]["code"] != "MARKET" else "market"
    if ent.get("party"):
        fill["party"] = ent["party"]["name"].title()
    focus = "coil" if ent.get("coil") else "party" if ent.get("party") else "customer" if ent.get("customer") else None
    words = re.findall(r"[a-z0-9']+", low)
    qt = set(tokens(q))
    last = words[-1] if words and not low.endswith(" ") else ""
    prompts = []
    for it in _compiled_intents():
        for n, e in enumerate(it["examples"]):
            score = 0.0
            if focus:
                if "{" + focus + "}" not in e:
                    continue
                score = 3 - n * 0.1 + it.get("priority", 5) * 0.05
            else:
                if "{" in e and not any(w in e for w in words):
                    continue
                et = set(tokens(e))
                score = len(qt & et) * 1.0
                if last and len(last) >= 2 and any(w.startswith(last) for w in re.findall(r"[a-z]+", e.lower())):
                    score += 0.6
                if e.lower().startswith(low):
                    score += 1.5
                if score <= 0:
                    continue
            ex = re.sub(r"(older than|over|more than) \{number\}", r"\1 90", e)
            for k, v in fill.items():
                ex = ex.replace("{" + k + "}", v)
            prompts.append((score, ex))
    seen, ranked = set(), []
    for _, ex in sorted(prompts, key=lambda x: -x[0]):
        if ex.lower() not in seen:
            seen.add(ex.lower())
            ranked.append(ex)
    out["prompts"] = ranked[:5]
    return out
