"""Excel parsers – locate sheets & columns by header names (layouts differ per customer)."""
from __future__ import annotations

import re
import zipfile
from io import BytesIO

import openpyxl

from .utils import is_num, iso, norm, text, to_date, to_num

MAX_COL = 40
EMPTY_STOP = 300  # stop reading after this many consecutive blank rows


class ParseError(Exception):
    pass


# --------------------------------------------------------------------------- helpers
def _read_rows(ws) -> list[list]:
    rows, blanks = [], 0
    for r in ws.iter_rows(max_col=MAX_COL, values_only=True):
        r = list(r) + [None] * (MAX_COL - len(r))
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in r):
            blanks += 1
            if blanks >= EMPTY_STOP:
                break
            rows.append(r)
            continue
        blanks = 0
        rows.append(r)
    while rows and all(v is None for v in rows[-1]):
        rows.pop()
    return rows


def _find_header(rows: list[list], required: list[str], scan: int = 15) -> int | None:
    for i, r in enumerate(rows[:scan]):
        cells = [norm(v) for v in r]
        if all(any(req in c for c in cells if c) for req in required):
            return i
    return None


# Bumped when parsed records gain fields; older parsed files are re-read in the background (store.upgrade_parsed).
PARSER_VERSION = 2


def _col(header: list, *cands: str, exclude: tuple[str, ...] = ()) -> int | None:
    cells = [norm(v) for v in header]
    for c in cands:  # exact match first
        nc = norm(c)
        for j, v in enumerate(cells):
            if v == nc:
                return j
    for c in cands:  # then substring
        nc = norm(c)
        for j, v in enumerate(cells):
            if v and nc in v and not any(e in v for e in exclude):
                return j
    return None


def _get(row, idx):
    return row[idx] if idx is not None and idx < len(row) else None


# a cell right of column MAX_COL (AN): AO…AZ, BA…ZZ or any 3-letter column — only when r="…" is its first attribute
_WIDE_CELL_RE = re.compile(rb'<c r="(?:A[O-Z]|[B-Z][A-Z]|[A-Z]{3})\d+"')


def _trim_wide(content: bytes) -> bytes:
    """Drop the cells right of column MAX_COL from big worksheets before openpyxl reads them.

    Some customer sheets have formatted cells out to column XFD (16 000 per row, ~36 MB of XML); openpyxl parses
    every one of them even with max_col set. Only whole <c> elements right of the last read column are removed, so
    every value openpyxl returns is exactly what it returned before — just ~10x faster."""
    try:
        zin = zipfile.ZipFile(BytesIO(content))
    except zipfile.BadZipFile:
        return content
    with zin:
        big = [i for i in zin.infolist() if i.filename.startswith("xl/worksheets/") and i.filename.endswith(".xml")
               and i.file_size > 2_000_000]
        if not big:
            return content
        out = BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zout:
            for info in zin.infolist():
                data = zin.read(info.filename)
                if info in big:
                    parts, pos = [], 0
                    while True:
                        m = _WIDE_CELL_RE.search(data, pos)
                        if not m:
                            break
                        end = data.find(b"</row>", m.start())
                        if end < 0:
                            break
                        parts.append(data[pos:m.start()])
                        pos = end
                    parts.append(data[pos:])
                    data = b"".join(parts)
                zout.writestr(info.filename, data)
        return out.getvalue()


