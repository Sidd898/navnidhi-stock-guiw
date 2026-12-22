"""Detect a customer's RM-entry template directly from its Excel workbook.

Nothing here is customer-specific: the RM sheet is located by its headers, every column is
mapped to a canonical role by header synonyms (unknown columns become custom fields), the
derived-value formulas are read from the cells themselves, and option lists / numeric ranges /
required-ness are measured from the data.
"""
from __future__ import annotations

import ast
import re
import statistics
from collections import Counter
from datetime import date, datetime

import openpyxl
from openpyxl.utils import get_column_letter

from ..utils import is_num, norm, text, to_date, to_num

MAX_COL = 40
RECENT = 120          # rows used to measure "current practice" (fill rates, options)

# canonical key -> (header synonyms (normalised, exact), substring synonyms)
SYNONYMS: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = [
    ("recv_date", ("RECVDATE", "RECEIVEDDATE", "RECEIPTDATE", "INWARDDATE"), ()),
    ("today", ("TODAY",), ()),
    ("aging", ("AGING", "AGEING"), ()),
    ("party", ("JWCUSTOMER",), ()),
    ("challan", (), ("CHALLAN", "CALLAN")),
    ("mother_coil", ("MOTHERCOIL",), ()),
    ("coil_no", ("NAVNIDHICOILNO", "COILNO"), ()),
    ("batch_no", ("BATCHNO",), ()),
    ("grade", ("GRADE",), ()),
    ("thick", ("THICK", "THICKNESS"), ()),
    ("width", ("WIDTH",), ()),
    ("length", ("LENGTH",), ()),
    ("finish", ("FINISH",), ()),
    ("edge", ("EDGECONDITION", "EDGE"), ()),
    ("nos", ("NOS", "NOOFSHEET", "NOOFSHEETS", "PCS"), ()),
    ("net_wt", ("NETWT", "NETWEIGHT"), ()),
    ("dispatched", ("DISPATCHEDQTY",), ()),
    ("avail_rm", ("AVAILABLEQTYRM",), ()),
    ("wip", ("WIP",), ()),
    ("avail_fg", ("AVAILABLEQTYFG",), ()),
    ("scrap", ("SCRAP",), ()),
    ("scrap_adjust", ("SCRAPADJUST", "SCRAPADJEST", "SCRAPADJ"), ()),
    ("ilp_wt", ("NETWTWITHILP",), ()),
    ("bal_scrap", ("BALSCRAP", "BALANCESCRAP"), ()),
    ("remarks", ("REMARKS", "REMARK"), ()),
    ("location", ("UNLOADINGPOINT", "LOCATION"), ()),
    ("scrap_invoice_no", ("SCRAPINVOICENO",), ()),
    ("invoice_no", ("INVOICENO", "INCOICENO"), ()),
]

# canonical meaning of each key (for the UI) and its lifecycle stage
META = {
    "recv_date": ("Receipt date", "date", "input"),
    "today": ("Today", "date", "system"),
    "aging": ("Aging (days)", "number", "system"),
    "party": ("J/W customer", "text", "input"),
    "challan": ("Challan no.", "text", "input"),
    "mother_coil": ("Mother coil", "text", "input"),
    "coil_no": ("Navnidhi coil no.", "text", "input"),
    "batch_no": ("Mill batch no.", "text", "input"),
    "grade": ("Grade", "text", "input"),
    "thick": ("Thickness (mm)", "number", "input"),
    "width": ("Width (mm)", "number", "input"),
    "length": ("Length", "text", "input"),
    "finish": ("Finish", "text", "input"),
    "edge": ("Edge condition", "text", "input"),
    "nos": ("Quantity (nos)", "number", "input"),
    "net_wt": ("Net weight (MT)", "number", "input"),
    "dispatched": ("Dispatched qty", "number", "lifecycle"),
    "avail_rm": ("Available RM", "number", "computed"),
    "wip": ("WIP", "number", "lifecycle"),
    "avail_fg": ("Available FG", "number", "lifecycle"),
    "scrap": ("Scrap", "number", "computed"),
    "scrap_adjust": ("Scrap adjust", "number", "lifecycle"),
    "ilp_wt": ("Net wt with ILP", "number", "lifecycle"),
    "bal_scrap": ("Balance scrap", "number", "computed"),
    "remarks": ("Remarks", "text", "input"),
    "location": ("Location (unloading point)", "text", "input"),
    "invoice_no": ("Invoice no.", "text", "lifecycle"),
    "scrap_invoice_no": ("Scrap invoice no.", "text", "lifecycle"),
}
ALWAYS_REQUIRED = {"recv_date", "coil_no", "net_wt"}
FREE_TEXT = {"remarks", "mother_coil"}          # notes are never mandatory
OPTION_FIELDS = {"grade", "finish", "edge", "length", "location", "party"}
NUMERIC_FIELDS = {"thick", "width", "nos", "net_wt"}
LEDGER_KEYS = ("net_wt", "dispatched", "avail_rm", "wip", "avail_fg")

