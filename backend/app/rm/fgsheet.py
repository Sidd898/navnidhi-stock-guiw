"""Shared helpers for the FG and Dispatch modules: FG-sheet layout, fast row reading, coil / width matching,
invoice numbering and opening a customer's RM + FG sheets together.

What the real files do (studied on the 14.11.2026 stock files, the processing file and BILLING DETAILS.xlsx):

* every customer workbook has an FG sheet ('NG-FG', 'UB-FG', 'LLABDHI FG', 'FG' …) with the header
  PROCESS DATE | TODAY | AGING | COIL NO. | Grade | Thick | Width | Length | Nos | QTY | Cus | … ;
  the columns after Cus differ: NG has PROCESS, Dispatch Date, Dispatch Invoice No., REMARKS, PACKING CONDITION;
  LLABDHI / NEXUS have DISPATCH DATE, Dispatch Invoice No., PACKING CONDITION, REMARKS; UB / BHULNI / MARKET …
  only the dispatch date and invoice.  The layout is therefore read from each sheet's own header.
* the dispatch date is a real date in NG ('n' cells with a date style) and text 'dd.mm.yyyy' everywhere else;
  the invoice is 'NS/JW/26-27/507' (older ones zero-padded 'NS/JW/26-27/0169').
"""
from __future__ import annotations

import re
import zipfile
from datetime import date, timedelta

from lxml import etree
from openpyxl.utils import get_column_letter

from ..utils import norm
from . import workbook as wbk
from .numbering import identity

TOL = 0.0005
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
FG_HEADERS = dict(
    process_date=r"PROCESS\s*DATE", today=r"\+?TODAY", aging=r"AGING", coil=r"COIL\s*NO\.?", grade=r"GRADE",
    thick=r"THICK(NESS)?", width=r"WIDTH", length=r"LENGTH", nos=r"NOS\.?|PCS", qty=r"QTY\.?",
    cus=r"CUS(TOMER)?(\s*NAME)?", process=r"PROCESS(ING)?(\s*CONDITION)?", disp_date=r"DISPATCH\s*DATE",
    invoice=r"(DISPATCH\s*)?INVOICE\s*NO\.?", remarks=r"REMARKS?", packing=r"PACKING\s*CONDITION",
)


# =========================================================================== small value helpers
def r3(x) -> float:
    return round(float(x or 0), 3)


