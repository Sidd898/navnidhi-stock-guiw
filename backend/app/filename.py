"""Detect snapshot date, file kind and customer from an uploaded file name."""
from __future__ import annotations

import re
from datetime import date

from .config import CUSTOMERS, FILENAME_STOPWORDS, PROCESSING_TOKENS

_DMY = re.compile(r"(?<!\d)(\d{1,2})[.\-_ /](\d{1,2})[.\-_ /](\d{4}|\d{2})(?!\d)")
_YMD = re.compile(r"(?<!\d)(\d{4})[.\-_ /](\d{1,2})[.\-_ /](\d{1,2})(?!\d)")


def _tokens(s: str) -> list[str]:
    return re.findall(r"[A-Z0-9]+", s.upper())


def detect_date(name: str) -> tuple[date | None, str]:
    for rx, order in ((_YMD, "ymd"), (_DMY, "dmy")):
        m = rx.search(name)
        if not m:
            continue
        a, b, c = (int(x) for x in m.groups())
        y, mth, d = (a, b, c) if order == "ymd" else (c, b, a)
        if y < 100:
            y += 2000
        try:
            return date(y, mth, d), name[:m.start()] + " " + name[m.end():]
        except ValueError:
            continue
    return None, name


def _contains_seq(tokens: list[str], seq: list[str]) -> bool:
    n = len(seq)
    return any(tokens[i:i + n] == seq for i in range(len(tokens) - n + 1))


def match_customer(label: str) -> dict | None:
    toks = _tokens(label)
    joined = "".join(toks)
    for c in CUSTOMERS:
        for alias in c["aliases"]:
            at = _tokens(alias)
            if _contains_seq(toks, at) or (len(alias) > 4 and "".join(at) == joined):
                return c
    return None


def detect(filename: str) -> dict:
    """Return {kind, customer_code, customer_name, date, label, errors}."""
    base = re.sub(r"\.(xlsx|xlsm|xls)$", "", filename, flags=re.I).strip()
    errors: list[str] = []
    d, rest = detect_date(base)
    if d is None:
        errors.append("Could not find a date in the file name (expected e.g. 'NG STOCK 14.11.2026.xlsx').")

    toks = _tokens(rest)
    if any(t in toks for t in PROCESSING_TOKENS):
        return dict(kind="processing", customer_code=None, customer_name="Job Work Processing",
                    date=d.isoformat() if d else None, label=rest.strip(), errors=errors)

    cust = match_customer(rest)
    if cust:
        code, name = cust["code"], cust["name"]
    else:
        clean = [t for t in toks if t not in FILENAME_STOPWORDS]
        if not clean:
            errors.append("Could not detect a customer name in the file name.")
            code = name = None
        else:
            code = " ".join(clean)
            name = code.title()
    return dict(kind="customer", customer_code=code, customer_name=name,
                date=d.isoformat() if d else None, label=rest.strip(), errors=errors)
