"""Read workbook styles (number formats, fonts, fills, alignment, borders) and format cell values like Excel."""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta

from lxml import etree

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
EPOCH = datetime(1899, 12, 30)

BUILTIN_FORMATS = {
    0: "General", 1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%", 11: "0.00E+00",
    12: "# ?/?", 13: "# ??/??", 14: "dd-mm-yyyy", 15: "d-mmm-yy", 16: "d-mmm", 17: "mmm-yy", 18: "h:mm AM/PM",
    19: "h:mm:ss AM/PM", 20: "h:mm", 21: "h:mm:ss", 22: "dd-mm-yyyy h:mm", 37: "#,##0 ;(#,##0)",
    38: "#,##0 ;[Red](#,##0)", 39: "#,##0.00;(#,##0.00)", 40: "#,##0.00;[Red](#,##0.00)", 45: "mm:ss",
    46: "[h]:mm:ss", 47: "mmss.0", 48: "##0.0E+0", 49: "@",
}
INDEXED = ["000000", "FFFFFF", "FF0000", "00FF00", "0000FF", "FFFF00", "FF00FF", "00FFFF", "000000", "FFFFFF", "FF0000",
           "00FF00", "0000FF", "FFFF00", "FF00FF", "00FFFF", "800000", "008000", "000080", "808000", "800080", "008080",
           "C0C0C0", "808080", "9999FF", "993366", "FFFFCC", "CCFFFF", "660066", "FF8080", "0066CC", "CCCCFF", "000080",
           "FF00FF", "FFFF00", "00FFFF", "800080", "800000", "008080", "0000FF", "00CCFF", "CCFFFF", "CCFFCC", "FFFF99",
           "99CCFF", "FF99CC", "CC99FF", "FFCC99", "3366FF", "33CCCC", "99CC00", "FFCC00", "FF9900", "FF6600", "666699",
           "969696", "003366", "339966", "003300", "333300", "993300", "993366", "333399", "333333"]
THEME_DEFAULT = ["FFFFFF", "000000", "E7E6E6", "44546A", "4472C4", "ED7D31", "A5A5A5", "FFC000", "5B9BD5", "70AD47",
                 "0563C1", "954F72"]


def _tint(hex6: str, tint: float) -> str:
    r, g, b = (int(hex6[i:i + 2], 16) for i in (0, 2, 4))
    if tint < 0:
        f = 1 + tint
        r, g, b = (round(x * f) for x in (r, g, b))
    else:
        r, g, b = (round(x + (255 - x) * tint) for x in (r, g, b))
    return f"{r:02X}{g:02X}{b:02X}"


def theme_colors(theme_xml: bytes | None) -> list[str]:
    if not theme_xml:
        return THEME_DEFAULT
    try:
        root = etree.fromstring(theme_xml)
        scheme = root.find(f".//{NS_A}clrScheme")
        cols = []
        for el in scheme:
            ch = el[0]
            cols.append((ch.get("lastClr") or ch.get("val") or "000000")[-6:])
        # theme index order in cell colours: lt1, dk1, lt2, dk2, accent1..6, hlink, folHlink
        if len(cols) >= 4:
            cols[0], cols[1], cols[2], cols[3] = cols[1], cols[0], cols[3], cols[2]
        return cols + THEME_DEFAULT[len(cols):]
    except Exception:  # noqa: BLE001
        return THEME_DEFAULT


def _color(el, theme: list[str]) -> str | None:
    if el is None:
        return None
    if el.get("rgb"):
        rgb = el.get("rgb")[-6:]
    elif el.get("theme") is not None:
        i = int(el.get("theme"))
        rgb = theme[i] if i < len(theme) else None
    elif el.get("indexed") is not None:
        i = int(el.get("indexed"))
        if i in (64, 65):           # system foreground / background
            return None
        rgb = INDEXED[i] if i < len(INDEXED) else None
    else:
        return None
    if rgb and el.get("tint"):
        rgb = _tint(rgb, float(el.get("tint")))
    return f"#{rgb}" if rgb else None