def _open(content: bytes):
    try:
        return openpyxl.load_workbook(BytesIO(_trim_wide(content)), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise ParseError(f"Not a valid .xlsx workbook ({exc.__class__.__name__}).") from exc


# --------------------------------------------------------------------------- processing file
def parse_processing(content: bytes) -> dict:
    wb = _open(content)
    for ws in wb.worksheets:
        rows = _read_rows(ws)
        hi = _find_header(rows, ["COILNO", "WIP", "PLANNEDQTY"])
        if hi is None:
            continue
        h = rows[hi]
        c = dict(
            date=_col(h, "DATE"), cust_wo=_col(h, "Customer W/O No."), wo=_col(h, "W/O NO.", exclude=("CUSTOMER",)),
            coil=_col(h, "COIL NO."), input=_col(h, "Input Coil Wt"), grade=_col(h, "GRADE"),
            thick=_col(h, "THICK"), width=_col(h, "WIDTH"), length=_col(h, "LENGTH"), nos=_col(h, "NOS"),
            planned=_col(h, "PLANNED QTY"), wip=_col(h, "WIP"), disp=_col(h, "DISPATCHED QTY"),
            cus=_col(h, "CUS NAME", "CUSTOMER"), location=_col(h, "LOCATION"),
            condition=_col(h, "PROCESSING CONDITION"), remarks=_col(h, "PVC REMARKS", "REMARKS"),
        )
        missing = [k for k in ("coil", "planned", "wip", "cus") if c[k] is None]
        if missing:
            raise ParseError(f"Processing sheet '{ws.title}' is missing columns: {', '.join(missing)}")
        recs, warnings = [], []
        for n, r in enumerate(rows[hi + 1:], start=hi + 2):
            coil = text(_get(r, c["coil"]))
            if not coil:
                continue
            d_raw = _get(r, c["disp"])
            d_num = to_num(d_raw) if is_num(d_raw) else None
            d_txt = text(d_raw) if (d_raw is not None and not is_num(d_raw) and text(d_raw)) else None
            recs.append(dict(
                row=n, date=iso(to_date(_get(r, c["date"]))), cust_wo=text(_get(r, c["cust_wo"])),
                wo=text(_get(r, c["wo"])), coil=coil, input=to_num(_get(r, c["input"])),
                grade=text(_get(r, c["grade"])), thick=text(_get(r, c["thick"])),
                width=text(_get(r, c["width"])), length=text(_get(r, c["length"])),
                planned=to_num(_get(r, c["planned"])), wip=to_num(_get(r, c["wip"])),
                disp=d_num, disp_text=d_txt, cus=text(_get(r, c["cus"])).upper(),
                condition=text(_get(r, c["condition"])), remarks=text(_get(r, c["remarks"])),
            ))
        if not recs:
            raise ParseError("Processing sheet contains no data rows.")
        dates = sorted(x["date"] for x in recs if x["date"])
        return dict(kind="processing", pv=PARSER_VERSION, sheet=ws.title, records=recs, warnings=warnings,
                    stats=dict(rows=len(recs), first_date=dates[0] if dates else None,
                               last_date=dates[-1] if dates else None,
                               customers=len({x["cus"] for x in recs})))
    raise ParseError("No sheet with processing headers (COIL NO., PLANNED QTY, WIP) was found.")


# --------------------------------------------------------------------------- customer file
def parse_customer(content: bytes) -> dict:
    wb = _open(content)
    rm = fg = scrap = None
    sheets = dict(rm=None, fg=None, scrap=None)
    calc_date = None
    warnings: list[str] = []

    for ws in wb.worksheets:
        rows = _read_rows(ws)
        if not rows:
            continue
        # ---------- RM ledger
        hi = _find_header(rows, ["NETWT", "AVAILABLEQTYRM"])
        if hi is not None and rm is None:
            h = rows[hi]
            c = dict(
                coil=_col(h, "NAVNIDHI COIL NO", "COIL NO.", "Batch No"),
                mother=_col(h, "MOTHER COIL"), sub=_col(h, "J/W Customer"),
                date=_col(h, "RECV DATE", "Received Date"), today=_col(h, "TODAY"),
                challan=_col(h, "Customer Callan no", "Cutomer Challan No.", "CUSTOMER CALLAN No.",
                             "CUSTOMER CHALLAN No", "CHALLAN No.", "Invoice no / Customer Challan No."),
                grade=_col(h, "GRADE"), thick=_col(h, "Thick"), width=_col(h, "Width"), length=_col(h, "Length"),
                net=_col(h, "Net Wt"), disp=_col(h, "Dispatched Qty"), rm=_col(h, "Available Qty RM"),
                wip=_col(h, "WIP"), fg=_col(h, "Available Qty FG"),
                scrap=_col(h, "Scrap", exclude=("ADJ", "BAL")), remarks=_col(h, "Remarks"),
                point=_col(h, "UNLOADING POINT"),
            )
            missing = [k for k in ("coil", "net", "disp", "rm", "wip", "fg") if c[k] is None]
            if missing:
                raise ParseError(f"RM sheet '{ws.title}' is missing columns: {', '.join(missing)}")
            recs = []
            for n, r in enumerate(rows[hi + 1:], start=hi + 2):
                coil = text(_get(r, c["coil"]))
                net_raw = _get(r, c["net"])
                if not coil or not is_num(net_raw):
                    continue
                if calc_date is None and c["today"] is not None:
                    calc_date = to_date(_get(r, c["today"]))
                net, disp, rmq = to_num(net_raw), to_num(_get(r, c["disp"])), to_num(_get(r, c["rm"]))
                wip, fgq = to_num(_get(r, c["wip"])), to_num(_get(r, c["fg"]))
                s_raw = _get(r, c["scrap"])
                scrap_v = to_num(s_raw) if is_num(s_raw) else round(net - disp - rmq - wip - fgq, 6)
                recs.append(dict(
                    row=n, coil=coil, mother=text(_get(r, c["mother"])),
                    sub=text(_get(r, c["sub"])).upper(), recv_date=iso(to_date(_get(r, c["date"]))),
                    challan=text(_get(r, c["challan"])), grade=text(_get(r, c["grade"])),
                    thick=text(_get(r, c["thick"])), width=text(_get(r, c["width"])),
                    length=text(_get(r, c["length"])), net=net, disp=disp, rm=rmq, wip=wip, fg=fgq,
                    scrap=scrap_v, remarks=text(_get(r, c["remarks"])), point=text(_get(r, c["point"])),
                ))
            rm, sheets["rm"] = recs, ws.title
            continue
        # ---------- FG register
        hi = _find_header(rows, ["COILNO", "QTY", "DISPATCH"])
        if hi is not None and fg is None:
            h = rows[hi]
            c = dict(coil=_col(h, "COIL NO."), date=_col(h, "PROCESS DATE"), grade=_col(h, "Grade"),
                     thick=_col(h, "Thick"), width=_col(h, "Width"), length=_col(h, "Length"),
                     nos=_col(h, "Nos"), qty=_col(h, "QTY"), cus=_col(h, "Cus"),
                     dd=_col(h, "Dispatch date"), inv=_col(h, "Dispatch Invoice No.", "INVOICE No."),
                     process=_col(h, "PROCESS", exclude=("DATE",)), packing=_col(h, "PACKING CONDITION"))
            recs = []
            for n, r in enumerate(rows[hi + 1:], start=hi + 2):
                coil = text(_get(r, c["coil"]))
                if not coil or not is_num(_get(r, c["qty"])):
                    continue
                dd_raw = _get(r, c["dd"])
                dd = to_date(dd_raw)
                dd_txt = text(dd_raw)
                if not dd_txt:
                    status = "PENDING"
                elif dd and (not isinstance(dd_raw, str) or dd_txt[:1].isdigit()):
                    status = "DISPATCHED"
                else:
                    status = "OTHER"  # REPLAN / TRANSFER / CANCEL text
                recs.append(dict(
                    row=n, coil=coil, process_date=iso(to_date(_get(r, c["date"]))),
                    grade=text(_get(r, c["grade"])), thick=text(_get(r, c["thick"])),
                    width=text(_get(r, c["width"])), length=text(_get(r, c["length"])),
                    nos=text(_get(r, c["nos"])), qty=to_num(_get(r, c["qty"])),
                    cus=text(_get(r, c["cus"])), status=status, dispatch_date=iso(dd) if status == "DISPATCHED" else None,
                    dispatch_text=dd_txt if status == "OTHER" else "", invoice=text(_get(r, c["inv"])),
                    process=text(_get(r, c["process"])), packing=text(_get(r, c["packing"])),
                ))
            fg, sheets["fg"] = recs, ws.title
            continue
        # ---------- Scrap dispatch register
        hi = _find_header(rows, ["DESCRIPTION", "QTY"])
        if hi is not None and scrap is None:
            h = rows[hi]
            c = dict(date=_col(h, "DISPATCH Date"), desc=_col(h, "DESCRIPTION"), qty=_col(h, "QTY"),
                     inv=_col(h, "Invoice No", "INVOICE"))
            recs = []
            for r in rows[hi + 1:]:
                q = _get(r, c["qty"])
                if not is_num(q):
                    continue
                recs.append(dict(date=iso(to_date(_get(r, c["date"]))), desc=text(_get(r, c["desc"])),
                                 qty=to_num(q), invoice=text(_get(r, c["inv"]))))
            scrap, sheets["scrap"] = recs, ws.title

    if rm is None:
        raise ParseError("No RM ledger sheet found (needs headers 'Net Wt' and 'Available Qty RM').")
    if fg is None:
        warnings.append("FG sheet not found – FG ledger cross-check skipped.")
    return dict(kind="customer", pv=PARSER_VERSION, rm=rm, fg=fg or [], has_fg=fg is not None, scrap=scrap or [],
                sheets=sheets, calc_date=iso(calc_date), warnings=warnings,
                stats=dict(rm_rows=len(rm), fg_rows=len(fg or []), scrap_rows=len(scrap or [])))