_REF = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)")


class TemplateError(Exception):
    pass


# --------------------------------------------------------------------------- header → canonical keys
def map_headers(headers: dict[int, str]) -> dict[int, str]:
    """col -> canonical key. Coil column precedence: NAVNIDHI COIL NO > COIL NO. > Batch No."""
    out: dict[int, str] = {}
    used: set[str] = set()
    normed = {c: norm(h) for c, h in headers.items()}
    for key, exact, subs in SYNONYMS:
        for c, n in normed.items():
            if c in out or key in used:
                continue
            if n in exact or any(s in n for s in subs):
                out[c] = key
                used.add(key)
    # a sheet without a Navnidhi/COIL column uses "Batch No" as the coil number
    if "coil_no" not in used:
        bc = next((c for c, k in out.items() if k == "batch_no"), None)
        if bc is not None:
            out[bc] = "coil_no"
    for c, h in headers.items():
        if c not in out:
            slug = re.sub(r"[^a-z0-9]+", "_", h.lower()).strip("_") or f"col_{c}"
            out[c] = f"x_{slug}"
    return out


# --------------------------------------------------------------------------- formula handling
def canonical_formula(expr: str, row: int, colmap: dict[str, str]) -> str | None:
    """'=N12-O12-P12-R12-Q12' -> 'net_wt - dispatched - avail_rm - avail_fg - wip'.
    Returns None for row-specific manual arithmetic (no same-row references)."""
    body = expr.lstrip("=").lstrip("+")
    refs = list(_REF.finditer(body))
    if not refs or any(int(m.group(2)) != row for m in refs):
        return None
    if any(m.group(1) not in colmap for m in refs):
        return None
    out = _REF.sub(lambda m: f" {colmap[m.group(1)]} ", body)
    out = re.sub(r"\s+", " ", out.replace("-", " - ").replace("+", " + ").replace("*", " * ").replace("/", " / "))
    return out.strip()


_ALLOWED = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load,
            ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd)


def evaluate(expr: str, values: dict[str, float]) -> float:
    tree = ast.parse(expr, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise ValueError(f"unsupported token in formula: {expr}")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant):
            return float(n.value)
        if isinstance(n, ast.Name):
            return float(values.get(n.id) or 0.0)
        if isinstance(n, ast.UnaryOp):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        a, b = ev(n.left), ev(n.right)
        if isinstance(n.op, ast.Add):
            return a + b
        if isinstance(n.op, ast.Sub):
            return a - b
        if isinstance(n.op, ast.Mult):
            return a * b
        return a / b if b else 0.0
    return ev(tree)


def pretty_formula(expr: str, labels: dict[str, str]) -> str:
    return re.sub(r"[a-z_]+", lambda m: labels.get(m.group(), m.group()), expr)


# --------------------------------------------------------------------------- sheet location
def _rows(ws) -> list[list]:
    out, blanks = [], 0
    for r in ws.iter_rows(max_col=MAX_COL, values_only=True):
        r = list(r) + [None] * (MAX_COL - len(r))
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in r):
            blanks += 1
            if blanks > 300:
                break
        else:
            blanks = 0
        out.append(r)
    return out


def _header_index(rows: list[list]) -> int | None:
    for i, r in enumerate(rows[:15]):
        cells = {norm(v) for v in r if v is not None}
        if any("NETWT" in c for c in cells) and any("AVAILABLEQTYRM" in c for c in cells):
            return i
    return None


def _cell_date(v) -> str | None:
    d = to_date(v) if isinstance(v, (date, datetime)) else None
    return d.isoformat() if d else None


