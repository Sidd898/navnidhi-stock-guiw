"""Small value-normalisation helpers shared by parsers and engine."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

_DATE_TXT = re.compile(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})")


def norm(value) -> str:
    """Upper-case alphanumerics only – used for header & name comparison."""
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def to_num(value) -> float:
    if value is None or value == "":
        return 0.0
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return 0.0


def is_num(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    try:
        float(str(value).replace(",", "").strip())
        return True
    except (ValueError, TypeError):
        return False


def to_date(value) -> date | None:
    """Parse datetime / 'dd.mm.yyyy' / 'dd-mm-yyyy' / Excel serial into a date."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and 20000 < value < 80000:
        return (datetime(1899, 12, 30) + timedelta(days=float(value))).date()
    m = _DATE_TXT.search(str(value))
    if m:
        d, mth, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        try:
            return date(y, mth, d)
        except ValueError:
            return None
    return None


def iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def r3(x: float) -> float:
    return round(float(x or 0.0), 3)
