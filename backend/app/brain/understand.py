"""What the person meant — the step between speech recognition and the assistant.

Speech engines write the customers' names, grades and coil numbers the way they sound ("love d stock" for LLABDHI stock,
"three oh four" for 304, "n g 1539" for NG-1539) and misspell office words ("summery"). interpret() turns that into the
sentence the assistant should work with and lists every change, so people (and the admin's test window) can see how a
sentence was understood. Admins can teach their own corrections ("heard" → "means"); those are applied first.

Only names and words of this business are changed; everything else stays exactly as it was said.
"""
from __future__ import annotations

import difflib
import json
import re
import threading
import time

from ..config import CUSTOMERS, DATA_DIR
from . import lang as L

FILE = DATA_DIR / "voice_corrections.json"
_lock = threading.Lock()

# how speech engines (Chrome en-IN / hi-IN / mr-IN) commonly write the customers' names
SPOKEN: dict[str, list[str]] = {
    "LLABDHI": ["love d", "love the", "lab d", "lab the", "lab dhi", "lab di", "labdhi", "labdi", "labdy", "lovedy", "lap d",
                "laabdhi", "l abdhi", "la bdhi", "lab dee", "love dee", "love di", "labdi's",
                "लब्धि", "लब्धी", "लाब्धी", "लबधी", "लाबधी", "लब्दी", "लव डी", "लॅब डी"],
    "NG": ["n g", "n.g.", "en g", "en ji", "en gee", "engee", "n ji", "एनजी", "एन जी"],
    "UB": ["u b", "u.b.", "you be", "you b", "yu bi", "u bee", "यूबी", "यू बी"],
    "BHULNI": ["bhulni", "bulni", "bhoolni", "bholni", "phulni", "bull knee", "bul ni", "bhul ni", "bhulani", "भुलनी", "भूलनी", "बुलनी"],
    "NEXUS": ["nexus", "next us", "nexas", "nexes", "nexis", "नेक्सस"],
    "TENNECO": ["tenneco", "tenaco", "teneco", "tanneco", "tenico", "ten echo", "tennico", "टेनेको"],
    "HINDALCO": ["hindalco", "hindalko", "hind alco", "hindal co", "hindal ko", "हिंडाल्को", "हिंदाल्को"],
    "METAL ONE": ["metal one", "metal 1", "metal won", "medal one", "mettle one", "मेटल वन"],
}
# office words: what was written → what was meant
WORDS = {
    "summery": "summary", "sumary": "summary", "summry": "summary", "summari": "summary", "samari": "summary",
    "coal": "coil", "coals": "coils", "coyle": "coil", "coyles": "coils", "koil": "coil", "koils": "coils", "quail": "coil",
    "despatch": "dispatch", "despatched": "dispatched", "dispach": "dispatch", "dispatchs": "dispatches",
    "stok": "stock", "stalk": "stock", "stocks": "stock",
    "chalan": "challan", "chalaan": "challan", "challen": "challan", "chillan": "challan",
    "recieved": "received", "recived": "received", "invoce": "invoice", "invoise": "invoice",
    "ageing": "aging", "agin": "aging", "pendings": "pending",
    "thikness": "thickness", "thickeness": "thickness", "widht": "width",
    "statment": "statement", "regester": "register", "registor": "register",
    "scarp": "scrap", "scrapp": "scrap", "mismatched": "mismatch",
}
PHRASES = {   # several words → one term (letters said one by one, split words)
    "r m": "RM", "are m": "RM", "aar em": "RM", "आर एम": "RM", "आरएम": "RM",
    "f g": "FG", "ef g": "FG", "ef gee": "FG", "एफ जी": "FG", "एफजी": "FG",
    "w i p": "WIP", "डब्ल्यू आई पी": "WIP",
    "m t": "MT", "metric tonne": "MT", "metric tonnes": "MT",
    "miss match": "mismatch", "mis match": "mismatch", "name miss match": "name mismatch",
    "finish good": "finished goods", "finish goods": "finished goods", "finished good": "finished goods",
    "raw materials": "raw material", "work orders": "work orders",
}
GRADES = {"201", "202", "301", "304", "309", "310", "316", "317", "321", "409", "410", "420", "430", "436", "439", "441", "904"}
# a customer name that only sounds similar is used only when the sentence is about stock / a customer
_CTX_BEFORE = {"of", "for", "from", "in", "to", "customer", "party", "at", "with", "about", "show", "check", "open",
               "की", "का", "के", "चा", "ची", "चे", "मध्ये", "मधील", "ला"}
