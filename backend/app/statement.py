"""Customer stock statement: available RM / WIP / FG / scrap of one customer on the company letterhead.

The numbers come from the same snapshot the dashboards use (the session's live workbooks + entries posted in the
app), so the statement always matches what the user sees on screen. Output: preview JSON, Excel and PDF.
"""
from __future__ import annotations

import io
import re
from collections import defaultdict
from datetime import date, datetime

from . import engine, envfile, workspace
from .config import CUSTOMERS
from .utils import r3

SECTIONS = {
    "rm": "Raw material (available)",
    "wip": "Work in progress",
    "fg": "Finished goods (ready for dispatch)",
    "scrap": "Scrap",
}
ORDER = ["rm", "wip", "fg", "scrap"]
LETTERHEAD_KEYS = {
    "COMPANY_NAME": "Navnidhi Steels LLP",
    "COMPANY_TAGLINE": "Stainless steel coil processing · Slitting · Cut to length",
    "COMPANY_ADDRESS": "",
    "COMPANY_GSTIN": "",
    "COMPANY_PHONE": "",
    "COMPANY_EMAIL": "",
}
TOL = 0.0005


class StatementError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


# ------------------------------------------------------------------ letterhead
def letterhead() -> dict:
    out = {}
    for k, default in LETTERHEAD_KEYS.items():
        v = envfile.get(k)
        out[k.lower().replace("company_", "")] = v if v else default
    if not out["email"]:
        out["email"] = envfile.get("MAIL_ADDRESS") or envfile.get("MAIL_USER") or ""
    return out


def save_letterhead(values: dict) -> dict:
    upd = {}
    for k in LETTERHEAD_KEYS:
        short = k.lower().replace("company_", "")
        if short in values:
            v = " ".join(str(values[short] or "").split())[:200]
            upd[k] = v
    if "COMPANY_NAME" in upd and not upd["COMPANY_NAME"]:
        raise StatementError("Company name cannot be empty")
    envfile.update(upd, header="Letterhead of customer statements (Statement page)")
    return letterhead()


# ------------------------------------------------------------------ data
def _snap() -> dict:
    snaps = engine.list_snapshots()
    if not snaps:
        raise StatementError("Upload the stock files first — there is no data in this session yet", 404)
    return engine.get_snapshot(snaps[0]["date"])


def _norm_num(s) -> str:
    try:
        return f"{float(str(s).strip()):g}"
    except (TypeError, ValueError):
        return str(s or "").strip().upper()


def _match(row: dict, f: dict) -> bool:
    if f.get("grade") and str(row.get("grade") or "").strip().upper() != f["grade"].strip().upper():
        return False
    if f.get("thick") and _norm_num(row.get("thick")) != _norm_num(f["thick"]):
        return False
    if f.get("width") and _norm_num(row.get("width")) != _norm_num(f["width"]):
        return False
    if f.get("party") and str(row.get("sub") or "").strip().upper() != f["party"].strip().upper():
        return False
    if f.get("q"):
        q = re.sub(r"[^A-Z0-9]", "", f["q"].upper())
        if q and q not in re.sub(r"[^A-Z0-9]", "", str(row.get("coil") or "").upper()):
            return False
    return True


def _size(r: dict) -> str:
    t, w = str(r.get("thick") or "").strip(), str(r.get("width") or "").strip()
    ln = str(r.get("length") or "").strip()
    s = " × ".join(x for x in (t, w) if x)
    if ln and ln.upper() != "COIL":
        s = f"{s} × {ln}" if s else ln
    elif ln.upper() == "COIL":
        s = f"{s} (coil)" if s else "Coil"
    return s


# Processing conditions of FG packets (PROCESS column of the FG sheet / PROCESSING CONDITION of the processing
# file, e.g. "WSLT + N4 + ECOPLAST (80) PVC + WCTL + END CUT"), split into tags the statement can filter on.
PROCESS_TAGS = [
    ("endcut", "End cut", "process", re.compile(r"END\s*-?\s*CUT")),
    ("slit", "Slitting", "process", re.compile(r"\b[WN]?SLT\b|SLITT|\bNST\b")),
    ("ctl", "Cut to length", "process", re.compile(r"\b[WN]?CTL\b")),
    ("pvc", "PVC coating", "process", re.compile(r"PVC")),
    ("polish", "N4 / polish", "process", re.compile(r"\bN[O.]?\s?4\b|POLISH")),
    ("laser", "Laser / rework", "process", re.compile(r"LASER|REWORK")),
    ("parts", "Equal parts / baby coil", "process", re.compile(r"EQUAL\s+PART|\bPARTS?\b|BABY\s+COIL")),
    ("metal", "Metal packing", "packing", re.compile(r"METAL\s*PAC")),
    ("normal", "Normal packing", "packing", re.compile(r"NORMAL\s*PAC")),
    ("loose", "Loose", "packing", re.compile(r"\bLOOSE\b")),
    ("wooden", "Wooden box", "packing", re.compile(r"WOOD")),
    ("none", "Condition not recorded", "other", None),
]
TAG_LABEL = {t[0]: t[1] for t in PROCESS_TAGS}
FG_FILTER_KEYS = ("fg_only", "fg_exclude", "fg_cond")


