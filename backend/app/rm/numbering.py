"""Coil-number scheme inference + next-number generation.

The scheme of a customer (or a Market party) is read from its own coil column:
  * family prefix  – the Navnidhi prefix used in the most recent rows (NG, L, UB, KA …)
  * style          – 'lead'  PREFIX-NUM-BATCH   (NG-1514-H1A0822733)
                     'tail'  BATCH-PREFIX-NUM   (BG26-93-BH-75, 35-383300-M-001)
  * pad            – zero padding seen in the series (L-001 → 3, NG-01 → 2)
  * batch share    – how often the mill batch is appended
  * sub letters    – whether lots are split as M-072-A, M-072-B …
Prefixes that occur across ≥3 customers (the supplier 'N-####' series) are never a family.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from ..coils import parse_coil
from ..utils import norm

RECENT = 30
_BATCH_OK = re.compile(r"^[A-Z0-9][A-Z0-9 ./()\-]*$")


def serial_key(prefix: str | None, num: int | None, suffix: str | None = "") -> str | None:
    if not prefix or num is None:
        return None
    return f"{prefix}-{num}" + (f"-{suffix}" if suffix else "")


def identity(coil_no: str) -> dict:
    p = parse_coil(coil_no)
    return dict(coil_norm=norm(coil_no), serial_key=serial_key(p["prefix"], p["num"], p["suffix"]),
                prefix=p["prefix"], seq_num=p["num"], suffix=p["suffix"] or "",
                batch=p["batch"], batch_norm=p["batch_norm"] or None, ids=p["ids"])


def _num_txt(coil: str, prefix: str, num: int) -> str | None:
    m = re.search(rf"(?:^|[^A-Z]){re.escape(prefix)}\s*-\s*(0*{num})(?![0-9])", coil.upper())
    return m.group(1) if m else None


def global_series(all_rows: dict[str, list[str]]) -> tuple[set[str], dict[str, int]]:
    """(prefixes shared by ≥3 customers, max number per prefix across every customer)."""
    owners: dict[str, set] = defaultdict(set)
    maxima: dict[str, int] = defaultdict(int)
    for cust, coils in all_rows.items():
        for c in coils:
            for pre, num, _suf in parse_coil(c)["ids"]:
                owners[pre].add(cust)
                maxima[pre] = max(maxima[pre], num)
    return {p for p, o in owners.items() if len(o) >= 3}, dict(maxima)


def infer_scheme(coils: list[str], shared: set[str], maxima: dict[str, int]) -> dict | None:
    """Scheme for one sequence owner (customer or party). `coils` in ledger (row) order."""
    parsed = [(c, parse_coil(c)) for c in coils if c]
    fam_rows = []
    for c, p in parsed:
        if p["id"] and p["prefix"] not in shared:
            style = "lead" if c.upper().lstrip("(").startswith(p["prefix"]) else "tail"
            fam_rows.append((c, p, style))
    if not fam_rows:
        return None
    window = fam_rows[-RECENT:]
    latest_prefix = window[-1][1]["prefix"]
    prefix = latest_prefix
    same = [x for x in fam_rows if x[1]["prefix"] == prefix]
    recent = [x for x in window if x[1]["prefix"] == prefix]
    last_two = {s for _, _, s in recent[-2:]}
    style = last_two.pop() if len(last_two) == 1 else Counter(s for _, _, s in recent[-10:]).most_common(1)[0][0]
    padded = [len(t) for c, p, _ in same if (t := _num_txt(c, prefix, p["num"])) and t.startswith("0")]
    pad = max(padded) if padded else 2
    batch_share = round(sum(1 for _, p, _ in recent if p["batch"]) / len(recent), 3)
    subs = sum(1 for _, p, _ in same if p["suffix"])
    last_c, last_p, _ = max(same, key=lambda x: x[1]["num"])
    return dict(prefix=prefix, style=style, pad=pad, batch_share=batch_share,
                uses_sub_letters=subs > 0, sub_letter_rows=subs,
                last_num=max(maxima.get(prefix, 0), last_p["num"]), last_coil=last_c,
                latest_coil=window[-1][0], rows=len(same),
                examples=[c for c, _, _ in recent[-4:]],
                other_prefixes=sorted({p["prefix"] for _, p, _ in fam_rows} - {prefix}))


def compose(prefix: str, num: int, pad: int, style: str, batch: str | None, sub: str | None = None) -> str:
    core = f"{prefix}-{str(num).zfill(pad)}" + (f"-{sub}" if sub else "")
    b = clean_batch(batch)
    if not b:
        return core
    return f"{b}-{core}" if style == "tail" else f"{core}-{b}"


def clean_batch(batch: str | None) -> str:
    b = re.sub(r"\s+", " ", (batch or "").strip().upper())
    return re.sub(r"\s*-\s*", "-", b).strip("-")


def batch_valid(batch: str) -> bool:
    return not batch or bool(_BATCH_OK.match(batch)) and len(batch) <= 48


def suggest_prefix(name: str, taken: set[str]) -> str:
    """Initials-based prefix for a party with no Navnidhi series yet (never collides)."""
    words = [w for w in re.split(r"[^A-Z]+", name.upper()) if w and w not in {"AND", "THE", "PVT", "LTD"}]
    cands = []
    if len(words) >= 2:
        cands += [words[0][0] + words[1][0], words[0][0] + words[1][:2], words[0][:2] + words[1][0]]
    if words:
        cands += [words[0][:2], words[0][:3], words[0][:4]]
    for c in cands:
        if c and c not in taken:
            return c
    base = (words[0][:2] if words else "P")
    i = 2
    while f"{base}{i}" in taken:
        i += 1
    return f"{base}{i}"
