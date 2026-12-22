"""Reads the company's own ("Lodha") stock workbooks.

Four kinds of workbook are recognised — by their sheet names first, the file name second:

* ``lodha``       LODHA STOCK dd.mm.yyyy.xlsx   — sheets LODHA RM, LODHA FG, LAZER (the main stock book)
* ``llp``         AUTO STOCK LLP dd.mm.yyyy.xlsx — RM / FG sheet pairs per location (HEMNIL, KALAMBOLI, MITA, STEELEX)
* ``pvt``         Auto Stocks PVT.xlsx           — RM / FG pairs (RAMDEV, KALAMBOLI, MITA, STEELEX, LODHA)
* ``processing``  LLP PROCESSING FILE … .xlsx    — one PROCESSING sheet (work orders, slitting / cutting lines)

Every RM row becomes a coil record and every FG row a finished-goods line, tagged with its *book*
(company + location, e.g. ``LLP:KALAMBOLI``). Columns are found by their header text, so the slightly
different layouts of each sheet ("Net  Wt" / "Net weight (MT)", "Cus" / "Customer name" …) all work.
The workbooks are only read — never written.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import openpyxl

KINDS = {
    "lodha": "Lodha stock (main)",
    "llp": "Auto stock — LLP",
    "pvt": "Auto stock — PVT",
    "processing": "Processing file (LLP)",
}
COMPANY_LABEL = {"LODHA": "Lodha", "LLP": "LLP", "PVT": "PVT"}
LOCATIONS = ("HEMNIL", "KALAMBOLI", "MITA", "STEELEX", "RAMDEV", "LODHA")
EPS = 0.0005


class LodhaParseError(Exception):
    pass


# ------------------------------------------------------------------ small helpers
def _norm(h) -> str:
    return re.sub(r"[^a-z]", "", str(h or "").lower())


def num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, datetime):
        return v.strftime("%d.%m.%Y")
    return re.sub(r"\s+", " ", str(v).replace("\xa0", " ")).strip()


_DATE_RX = re.compile(r"(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{2,4})")


def to_date(v) -> str | None:
    """Excel date, or text such as 03.01.2026 / 3-1-26 / 'DISPATCH 28.4.2021' → ISO date (first date found)."""
    if isinstance(v, datetime):
        return v.date().isoformat() if 1990 < v.year < 2100 else None
    if isinstance(v, date):
        return v.isoformat()
    if v is None:
        return None
    m = _DATE_RX.search(str(v))
    if not m:
        return None
    d, mo, y = (int(x) for x in m.groups())
    if y < 100:
        y += 2000
    try:
        out = date(y, mo, d)
    except ValueError:
        return None
    return out.isoformat() if 2000 < out.year < 2100 else None


def coil_key(s: str) -> str:
    """Comparable coil number: upper-case, no spaces / punctuation."""
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def date_from_name(name: str) -> str | None:
    m = re.search(r"(\d{1,2})[.\-_](\d{1,2})[.\-_](\d{4})", name or "")
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
    except ValueError:
        return None


class _Cols:
    """Header lookup: first column whose normalised header matches one of the names."""

    def __init__(self, header):
        self.h = [_norm(x) for x in header]

    def get(self, *names):
        for n in names:
            for i, h in enumerate(self.h):
                if h == n:
                    return i
        return None


def _rows(ws, max_col=40, blank_stop=300):
    """Data rows (with their Excel row number); stops after a long run of empty rows (some sheets claim 1M rows)."""
    blank = 0
    for i, row in enumerate(ws.iter_rows(min_row=2, max_col=max_col, values_only=True), start=2):
        if not any(v not in (None, "") and not (isinstance(v, str) and not v.strip()) for v in row):
            blank += 1
            if blank >= blank_stop:
                return
            continue
        blank = 0
        yield i, row


def _header(ws, max_col=40):
    for row in ws.iter_rows(min_row=1, max_row=1, max_col=max_col, values_only=True):
        return list(row)
    return []


def _cell(row, i):
    return row[i] if i is not None and i < len(row) else None


# ------------------------------------------------------------------ detection
def sheet_kind(title: str) -> tuple[str, str] | None:
    """'KALAMBOLI RM' → ('KALAMBOLI', 'RM'); 'Steelex FG stocks ' → ('STEELEX', 'FG'); 'LAZER' → ('LODHA', 'LAZER')."""
    t = re.sub(r"\s+", " ", title.strip().upper())
    if t in ("LAZER", "LASER"):
        return ("LODHA", "LAZER")
    m = re.match(r"^([A-Z]+)\s+(RM|FG)\b", t)
    if not m:
        return None
    loc = m.group(1)
    return (loc, m.group(2)) if loc in LOCATIONS else None


def detect(path: Path, name: str = "") -> str:
    """Which of the four workbooks is this?"""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        titles = [ws.title.strip().upper() for ws in wb.worksheets]
        if any(t == "PROCESSING" for t in titles):
            ws = wb[[w.title for w in wb.worksheets if w.title.strip().upper() == "PROCESSING"][0]]
            hdr = [_norm(x) for x in _header(ws, 20)]
            if "wono" in hdr or "coilno" in hdr:
                return "processing"
        pairs = {sheet_kind(t) for t in titles} - {None}
        locs = {p[0] for p in pairs}
        if "RAMDEV" in locs:
            return "pvt"
        if locs & {"HEMNIL", "KALAMBOLI", "MITA", "STEELEX"}:
            return "llp" if "LODHA" not in locs else ("pvt" if "pvt" in name.lower() else "llp")
        if "LODHA" in locs:
            return "lodha"
    finally:
        wb.close()
    n = name.lower()
    if "process" in n:
        return "processing"
    if "pvt" in n:
        return "pvt"
    if "llp" in n:
        return "llp"
    if "lodha" in n:
        return "lodha"
    raise LodhaParseError("Not a Lodha stock workbook — expected the LODHA STOCK, AUTO STOCK LLP, Auto Stocks PVT or "
                          "LLP PROCESSING file")


# ------------------------------------------------------------------ RM / FG sheets
def _parse_rm(ws, book: str, sheet: str) -> list[dict]:
    hdr = _header(ws)
    c = _Cols(hdr)
    col = dict(
        recv=c.get("recvdate"), make=c.get("make"), invoice=c.get("invoiceno"),
        coil=c.get("coilno", "batchno") if c.get("coilno") is not None and c.get("batchno") is not None and "STEELEX" in book
        else c.get("batchno", "coilno"),
        alt=c.get("batchno") if "STEELEX" in book else None,
        grade=c.get("grade", "spec"), thick=c.get("thick"), width=c.get("width"), length=c.get("length"),
        finish=c.get("finish", "coating"), coating=c.get("coating") if c.get("finish") is not None else None,
        edge=c.get("edgecondition"), nos=c.get("nos", "noofsheet"), net=c.get("netwt", "netweightmt"),
        disp=c.get("dispatchedqty"), rm=c.get("availableqtyrm", "availablermqty"), wip=c.get("wip"),
        fg=c.get("availableqtyfg", "availablefgqty"), scrap=c.get("scrap", "calclulativescrapqty", "calculativescrapqty"),
        bscrap=c.get("balancescrap"), remarks=c.get("remarks"),
        loc=c.get("pointunloading", "loc", "rmlocation"), purchase=c.get("purchase"),
        physical=c.get("physicalremark", "phystatus"),
    )
    if col["coil"] is None or col["net"] is None:
        raise LodhaParseError(f"Sheet {sheet}: coil / net weight columns not found")
    out = []
    for r, row in _rows(ws):
        coil = text(_cell(row, col["coil"]))
        if not coil or coil.upper() in ("CLOSE BATCH", "TOTAL", "GRAND TOTAL"):
            continue
        g = lambda k: _cell(row, col[k])  # noqa: E731
        rm, wip, fg = (num(g("rm")) or 0.0, num(g("wip")) or 0.0, num(g("fg")) or 0.0)
        alt = text(g("alt")) if col["alt"] is not None else ""
        closed_mark = any(isinstance(v, str) and v.strip().upper() == "CLOSED" for v in row)
        out.append(dict(
            book=book, sheet=sheet, row=r, coil=coil, alt=alt if alt and alt != coil else "",
            recv=to_date(g("recv")), make=text(g("make")), invoice=text(g("invoice")),
            grade=text(g("grade")), thick=num(g("thick")), width=num(g("width")), length=text(g("length")),
            finish=text(g("finish")), coating=text(g("coating")) if col["coating"] is not None else "",
            edge=text(g("edge")), nos=num(g("nos")), net=num(g("net")) or 0.0, disp=num(g("disp")) or 0.0,
            rm=round(rm, 3), wip=round(wip, 3), fg=round(fg, 3), scrap=round(num(g("scrap")) or 0.0, 3),
            remarks=text(g("remarks")), loc=text(g("loc")), purchase=text(g("purchase")), physical=text(g("physical")),
            closed_mark=closed_mark,
        ))
    return out


_TRANSFER = re.compile(r"TRANSF|TRANSFR|SEND\s+TO|SENT\s+TO|MOVE", re.I)
_REPLAN = re.compile(r"\bRE-?PLAN|\bPLAN\b|RETURN\s+TO\s+RM|REWIND", re.I)
_SCRAP = re.compile(r"SCRAP", re.I)


def fg_kind(disp: str) -> str:
    if not disp:
        return "stock"
    if _SCRAP.search(disp):
        return "scrap"
    if _TRANSFER.search(disp):
        return "transfer"
    if _REPLAN.search(disp):
        return "replan"
    return "dispatch"


def _parse_fg(ws, book: str, sheet: str) -> list[dict]:
    c = _Cols(_header(ws))
    cus = c.get("cus", "customername")
    col = dict(
        date=c.get("processdate", "date"), coil=c.get("coilno", "batchno"), alt=c.get("steelexbatchid"),
        grade=c.get("grade"), finish=c.get("finish"), thick=c.get("thick"), width=c.get("width"), length=c.get("length"),
        nos=c.get("nos", "noofsheets"), qty=c.get("qty"), cus=cus if cus is not None else c.get("remarks"),
        disp=c.get("dispatchdate", "dispatchedate"),
        remark=c.get("pvcremarks", "remark") if cus is not None or c.get("pvcremarks") is not None else c.get("remark"),
        loc=c.get("loc", "location"), physical=c.get("physicalremark"),
    )
    if col["coil"] is None or col["qty"] is None:
        raise LodhaParseError(f"Sheet {sheet}: coil / qty columns not found")
    out = []
    for r, row in _rows(ws, max_col=20):
        coil = text(_cell(row, col["coil"]))
        qty = num(_cell(row, col["qty"]))
        if not coil or qty is None:
            continue                      # totals / notes rows
        g = lambda k: _cell(row, col[k])  # noqa: E731
        disp = text(g("disp"))
        remark, physical = text(g("remark")), text(g("physical"))
        kind = fg_kind(disp)
        if kind == "stock" and re.search(r"DIVERT\s+INTO\s+SCRAP", f"{remark} {physical}", re.I):
            kind = "scrap"
        out.append(dict(
            book=book, sheet=sheet, row=r, coil=coil, alt=text(g("alt")) if col["alt"] is not None else "",
            date=to_date(g("date")), grade=text(g("grade")), finish=text(g("finish")), thick=num(g("thick")),
            width=num(g("width")), length=text(g("length")), nos=num(g("nos")), qty=round(qty, 3),
            customer=text(g("cus")), dispatch=disp, dispatch_date=to_date(disp) if kind != "stock" else None,
            kind=kind, remark=remark, loc=text(g("loc")), physical=physical,
        ))
    return out


def parse_stock(path: Path, kind: str) -> dict:
    company = {"lodha": "LODHA", "llp": "LLP", "pvt": "PVT"}[kind]
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rm, fg, sheets, today = [], [], [], []
    try:
        for ws in wb.worksheets:
            sk = sheet_kind(ws.title)
            if not sk:
                sheets.append(dict(sheet=ws.title, used=False))
                continue
            loc, part = sk
            book = f"{company}:{loc}"
            if part == "RM":
                rows = _parse_rm(ws, book, ws.title.strip())
                rm += rows
            else:
                rows = _parse_fg(ws, book, ws.title.strip())
                fg += rows
            sheets.append(dict(sheet=ws.title.strip(), used=True, book=book, part=part, rows=len(rows)))
        # the stock date of the file = most common TODAY value on the RM sheets
        for ws in wb.worksheets:
            sk = sheet_kind(ws.title)
            if sk and sk[1] == "RM":
                c = _Cols(_header(ws))
                ti = c.get("today")
                if ti is not None:
                    for _, row in _rows(ws):
                        d = to_date(_cell(row, ti))
                        if d:
                            today.append(d)
    finally:
        wb.close()
    if not rm and not fg:
        raise LodhaParseError("No RM / FG sheets found")
    stock_date = max(set(today), key=today.count) if today else None
    return dict(kind=kind, company=company, rm=rm, fg=fg, sheets=sheets, stock_date=stock_date)


# ------------------------------------------------------------------ processing file
def parse_processing(path: Path) -> dict:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = [w for w in wb.worksheets if w.title.strip().upper() == "PROCESSING"][0]
        c = _Cols(_header(ws, 20))
        col = dict(date=c.get("date"), wo=c.get("wono"), coil=c.get("coilno"), net=c.get("netwt"), grade=c.get("grade"),
                   thick=c.get("thick"), width=c.get("width"), length=c.get("length"), slits=c.get("noofslit"),
                   planned=c.get("plannedqty"), wip=c.get("wip"), disp=c.get("dispatchedqty"), cus=c.get("cusname"),
                   loc=c.get("location"), process=c.get("process"), remark=c.get("pvcremarks"))
        out = []
        for r, row in _rows(ws, max_col=20):
            g = lambda k: _cell(row, col[k])  # noqa: E731
            coil = text(g("coil"))
            if not coil:
                continue
            out.append(dict(
                row=r, date=to_date(g("date")), wo=text(g("wo")), coil=coil, net=num(g("net")), grade=text(g("grade")),
                thick=num(g("thick")), width=num(g("width")), length=text(g("length")), slits=num(g("slits")),
                planned=round(num(g("planned")) or 0.0, 3), wip=round(num(g("wip")) or 0.0, 3),
                dispatched=round(num(g("disp")) or 0.0, 3), customer=text(g("cus")), loc=text(g("loc")).upper(),
                process=text(g("process")).upper(), remark=text(g("remark")),
            ))
    finally:
        wb.close()
    dates = [p["date"] for p in out if p["date"]]
    # the file's date: its newest work-order date that is not in the future of the name date
    return dict(kind="processing", rows=out, stock_date=max(dates) if dates else None)


def parse(path: Path, name: str = "") -> dict:
    kind = detect(path, name)
    res = parse_processing(path) if kind == "processing" else parse_stock(path, kind)
    res["file_date"] = date_from_name(name) or res.get("stock_date")
    return res


def aging(d: str | None, ref: str) -> int | None:
    if not d:
        return None
    try:
        return (date.fromisoformat(ref) - date.fromisoformat(d)).days
    except ValueError:
        return None


def days_before(ref: str, n: int) -> str:
    return (date.fromisoformat(ref) - timedelta(days=n)).isoformat()