_CTX_AFTER = {"stock", "coil", "coils", "customer", "fg", "rm", "wip", "dispatch", "dispatches", "summary", "report",
              "statement", "entry", "ledger", "aging", "balance", "invoice", "invoices", "scrap", "pending", "order",
              "orders", "material", "file", "sheet", "ka", "ki", "ke", "का", "की", "के", "चा", "ची", "चे", "चं", "मध्ये",
              "स्टॉक", "कॉइल", "माल"}
# everyday words a sound-alike match must never replace on their own
_COMMON = set("""loved lived love live lobbed label able table level novel nexus? tunic tonic tannic tenet
hindu hinder under bundle bottle bubble double noble mobile metal medal market""".replace("?", "").split())

_STOP = set("""the a an of to me is in and for on at my i you it this that show what how give tell are was be by with all
any some from stock coils coil please can will do did does we our your his her its they them there here which who whom
whose when where why get let need want not no yes ok okay so but or if then than too very just only also more most""".split())

_cache: dict = {}


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^\w\u0900-\u097F' ]+", " ", (s or "").lower()).split())


def _skel(s: str) -> str:
    """Sound skeleton: consonant classes only ('love d' and 'labdhi' → 'lbd')."""
    s = re.sub(r"[^a-z]", "", (s or "").lower())
    for a, b in (("ph", "f"), ("bh", "b"), ("dh", "d"), ("th", "d"), ("kh", "k"), ("gh", "g"), ("ch", "c"), ("sh", "s"),
                 ("ck", "k"), ("q", "k"), ("x", "ks")):
        s = s.replace(a, b)
    s = s.translate(str.maketrans({"w": "b", "v": "b", "p": "b", "t": "d", "z": "s", "c": "k", "g": "k"}))
    head, rest = s[:1], re.sub(r"[aeiouyh]", "", s[1:])
    if head in "aeiouyh":
        head = ""
    return re.sub(r"(.)\1+", r"\1", head + rest)


def corrections() -> list[dict]:
    try:
        v = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else []
        return [x for x in v if isinstance(x, dict) and x.get("heard") and x.get("means")]
    except (OSError, json.JSONDecodeError):
        return []