# --------------------------------------------------------------------------- main entry point
def detect(path, customer_code: str) -> dict:
    """Return dict(template=..., rows=[canonical row dicts]) for the RM sheet in `path`."""
    from io import BytesIO
    from pathlib import Path
    from ..parsers import _trim_wide                  # only columns 1…MAX_COL are read: skip the rest (~10x faster)
    content = _trim_wide(path if isinstance(path, (bytes, bytearray)) else Path(path).read_bytes())
    wb_f = openpyxl.load_workbook(BytesIO(content), read_only=True, data_only=False)
    wb_v = openpyxl.load_workbook(BytesIO(content), read_only=True, data_only=True)
    sheet = None
    for ws in wb_v.worksheets:
        rows_v = _rows(ws)
        hi = _header_index(rows_v)
        if hi is not None:
            sheet = ws.title
            break
    if sheet is None:
        raise TemplateError("No RM sheet (headers 'Net Wt' + 'Available Qty RM') found.")
    rows_f = _rows(wb_f[sheet])
    header = rows_v[hi]
    headers = {c: text(v) for c, v in enumerate(header) if text(v)}
    colmap_idx = map_headers(headers)                                   # 0-based col -> key
    letters = {get_column_letter(c + 1): k for c, k in colmap_idx.items()}
    key_col = {k: c for c, k in colmap_idx.items()}
    if "coil_no" not in key_col or "net_wt" not in key_col:
        raise TemplateError("RM sheet has no coil-number or Net Wt column.")

    # ---- data rows (coil present and numeric Net Wt)
    data: list[tuple[int, list, list]] = []
    for i in range(hi + 1, len(rows_v)):
        rv = rows_v[i]
        rf = rows_f[i] if i < len(rows_f) else [None] * MAX_COL
        if text(rv[key_col["coil_no"]]) and is_num(rv[key_col["net_wt"]]):
            data.append((i + 1, rv, rf))       # excel row number (1-based)
    if not data:
        raise TemplateError("RM sheet has no data rows.")
    recent = data[-RECENT:]

    # ---- formulas per column
    formulas: dict[str, dict] = {}
    for c, key in colmap_idx.items():
        pats: Counter = Counter()
        sample: dict[str, str] = {}
        for excel_row, _rv, rf in data:
            v = rf[c]
            if isinstance(v, str) and v.startswith("="):
                canon = canonical_formula(v, excel_row, letters)
                if canon:
                    pats[canon] += 1
                    sample.setdefault(canon, f"{v}  (row {excel_row})")
        if pats:
            expr, n = pats.most_common(1)[0]
            formulas[key] = dict(expr=expr, rows=n, coverage=round(n / len(data), 3), excel=sample[expr],
                                 column=get_column_letter(c + 1), header=headers[c],
                                 alternates=[dict(expr=e, rows=k) for e, k in pats.most_common()[1:4]])

    # ---- fields
    fields = []
    for c in sorted(colmap_idx):
        key = colmap_idx[c]
        label, kind, role = META.get(key, (headers[c], "text", "input"))
        vals_all = [rv[c] for _, rv, _ in data]
        vals_recent = [rv[c] for _, rv, _ in recent]
        filled_recent = [v for v in vals_recent if text(v) not in ("", "-")]
        fill = round(len(filled_recent) / len(recent), 3)
        f = dict(key=key, header=headers[c], label=label, column=get_column_letter(c + 1), order=len(fields),
                 kind=kind, role=role, custom=key.startswith("x_"), fill_recent=fill,
                 fill_all=round(sum(1 for v in vals_all if text(v) not in ("", "-")) / len(data), 3))
        if key in formulas and formulas[key]["coverage"] >= 0.5:
            f["role"] = "computed"
            f["formula"] = formulas[key]["expr"]
        if key.startswith("x_"):
            # unknown customer column: an input if people type into it, else lifecycle
            f["role"] = "input" if f["fill_recent"] >= 0.05 else "lifecycle"
            f["kind"] = "number" if filled_recent and all(is_num(v) for v in filled_recent) else "text"
        f["required"] = f["role"] == "input" and (key in ALWAYS_REQUIRED or (fill >= 0.9 and key not in FREE_TEXT))
        if key in OPTION_FIELDS or (f["custom"] and f["kind"] == "text"):
            cnt = Counter(text(v).upper() for v in vals_recent if text(v) not in ("", "-"))
            cnt_all = Counter(text(v).upper() for v in vals_all if text(v) not in ("", "-"))
            for k2, n2 in cnt_all.items():          # keep historic values, ranked after recent ones
                cnt.setdefault(k2, 0)
                cnt[k2] += n2 / 1000
            if len(cnt_all) <= 80:
                f["options"] = [dict(value=v, count=int(round(cnt_all[v]))) for v, _ in cnt.most_common(40)]
            if cnt:
                f["default"] = cnt.most_common(1)[0][0]
        if key in NUMERIC_FIELDS:
            nums = [to_num(v) for v in vals_all if is_num(v) and to_num(v) > 0]
            if nums:
                nums.sort()
                q = lambda p: nums[min(len(nums) - 1, int(p * (len(nums) - 1)))]  # noqa: E731
                f["stats"] = dict(min=nums[0], max=nums[-1], p01=q(0.01), p99=q(0.99),
                                  median=statistics.median(nums), n=len(nums),
                                  common=[v for v, _ in Counter(nums).most_common(8)])
            if key == "nos":
                coil_nos = [to_num(rv[c]) for _, rv, _ in data
                            if "length" in key_col and text(rv[key_col["length"]]).upper() == "COIL" and is_num(rv[c])]
                if coil_nos:
                    f["default_for_coil"] = Counter(coil_nos).most_common(1)[0][0]
        if key == "length":
            vals = [text(v).upper() for v in vals_recent if text(v)]
            f["coil_share"] = round(sum(1 for v in vals if v == "COIL") / max(1, len(vals)), 3)
        if key == "challan":
            f["recent"] = list(dict.fromkeys(text(rv[c]) for _, rv, _ in reversed(recent) if text(rv[c])))[:12]
            shapes = Counter(_shape(v) for v in f["recent"])
            f["shape"] = shapes.most_common(1)[0][0] if shapes else None
        fields.append(f)

    # ---- verified business rules
    rules = _rules(data, key_col, formulas)

    # ---- canonical rows
    rows = []
    for excel_row, rv, _rf in data:
        rec = {"_row": excel_row}
        for c, key in colmap_idx.items():
            v = rv[c]
            if key in ("recv_date", "today"):
                rec[key] = _cell_date(v) or (to_date(v).isoformat() if to_date(v) else None)
            elif key in ("net_wt", "dispatched", "avail_rm", "wip", "avail_fg", "scrap", "scrap_adjust",
                         "ilp_wt", "bal_scrap"):
                rec[key] = to_num(v) if is_num(v) else (None if v in (None, "") else 0.0)
            else:
                rec[key] = text(v)
        if rec.get("scrap") is None:
            rec["scrap"] = round(to_num(rec.get("net_wt")) - sum(to_num(rec.get(k)) for k in LEDGER_KEYS[1:]), 6)
        rows.append(rec)

    labels = {f["key"]: f["header"] for f in fields}
    for fx in formulas.values():
        fx["display"] = pretty_formula(fx["expr"], labels)
    tpl = dict(customer=customer_code, sheet=sheet, header_row=hi + 1, rows=len(data), fields=fields,
               formulas=formulas, rules=rules)
    return dict(template=tpl, rows=rows)