def process_tags(text: str) -> list[str]:
    t = " ".join(str(text or "").upper().split())
    if not t:
        return ["none"]
    return [k for k, _, _, rx in PROCESS_TAGS if rx is not None and rx.search(t)]


def _tag_list(v) -> list[str]:
    return [x for x in re.split(r"[,\s]+", str(v or "").lower()) if x in TAG_LABEL]


def _fg_match(row: dict, f: dict) -> bool:
    tags = set(row.get("tags") or process_tags(row.get("process")))
    only, excl = _tag_list(f.get("fg_only")), _tag_list(f.get("fg_exclude"))
    if only and not tags.intersection(only):
        return False
    if excl and tags.intersection(excl):
        return False
    if f.get("fg_cond"):
        q = " ".join(f["fg_cond"].upper().split())
        if q not in " ".join(str(row.get("process") or "").upper().split()):
            return False
    return True


def fg_tag_stats(fg: list[dict]) -> list[dict]:
    """Tags present among a customer's pending FG packets, with packets / MT, in display order."""
    acc: dict[str, list] = {}
    for x in fg:
        for t in process_tags(x.get("process")):
            a = acc.setdefault(t, [0, 0.0])
            a[0] += 1
            a[1] += x.get("qty") or 0
    return [dict(id=k, label=lbl, group=g, count=acc[k][0], qty=r3(acc[k][1])) for k, lbl, g, _ in PROCESS_TAGS if k in acc]


def _pick_columns(cols: list[tuple], want) -> list[tuple]:
    """Keep the chosen columns (in their natural order); an empty / unknown choice keeps every column."""
    if not want:
        return cols
    keep = [c for c in cols if c[0] in set(want)]
    return keep if any(c[0] != "sr" for c in keep) else cols


def _total_row_for(cols: list[tuple], totals: dict, label: str) -> dict:
    """Totals keyed by the visible columns; the 'TOTAL · n coils' label goes to the first free text column."""
    row = {k: v for k, v in totals.items() if any(c[0] == k for c in cols)}
    free = [c[0] for c in cols if c[0] not in row and c[2] in ("text", "date", "int")]
    spot = next((k for k in free if k != "sr"), free[0] if free else None)
    if spot:
        row[spot] = f"TOTAL · {label}" if spot != "sr" else "TOTAL"
        if spot != "sr" and "sr" in free:
            row["sr"] = ""
    return row


def options() -> dict:
    snap = _snap()
    out = []
    for c in snap["customers"]:
        det = snap["details"].get(c["code"]) or {}
        coils = det.get("coils") or []
        open_ = [x for x in coils if x["rm"] > TOL or x["wip"] > TOL or x["fg"] > TOL]
        fgp = det.get("fg_pending") or []
        grades = sorted({str(x.get("grade") or "").strip().upper() for x in open_ + fgp
                         if re.fullmatch(r"[A-Z0-9][A-Z0-9 .\-/]{1,15}", str(x.get("grade") or "").strip().upper())})
        parties = sorted({x["sub"] for x in open_ if x.get("sub")})
        out.append(dict(code=c["code"], name=c["name"], rm=c["kpi"]["rm"], wip=c["kpi"]["wip"], fg=c["kpi"]["fg"],
                        fg_pending=r3(sum(x["qty"] for x in fgp)), stock=c["kpi"]["stock"], grades=grades, parties=parties,
                        fg_tags=fg_tag_stats(fgp)))
    return dict(customers=out, sections=[dict(id=k, label=SECTIONS[k]) for k in ORDER], letterhead=letterhead(),
                process_tags=[dict(id=k, label=lbl, group=g) for k, lbl, g, _ in PROCESS_TAGS],
                data_date=snap["date"], today=workspace.today().isoformat())


