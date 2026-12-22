"""Excel reconciliation report export."""
from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .config import COMPANY

HEAD_FILL = PatternFill("solid", fgColor="0F2A4A")
HEAD_FONT = Font(color="FFFFFF", bold=True)
THIN = Side(style="thin", color="D0D7E2")
SEV_FILL = {"critical": "FDE2E1", "warning": "FEF3C7", "info": "E0ECFF",
            "match": "DCFCE7", "mismatch": "FDE2E1", "review": "FEF3C7"}


def _sheet(wb, title, headers, rows, widths=None):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for c in ws[1]:
        c.fill, c.font, c.alignment = HEAD_FILL, HEAD_FONT, Alignment(vertical="center", wrap_text=True)
    for r in rows:
        ws.append(r)
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
        for c in row:
            c.border = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
    for i, h in enumerate(headers, start=1):
        ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(h, max(12, min(40, len(h) + 4)))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def build_report(s: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)

    rows = []
    for c in s["customers"]:
        k, p = c["kpi"], c["proc"] or {}
        rows.append([c["name"], k["coils"], k["open_coils"], k["received"], k["disp"], k["rm"], k["wip"], k["fg"],
                     k["scrap"], k["stock"], p.get("wip"), p.get("pending"), p.get("disp"),
                     c["issues"]["critical"], c["issues"]["warning"], c["status"].upper()])
    t = s["totals"]
    rows.append(["TOTAL", t["coils"], t["open_coils"], t["received"], t["disp"], t["rm"], t["wip"], t["fg"], t["scrap"],
                 t["stock"], t["proc_wip"], t["proc_pending"], None, s["health"]["issues"]["critical"],
                 s["health"]["issues"]["warning"], ""])
    ws = _sheet(wb, "Customer KPI", ["Customer", "Coils", "Open coils", "Received MT", "Dispatched MT", "RM MT",
                                     "WIP MT", "FG MT", "Scrap MT", "Stock in hand MT", "Proc. WIP MT",
                                     "Proc. undispatched MT", "Proc. dispatched MT", "Critical", "Warnings", "Status"],
                rows, {"Customer": 28})
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    ws.insert_rows(1, 2)
    ws["A1"] = f"{COMPANY} – Stock Reconciliation Report · Snapshot {s['date']}"
    ws["A1"].font = Font(size=14, bold=True, color="0F2A4A")
    ws.freeze_panes = "A4"

    crow = []
    for c in s["customers"]:
        for m in c["compare"]:
            crow.append([c["name"], m["metric"], m["customer"], m["fg_sheet"], m["processing"], m["variance"],
                         m["status"].upper(), m["note"]])
    ws = _sheet(wb, "Comparison", ["Customer", "Metric", "Customer file MT", "FG sheet MT", "Processing MT",
                                   "Variance MT", "Status", "Basis"], crow, {"Basis": 70, "Customer": 26})
    for r in ws.iter_rows(min_row=2):
        st = str(r[6].value).lower()
        if st in SEV_FILL:
            r[6].fill = PatternFill("solid", fgColor=SEV_FILL[st])

    irows = [[i["severity"].upper(), i["title"], i["customer"], i["coil"], i["message"], i["expected"], i["actual"],
              i["variance"], i["source"]] for i in s["issues"]]
    ws = _sheet(wb, "Issues", ["Severity", "Rule", "Customer", "Coil", "Detail", "Expected", "Actual", "Variance",
                               "Source"], irows, {"Detail": 90, "Rule": 38, "Coil": 30, "Source": 28})
    for r in ws.iter_rows(min_row=2):
        r[0].fill = PatternFill("solid", fgColor=SEV_FILL.get(str(r[0].value).lower(), "FFFFFF"))

    orows = []
    for c in s["customers"]:
        for x in s["details"][c["code"]]["coils"]:
            if x["status"] == "OPEN" or x["flags"]:
                orows.append([c["name"], x["coil"], x["recv_date"], x["age"], x["grade"], x["thick"], x["width"],
                              x["net"], x["disp"], x["rm"], x["wip"], x["fg"], x["scrap"], x["fg_sheet_pending"],
                              x["proc_wip"], x["proc_pending"], x["status"], ", ".join(x["flags"])])
    _sheet(wb, "Open & flagged coils", ["Customer", "Coil", "Received", "Age d", "Grade", "Thick", "Width", "Net",
                                        "Dispatched", "RM", "WIP", "FG", "Scrap", "FG sheet pending", "Proc WIP",
                                        "Proc undispatched", "Status", "Flags"], orows,
           {"Coil": 32, "Flags": 50, "Customer": 24})

    if s.get("processing"):
        prow = [[x["date"], x["coil"], x["customer"], x["grade"], x["thick"], x["width"], x["planned"], x["wip"],
                 x["condition"]] for x in s["processing"]["wip_list"]]
        _sheet(wb, "Processing WIP", ["Date", "Coil", "Customer", "Grade", "Thick", "Width", "Planned MT", "WIP MT",
                                      "Processing condition"], prow, {"Coil": 32, "Processing condition": 50})

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