def _shape(v: str) -> str:
    return re.sub(r"\d", "9", re.sub(r"[A-Za-z]", "A", v.strip()))


def _rules(data, key_col, formulas) -> dict:
    """Measure the inward rule & ledger identity directly from the rows."""
    def g(rv, k):
        return to_num(rv[key_col[k]]) if k in key_col else 0.0
    untouched = [rv for _, rv, _ in data
                 if all(abs(g(rv, k)) < 1e-9 for k in ("dispatched", "wip", "avail_fg"))]
    rm_eq_net = sum(1 for rv in untouched if abs(g(rv, "avail_rm") - g(rv, "net_wt")) < 0.0005)
    ident_ok = 0
    for _, rv, _ in data:
        s = to_num(rv[key_col["scrap"]]) if "scrap" in key_col and is_num(rv[key_col["scrap"]]) else None
        if s is None:
            continue
        if abs(g(rv, "net_wt") - (g(rv, "dispatched") + g(rv, "avail_rm") + g(rv, "wip") + g(rv, "avail_fg") + s)) < 0.0105:
            ident_ok += 1
    return dict(
        receipt=dict(rule="Available Qty RM = Net Wt on receipt (nothing dispatched / in WIP / in FG yet)",
                     untouched_rows=len(untouched), confirmed=rm_eq_net,
                     confidence=round(rm_eq_net / len(untouched), 3) if untouched else None),
        identity=dict(rule="Net Wt = Dispatched + Available RM + WIP + Available FG + Scrap",
                      rows=len(data), holds=ident_ok, share=round(ident_ok / len(data), 3)),
        scrap_formula=formulas.get("scrap", {}).get("expr"),
        bal_scrap_formula=formulas.get("bal_scrap", {}).get("expr"),
    )