def build(code: str, sections: list[str] | None = None, filters: dict | None = None,  # noqa: C901
          columns: dict | None = None, fg_groups: bool = True) -> dict:
    """columns: {section: [column keys to include]} — missing / empty means every column of that section."""
    snap = _snap()
    code = (code or "").strip().upper()
    cust = next((c for c in snap["customers"] if c["code"] == code), None)
    if not cust:
        raise StatementError(f"No stock file for customer {code} in this session", 404)
    sections = [s for s in ORDER if s in (sections or ORDER)]
    if not sections:
        raise StatementError("Choose at least one section (RM, WIP, FG or scrap)")
    f = {k: str(v).strip() for k, v in (filters or {}).items() if v not in (None, "") and str(v).strip()}
    for k in ("fg_only", "fg_exclude"):
        if k in f:
            f[k] = ",".join(_tag_list(f[k]))
            if not f[k]:
                del f[k]
    columns = {k: [str(x) for x in (v or []) if str(x).strip()] for k, v in (columns or {}).items() if k in SECTIONS}
    det = snap["details"][code]
    raw = snap["_coil"]["custs"].get(code) or {}
    coils = det.get("coils") or []
    has_party = any(x.get("sub") for x in coils)
    out = dict(customer=dict(code=code, name=cust["name"]), sections=sections, filters=f, letterhead=letterhead(),
               as_on=workspace.today().isoformat(), data_date=snap["date"],
               generated_at=datetime.now().isoformat(timespec="minutes"), blocks={})
    summary = {}

    if "rm" in sections:
        rows = [x for x in coils if x["rm"] > TOL and _match(x, f)]
        rows.sort(key=lambda x: (x.get("recv_date") or "", x["coil"]))
        cols = [("sr", "Sr", "int"), ("coil", "Coil no.", "text")] + ([("sub", "Party", "text")] if has_party else []) + [
            ("recv_date", "Received", "date"), ("age", "Age (days)", "int"), ("grade", "Grade", "text"),
            ("size", "Size (mm)", "text"), ("net", "Net wt (MT)", "mt"), ("rm", "Available RM (MT)", "mt")]
        data = [dict(sr=i + 1, coil=x["coil"], sub=x.get("sub") or "", recv_date=x.get("recv_date"), age=x.get("age"),
                     grade=x.get("grade") or "", size=_size(x), net=r3(x["net"]), rm=r3(x["rm"])) for i, x in enumerate(rows)]
        out["blocks"]["rm"] = _block("rm", cols, data, dict(net=r3(sum(x["net"] for x in data)), rm=r3(sum(x["rm"] for x in data))),
                                     f"{len(data)} coil(s)", columns)
        summary["rm"] = dict(label="Raw material", qty=r3(sum(x["rm"] for x in data)), count=len(data), unit="coils")

    if "wip" in sections:
        rows = [x for x in coils if x["wip"] > TOL and _match(x, f)]
        rows.sort(key=lambda x: (x.get("last_plan") or "", x["coil"]))
        cols = [("sr", "Sr", "int"), ("coil", "Coil no.", "text")] + ([("sub", "Party", "text")] if has_party else []) + [
            ("grade", "Grade", "text"), ("size", "Size (mm)", "text"), ("last_plan", "Planned on", "date"),
            ("net", "Net wt (MT)", "mt"), ("wip", "In process (MT)", "mt")]
        data = [dict(sr=i + 1, coil=x["coil"], sub=x.get("sub") or "", grade=x.get("grade") or "", size=_size(x),
                     last_plan=x.get("last_plan"), net=r3(x["net"]), wip=r3(x["wip"])) for i, x in enumerate(rows)]
        out["blocks"]["wip"] = _block("wip", cols, data, dict(net=r3(sum(x["net"] for x in data)), wip=r3(sum(x["wip"] for x in data))),
                                      f"{len(data)} coil(s)", columns)
        summary["wip"] = dict(label="Work in progress", qty=r3(sum(x["wip"] for x in data)), count=len(data), unit="coils")

    if "fg" in sections:
        subs = {x["coil"].upper(): x.get("sub") for x in coils}
        fg = [dict(x, sub=subs.get(str(x.get("coil") or "").split(" (")[0].upper())) for x in (det.get("fg_pending") or [])]
        for x in fg:
            x["tags"] = process_tags(x.get("process"))
        base = [x for x in fg if _match(x, f)]
        rows = [x for x in base if _fg_match(x, f)]
        rows.sort(key=lambda x: (x.get("process_date") or "", str(x.get("coil"))))
        cols = [("sr", "Sr", "int"), ("coil", "Coil no.", "text"), ("process_date", "Processed", "date"), ("age", "Age (days)", "int"),
                ("grade", "Grade", "text"), ("thick", "Thick", "text"), ("width", "Width", "text"), ("length", "Length", "text"),
                ("nos", "Nos", "text"), ("process", "Process condition", "text"), ("qty", "Qty (MT)", "mt")]
        data = [dict(sr=i + 1, coil=x.get("coil"), process_date=x.get("process_date"), age=x.get("age"), grade=x.get("grade") or "",
                     thick=x.get("thick") or "", width=x.get("width") or "", length=x.get("length") or "", nos=x.get("nos") or "",
                     process=x.get("process") or "", qty=r3(x["qty"])) for i, x in enumerate(rows)]
        by_size = defaultdict(lambda: dict(qty=0.0, pieces=0))
        for x in rows:
            k = (str(x.get("grade") or "").strip(), _size(x))
            by_size[k]["qty"] += x["qty"]
            by_size[k]["pieces"] += 1
        groups = [dict(grade=g, size=s, pieces=v["pieces"], qty=r3(v["qty"])) for (g, s), v in sorted(by_size.items(), key=lambda kv: -kv[1]["qty"])]
        out["blocks"]["fg"] = _block("fg", cols, data, dict(qty=r3(sum(x["qty"] for x in data))), f"{len(data)} packet(s)", columns)
        if fg_groups:
            out["blocks"]["fg"]["groups"] = dict(
                title="FG summary by grade & size",
                columns=[("grade", "Grade", "text"), ("size", "Size (mm)", "text"), ("pieces", "Packets", "int"), ("qty", "Qty (MT)", "mt")],
                rows=groups)
        out["blocks"]["fg"]["tags"] = fg_tag_stats(base)
        hidden = len(base) - len(rows)
        if hidden:
            out["blocks"]["fg"]["note"] = (f"{hidden} packet(s) · {r3(sum(x['qty'] for x in base) - sum(x['qty'] for x in rows)):,.3f} MT "
                                           f"left out by the processing-condition filter.")
        summary["fg"] = dict(label="Finished goods", qty=r3(sum(x["qty"] for x in data)), count=len(data), unit="packets")

    if "scrap" in sections:
        gen = r3(sum(x["scrap"] for x in coils if x["scrap"] > 0))
        lines = raw.get("scrap") or []
        disp = r3(sum((s.get("qty") or 0) for s in lines if s.get("invoice")))
        pend = [s for s in lines if not s.get("invoice") and (s.get("qty") or 0) > 0]
        bal = r3(gen - disp)
        by_type = defaultdict(lambda: dict(gen=0.0, disp=0.0))
        for s in lines:
            t = (s.get("desc") or "Scrap").strip().title() or "Scrap"
            by_type[t]["disp" if s.get("invoice") else "gen"] += s.get("qty") or 0
        cols = [("sr", "Sr", "int"), ("date", "Date", "date"), ("desc", "Scrap type", "text"), ("qty", "Qty (MT)", "mt")]
        data = [dict(sr=i + 1, date=s.get("date"), desc=(s.get("desc") or "Scrap").strip().title(), qty=r3(s.get("qty") or 0))
                for i, s in enumerate(sorted(pend, key=lambda s: s.get("date") or ""))]
        out["blocks"]["scrap"] = dict(
            _block("scrap", cols, data, dict(qty=r3(sum(x["qty"] for x in data))), f"{len(data)} line(s)", columns),
            rows_title="Scrap lying with us (not yet invoiced)",
            facts=[dict(label="Scrap generated in processing", qty=gen), dict(label="Scrap dispatched (invoiced)", qty=disp),
                   dict(label="Scrap balance", qty=bal, strong=True)],
            note=("Generated = processing loss recorded against coils in the RM sheet; dispatched = invoiced lines of the "
                  "SCRAP sheet." if lines else "This customer's workbook has no SCRAP sheet; generated scrap is from the RM sheet."))
        summary["scrap"] = dict(label="Scrap balance" if lines else "Scrap generated", qty=max(bal, 0.0) if lines else gen,
                                count=len(data), unit="lines not invoiced" if lines else "from RM sheet")

    for v in summary.values():
        if v.get("count") == 1:
            v["unit"] = re.sub(r"^(\w+?)s\b", r"\1", v["unit"])
    out["summary"] = [dict(key=k, **summary[k]) for k in ORDER if k in summary]
    stock = sum(summary[k]["qty"] for k in ("rm", "wip", "fg") if k in summary)
    out["total_stock"] = r3(stock)
    out["filters_text"] = filters_text(f)
    out["filename"] = _filename(cust["name"], sections, f)
    return out