def read_styles(styles_xml: bytes | None, theme_xml: bytes | None) -> list[dict]:
    """One dict per cellXfs entry: fmt (format code), b, i, u, color, bg, align, valign, wrap, border flags."""
    if not styles_xml:
        return [dict(fmt="General")]
    theme = theme_colors(theme_xml)
    root = etree.fromstring(styles_xml)
    fmts = dict(BUILTIN_FORMATS)
    nf = root.find(NS + "numFmts")
    for n in (nf if nf is not None else []):
        fmts[int(n.get("numFmtId"))] = n.get("formatCode")
    fonts = []
    for f in (root.find(NS + "fonts") if root.find(NS + "fonts") is not None else []):
        fonts.append(dict(b=f.find(NS + "b") is not None and f.find(NS + "b").get("val") not in ("0", "false"),
                          i=f.find(NS + "i") is not None and f.find(NS + "i").get("val") not in ("0", "false"),
                          u=f.find(NS + "u") is not None,
                          color=_color(f.find(NS + "color"), theme),
                          size=float(f.find(NS + "sz").get("val")) if f.find(NS + "sz") is not None else None))
    fills = []
    for f in (root.find(NS + "fills") if root.find(NS + "fills") is not None else []):
        p = f.find(NS + "patternFill")
        bg = None
        if p is not None and p.get("patternType") not in (None, "none"):
            bg = _color(p.find(NS + "fgColor"), theme) or _color(p.find(NS + "bgColor"), theme)
        fills.append(bg)
    borders = []
    for b in (root.find(NS + "borders") if root.find(NS + "borders") is not None else []):
        borders.append({side: (b.find(NS + side) is not None and b.find(NS + side).get("style") is not None)
                        for side in ("left", "right", "top", "bottom")})
    out = []
    xfs = root.find(NS + "cellXfs")
    for x in (xfs if xfs is not None else []):
        fid = int(x.get("numFmtId") or 0)
        font = fonts[int(x.get("fontId") or 0)] if fonts else {}
        al = x.find(NS + "alignment")
        bd = borders[int(x.get("borderId") or 0)] if borders else {}
        out.append(dict(fmt=fmts.get(fid, "General"), date=is_date_format(fmts.get(fid, "General"), fid),
                        b=font.get("b", False), i=font.get("i", False), u=font.get("u", False),
                        color=font.get("color") if font.get("color") not in ("#000000",) else None,
                        bg=fills[int(x.get("fillId") or 0)] if fills else None,
                        align=al.get("horizontal") if al is not None else None,
                        wrap=al is not None and al.get("wrapText") in ("1", "true"),
                        border=any(bd.values()) if bd else False))
    return out or [dict(fmt="General")]


_DATE_TOKENS = re.compile(r"(?<![A-Za-z])(yy|yyyy|m{1,5}|d{1,4}|h{1,2}|s{1,2})(?![A-Za-z])", re.I)


def is_date_format(code: str, fid: int | None = None) -> bool:
    if fid is not None and (14 <= fid <= 22 or 45 <= fid <= 47 or 27 <= fid <= 36 or 50 <= fid <= 58):
        return True
    if not code or code == "General":
        return False
    c = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", code.split(";")[0])
    return bool(re.search(r"[dy]", c, re.I)) or bool(re.search(r"(?<![0#?])m", c) and re.search(r"[hs:]", c))


def serial_to_date(v: float) -> datetime | None:
    try:
        if v < 0 or v > 2958465:
            return None
        return EPOCH + timedelta(days=float(v))
    except (OverflowError, ValueError):
        return None