def num(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(str(v).strip())
    except ValueError:
        return None


def clean(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def dmy(d: date) -> str:
    return f"{d:%d.%m.%Y}"


def from_serial(v) -> date | None:
    f = num(v)
    if f is None or not 20000 < f < 80000:
        return None
    return wbk.EPOCH + timedelta(days=int(f))


def parse_dmy(t: str | None) -> date | None:
    m = re.match(r"^\s*(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\s*$", str(t or ""))
    if not m:
        return None
    d, mth, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    y = y + 2000 if y < 100 else y
    try:
        return date(y, mth, d)
    except ValueError:
        return None


def width_text(v) -> str:
    """'1220', '157.5', '40-BAL' — how the sheets write a width."""
    f = num(v)
    if f is not None:
        return f"{f:g}"
    return clean(v).upper()


def is_bal(w) -> bool:
    return "BAL" in str(w or "").upper()


def width_num(w) -> float | None:
    f = num(w)
    if f is not None:
        return f
    m = re.search(r"(\d+(?:\.\d+)?)", str(w or ""))
    return float(m.group(1)) if m else None


def same_width(a, b) -> bool:
    if is_bal(a) or is_bal(b):
        return is_bal(a) and is_bal(b)
    fa, fb = width_num(a), width_num(b)
    return fa is not None and fb is not None and abs(fa - fb) < 0.051


def length_key(v) -> str:
    f = num(v)
    if f is not None:
        return f"{f:g}"
    t = clean(v).upper()
    # 'COIL', 'COILS', '4 COIL', '3 COILS' (a piece count written in the length column) are all coil form
    return "COIL" if not t or t.startswith("COIL") or re.fullmatch(r"\d{1,3}\s*COILS?", t) else t


# =========================================================================== coil matching
def coil_keys(text: str) -> tuple[str, str | None, str | None]:
    """(normalised coil, serial key 'NG-1484', batch norm) of a coil as written anywhere."""
    i = identity(clean(text))
    return i["coil_norm"] or norm(text), i["serial_key"], i["batch_norm"]


def coil_matches(text: str, reg: dict) -> bool:
    """Does a coil written in a sheet (processing / FG) refer to register coil `reg`?"""
    cn, sk, _ = coil_keys(text)
    if not cn:
        return False
    if cn == reg["coil_norm"]:
        return True
    if sk and reg.get("serial_key") and sk == reg["serial_key"]:
        # 'NG-1484' (short) or 'NG-1079 A' (a sub-coil of the same serial) — the short form names the coil
        rest = cn[len(norm(sk)):]
        return not rest or reg["coil_norm"].endswith(rest) or reg["coil_norm"].startswith(cn)
    return False


# =========================================================================== invoice numbering
def fy_of(d: date) -> str:
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y % 100:02d}-{(y + 1) % 100:02d}"


INV_RX = re.compile(r"^\s*([A-Z]{1,4})\s*/\s*([A-Z]{1,4})\s*/\s*(\d{2}-\d{2})\s*/\s*-?\s*(\d+)\s*$", re.I)


def parse_invoice(t: str | None) -> tuple[str, int, str] | None:
    """'NS/JW/26-27/0169' -> ('26-27', 169, 'NS/JW')."""
    m = INV_RX.match(str(t or ""))
    if not m:
        return None
    return m.group(3), int(m.group(4)), f"{m.group(1).upper()}/{m.group(2).upper()}"


def invoice_text(n: int, fy: str, recent: list[str] | None = None) -> str:
    """Invoice as the FG sheets write it — follows the padding of the most recent invoices in the sheet."""
    pad = False
    for t in reversed(recent or []):
        p = parse_invoice(t)
        if p and p[0] == fy:
            raw = str(t).strip().rsplit("/", 1)[-1].strip().lstrip("-").strip()
            pad = raw.startswith("0") and len(raw) == 4
            break
    return f"NS/JW/{fy}/{n:04d}" if pad else f"NS/JW/{fy}/{n}"


# =========================================================================== workbook structure
def sheet_names(path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        wb = etree.fromstring(z.read("xl/workbook.xml"))
    return [s.get("name") for s in wb.find(NS + "sheets")]


def fg_sheet_name(path) -> str | None:
    names = sheet_names(path)
    for n in names:
        if re.search(r"(^|[\s\-_])FG$", n.strip().upper()):
            return n
    return next((n for n in names if "FG" in n.upper()), None)


def fg_layout(book: wbk.SheetBook) -> tuple[int, dict[str, str]]:
    """(header row, key -> column) read from the FG sheet's own header."""
    for rn, _ in book.row_list[:6]:
        texts = {get_column_letter(i): clean(book.text_at(get_column_letter(i), rn)).upper() for i in range(1, 26)}
        if not any(re.fullmatch(FG_HEADERS["coil"], t) for t in texts.values() if t):
            continue
        if not any(t.startswith("QTY") for t in texts.values()):
            continue
        cols: dict[str, str] = {}
        for key, rx in FG_HEADERS.items():
            for col, t in texts.items():
                if t and re.fullmatch(rx, t) and col not in cols.values():
                    cols[key] = col
                    break
        missing = [k for k in ("coil", "qty", "disp_date") if k not in cols]
        if missing:
            raise wbk.WorkbookError(f"FG sheet header misses {', '.join(missing)}")
        return rn, cols
    raise wbk.WorkbookError("FG sheet header (COIL NO. / QTY) not found")


def read_fg(book: wbk.SheetBook, hdr: int, cols: dict[str, str]) -> list[dict]:
    """Every FG row with a coil and a numeric quantity (status PENDING / DISPATCHED / OTHER like the parser)."""
    tx = {k: book.column_texts(col, start=hdr + 1) for k, col in cols.items()
          if k in ("process_date", "coil", "grade", "thick", "width", "length", "nos", "qty", "cus", "process",
                   "disp_date", "invoice", "remarks", "packing")}
    out = []
    for rn in sorted(tx["coil"]):
        coil = clean(tx["coil"][rn])
        q = num(tx["qty"].get(rn))
        if not coil or q is None:
            continue
        dd_raw = clean(tx.get("disp_date", {}).get(rn))
        dd = from_serial(dd_raw) or parse_dmy(dd_raw)
        status = "PENDING" if not dd_raw else ("DISPATCHED" if dd else "OTHER")
        g = lambda k: clean(tx.get(k, {}).get(rn))  # noqa: E731
        pd_ = from_serial(g("process_date"))
        out.append(dict(row=rn, coil=coil, process_date=pd_.isoformat() if pd_ else None, grade=g("grade"),
                        thick=g("thick"), width=width_text(g("width")) if g("width") else "", length=g("length"),
                        nos=num(g("nos")), qty=r3(q), cus=g("cus"), process=g("process"), packing=g("packing"),
                        remarks=g("remarks"), status=status, dispatch_date=dd.isoformat() if dd else None,
                        dispatch_text=dd_raw if status == "OTHER" else "", invoice=g("invoice")))
    return out


def recent_invoices(book: wbk.SheetBook, hdr: int, cols: dict[str, str], n: int = 40) -> list[str]:
    if "invoice" not in cols:
        return []
    t = book.column_texts(cols["invoice"], start=hdr + 1)
    return [t[k] for k in sorted(t)][-n:]


def dispatch_date_style(book: wbk.SheetBook, hdr: int, cols: dict[str, str]) -> tuple[str, str | None]:
    """('n', date style) when the sheet stores real dates in the dispatch column (NG), else ('s', None)."""
    col = cols["disp_date"]
    numeric, text, style = 0, 0, None
    rx = re.compile(rb'<c\b[^>]*?\sr="' + col.encode() + rb'(\d+)"([^>]*?)>(?:<f[^<]*</f>)?<v>')
    for rn, b in book.row_list[-500:]:
        m = rx.search(b)
        if not m:
            continue
        attrs = m.group(2)
        if b't="s"' in attrs or b't="inlineStr"' in attrs or b't="str"' in attrs:
            text += 1
        else:
            numeric += 1
            sm = re.search(rb'\ss="(\d+)"', attrs)
            if sm:
                style = sm.group(1).decode()
    return ("n", style) if numeric > text else ("s", None)


# =========================================================================== processing-file rows
_proc_cache: dict = {}


def read_proc(path, sheet: str) -> tuple[int, dict[str, str], list[dict]]:
    """All processing rows (row, coil, width, length, nos, planned, wip, disp …), cached per file version."""
    from . import processing as proc
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key in _proc_cache:
        return _proc_cache[key]
    book = wbk.SheetBook(path, sheet)
    hdr, cols = proc.proc_columns(book)
    tx = {k: book.column_texts(col, start=hdr + 1) for k, col in cols.items()}
    rows = []
    for rn in sorted(tx["coil"]):
        coil = clean(tx["coil"][rn])
        if not coil:
            continue
        g = lambda k: tx.get(k, {}).get(rn)  # noqa: E731
        d = from_serial(g("date"))
        disp_raw = g("disp")
        rows.append(dict(row=rn, date=d.isoformat() if d else None, cust_wo=clean(g("cust_wo")), wo=clean(g("wo")),
                         coil=coil, input=num(g("input")), grade=clean(g("grade")), thick=clean(g("thick")),
                         width=width_text(g("width")) if g("width") else "", length=clean(g("length")) or "COIL",
                         nos=num(g("nos")), planned=r3(num(g("planned")) or 0), wip=r3(num(g("wip")) or 0),
                         disp=num(disp_raw), disp_text=None if num(disp_raw) is not None else (clean(disp_raw) or None),
                         cus=clean(g("cus")).upper(), location=clean(g("location")), condition=clean(g("condition")),
                         pvc=clean(g("pvc"))))
    _proc_cache.clear()
    _proc_cache[key] = (hdr, cols, rows)
    return _proc_cache[key]


def locate_proc(book: wbk.SheetBook, cols: dict[str, str], hint: int | None, coil: str, width: str,
                planned: float | None) -> int | None:
    """Row of a processing line, checked by content (rows move when a work order above is reversed)."""
    def ok(rn):
        if norm(book.text_at(cols["coil"], rn) or "") != norm(coil):
            return False
        if width and not same_width(book.text_at(cols["width"], rn), width):
            return False
        if planned is not None:
            v, _ = book.cell_value(cols["planned"], rn)
            if not isinstance(v, float) or abs(v - float(planned)) > TOL:
                return False
        return True
    if hint and ok(hint):
        return hint
    target = norm(coil)
    for rn, t in book.column_texts(cols["coil"], start=2).items():
        if norm(t) == target and ok(rn):
            return rn
    return None


def locate_fg(book: wbk.SheetBook, cols: dict[str, str], hint: int | None, coil: str, qty: float | None = None,
              invoice: str | None = None) -> int | None:
    """Row of an FG line, checked by coil (and quantity / invoice when given)."""
    def ok(rn):
        if norm(book.text_at(cols["coil"], rn) or "") != norm(coil):
            return False
        if qty is not None:
            v, _ = book.cell_value(cols["qty"], rn)
            if not isinstance(v, float) or abs(v - float(qty)) > TOL:
                return False
        if invoice is not None and "invoice" in cols:
            if norm(book.text_at(cols["invoice"], rn) or "") != norm(invoice):
                return False
        return True
    if hint and ok(hint):
        return hint
    target = norm(coil)
    for rn, t in book.column_texts(cols["coil"], start=2).items():
        if norm(t) == target and ok(rn):
            return rn
    return None


# =========================================================================== RM sheet cell maths
def add_term(book: wbk.SheetBook, col: str, rn: int, delta: float, result: float) -> dict:
    """Cell spec that adds `delta` the way the sheets do it: '=3.972+0.77' (typed sum), value when it was 0."""
    old, fx = book.cell_value(col, rn)
    old_f = old if isinstance(old, float) else 0.0
    term = wbk._num_text(r3(delta))
    if fx:
        return dict(formula=f"{fx}+{term}", cached=r3(result))
    if abs(old_f) <= TOL:
        return dict(value=r3(result), kind="n")
    return dict(formula=f"={wbk._num_text(old_f)}+{term}", cached=r3(result))


def remove_term(book: wbk.SheetBook, col: str, rn: int, delta: float, result: float) -> dict:
    """Inverse of add_term (used by reversals)."""
    _, fx = book.cell_value(col, rn)
    add = "+" + wbk._num_text(r3(delta))
    if fx and fx.endswith(add) and len(fx) > len(add) + 1:
        rest = fx[: -len(add)]
        if re.fullmatch(r"=-?[\d.]+", rest):
            return dict(value=float(rest[1:]), kind="n")
        return dict(formula=rest, cached=r3(result))
    return dict(value=r3(result), kind="n")


def scrap_after(tpl: dict, vals: dict) -> tuple[float, float | None]:
    """Scrap (and balance scrap) with the customer's own formula."""
    from .template import evaluate
    f = tpl["formulas"]
    v = dict(vals)
    v.setdefault("scrap_adjust", 0.0)
    scrap = r3(evaluate(f["scrap"]["expr"], v)) if "scrap" in f else r3(
        v["net_wt"] - v["dispatched"] - v["avail_rm"] - v["avail_fg"] - v["wip"])
    v["scrap"] = scrap
    bal = r3(evaluate(f["bal_scrap"]["expr"], v)) if "bal_scrap" in f else None
    return scrap, bal


def rm_state(r: dict) -> dict:
    return dict(net_wt=r3(r["net_wt"]), dispatched=r3(r["dispatched"]), avail_rm=r3(r["avail_rm"]), wip=r3(r["wip"]),
                avail_fg=r3(r["avail_fg"]), scrap=r3(r["scrap"]),
                bal_scrap=float(r["bal_scrap"]) if r.get("bal_scrap") is not None else None,
                scrap_adjust=float(r["scrap_adjust"] or 0), remarks=r.get("remarks") or "")


def rm_scrap_cells(book: wbk.SheetBook, tpl: dict, rn: int, after: dict) -> dict:
    cols = {f["key"]: f["column"] for f in tpl["fields"]}
    out = {}
    for key in ("scrap", "bal_scrap"):
        if key in cols and after.get(key) is not None:
            _, fx = book.cell_value(cols[key], rn)
            out[cols[key]] = dict(cached=after[key]) if fx else dict(value=after[key], kind="n")
    return out


# =========================================================================== customer workbook (RM + FG sheets)
def open_customer(c, wb, code: str):
    """(live workbook, RM sheet book, FG sheet book, RM template, FG header row, FG columns) for writing."""
    from . import service as svc
    tpl = svc.current_template(c, code)
    lw, book = wb.open(c, code, tpl)
    if book is None:
        raise wbk.WorkbookError(f"no workbook uploaded for {code}")
    name = fg_sheet_name(lw["path"])
    if not name:
        raise wbk.WorkbookError(f"{lw['file']['filename']} has no FG sheet")
    fg = book.sibling(name)
    hdr, cols = fg_layout(fg)
    return lw, book, fg, tpl, hdr, cols


def read_customer_fg(c, code: str) -> dict | None:
    """Read-only view of a customer's live FG sheet: rows + layout (no locks held afterwards)."""
    from . import service as svc
    with svc._live_lock(code):
        lw = svc.live_workbook(c, code)
        if not lw:
            return None
        name = fg_sheet_name(lw["path"])
        if not name:
            return dict(lw=lw, sheet=None, rows=[], cols={}, hdr=1, recent=[], date_kind=("s", None))
        st = lw["path"].stat()
        key = (str(lw["path"]), st.st_mtime_ns, st.st_size)
        hit = _fg_cache.get(str(lw["path"]))
        if hit and hit[0] == key:
            return dict(hit[1], lw=lw)
        book = wbk.SheetBook(lw["path"], name)
        hdr, cols = fg_layout(book)
        out = dict(sheet=name, rows=read_fg(book, hdr, cols), cols=cols, hdr=hdr,
                   recent=recent_invoices(book, hdr, cols), date_kind=dispatch_date_style(book, hdr, cols))
        while len(_fg_cache) >= 24:                    # several sessions × customers
            del _fg_cache[next(iter(_fg_cache))]
        _fg_cache[str(lw["path"])] = (key, out)
        return dict(out, lw=lw)


_fg_cache: dict = {}