def _block(key: str, cols: list[tuple], rows: list[dict], totals: dict, label: str, chosen: dict) -> dict:
    shown = _pick_columns(cols, chosen.get(key))
    return dict(title=SECTIONS[key], columns=shown, all_columns=[[c[0], c[1]] for c in cols], rows=rows,
                totals=dict(totals, label=label), total_row=_total_row_for(shown, totals, label))


def filters_text(f: dict) -> str:
    parts = [f"{k.title()}: {v}" for k, v in f.items() if k in ("grade", "party", "thick", "width")]
    if f.get("q"):
        parts.append(f"Coil: {f['q']}")
    if f.get("fg_only"):
        parts.append("FG only " + " / ".join(TAG_LABEL[t] for t in _tag_list(f["fg_only"])))
    if f.get("fg_exclude"):
        parts.append("FG without " + " / ".join(TAG_LABEL[t] for t in _tag_list(f["fg_exclude"])))
    if f.get("fg_cond"):
        parts.append(f"FG condition contains \"{f['fg_cond']}\"")
    return ", ".join(parts)


def _total_row(b: dict) -> dict:
    return b.get("total_row") or {}


def _filename(name: str, sections, f) -> str:
    what = "Stock statement" if len(sections) > 1 else {"rm": "RM stock", "wip": "WIP", "fg": "FG stock", "scrap": "Scrap"}[sections[0]]
    extra = " ".join(v for k, v in f.items() if k in ("grade", "party"))
    base = f"{name} {what}{' ' + extra if extra else ''} {workspace.today().strftime('%d.%m.%Y')}"
    return re.sub(r'[\\/:*?"<>|]+', " ", base).strip()