def date_to_serial(d: date | datetime) -> float:
    if isinstance(d, datetime):
        return (d - EPOCH).total_seconds() / 86400
    return float((d - EPOCH.date()).days)


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _fmt_date(dt: datetime, code: str) -> str:
    c = re.sub(r"\[[^\]]*\]", "", code.split(";")[0])
    c = c.replace("\\", "")
    has_time = bool(re.search(r"[hs]", re.sub(r'"[^"]*"', "", c), re.I))
    out, i, last = [], 0, None
    lower = c.lower()
    ampm = "am/pm" in lower or "a/p" in lower
    while i < len(c):
        ch = c[i]
        if ch == '"':
            j = c.find('"', i + 1)
            j = len(c) if j < 0 else j
            out.append(c[i + 1:j])
            i = j + 1
            continue
        m = re.match(r"(yyyy|yy|mmmm|mmm|mm|m|dddd|ddd|dd|d|hh|h|ss|s|am/pm|a/p)", lower[i:])
        if m:
            tok = m.group(1)
            if tok == "yyyy":
                out.append(f"{dt.year:04d}")
            elif tok == "yy":
                out.append(f"{dt.year % 100:02d}")
            elif tok in ("mm", "m") and (last in ("h", "hh") or lower[i + len(tok):i + len(tok) + 1] == ":"
                                          or (has_time and re.match(r"\W*s", lower[i + len(tok):]))):
                out.append(f"{dt.minute:02d}" if tok == "mm" else str(dt.minute))
            elif tok == "mmmm":
                out.append(dt.strftime("%B"))
            elif tok == "mmm":
                out.append(MONTHS[dt.month - 1])
            elif tok == "mm":
                out.append(f"{dt.month:02d}")
            elif tok == "m":
                out.append(str(dt.month))
            elif tok == "dddd":
                out.append(dt.strftime("%A"))
            elif tok == "ddd":
                out.append(dt.strftime("%a"))
            elif tok == "dd":
                out.append(f"{dt.day:02d}")
            elif tok == "d":
                out.append(str(dt.day))
            elif tok in ("hh", "h"):
                h = dt.hour % 12 or 12 if ampm else dt.hour
                out.append(f"{h:02d}" if tok == "hh" else str(h))
            elif tok in ("ss", "s"):
                out.append(f"{dt.second:02d}" if tok == "ss" else str(dt.second))
            elif tok in ("am/pm", "a/p"):
                out.append("AM" if dt.hour < 12 else "PM")
            last = tok
            i += len(tok)
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _fmt_number(v: float, code: str) -> str:
    secs = code.split(";")
    sec = secs[0]
    if v < 0 and len(secs) > 1:
        sec, v = secs[1], -v
    elif v == 0 and len(secs) > 2:
        sec = secs[2]
    lit = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]|_.|\*.', "", sec)
    if "@" in lit and not re.search(r"[0#?]", lit):
        return _general(v)
    pct = "%" in lit
    if pct:
        v *= 100
    m = re.search(r"\.([0#?]+)", lit)
    dec = len(m.group(1)) if m else 0
    opt = len(re.findall(r"#", m.group(1))) if m else 0
    if "E+" in lit.upper():
        return f"{v:.{dec}E}"
    s = f"{abs(v):,.{dec}f}" if "," in lit.split(".")[0] else f"{abs(v):.{dec}f}"
    if opt and "." in s:
        while opt and s.endswith("0"):
            s, opt = s[:-1], opt - 1
        s = s.rstrip(".")
    sign = "-" if v < 0 else ""
    prefix = re.match(r'^(?:"([^"]*)"|\\(.))', sec)
    pre = (prefix.group(1) or prefix.group(2)) if prefix else ""
    if "(" in lit and ")" in lit and len(secs) > 1 and sec is secs[1]:
        return f"({s})"
    return f"{pre}{sign}{s}{'%' if pct else ''}"


def _general(v: float) -> str:
    if float(v).is_integer() and abs(v) < 1e15:
        return str(int(v))
    s = f"{v:.10g}"
    if "e" in s:
        return f"{v:.4E}"
    return s


def display(value, style: dict | None) -> str:
    """Text Excel would show for a stored value."""
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, str):
        return value
    code = (style or {}).get("fmt") or "General"
    if (style or {}).get("date"):
        dt = serial_to_date(value)
        if dt:
            return _fmt_date(dt, code if code != "General" else "dd-mm-yyyy")
    if code in ("General", "@") or not code:
        return _general(value)
    try:
        if math.isfinite(value):
            return _fmt_number(value, code)
    except Exception:  # noqa: BLE001
        pass
    return _general(value)


_DATE_IN = [(re.compile(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{4}|\d{2})$"), "dmy"),
            (re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$"), "ymd"),
            (re.compile(r"^(\d{1,2})[ -]([A-Za-z]{3})[A-Za-z]*[ -](\d{4}|\d{2})$"), "dMy")]


def parse_date_input(text: str) -> date | None:
    t = text.strip()
    for rx, kind in _DATE_IN:
        m = rx.match(t)
        if not m:
            continue
        try:
            if kind == "dmy":
                d, mth, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            elif kind == "ymd":
                y, mth, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:
                d, y = int(m.group(1)), int(m.group(3))
                mth = [x.lower() for x in MONTHS].index(m.group(2).lower()) + 1
            if y < 100:
                y += 2000
            return date(y, mth, d)
        except (ValueError, IndexError):
            return None
    return None


def css(style: dict) -> dict:
    """Compact style for the grid (only what differs from plain)."""
    out = {}
    for k in ("b", "i", "u", "wrap", "border"):
        if style.get(k):
            out[k] = 1
    for k in ("color", "bg", "align"):
        if style.get(k):
            out[k] = style[k]
    if style.get("date"):
        out["date"] = 1
    return out