def save_corrections(items: list[dict]) -> list[dict]:
    out, seen = [], set()
    for x in items or []:
        h, m = " ".join(str(x.get("heard") or "").split())[:80], " ".join(str(x.get("means") or "").split())[:80]
        if h and m and h.lower() not in seen and h.lower() != m.lower():
            seen.add(h.lower())
            out.append(dict(heard=h, means=m))
    with _lock:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(out[:300], indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(FILE)
    _cache.clear()
    return out


def _vocab(d: str | None) -> dict:
    key = (d, int(time.time() // 120))
    if key in _cache:
        return _cache[key]
    names: dict[str, str] = {}          # spoken / written form (normalised) → customer code
    skels: list[tuple[str, str]] = []   # sound skeleton → code
    for c in CUSTOMERS:
        code = c["code"]
        for n in {code, c.get("name") or "", *(c.get("aliases") or []), *(c.get("proc_names") or [])}:
            if n and len(n) >= 2:
                names[_norm(n)] = code
        for n in {code, c.get("name") or ""}:
            first = (n or "").split()[0] if n else ""
            if len(_skel(first)) >= 3 and code not in ("MARKET",):
                skels.append((_skel(first), code))
    for code, forms in SPOKEN.items():
        for f in forms:
            names.setdefault(_norm(f), code)
    parties, prefixes = [], {"L"}
    try:
        if d:
            from .. import engine
            snap = engine.get_snapshot(d)
            parties = sorted({str(x.get("name") or "").strip() for x in (snap["details"].get("MARKET", {}).get("subcustomers") or [])
                              if len(str(x.get("name") or "").strip()) >= 5})
            coils = set()
            for code, det in snap["details"].items():
                for x in det.get("coils") or []:
                    m = re.match(r"([A-Z]+)-(\d+)", str(x.get("coil") or ""))
                    if m:
                        prefixes.add(m.group(1))
                        coils.add(f"{m.group(1)}-{m.group(2)}")
            prefixes |= {c["code"] for c in CUSTOMERS if " " not in c["code"]}
            out = dict(names=names, skels=skels, parties=parties, prefixes=prefixes, coils=coils)
            _cache.clear()
            _cache[key] = out
            return out
    except Exception:  # noqa: BLE001 — understanding works without a snapshot too
        pass
    out = dict(names=names, skels=skels, parties=parties, prefixes=prefixes | {c["code"] for c in CUSTOMERS if " " not in c["code"]},
               coils=None)
    _cache.clear()
    _cache[key] = out
    return out


_PUNCT_L = re.compile(r"^[^\w\u0900-\u097F]+")
_PUNCT_R = re.compile(r"[^\w\u0900-\u097F]+$")


def _core(tok: str) -> str:
    return _PUNCT_R.sub("", _PUNCT_L.sub("", tok)).lower()


_NUMW = {"zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"}


def _oh_zero(t: str) -> str:
    """'three oh four' → 'three zero four' (only 'oh' between two digits)."""
    w = t.split()
    isnum = lambda x: x.lower() in _NUMW or x.isdigit()  # noqa: E731
    return " ".join("zero" if x.lower() in ("oh", "o") and 0 < k < len(w) - 1 and isnum(w[k - 1]) and isnum(w[k + 1]) else x
                    for k, x in enumerate(w))


def interpret(text: str, d: str | None = None) -> dict:
    """→ {heard, understood, changes:[{from, to, kind}], changed}"""
    heard = " ".join(str(text or "").split())
    if not heard:
        return dict(heard="", understood="", changes=[], changed=False)
    v = _vocab(d)
    changes: list[dict] = []
    t = heard

    # 1. corrections taught by the admin (exact phrases, applied first)
    for c in sorted(corrections(), key=lambda x: -len(x["heard"])):
        rx = re.compile(r"(?<![\w\u0900-\u097F])" + re.escape(c["heard"]) + r"(?![\w\u0900-\u097F])", re.I)
        if rx.search(t):
            t = rx.sub(c["means"], t)
            changes.append({"from": c["heard"], "to": c["means"], "kind": "taught"})

    # 3. names and office words, word by word (longest phrase first)
    toks = t.split()
    cores = [_core(x) for x in toks]
    out: list[str] = []
    i = 0
    while i < len(toks):
        hit = None
        for n in (3, 2, 1):
            if i + n > len(toks):
                continue
            phrase = " ".join(cores[i:i + n]).strip()
            if not phrase:
                continue
            raw = " ".join(toks[i:i + n])
            before = cores[i - 1] if i else ""
            after = cores[i + n] if i + n < len(cores) else ""
            in_ctx = before in _CTX_BEFORE or after in _CTX_AFTER
            code = v["names"].get(phrase)
            if code:
                exact = phrase == _norm(code) or any(phrase == _norm(c.get("name") or "") for c in CUSTOMERS if c["code"] == code)
                risky = any(w in _COMMON or len(w) == 1 for w in phrase.split()) and not exact
                if risky and not in_ctx:
                    continue
                hit = (n, code, "customer" if not exact else None)
                break
            if phrase in PHRASES and n > 1:
                hit = (n, PHRASES[phrase], "term")
                break
            if n == 1 and phrase in WORDS:
                hit = (1, WORDS[phrase], "spelling")
                break
            # a market party said slightly differently
            if v["parties"] and len(phrase) >= 6:
                flat = phrase.replace(" ", "")
                for p in v["parties"]:
                    pw = p.split()
                    if abs(len(pw) - n) > 1:
                        continue
                    pf = p.lower().replace(" ", "")
                    if pf == flat:
                        hit = (n, p, None)
                        break
                    if flat[0] == pf[0] and difflib.SequenceMatcher(None, flat, pf).ratio() >= 0.86:
                        hit = (n, p, "party")
                        break
                if hit:
                    break
            # a customer name that sounds alike ("love d" → LLABDHI) — only when the sentence is about stock / a customer
            words = phrase.split()
            if n <= 2 and in_ctx and not re.search(r"\d", phrase) and not any(w in _COMMON or w in _STOP for w in words) \
                    and not (n == 1 and len(phrase) < 4):
                sk = _skel(phrase)
                if len(sk) >= 3:
                    m = next((code for s_, code in v["skels"] if s_ == sk), None)
                    if m:
                        hit = (n, m, "customer")
                        break
        if hit:
            n, to, kind = hit
            raw = " ".join(toks[i:i + n])
            lead = _PUNCT_L.match(toks[i])
            trail = _PUNCT_R.search(toks[i + n - 1])
            out.append((lead.group(0) if lead else "") + to + (trail.group(0) if trail else ""))
            if kind and _core(raw) != to.lower():
                changes.append({"from": raw, "to": to, "kind": kind})
            i += n
            continue
        out.append(toks[i])
        i += 1
    t = " ".join(out)

    # 2. spoken numbers → digits ("three oh four", "zero point five", Devanagari digits) — names found above are kept
    keep: list[str] = []

    def _hold(m):
        keep.append(m.group(0))
        return f"\u2063{len(keep) - 1}\u2063"
    names_rx = sorted({c["to"] for c in changes if c["kind"] in ("customer", "party", "taught")} | {c["code"] for c in CUSTOMERS},
                      key=len, reverse=True)
    held = re.sub(r"(?<![\w\u0900-\u097F])(?:" + "|".join(re.escape(x) for x in names_rx) + r")(?![\w\u0900-\u097F])", _hold, t) \
        if names_rx else t
    t2 = L.normalize(_oh_zero(held))
    t2 = re.sub(r"(\d)\s+\.\s*(\d)", r"\1.\2", t2)
    if t2 != held:
        a, b = held.split(), t2.split()
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [x.lower() for x in a], [x.lower() for x in b]).get_opcodes():
            if op != "equal" and re.search(r"\d", " ".join(b[j1:j2])):
                changes.append({"from": re.sub("\u2063(\\d+)\u2063", lambda m: keep[int(m.group(1))], " ".join(a[i1:i2])),
                                "to": " ".join(b[j1:j2]), "kind": "number"})
    t = re.sub("\u2063(\\d+)\u2063", lambda m: keep[int(m.group(1))], t2)

    # 4. grades: "3 0 4" → 304, "304 l" → 304L
    def _grade(m):
        g = m.group(0).replace(" ", "")
        return g if g[:3] in GRADES else m.group(0)
    t3 = re.sub(r"\b\d \d \d\b", _grade, t)
    t3 = re.sub(r"\b(" + "|".join(GRADES) + r")\s+(l|ln|h|ti)\b", lambda m: m.group(1) + m.group(2).upper(), t3, flags=re.I)
    if t3 != t:
        for a, b in zip(re.findall(r"\b\d \d \d\b|\b\d{3}\s+(?:l|ln|h|ti)\b", t, re.I), re.findall(r"\b\d{3}(?:L|LN|H|TI)?\b", t3)):
            if a != b:
                changes.append({"from": a, "to": b, "kind": "grade"})
        t = t3

    # 5. coil numbers: "NG 1539" → NG-1539 (only when that coil exists)
    def _coil(m):
        pre, num = m.group(1).upper(), m.group(2)
        cand = f"{pre}-{num}"
        if pre in v["prefixes"] and (v["coils"] is None or cand in v["coils"]):
            changes.append({"from": m.group(0), "to": cand, "kind": "coil"})
            return cand
        return m.group(0)
    t = re.sub(r"(?<![\w-])([A-Za-z]{1,8})\s+(\d{2,5})(?![\w.-]|\s*(?:mt|kg|mm|days?|coils?|pcs|nos|%))", _coil, t)

    # "three oh four" → "3 0 4" → "304": show it as one change
    merged: list[dict] = []
    for c in changes:
        prev = next((p for p in merged if p["to"] == c["from"]), None)
        if prev:
            prev.update(to=c["to"], kind=c["kind"])
        else:
            merged.append(dict(c))
    changes = merged
    if t and t[0].islower() and t[0].isascii():
        t = t[0].upper() + t[1:]
    return dict(heard=heard, understood=t, changes=changes, changed=_norm(t) != _norm(heard))