def _dmy(s) -> str:
    if not s:
        return ""
    try:
        return date.fromisoformat(str(s)[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return str(s)


def _fmt(v, kind) -> str:
    if v is None or v == "":
        return ""
    if kind == "mt":
        return f"{float(v):,.3f}"
    if kind == "date":
        return _dmy(v)
    if kind == "int":
        try:
            return f"{int(v)}"
        except (TypeError, ValueError):
            return str(v)
    return str(v)


# ------------------------------------------------------------------ Excel
def to_excel(st: dict) -> bytes:  # noqa: C901
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Statement"
    lh = st["letterhead"]
    navy, light, grid = "1E3A5F", "EEF2F7", "C9D3E0"
    thin = Side(style="thin", color=grid)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    ncol = max(len(b["columns"]) for b in st["blocks"].values()) if st["blocks"] else 6
    ncol = max(ncol, 6)
    pref = {"sr": 6, "coil": 26, "process": 40, "sub": 18, "size": 18, "desc": 22}
    kind_w = {"int": 10, "date": 12, "mt": 15, "text": 11}
    widths = [0] * ncol
    for b in st["blocks"].values():
        for i, (k, _, kind) in enumerate(b["columns"]):
            widths[i] = max(widths[i], pref.get(k, kind_w.get(kind, 12)))
    widths = [w or 12 for w in widths]
    for i in range(1, ncol + 1):
        ws.column_dimensions[get_column_letter(i)].width = widths[i - 1]

    def merged(row, text, font=None, align="left", fill=None, height=None):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncol)
        c = ws.cell(row=row, column=1, value=text)
        c.font = font or Font(size=10)
        c.alignment = Alignment(horizontal=align, vertical="center", wrap_text=True)
        if fill:
            for i in range(1, ncol + 1):
                ws.cell(row=row, column=i).fill = PatternFill("solid", fgColor=fill)
        if height:
            ws.row_dimensions[row].height = height

    r = 1
    merged(r, lh["name"].upper(), Font(size=18, bold=True, color=navy), "center", height=30)
    r += 1
    if lh.get("tagline"):
        merged(r, lh["tagline"], Font(size=9, italic=True, color="5B6B7F"), "center")
        r += 1
    if lh.get("address"):
        merged(r, lh["address"], Font(size=9, color="33475B"), "center")
        r += 1
    contact = "   ·   ".join(x for x in (f"GSTIN: {lh['gstin']}" if lh.get("gstin") else "", f"Phone: {lh['phone']}" if lh.get("phone") else "",
                                         f"Email: {lh['email']}" if lh.get("email") else "") if x)
    if contact:
        merged(r, contact, Font(size=9, color="33475B"), "center")
        r += 1
    for i in range(1, ncol + 1):
        ws.cell(row=r, column=i).border = Border(bottom=Side(style="medium", color=navy))
    r += 2
    title = "STOCK STATEMENT" if len(st["sections"]) > 1 else SECTIONS[st["sections"][0]].upper()
    merged(r, title, Font(size=14, bold=True, color=navy), "center", height=22)
    r += 1
    merged(r, f"Customer: {st['customer']['name']}        Stock as on: {_dmy(st['as_on'])}", Font(size=10, bold=True), "center")
    r += 1
    if st.get("filters_text"):
        merged(r, f"Filtered — {st['filters_text']}", Font(size=9, italic=True, color="5B6B7F"), "center")
        r += 1
    r += 1
    # summary
    ws.cell(row=r, column=2, value="Summary").font = Font(bold=True, size=11, color=navy)
    r += 1
    for k, h in ((2, "Stock"), (3, "Qty (MT)"), (4, "Count")):
        c = ws.cell(row=r, column=k, value=h)
        c.font, c.fill, c.border = Font(bold=True, color="FFFFFF", size=9), PatternFill("solid", fgColor=navy), box
        c.alignment = Alignment(horizontal="center")
    r += 1
    for s in st["summary"]:
        ws.cell(row=r, column=2, value=s["label"]).border = box
        c = ws.cell(row=r, column=3, value=s["qty"])
        c.number_format, c.border = "#,##0.000", box
        c = ws.cell(row=r, column=4, value=f"{s['count']} {s['unit']}")
        c.border, c.alignment = box, Alignment(horizontal="right")
        r += 1
    if any(k in st["blocks"] for k in ("rm", "wip", "fg")):
        ws.cell(row=r, column=2, value="Total stock (RM + WIP + FG)").font = Font(bold=True)
        c = ws.cell(row=r, column=3, value=st["total_stock"])
        c.number_format, c.font = "#,##0.000", Font(bold=True)
        for k in (2, 3, 4):
            ws.cell(row=r, column=k).fill = PatternFill("solid", fgColor=light)
            ws.cell(row=r, column=k).border = box
        r += 1
    r += 1

    def table(r, columns, rows, totals=None):
        for j, (_, label, kind) in enumerate(columns, start=1):
            c = ws.cell(row=r, column=j, value=label)
            c.font, c.fill, c.border = Font(bold=True, color="FFFFFF", size=9), PatternFill("solid", fgColor=navy), box
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[r].height = 28
        r += 1
        for n, row in enumerate(rows):
            for j, (key, _, kind) in enumerate(columns, start=1):
                v = row.get(key)
                if kind == "date" and v:
                    try:
                        v = date.fromisoformat(str(v)[:10])
                    except ValueError:
                        pass
                c = ws.cell(row=r, column=j, value=v if v != "" else None)
                c.border = box
                c.font = Font(size=9)
                if kind == "mt":
                    c.number_format = "#,##0.000"
                elif kind == "date":
                    c.number_format = "dd.mm.yyyy"
                    c.alignment = Alignment(horizontal="center")
                elif kind == "int":
                    c.alignment = Alignment(horizontal="center")
                elif key == "process":
                    c.alignment = Alignment(wrap_text=True, vertical="top")
                if n % 2:
                    c.fill = PatternFill("solid", fgColor="F7F9FC")
            r += 1
        if totals:
            for j, (key, _, kind) in enumerate(columns, start=1):
                v = totals.get(key)
                c = ws.cell(row=r, column=j, value=v)
                c.font, c.fill, c.border = Font(bold=True, size=9), PatternFill("solid", fgColor=light), box
                if kind == "mt":
                    c.number_format = "#,##0.000"
            r += 1
        return r

    for key in ORDER:
        b = st["blocks"].get(key)
        if not b:
            continue
        merged(r, b["title"], Font(size=12, bold=True, color=navy), height=20)
        r += 1
        for fct in b.get("facts") or []:
            ws.cell(row=r, column=2, value=fct["label"]).font = Font(bold=bool(fct.get("strong")), size=10)
            c = ws.cell(row=r, column=3, value=fct["qty"])
            c.number_format, c.font = "#,##0.000 \"MT\"", Font(bold=bool(fct.get("strong")), size=10)
            r += 1
        if b.get("facts"):
            r += 1
        if b.get("groups") and b["groups"]["rows"]:
            ws.cell(row=r, column=1, value=b["groups"]["title"]).font = Font(bold=True, size=10, color="33475B")
            r += 1
            r = table(r, b["groups"]["columns"], b["groups"]["rows"],
                      dict(grade="TOTAL", pieces=sum(x["pieces"] for x in b["groups"]["rows"]), qty=r3(sum(x["qty"] for x in b["groups"]["rows"]))))
            r += 1
            ws.cell(row=r, column=1, value="Packet details").font = Font(bold=True, size=10, color="33475B")
            r += 1
        if b.get("rows_title"):
            ws.cell(row=r, column=1, value=b["rows_title"]).font = Font(bold=True, size=10, color="33475B")
            r += 1
        if b["rows"]:
            r = table(r, b["columns"], b["rows"], _total_row(b))
        else:
            ws.cell(row=r, column=1, value="Nil").font = Font(italic=True, color="5B6B7F")
            r += 1
        if b.get("note"):
            merged(r, b["note"], Font(size=8, italic=True, color="5B6B7F"))
            r += 1
        r += 1
    r += 1
    merged(r, f"Generated on {datetime.now().strftime('%d.%m.%Y %H:%M')} · Based on stock files dated {_dmy(st['data_date'])} and entries "
              f"posted since. This is a computer-generated statement.", Font(size=8, italic=True, color="7B8794"))
    r += 3
    ws.cell(row=r, column=ncol - 2, value=f"For {lh['name']}").font = Font(bold=True, size=10)
    ws.cell(row=r + 3, column=ncol - 2, value="Authorised signatory").font = Font(size=9, color="5B6B7F")

    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.oddFooter.center.text = "Page &P of &N"
    ws.sheet_view.showGridLines = False
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ PDF
def to_pdf(st: dict) -> bytes:  # noqa: C901
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    lh = st["letterhead"]
    navy = colors.HexColor("#1E3A5F")
    muted = colors.HexColor("#5B6B7F")
    light = colors.HexColor("#EEF2F7")
    grid = colors.HexColor("#C9D3E0")
    W, H = A4
    head_h = 30 * mm + (4 * mm if lh.get("address") else 0)

    def esc(s):
        return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def page(canvas, doc):
        canvas.saveState()
        y = H - 14 * mm
        canvas.setFillColor(navy)
        canvas.setFont("Helvetica-Bold", 17)
        canvas.drawCentredString(W / 2, y, lh["name"].upper())
        y -= 5.2 * mm
        canvas.setFont("Helvetica-Oblique", 8.5)
        canvas.setFillColor(muted)
        if lh.get("tagline"):
            canvas.drawCentredString(W / 2, y, lh["tagline"])
            y -= 4.4 * mm
        canvas.setFont("Helvetica", 8.5)
        canvas.setFillColor(colors.HexColor("#33475B"))
        if lh.get("address"):
            canvas.drawCentredString(W / 2, y, lh["address"][:150])
            y -= 4.2 * mm
        contact = "   |   ".join(x for x in (f"GSTIN: {lh['gstin']}" if lh.get("gstin") else "", f"Ph: {lh['phone']}" if lh.get("phone") else "",
                                             lh.get("email") or "") if x)
        if contact:
            canvas.drawCentredString(W / 2, y, contact)
            y -= 3 * mm
        canvas.setStrokeColor(navy)
        canvas.setLineWidth(1.4)
        canvas.line(15 * mm, y, W - 15 * mm, y)
        canvas.setLineWidth(0.4)
        canvas.line(15 * mm, y - 1.1 * mm, W - 15 * mm, y - 1.1 * mm)
        # footer
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(muted)
        canvas.drawString(15 * mm, 10 * mm, f"{st['customer']['name']} · stock as on {_dmy(st['as_on'])} · generated {datetime.now().strftime('%d.%m.%Y %H:%M')}")
        canvas.drawRightString(W - 15 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=head_h + 6 * mm, bottomMargin=17 * mm,
                            title=st["filename"], author=lh["name"], subject="Stock statement")
    sty = dict(
        title=ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=13.5, textColor=navy, alignment=TA_CENTER, spaceAfter=2 * mm),
        sub=ParagraphStyle("s", fontName="Helvetica", fontSize=9.5, alignment=TA_CENTER, textColor=colors.black, spaceAfter=1 * mm),
        note=ParagraphStyle("n", fontName="Helvetica-Oblique", fontSize=7.5, textColor=muted, leading=9.5),
        h=ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=11, textColor=navy, spaceBefore=5 * mm, spaceAfter=2 * mm),
        h2=ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=8.8, textColor=colors.HexColor("#33475B"), spaceBefore=2 * mm, spaceAfter=1.2 * mm),
        cell=ParagraphStyle("c", fontName="Helvetica", fontSize=7.6, leading=9),
        cellr=ParagraphStyle("cr", fontName="Helvetica", fontSize=7.6, leading=9, alignment=TA_RIGHT),
        sign=ParagraphStyle("sg", fontName="Helvetica-Bold", fontSize=9, alignment=TA_RIGHT),
    )
    story = []
    title = "STOCK STATEMENT" if len(st["sections"]) > 1 else SECTIONS[st["sections"][0]].upper()
    story.append(Paragraph(title, sty["title"]))
    story.append(Paragraph(f"<b>Customer:</b> {esc(st['customer']['name'])} &nbsp;&nbsp;&nbsp; <b>Stock as on:</b> {_dmy(st['as_on'])}", sty["sub"]))
    if st.get("filters_text"):
        story.append(Paragraph(f"Filtered — {esc(st['filters_text'])}", ParagraphStyle("f", parent=sty["note"], alignment=TA_CENTER)))
    story.append(Spacer(1, 4 * mm))

    # summary cards as a table
    cards = [[Paragraph(f"<font size=7.5 color='#5B6B7F'>{esc(s['label'].upper())}</font><br/><font size=13><b>{s['qty']:,.3f}</b></font>"
                        f"<font size=7.5> MT</font><br/><font size=7 color='#5B6B7F'>{s['count']} {s['unit']}</font>", sty["cell"])
              for s in st["summary"]]]
    card = ParagraphStyle("card", parent=sty["cell"], leading=15)
    cards = [[Paragraph(p.text, card) for p in cards[0]]]
    if any(k in st["blocks"] for k in ("rm", "wip", "fg")) and len(st["summary"]) > 1:
        cards[0].append(Paragraph(f"<font size=7.5 color='#DCE6F2'>TOTAL STOCK</font><br/><font size=13 color='white'><b>{st['total_stock']:,.3f}</b></font>"
                                  f"<font size=7.5 color='white'> MT</font><br/><font size=7 color='#DCE6F2'>RM + WIP + FG</font>", card))
    if cards[0]:
        n = len(cards[0])
        t = Table(cards, colWidths=[(W - 30 * mm) / n] * n)
        ts = [("BOX", (0, 0), (-1, -1), 0.6, grid), ("INNERGRID", (0, 0), (-1, -1), 0.6, grid), ("BACKGROUND", (0, 0), (-1, -1), light),
              ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("LEFTPADDING", (0, 0), (-1, -1), 7)]
        if any(k in st["blocks"] for k in ("rm", "wip", "fg")) and len(st["summary"]) > 1:
            ts.append(("BACKGROUND", (-1, 0), (-1, 0), navy))
        t.setStyle(TableStyle(ts))
        story.append(t)

    def ptable(columns, rows, totals=None, col_w=None):
        head = [Paragraph(f"<font color='white'><b>{esc(lbl)}</b></font>", ParagraphStyle("hh", parent=sty["cell"], alignment=TA_RIGHT if kind == "mt" else TA_CENTER if kind in ("int", "date") else 0))
                for _, lbl, kind in columns]
        data = [head]
        for row in rows:
            data.append([Paragraph(esc(_fmt(row.get(k), kind)), sty["cellr"] if kind == "mt" else ParagraphStyle("cc", parent=sty["cell"], alignment=TA_CENTER) if kind in ("int", "date") else sty["cell"])
                         for k, _, kind in columns])
        if totals:
            data.append([Paragraph(f"<b>{esc(_fmt(totals.get(k), kind) if k in totals else '')}</b>", sty["cellr"] if kind == "mt" else sty["cell"])
                         for i, (k, _, kind) in enumerate(columns)])
        avail = W - 30 * mm
        if not col_w:
            weight = {"int": 0.55, "date": 0.95, "mt": 1.05, "text": 1.0}
            ws_ = [weight[kind] * {"coil": 2.0, "process": 2.8, "sub": 1.5}.get(k, 1.0) for k, _, kind in columns]
            col_w = [avail * w / sum(ws_) for w in ws_]
        t = Table(data, colWidths=col_w, repeatRows=1)
        ts = [("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.4, grid), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
              ("TOPPADDING", (0, 0), (-1, -1), 2.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
              ("ROWBACKGROUNDS", (0, 1), (-1, -2 if totals else -1), [colors.white, colors.HexColor("#F7F9FC")])]
        if totals:
            ts.append(("BACKGROUND", (0, -1), (-1, -1), light))
        t.setStyle(TableStyle(ts))
        return t

    for key in ORDER:
        b = st["blocks"].get(key)
        if not b:
            continue
        head = [Paragraph(esc(b["title"]), sty["h"])]
        if b.get("facts"):
            ft = Table([[Paragraph(("<b>%s</b>" if f.get("strong") else "%s") % esc(f["label"]), sty["cell"]),
                         Paragraph(("<b>%s MT</b>" if f.get("strong") else "%s MT") % f"{f['qty']:,.3f}", sty["cellr"])] for f in b["facts"]],
                       colWidths=[70 * mm, 35 * mm], hAlign="LEFT")
            ft.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -2), 0.3, grid), ("LINEABOVE", (0, -1), (-1, -1), 0.8, navy),
                                    ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
            head.append(ft)
        if b.get("groups") and b["groups"]["rows"]:
            head.append(Paragraph(esc(b["groups"]["title"]), sty["h2"]))
            g = b["groups"]
            gt = ptable(g["columns"], g["rows"], dict(grade="TOTAL", pieces=sum(x["pieces"] for x in g["rows"]),
                                                      qty=r3(sum(x["qty"] for x in g["rows"]))),
                        col_w=[30 * mm, 70 * mm, 30 * mm, 35 * mm])
            if len(g["rows"]) <= 18:
                story.append(KeepTogether(head + [gt]))
            else:                              # long summaries flow across pages (a KeepTogether would leave a blank page)
                story.extend(head)
                story.append(gt)
            head = [Paragraph("Packet details", sty["h2"])]
        if b.get("rows_title"):
            head.append(Paragraph(esc(b["rows_title"]), sty["h2"]))
        if b["rows"]:
            story.extend(head)
            story.append(ptable(b["columns"], b["rows"], _total_row(b)))
        else:
            story.append(KeepTogether(head + [Paragraph("<i>Nil</i>", sty["cell"])]))
        if b.get("note"):
            story.append(Spacer(1, 1.5 * mm))
            story.append(Paragraph(esc(b["note"]), sty["note"]))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(f"Based on stock files dated {_dmy(st['data_date'])} and entries posted since. This is a computer-generated statement.", sty["note"]))
    story.append(Spacer(1, 12 * mm))
    story.append(KeepTogether([Paragraph(f"For {esc(lh['name'])}", sty["sign"]), Spacer(1, 12 * mm),
                               Paragraph("<font color='#5B6B7F' size=8>Authorised signatory</font>", ParagraphStyle("a", parent=sty["sign"], fontName="Helvetica"))]))
    doc.build(story, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()


def customer_code(text: str) -> str | None:
    t = (text or "").strip().upper()
    for c in CUSTOMERS:
        if t in (c["code"], c["name"].upper()):
            return c["code"]
    return None


def table_excel(title: str, subtitle: str, columns: list[tuple], rows: list[dict], totals: dict | None = None) -> bytes:
    """A simple letterhead Excel table (used for AI-assistant exports such as dispatch lists)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    lh = letterhead()
    wb = Workbook()
    ws = wb.active
    ws.title = re.sub(r"[\[\]:*?/\\]", " ", title)[:31] or "Sheet1"
    navy, light = "1E3A5F", "EEF2F7"
    thin = Side(style="thin", color="C9D3E0")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    n = max(len(columns), 4)
    for i, (_, _, kind) in enumerate(columns, start=1):
        ws.column_dimensions[get_column_letter(i)].width = {"mt": 13, "date": 12, "int": 8}.get(kind, 26)
    r = 1
    for text, font in ((lh["name"].upper(), Font(size=16, bold=True, color=navy)),
                       (lh.get("address") or lh.get("tagline") or "", Font(size=9, color="33475B")),
                       (title, Font(size=12, bold=True, color=navy)), (subtitle, Font(size=10, italic=True, color="5B6B7F"))):
        if not text:
            continue
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=n)
        c = ws.cell(row=r, column=1, value=text)
        c.font, c.alignment = font, Alignment(horizontal="center")
        r += 1
    r += 1
    for j, (_, label, _) in enumerate(columns, start=1):
        c = ws.cell(row=r, column=j, value=label)
        c.font, c.fill, c.border = Font(bold=True, color="FFFFFF", size=9), PatternFill("solid", fgColor=navy), box
        c.alignment = Alignment(horizontal="center")
    ws.freeze_panes = ws.cell(row=r + 1, column=1)
    r += 1
    for row in rows:
        for j, (key, _, kind) in enumerate(columns, start=1):
            v = row.get(key)
            if kind == "date" and v:
                try:
                    v = date.fromisoformat(str(v)[:10])
                except ValueError:
                    pass
            c = ws.cell(row=r, column=j, value=None if v in ("", "—") else v)
            c.border, c.font = box, Font(size=9)
            if kind == "mt":
                c.number_format = "#,##0.000"
            elif kind == "date":
                c.number_format = "dd.mm.yyyy"
        r += 1
    if totals:
        for j, (key, _, kind) in enumerate(columns, start=1):
            c = ws.cell(row=r, column=j, value=totals.get(key))
            c.font, c.fill, c.border = Font(bold=True, size=9), PatternFill("solid", fgColor=light), box
            if kind == "mt":
                c.number_format = "#,##0.000"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
