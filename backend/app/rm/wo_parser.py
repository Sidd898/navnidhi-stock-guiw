"""Parse a Navnidhi "JOB WORK ORDER NSL-…" workbook into processing-file lines.

Layout (sheet "COIL", studied on NSL-1247/1251/1252/1254/1277):

* header block — ``Job Work Order : JOB WORK ORDER NSL- 1247/ 26-27``, ``Customer Job work REF`` →
  ``WORK ORDER NO. : NGI/26-27/322``, ``CUSTOMER`` → ``NG``, ``Job Work Order Date : 26.10.2026``,
  ``Process Centre : NSL``, ``From Cutter: BAN`` (``Bansal Cutter``) and free instructions in row 6.
* table — header row ``Location | Batch / Coil No | Product | Thickness | Width | Length | PCS | COIL WT |
  <cutting plan> | Finish (Finish Size in mm.) | Qty MT | <pallets> | Packing | … | Details``.
  A coil row carries the input coil (with its weight); the rows below it carry the outputs
  (``149 X COIL``, ``1000 X 2130``, ``BAL-50``) with their quantity, ``SCRAP`` lines, the unloading
  point (``POINT-1``) and notes. ``REPLAN - 149 WIDTH - 2 PARTS`` / ``BAL SLIT PLAN - 144 - 2 PARTS``
  open a sub-plan that re-slits an output of the main plan — the parent output is then an
  intermediate and only its children go to the processing file (verified against NSL-1251).
* ``Ready Material Total`` closes the table.

NOS (processing file) = strips in the plan ``(n)`` × parent multiplicity × equal parts, e.g. NSL-1251
``1520 > 149 (2) + …`` then ``149 > 20 (7)`` in 2 parts → 28 strips of 20 mm (matches the register).
Equal parts come from the line's details (``… - 2 EQUAL PARTS``, ``- 3 EQUAL PART``) or, when the line says nothing,
from the coil instruction above the coil (``PROCESS IN SIX EQUAL PARTS``) — that applies to every output of the
coil including the balance. Numbers may be digits or words. Verified against the register for NSL-1298
(``620 > 136 (4)`` in TWO parts → 136 = 8, BAL-66 = 2; SIX parts → 435/136/BAL-39 = 6 each) and NSL-1314.
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime

import openpyxl


class WorkOrderError(ValueError):
    pass


def _t(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"[ \t]+", " ", str(v)).strip()


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _key(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def clean_coil(v) -> str:
    """'NG-1482-\\nXY251001200666-002-01' -> 'NG-1482-XY251001200666-002-01'."""
    s = re.sub(r"\s+", "", str(v or "")).upper()
    return s.strip("-")


def to_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = _t(v)
    m = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", s)
    if m:
        d, mth, y = (int(x) for x in m.groups())
        y = y + 2000 if y < 100 else y
        try:
            return date(y, mth, d)
        except ValueError:
            return None
    return None


WO_RX = re.compile(r"NSL\s*-?\s*(\d+)\s*(?:/\s*(\d{2}\s*-\s*\d{2}))?", re.I)
SUB_RX = re.compile(r"^(?:RE\s*-?\s*PLAN|BAL(?:ANCE)?\s+SLIT\s+PLAN)\b", re.I)
POINT_RX = re.compile(r"^POINT\s*[-:]?\s*(\d+)\s*$", re.I)
TOL_RX = re.compile(r"TOLERANCE|FLATNESS|BURR\s*HEIGHT|^REMARKS\s*:?\s*$|^(WIDTH|LENGTH|THICKNESS)\s*:.*\(\s*[+-]\s*\)", re.I)


def _size(size: str) -> tuple[str, str]:
    """Finish size -> (WIDTH, LENGTH) as written in the processing file."""
    s = size.upper().replace("×", "X").strip()
    m = re.match(r"^\s*BAL(?:ANCE)?\s*[-:]?\s*([\d.]+)\s*$", s)
    if m:
        return f"{_t(_num(m.group(1)))}-BAL", "COIL"
    m = re.match(r"^\s*([\d.]+)\s*[X*]\s*([\d.]+|COIL)\s*$", s)
    if m:
        w = _num(m.group(1))
        ln = m.group(2)
        return _t(w), ("COIL" if ln == "COIL" else _t(_num(ln)))
    m = re.match(r"^\s*([\d.]+)\s*$", s)
    if m:
        return _t(_num(m.group(1))), "COIL"
    return s, "COIL"


def _plan_mult(plan: str) -> dict[str, int]:
    """'1520 > 149 (2) + 210 + 258 + 122 (5) + BALANCE' -> {'149': 2, '210': 1, '258': 1, '122': 5}."""
    if ">" not in plan:
        return {}
    out = {}
    for tok in plan.split(">", 1)[1].split("+"):
        m = re.match(r"^\s*([\d.]+)\s*(?:\(\s*(\d+)\s*\))?\s*$", tok)
        if m:
            out[_t(_num(m.group(1)))] = int(m.group(2) or 1)
    return out


_NUM_WORDS = dict(ONE=1, TWO=2, THREE=3, FOUR=4, FIVE=5, SIX=6, SEVEN=7, EIGHT=8, NINE=9, TEN=10, ELEVEN=11,
                  TWELVE=12)
_PARTS_RX = re.compile(r"\b(\d+|" + "|".join(_NUM_WORDS) + r")\s*(?:EQUAL\s*)?PARTS?\b", re.I)


def _parts(text: str) -> int:
    """'… - 2 EQUAL PARTS' / 'TWO EQUAL PART' / 'PROCESS IN SIX EQUAL PARTS' / '3 PARTS' -> 2 / 2 / 6 / 3, else 1."""
    m = _PARTS_RX.search(text or "")
    if not m:
        return 1
    n = m.group(1).upper()
    return int(n) if n.isdigit() else _NUM_WORDS[n]


def _has_parts(text: str) -> bool:
    return bool(_PARTS_RX.search(text or ""))


def _coil_parts(notes: list[str]) -> int:
    """Coil-level instruction written above the coil, e.g. 'PROCESS IN SIX EQUAL PARTS' (NSL-1298) — the whole coil is
    processed in that many equal parts, so every output of the coil (balance included) comes out that many times."""
    for n in notes or []:
        if _has_parts(n) and not re.search(r"\bWIDTH\b|>", n, re.I):     # not a re-plan header / plan text
            return _parts(n)
    return 1


def parse(content: bytes, filename: str = "") -> dict:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    except Exception as exc:  # noqa: BLE001
        raise WorkOrderError(f"Not a readable .xlsx workbook: {exc}") from exc
    rows, sheet = None, None
    for ws in wb.worksheets:
        grid = [list(r) for r in ws.iter_rows(min_row=1, max_row=400, max_col=40, values_only=True)]
        if any(any("COIL NO" in _t(v).upper() and "BATCH" in _t(v).upper() for v in r) for r in grid[:40]):
            rows, sheet = grid, ws.title
            break
    wb.close()
    if rows is None:
        raise WorkOrderError("No 'Batch / Coil No' table found — is this a Navnidhi job work order?")
    W = max(len(r) for r in rows)
    rows = [r + [None] * (W - len(r)) for r in rows]

    # ------------------------------------------------------------------ header block
    hi = next(i for i, r in enumerate(rows) if any("COIL NO" in _t(v).upper() and "BATCH" in _t(v).upper() for v in r))

    def after(label_rx, upto=hi):
        rx = re.compile(label_rx, re.I)
        for r in rows[:upto]:
            for j, v in enumerate(r):
                if rx.match(_t(v)):
                    for x in r[j + 1:]:
                        if _t(x) and _t(x) not in (":", "-"):
                            return x
        return None

    wo_text = _t(after(r"^Job\s*Work\s*Order\s*:?$"))
    if not wo_text:
        wo_text = next((_t(v) for r in rows[:hi] for v in r if WO_RX.search(_t(v)) and "JOB WORK ORDER" in _t(v).upper()), "")
    m = WO_RX.search(wo_text)
    if not m:
        raise WorkOrderError("Job work order number (JOB WORK ORDER NSL-…) not found in the header")
    wo_num = int(m.group(1))
    fy = re.sub(r"\s", "", m.group(2) or "")
    wo_key = f"NSL-{wo_num}" + (f"/{fy}" if fy else "")
    customer_ref = _t(after(r"^Customer\s*Job\s*work\s*REF"))
    customer = _t(after(r"^CUSTOMER$"))
    wo_date = to_date(after(r"^Job\s*Work\s*Order\s*Date"))
    cust_date = to_date(after(r"^Customer\s*Job\s*work\s*Date"))
    centre = _t(after(r"^Process\s*Cent(re|er)"))
    cutter_code = _t(after(r".*From\s*Cutter\s*:?\s*$"))
    cutter_name = ""
    instructions = []
    for i, r in enumerate(rows[:hi]):
        cells = [_t(v) for v in r]
        if any(re.match(r"^Please arrange", c, re.I) for c in cells) and i + 1 < hi:
            cutter_name = next((c for c in (_t(v) for v in rows[i + 1]) if c), "")
        if any(re.match(r"^CUSTOMER$", c, re.I) for c in cells):
            j_lbl = next((j for j, c in enumerate(cells) if re.match(r"^Job\s*Work\s*Order\s*Date", c, re.I)), len(cells))
            j_cus = next(j for j, c in enumerate(cells) if re.match(r"^CUSTOMER$", c, re.I))
            vals = [c for c in cells[j_cus + 1:j_lbl] if c]
            instructions += vals[1:]                       # first value is the customer itself
    if not customer:
        raise WorkOrderError("CUSTOMER not found in the work order header")
    if not wo_date:
        raise WorkOrderError("Job Work Order Date not found / not a date")

    # ------------------------------------------------------------------ table columns
    h = [_t(v).upper() for v in rows[hi]]
    h_up = [_t(v).upper() for v in rows[hi - 1]] if hi else [""] * W

    def col(*names, default=None):
        """First column whose header matches — the patterns are tried in priority order, each over all columns."""
        for n in names:
            for alt in n.split("|"):
                for j, x in enumerate(h):
                    if x and re.fullmatch(alt, x):
                        return j
        return default

    def finish_col() -> int:
        """The finished-size column. Newer orders also carry a surface 'Finish' column (2B, BA, N4 …) in the input
        block (NSL-1317), so prefer the 'Finish (Finish Size in mm.)' header, else the Finish column holding sizes."""
        sized = col(r"FINISH.*SIZE.*")
        if sized is not None:
            return sized
        cands = [j for j, x in enumerate(h) if x.startswith("FINISH")]
        if not cands:
            return 9
        size_rx = re.compile(r"^\s*(BAL(ANCE)?\s*[-:]?\s*)?[\d.]+\s*([X*×]\s*([\d.]+|COIL))?\s*$|^\s*(SCRAP|TRIM(MING)?)\s*$", re.I)
        sample = rows[hi + 1:hi + 120]
        return max(cands, key=lambda j: (sum(1 for r in sample if size_rx.match(_t(r[j]))), j))

    c_loc = col(r"LOCATION", default=0)
    c_coil = col(r"BATCH\s*/\s*COIL\s*NO\.?", default=1)
    c_grade = col(r"PRODUCT|GRADE", default=2)
    c_thk = col(r"THICKNESS|THK", default=3)
    c_wid = col(r"WIDTH", default=4)
    c_len = col(r"LENGTH", default=5)
    c_pcs = col(r"PCS|NOS", default=6)
    c_wt = col(r"COIL\s*WT\.?|WEIGHT|WT", default=7)
    c_fin = finish_col()
    c_qty = col(r"QTY\s*MT|QTY", default=c_fin + 1)
    c_plan = c_fin - 1 if c_fin - 1 > c_wt else None
    c_pal = next((j for j, x in enumerate(h_up) if "PALLET" in x), None)
    c_pack = col(r"PACKING")
    c_det = col(r"DETAILS")
    end = next((i for i in range(hi + 1, len(rows)) if re.match(r"^READY\s*MATERIAL\s*TOTAL", _t(rows[i][0]), re.I)), len(rows))
    body = rows[hi + 1:end]
    if c_det is not None:                                  # 'Details' header sits one column left of its values
        cnt = {j: sum(1 for r in body if _t(r[j])) for j in (c_det, c_det + 1) if j < W}
        c_det = max(cnt, key=lambda j: (cnt[j], j))
    else:
        # some orders (NSL-1298/1314) leave the processing-condition column without a header — find it by content:
        # the column right of the finished size whose cells on output rows read like 'WSLT + METAL PACKING …'
        cond_rx = re.compile(r"\b(WSLT|NSLT|WCTL|CTL|SLIT\w*|PACKING|LOOSE|PVC)\b", re.I)
        skip = {c_fin, c_qty, c_pal, c_pack}
        out_rows = [r for r in body if _t(r[c_fin]) and _num(r[c_qty]) is not None]
        score = {j: sum(1 for r in out_rows if cond_rx.search(_t(r[j])) and "+" in _t(r[j]))
                 for j in range(c_qty + 1, W) if j not in skip}
        best = max(score, key=lambda j: (score[j], -j), default=None)
        c_det = best if best is not None and score[best] else None

    # ------------------------------------------------------------------ walk the table
    coils: list[dict] = []
    wo_notes: list[str] = []
    pending_notes: list[str] = []
    cur = None
    sub = None
    for off, r in enumerate(body):
        n = hi + 2 + off
        coil_v, wt = _t(r[c_coil]), _num(r[c_wt])
        plan_v = _t(r[c_plan]) if c_plan is not None else ""
        fin_v, qty = _t(r[c_fin]), _num(r[c_qty])
        if coil_v and wt is not None:                       # ---- new input coil
            cur = dict(row=n, coil_raw=str(r[c_coil]), coil=clean_coil(r[c_coil]), location=_t(r[c_loc]),
                       grade=_t(r[c_grade]), thick=_num(r[c_thk]), width=_num(r[c_wid]), length=_t(r[c_len]),
                       pcs=_num(r[c_pcs]), coil_wt=round(wt, 3), plan="", point=None, notes=pending_notes, outputs=[],
                       scrap=[], subs=[])
            pending_notes, sub = [], None
            coils.append(cur)
        elif coil_v and cur is not None:                    # ---- unloading point / note under the coil
            pm = POINT_RX.match(coil_v)
            if pm:
                cur["point"] = f"POINT-{pm.group(1)}"
            else:
                cur["notes"].append(coil_v)
        if plan_v:
            if SUB_RX.match(plan_v) and cur is not None:     # ---- REPLAN / BAL SLIT PLAN header
                pw = re.search(r"-\s*([\d.]+)\s*(?:MM\s*)?(?:WIDTH)?", plan_v)
                is_bal = bool(re.match(r"^BAL", plan_v, re.I))
                sub = dict(header=plan_v, parent=_t(_num(pw.group(1))) if pw else None, bal=is_bal,
                           parts=_parts(plan_v), plan="", row=n)
                cur["subs"].append(sub)
            elif TOL_RX.search(plan_v):
                wo_notes.append(plan_v)
            elif fin_v and qty is not None and cur is not None:   # plan text on an output row
                if sub is not None and not sub["plan"]:
                    sub["plan"] = plan_v
                elif not cur["plan"]:
                    cur["plan"] = plan_v
                else:
                    cur["notes"].append(plan_v)
            elif ">" in plan_v and cur is not None and not (coil_v and wt is not None) and sub is not None and not sub["plan"]:
                sub["plan"] = plan_v
            else:
                # a note right above a coil row belongs to that coil (e.g. 'APPLY NOVACEL (100) PVC')
                # — also when only other notes sit in between ('APPLY ECOPLAST (80) PVC …' then 'PROCESS IN THREE
                # EQUAL PARTS' then the coil, NSL-1314)
                def note_only(x):
                    return (c_plan is not None and _t(x[c_plan]) and not _t(x[c_coil]) and not _t(x[c_fin])
                            and _num(x[c_qty]) is None)
                nxt = next((x for x in body[off + 1:] if any(_t(v) for v in x) and not note_only(x)), None)
                if nxt is not None and _t(nxt[c_coil]) and _num(nxt[c_wt]) is not None and not (fin_v and qty is not None):
                    pending_notes.append(plan_v)
                elif cur is not None:
                    cur["notes"].append(plan_v)
                else:
                    pending_notes.append(plan_v)
        if fin_v and qty is not None and cur is not None:   # ---- output / scrap line
            line = dict(row=n, size=fin_v, qty=round(qty, 3), pallets=_t(r[c_pal]) if c_pal is not None else "",
                        packing=_t(r[c_pack]) if c_pack is not None else "",
                        details=_t(r[c_det]) if c_det is not None else "", sub=sub["parent"] if sub else None,
                        sub_bal=bool(sub and sub["bal"]))
            if re.fullmatch(r"SCRAP|TRIM(MING)?", fin_v.upper()):
                cur["scrap"].append(line)
            else:
                cur["outputs"].append(line)
    if not coils:
        raise WorkOrderError("The work order has no input coil rows")
    if pending_notes and coils:
        coils[-1]["notes"] += pending_notes

    # ------------------------------------------------------------------ resolve outputs -> processing lines
    warnings: list[str] = []
    for c in coils:
        mult = _plan_mult(c["plan"])
        mains = [o for o in c["outputs"] if o["sub"] is None]
        for s in c["subs"]:
            parent = None
            for o in mains:
                w, _ = _size(o["size"])
                if s["bal"] and (w == f"{s['parent']}-BAL" or w == s["parent"]):
                    parent = o
                elif not s["bal"] and w == s["parent"]:
                    parent = o
                if parent:
                    break
            s["parent_line"] = parent
            if parent is not None:
                parent["replanned"] = True
            else:
                warnings.append(f"{c['coil']}: re-plan '{s['header']}' — parent width {s['parent']} not found in the main plan")
        c["parts"] = _coil_parts(c["notes"])
        lines = []
        for o in c["outputs"]:
            if o.get("replanned"):
                continue
            width, length = _size(o["size"])
            if o["sub"] is None:
                # strips in the plan × equal parts (the line's own '- N EQUAL PARTS', else the coil's 'PROCESS IN N …')
                nos = mult.get(width, 1) * (_parts(o["details"]) if _has_parts(o["details"]) else c["parts"])
            else:
                s = next((x for x in c["subs"] if x["parent"] == o["sub"] and x["bal"] == o["sub_bal"]), None)
                child = _plan_mult(s["plan"]).get(width, 1) if s else 1
                pmult = 1
                if s and s.get("parent_line") is not None:
                    pw, _ = _size(s["parent_line"]["size"])
                    pmult = mult.get(pw, 1)
                parts = (s["parts"] if s and s["parts"] > 1
                         else _parts(o["details"]) if _has_parts(o["details"]) else c["parts"])
                nos = child * pmult * parts
            lines.append(dict(row=o["row"], size=o["size"], width=width, length=length, nos=nos, qty=o["qty"],
                              packing=o["packing"], pallets=o["pallets"], condition=o["details"],
                              via=(f"re-plan of {o['sub']}{'-BAL' if o['sub_bal'] else ''}" if o["sub"] else None)))
        c["lines"] = lines
        c["outputs_total"] = round(sum(x["qty"] for x in lines), 3)
        c["scrap_total"] = round(sum(x["qty"] for x in c["scrap"]), 3)
        c["consumed"] = round(c["outputs_total"] + c["scrap_total"], 3)
        if not lines:
            warnings.append(f"{c['coil']}: no finished sizes found under the coil")
        if c["consumed"] - c["coil_wt"] > 0.02:
            warnings.append(f"{c['coil']}: planned {c['consumed']:.3f} MT is more than the coil weight {c['coil_wt']:.3f} MT")
    totals = dict(coils=len(coils), lines=sum(len(c["lines"]) for c in coils),
                  input=round(sum(c["coil_wt"] for c in coils), 3),
                  outputs=round(sum(c["outputs_total"] for c in coils), 3),
                  scrap=round(sum(c["scrap_total"] for c in coils), 3))
    return dict(filename=filename, sheet=sheet, wo_key=wo_key, wo_num=wo_num, fy=fy, wo_text=wo_text,
                customer_ref=customer_ref, customer=customer.upper(), wo_date=wo_date.isoformat(),
                customer_date=cust_date.isoformat() if cust_date else None, process_centre=centre,
                cutter=dict(code=cutter_code, name=cutter_name), instructions=instructions,
                tolerances=[x for x in dict.fromkeys(wo_notes) if not re.match(r"^REMARKS\s*:?\s*$", x, re.I)], coils=coils, totals=totals, warnings=warnings)
