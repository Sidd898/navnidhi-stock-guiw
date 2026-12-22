"""Coil number normalisation & matching keys.

Examples seen in the data
  NG-1509-H1A0822735          -> P:NG-1509
  L-591-XY260700101257-02-01  -> P:L-591
  UB-222-(SK2606101R1217-02)  -> P:UB-222 , B:SK2606101R121702
  SK2606101R1217-02-N-6812    -> B:SK2606101R121702N6812  (matches the body above by prefix)
  BG26-93-BH-75               -> P:BH-75
  M-072-I                     -> P:M-72-I
  NEXUS-09-(NG-320-E0105403)  -> P:NEXUS-9
"""
from __future__ import annotations

import re

from .utils import norm, text

_PREFIX = re.compile(r"^\(?([A-Z]{1,8})-0*(\d{1,5})(?:-([A-Z]))?(?=$|-|\()")
_TAIL = re.compile(r"-([A-Z]{2,8})-0*(\d{1,5})$")
_STRIP_PREFIX = re.compile(r"^\(?[A-Z]{1,8}-\d{1,5}-?")


def coil_keys(raw) -> list[str]:
    """Ordered list of keys, strongest first."""
    s = text(raw).upper().replace(" ", "")
    if not s:
        return []
    keys: list[str] = []
    m = _PREFIX.match(s)
    if m:
        k = f"P:{m.group(1)}-{int(m.group(2))}"
        if m.group(3):
            k += f"-{m.group(3)}"
        keys.append(k)
    t = _TAIL.search(s)
    if t and not m:
        keys.append(f"P:{t.group(1)}-{int(t.group(2))}")
    body = norm(_STRIP_PREFIX.sub("", s))
    if len(body) >= 8:
        keys.append("B:" + body)
    keys.append("F:" + norm(s))
    return keys


class CoilIndex:
    """Key -> list of (owner, idx). Supports body-prefix fallback matching."""

    def __init__(self):
        self.map: dict[str, list[tuple[str, int]]] = {}
        self.bodies: list[tuple[str, tuple[str, int]]] = []

    def add(self, raw, owner: str, idx: int):
        for k in coil_keys(raw):
            lst = self.map.setdefault(k, [])
            if (owner, idx) not in lst:
                lst.append((owner, idx))
            if k.startswith("B:"):
                self.bodies.append((k[2:], (owner, idx)))

    def lookup(self, raw) -> list[tuple[str, int]]:
        keys = coil_keys(raw)
        for k in keys:
            if k in self.map:
                return self.map[k]
        # fallback: mill-batch body is a prefix of / prefixed by a known body
        for k in keys:
            if k.startswith("B:") and len(k) > 12:
                b = k[2:]
                hits = [ref for body, ref in self.bodies
                        if len(body) >= 10 and (body.startswith(b) or b.startswith(body))]
                if hits:
                    return list(dict.fromkeys(hits))
        return []


# --------------------------------------------------------------------------- universal coil identity
_TOKEN = re.compile(r"[A-Z0-9]+")
_LETTERS = re.compile(r"^[A-Z]{1,8}$")
_NUM = re.compile(r"^(\d{1,5})([A-Z]?)$")


def _fmt_id(prefix: str, num: int, suffix: str, width: int) -> str:
    out = f"{prefix}-{str(num).zfill(width)}"
    return f"{out}-{suffix}" if suffix else out


def parse_coil(raw) -> dict:
    """Split a coil number into Navnidhi coil id(s) and the mill batch number.

    'L-478-XY260700101257-02'     -> id L-478,   batch XY260700101257-02
    'XY260323900334-02-L-490'     -> id L-490,   batch XY260323900334-02
    '35-615009-M-029'             -> id M-029,   batch 35-615009
    'UB-209-(N-6847)'             -> id UB-209,  batch (N-6847)  (also id N-6847)
    'NG-14A' / 'M-066-E'          -> id NG-14-A / M-066-E
    """
    s = text(raw).upper()
    toks = [(m.group(), m.start(), m.end()) for m in _TOKEN.finditer(s)]
    ids: list[dict] = []
    i = 0
    while i < len(toks) - 1:
        t, nxt = toks[i], toks[i + 1]
        m = _NUM.match(nxt[0])
        if _LETTERS.match(t[0]) and m and s[t[2]:nxt[1]].strip() in ("-", "", "_", "/"):
            suffix, end, j = m.group(2), nxt[2], i + 2
            if not suffix and j < len(toks) and len(toks[j][0]) == 1 and toks[j][0].isalpha() \
                    and s[nxt[2]:toks[j][1]].strip() == "-" and (j == len(toks) - 1 or not toks[j + 1][0].isalpha()):
                suffix, end, j = toks[j][0], toks[j][2], j + 1
            num_txt = m.group(1)
            prefix, start, first = t[0], t[1], i == 0
            if i > 0 and all(x[0].isalpha() for x in toks[:i]) and not s[:t[1]].strip(" ").count("-"):
                prefix, start, first = " ".join(x[0] for x in toks[:i + 1]), 0, True   # 'FAMOUS PIPE-01'
            ids.append(dict(prefix=prefix, num=int(num_txt), suffix=suffix, width=len(num_txt),
                            start=start, end=end, first=first))
            i = j
            continue
        i += 1
    primary = next((x for x in ids if x["first"]), ids[-1] if ids else None)
    if primary:
        batch = (s[:primary["start"]] + " " + s[primary["end"]:]).replace("\n", " ")
        batch = re.sub(r"^[\s\-_/]+|[\s\-_/]+$", "", batch)
        batch = re.sub(r"\s*-\s*", "-", batch).strip()
        if batch.startswith("(") and batch.endswith(")") and batch.count("(") == 1:
            batch = batch[1:-1]
        cid = _fmt_id(primary["prefix"], primary["num"], primary["suffix"], max(primary["width"], 2))
    else:
        batch, cid = re.sub(r"\s+", " ", s).strip(), None
    return dict(
        id=cid,
        prefix=primary["prefix"] if primary else None,
        num=primary["num"] if primary else None,
        suffix=primary["suffix"] if primary else "",
        ids=[(x["prefix"], x["num"], x["suffix"]) for x in ids],
        batch=batch or None,
        batch_norm=norm(batch),
        norm=norm(s),
        display=f"{cid}-{batch}" if cid and batch else (cid or re.sub(r"\s+", " ", s).strip()),
    )
