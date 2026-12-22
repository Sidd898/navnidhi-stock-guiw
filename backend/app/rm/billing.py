"""BILLING DETAILS.xlsx — the billing tables per customer, and matching them to FG rows.

Structure found in the real workbook (sheets NG, TENNECO, NEXUS, MARKET, LLABDHI, UB, BHULNI; 306 tables):

* every table starts with a header row whose column A holds the **invoice number** (169 … 508) and whose
  next columns are  Batch no | Description | Thick | Width | Length | Nos | Packets | QTY | price | Challan No. | Date
  (UB / LLABDHI / BHULNI: COIL | DESCRIPTION | THICK | width | length | pcs | Packets | QTY | price | CHALLAN No. |
  CHALLAN DATE | DONE; some tables add a Grade column, one is shifted to column G, a few have no challan columns);
* one line per coil / packet billed (an FG row with Nos 6 is billed as 6 lines), then a total row with only the QTY,
  then blank rows. Packets / Nos / QTY cells are sometimes merged across lines;
* Batch no is the short coil number ('NG-1105', 'NG 952', '1448/1446/1445', 'XY260700101257-02-01');
  a few early NG tables are in kg (QTY 9356 with a total of 9.356).
* invoice N of a table = 'NS/JW/26-27/N' in the FG sheet's Dispatch Invoice No. (206 of the 257 tables whose
  invoice is already in an FG sheet match the FG quantity exactly; the rest differ by the weighed packing).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date, datetime

import openpyxl
from fastapi import HTTPException

from ..utils import norm
from . import fgsheet as fs
from .numbering import identity

def _bill_dir():
    from .. import workspace
    return workspace.data_dir() / "billing"
HEAD = {"batchno": "coil", "batchno.": "coil", "coil": "coil", "coilno": "coil", "coilno.": "coil",
        "description": "desc", "grade": "grade", "thick": "thick", "thickness": "thick", "width": "width",
        "length": "length", "nos": "nos", "pcs": "nos", "packets": "packets", "qty": "qty", "price": "price",
        "challanno.": "challan", "challanno": "challan", "challandate": "challan_date", "date": "challan_date",
        "done": "done", "unloadcoils": "unload"}


def _key(v) -> str:
    return re.sub(r"[\s\-]+", "", str(v).strip().lower())


_QTY_KEY = re.compile(r"^(qty|quantity|qnty|netwt|netweight|weight|wt)(\.|\(.*\)|mt|kg|inmt|inkg)?$")


def _head(k: str) -> str | None:
    """Field of a heading cell — the usual spellings plus 'QTY (MT)', 'Qty.', 'Batch No :', 'Coil Number', 'Challan Dt'."""
    if not k:
        return None
    f = HEAD.get(k) or HEAD.get(k.rstrip(".:"))
    if f:
        return f
    k = k.rstrip(".:")
    if _QTY_KEY.match(k):
        return "qty"
    if k.startswith(("batchno", "coilno", "coilnumber", "batchnumber")):
        return "coil"
    if k.startswith("challanno") or k in ("dcno", "dcno.", "challan"):
        return "challan"
    if k.startswith(("challandate", "challandt", "dcdate")):
        return "challan_date"
    if k in ("noofpcs", "pieces", "pcs.", "nos.", "qtypcs"):
        return "nos"
    if k.startswith("don"):
        return "done"
    return None


_INV_TXT = re.compile(r"(?:^|[^\d])(\d{2,5})\s*$")
_INV_FY = re.compile(r"(\d{2})\s*-\s*(\d{2})\s*/\s*(\d{1,5})\s*$")


def _invoice_cell(v) -> tuple[int | None, str | None]:
    """An invoice number written left of the table: 572, '572', 'INV 572', 'NS/JW/26-27/572' → (572, fy or None)."""
    if isinstance(v, bool) or v in (None, ""):
        return None, None
    if isinstance(v, (int, float)):
        return (int(v), None) if float(v).is_integer() and 0 < v < 100000 else (None, None)
    t = str(v).strip()
    if t.isdigit():
        return int(t), None
    m = _INV_FY.search(t)
    if m:
        return int(m.group(3)), f"{m.group(1)}-{m.group(2)}"
    if re.search(r"inv|bill|ns\s*/|jw", t, re.I):
        m = _INV_TXT.search(t)
        if m:
            return int(m.group(1)), None
    return None, None


def _is_head(ks: list[str]) -> bool:
    fs_ = [_head(k) for k in ks]
    return "coil" in fs_ and "qty" in fs_


def _strips(grid: list[list]) -> list[tuple[int, int]]:
    """Column ranges of billing tables laid side by side on one sheet (one range when they are stacked)."""
    best: list[int] = []
    best_row: list[str] = []
    for row in grid:
        ks = [_key(v) if v is not None else "" for v in row]
        if not _is_head(ks):
            continue
        coils = [j for j, k in enumerate(ks) if _head(k) == "coil"]
        # a 2nd 'coil' heading only starts a new table when a QTY heading sits between the two
        starts = [coils[0]] + [b for a, b in zip(coils, coils[1:]) if any(_head(k) == "qty" for k in ks[a + 1:b])]
        if len(starts) > len(best):
            best, best_row = starts, ks
    if len(best) <= 1:
        return [(0, max((len(r) for r in grid), default=0))]
    out, lo = [], 0
    for n, c in enumerate(best):
        nxt = best[n + 1] if n + 1 < len(best) else None
        if nxt is None:
            out.append((lo, max(len(r) for r in grid)))
            break
        last = max(j for j in range(c, nxt) if best_row[j] and _invoice_cell(best_row[j])[0] is None)  # its last heading
        out.append((lo, last + 1))
        lo = last + 1
    return out


# =========================================================================== storage
def _meta_path():
    return _bill_dir() / "billing.json"


def current() -> dict | None:
    try:
        m = json.loads(_meta_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    p = _bill_dir() / m["file"]
    return dict(m, path=p) if p.exists() else None


def store(content: bytes, filename: str) -> dict:
    if not filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(415, "Upload the billing details workbook as .xlsx")
    _bill_dir().mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9 ._()-]", "_", filename)
    tmp = _bill_dir() / f".upload-{os.getpid()}.xlsx"
    tmp.write_bytes(content)
    try:
        blocks = parse(tmp)
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise HTTPException(422, f"{filename}: not a billing details workbook ({exc})") from exc
    if not blocks:
        tmp.unlink(missing_ok=True)
        raise HTTPException(422, f"{filename}: no billing tables (Batch no / COIL … QTY header) found")
    old = current()
    if old and old["file"] != safe and old["path"].exists():
        arch = _bill_dir() / "previous"
        arch.mkdir(exist_ok=True)
        os.replace(old["path"], arch / f"{datetime.now():%Y%m%d-%H%M%S} {old['file']}")
    os.replace(tmp, _bill_dir() / safe)
    m = dict(file=safe, original=filename, sha=hashlib.sha256(content).hexdigest()[:16], size=len(content),
             uploaded_at=datetime.now().isoformat(timespec="seconds"), tables=len(blocks),
             sheets=sorted({b["sheet"] for b in blocks}))
    _meta_path().write_text(json.dumps(m, indent=2), encoding="utf-8")
    _cache.clear()
    return m


def remove() -> dict:
    """Remove the uploaded billing details workbook (Dispatch → Billing tables is empty until a new upload)."""
    m = current()
    if not m:
        raise HTTPException(404, "No billing details are uploaded")
    m["path"].unlink(missing_ok=True)
    _meta_path().unlink(missing_ok=True)
    _cache.clear()
    return dict(removed=m["original"], tables=m.get("tables"), sheets=m.get("sheets"))


# =========================================================================== parsing
_cache: dict = {}


def parse(path) -> list[dict]:
    st = os.stat(path)
    ck = (str(path), st.st_mtime_ns, st.st_size)
    if ck in _cache:
        return _cache[ck]
    while len(_cache) >= 4:
        del _cache[next(iter(_cache))]
    with open(path, "rb") as fh:          # file object: works for any name (uploads are checked as .xlsx above)
        wb = openpyxl.load_workbook(fh, data_only=True)
    blocks: list[dict] = []
    for ws in wb.worksheets:
        grid = [[c.value for c in row] for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=min(ws.max_column, 80))]
        for lo, hi in _strips(grid):
            _parse_grid(ws.title.strip(), [r[lo:hi] for r in grid], blocks, col0=lo)
    _finish(blocks)
    _cache.clear()
    _cache[ck] = blocks
    return blocks


def _parse_grid(title: str, grid: list[list], blocks: list[dict], col0: int = 0) -> None:
    """Billing tables in one sheet (or one HTML table of a billing email) → appended to blocks.
    col0: first column of this strip when tables sit side by side (part of the table id)."""
    cur = None
    for i, row in enumerate(grid, start=1):
        ks = [_key(v) if v is not None else "" for v in row]
        if _is_head(ks):
            cols: dict[str, int] = {}
            for j, k in enumerate(ks):
                f = _head(k)
                if f and f not in cols:
                    cols[f] = j
            first = cols["coil"]
            inv = next((v for v in row[:first] if v not in (None, "")), None)
            inv_no, inv_fy = _invoice_cell(inv)
            if inv_no is None and inv is None:
                # invoice written on its own line just above the heading ('INVOICE NO 573' / 573)
                for up in (i - 2, i - 3):
                    if up < 0:
                        break
                    prev = grid[up]
                    if any(_key(v) and _head(_key(v)) for v in prev if v is not None):
                        break
                    cand = [v for v in prev[:max(first, 1) + 2] if v not in (None, "")]
                    hit = next(((n, y) for n, y in map(_invoice_cell, cand) if n), None)
                    if hit and len([v for v in prev if v not in (None, "")]) <= 2:
                        inv_no, inv_fy = hit
                        inv = cand[0]
                        break
            cur = dict(sheet=title, row=i, col=col0, invoice=inv_no, invoice_fy=inv_fy,
                       invoice_raw=None if inv_no else (str(inv) if inv else None),
                       cols=cols, lines=[], total=None, header=[str(v).strip() if v is not None else "" for v in row])
            blocks.append(cur)
            continue
        if cur is None:
            continue
        c = cur["cols"]
        get = lambda k: row[c[k]] if k in c and c[k] < len(row) else None  # noqa: E731
        coil, qty, desc = get("coil"), get("qty"), get("desc")
        filled = [v for v in row if v not in (None, "")]
        if not filled:
            continue
        q = fs.num(qty)
        if coil in (None, "") and desc in (None, "") and q is not None and len(filled) <= 2:
            cur["total"] = q
            continue
        if coil in (None, "") and q is None:
            continue
        grade = fs.clean(get("grade")) or None
        dims = {k: get(k) for k in ("thick", "width", "length", "nos")}
        tc = c.get("thick")
        tv = row[tc] if tc is not None and tc < len(row) else None
        tn = fs.num(tv)
        nxt = fs.num(row[tc + 1]) if tc is not None and tc + 1 < len(row) else None
        looks_grade = (isinstance(tv, str) and tn is None and tv.strip() and norm(tv) != "COIL") or (tn is not None and tn > 20)
        if "grade" not in c and tc is not None and tc + 4 < len(row) and looks_grade and nxt is not None and nxt < 20:
            # UB tables carry the grade ('409L', 439, 441) under the THICK heading: the sizes sit one cell to the right
            grade = fs.clean(row[tc])
            dims = dict(thick=row[tc + 1], width=row[tc + 2], length=row[tc + 3], nos=row[tc + 4])
        lo, hi = (c.get("desc", c["coil"]) + 1, c["qty"])
        scrap = any(isinstance(v, str) and norm(v) == "SCRAP" for v in row[lo:hi])
        if not scrap and desc and re.search(r"\bSCRAP\b", str(desc).upper()) and fs.width_num(dims["width"]) is None:
            scrap = True                     # 'TRIMMING SCRAP' / 'END CUT SCRAP' lines: no size, sold as scrap
        if scrap and tc is not None:
            grade = fs.clean(tv) if looks_grade else grade
            th = fs.num(dims["thick"])
            dims = dict(thick=th if (th is not None and 0 < th < 20) else None, width="SCRAP", length=None, nos=None)
        inherited = False
        if coil in (None, "") and cur["lines"]:          # merged COIL cell spanning the coil's packets
            prev = cur["lines"][-1]
            coil, inherited = prev["coil"], True
            for k in ("width", "length", "thick"):
                if dims[k] in (None, ""):
                    dims[k] = prev[k]
        cd = get("challan_date")
        if isinstance(cd, datetime):
            cd = cd.date().isoformat()
        elif isinstance(cd, date):
            cd = cd.isoformat()
        else:
            d2 = fs.parse_dmy(cd)
            cd = d2.isoformat() if d2 else (str(cd).strip() if cd else None)
        cur["lines"].append(dict(r=i, coil=fs.clean(coil), desc=fs.clean(desc), grade=grade,
                                 thick=fs.num(dims["thick"]), width=fs.clean(dims["width"]), length=fs.clean(dims["length"]),
                                 nos=fs.num(dims["nos"]), packets=fs.clean(get("packets")) or None, qty=q, inherited=inherited, scrap=scrap,
                                 price=fs.clean(get("price")) or None, challan=fs.clean(get("challan")) or None,
                                 challan_date=cd))


def _finish(blocks: list[dict]) -> None:
    for b in blocks:
        qs = [ln["qty"] for ln in b["lines"] if ln["qty"] is not None]
        kg = bool(qs) and max(qs) > 100
        b["unit"] = "kg" if kg else "MT"
        if kg:
            for ln in b["lines"]:
                if ln["qty"] is not None:
                    ln["qty"] = round(ln["qty"] / 1000, 3)
            if b["total"] is not None and b["total"] > 100:
                b["total"] = round(b["total"] / 1000, 3)
        b["qty"] = round(sum(qs) / (1000 if kg else 1), 3)
        dates = sorted(ln["challan_date"] for ln in b["lines"] if ln["challan_date"] and re.match(r"\d{4}-", ln["challan_date"]))
        b["challan_date"] = dates[-1] if dates else None
        b["fy"] = b.get("invoice_fy") or (fs.fy_of(date.fromisoformat(dates[-1])) if dates else fs.fy_of(date.today()))
        b["challans"] = sorted({ln["challan"] for ln in b["lines"] if ln["challan"]})
        b["descs"] = sorted({ln["desc"] for ln in b["lines"] if ln["desc"]})
        b["id"] = f"{b['sheet']}:{b['row']}" if not b.get("col") else f"{b['sheet']}:{b['row']}:{b['col'] + 1}"


# =========================================================================== matching to pending FG rows
# A billing table lists what went on the truck — one line per coil / part / packet group ('NG 1615A', '4 COIL', 1 + 5 + 5
# pcs) — while the FG sheet has one row per slit width as produced (6 + 6 nos). So the lines are matched per coil + width
# *group*: the group's billed lines are pooled against its pending FG rows and laid over them piece by piece.
#   exact    billed pcs = FG pcs              → each FG row goes whole, at the billed (weighed) weight of its pieces
#   spread   fewer pcs billed, weight close   → every billed line goes at exactly its billed pcs and qty; the pieces not
#            (FG − billed ≤ pcs_spread MT)      billed are a leftover line holding the remaining FG weight (FG − billed),
#                                               which the user may dispatch as well (billed heavier than FG: the leftover
#                                               gets the billed weight per piece)
#   partial  fewer pcs, clearly lighter       → the billed pieces go at their billed weight, the rest stays pending
#   over     more pcs billed than FG has      → every FG row goes whole, the billed weight spread over its pieces
#   weight   pieces not known                 → by weight (whole rows, the last one a part)
SPREAD_DEFAULT = 0.200
_SIMPLE = re.compile(r"(?:([A-Z]{1,4})[\s-]*)?(\d{1,5})(?:\s*-?\s*([A-Z]))?")
_SFX_RX = re.compile(r"\d\s*[-\s]\s*([A-Z])\s*$")
_COILS_RX = re.compile(r"^\s*(\d{1,3})\s*COILS?\s*$", re.I)
_E = 1e-6
_TOL = 0.0005


def _r3(x) -> float:
    return round(float(x) + 0.0, 3)


def _ids(text: str, prefix: str | None) -> list[tuple[str | None, str | None, str]]:
    """Coil references in a batch cell: [(serial key, batch norm, part suffix)] —
    'NG 1615A' → NG-1615 part A · 'NG 1383 / NG 1385' and '1448/1446/1445' → several serials."""
    t = fs.clean(text).upper()
    parts = [p.strip() for p in re.split(r"\s*(?:/|,|&|\+|\bAND\b)\s*", t) if p.strip()]
    if parts and all(_SIMPLE.fullmatch(p) for p in parts):
        out, last = [], prefix
        for p in parts:
            m = _SIMPLE.fullmatch(p)
            pre = m.group(1) or last
            last = pre
            key = (f"{pre}-{int(m.group(2))}" if pre else None, None, m.group(3) or "")
            if key[0] and key not in out:
                out.append(key)
        if out:
            return out
    i = identity(t)
    sk, sfx = i["serial_key"], ""
    if sk and i["suffix"] and sk.endswith("-" + i["suffix"]):
        sk, sfx = sk[: -len(i["suffix"]) - 1], i["suffix"]
    elif sk:
        m = _SFX_RX.search(t)
        sfx = m.group(1) if m else ""
    return [(sk, i["batch_norm"] if not sfx else None, sfx)]


def _rkeys(r: dict) -> tuple:
    """(coil norm, base serial 'NG-1615', batch norm, part suffix) of an FG / processing row (cached on the row)."""
    k = r.get("_bk")
    if k is None:
        cn, sk, bn = r.get("_keys") or fs.coil_keys(r["coil"] or "")
        r["_keys"] = (cn, sk, bn)
        txt = fs.clean(r["coil"]).upper()
        i = identity(txt)
        sfx = i["suffix"] or ""
        if not sfx and sk:
            m = _SFX_RX.search(txt)
            sfx = m.group(1) if m else ""
        base = sk[: -len(sfx) - 1] if (sk and sfx and sk.endswith("-" + sfx)) else sk
        k = r["_bk"] = (cn or "", base, bn, sfx)
    return k


def _near_width(a, b) -> bool:
    """Full-width coils: the billing gives the mother-coil width (1250), the FG row the trimmed one (1220)."""
    if fs.is_bal(a) or fs.is_bal(b):
        return False
    fa, fb = fs.width_num(a), fs.width_num(b)
    return bool(fa and fb and min(fa, fb) >= 500 and abs(fa - fb) <= min(60.0, 0.04 * max(fa, fb)))


def _width_bonus(lw, rw, relaxed: bool) -> int | None:
    if not lw:
        return 0
    if fs.same_width(lw, rw):
        return 2
    if fs.is_bal(rw) and fs.width_num(lw) and fs.width_num(rw) and abs(fs.width_num(lw) - fs.width_num(rw)) < 15:
        return 1
    if relaxed and _near_width(lw, rw):
        return 0
    return None


def _score1(line: dict, ident: tuple, row: dict, relaxed: bool = False) -> int:
    serial, bnorm, sfx = ident
    cn, base, _bn, rsfx = _rkeys(row)
    if serial and base and serial == base:
        s = 3 if not sfx else (4 if rsfx == sfx else 1 if not rsfx else 0)
    elif bnorm and len(bnorm) >= 6 and bnorm in cn:
        s = 3
    else:
        s = 0
    if not s:
        return 0
    w = _width_bonus(line.get("width"), row.get("width"), relaxed)
    if w is None:
        return 0
    s += w
    if line.get("length") and row.get("length"):
        if fs.length_key(line["length"]) != fs.length_key(row["length"]):
            return 0
        s += 1
    return s


def _score(line: dict, ids, row: dict, relaxed: bool = False) -> int:
    return max((_score1(line, i, row, relaxed) for i in ids), default=0)


def line_hits(line: dict, row: dict, prefix: str | None) -> bool:
    """Does billed `line` name this row's coil at this width (exact or full-width tolerance)? — used for WIP lines."""
    ids = _ids(line.get("coil") or "", prefix)
    probe = dict(line, length=None)
    return any(_score1(probe, i, dict(row, length=None), True) > 0 for i in ids)


def _line_nos(ln: dict) -> float | None:
    n = ln.get("nos")
    if isinstance(n, (int, float)) and n > _E:
        return float(n)
    m = _COILS_RX.match(str(ln.get("length") or ""))          # '4 COIL' in the length column = 4 pieces
    return float(m.group(1)) if m and int(m.group(1)) > 0 else None


def _pcs(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and v > _E else None


def _split(total: float, parts: list[float]) -> list[float]:
    """Spread a weight over parts (pieces or weights) with cumulative rounding — the parts add up to `total` exactly."""
    tot = sum(parts)
    out, cum, prev = [], 0.0, 0.0
    for p in parts:
        cum += p
        cur = _r3(total * cum / tot) if tot > _E else 0.0
        out.append(_r3(cur - prev))
        prev = cur
    return out


def _candidates(ln: dict, ids, pending: list[dict], by_base: dict) -> tuple[list[int], bool]:
    """Pending FG rows a billed line may go to (best score per coil reference) and whether only the width tolerance fits."""
    for relaxed in (False, True):
        rows: set[int] = set()
        for ident in ids:
            pool = by_base.get(ident[0], []) if ident[0] else pending
            sc = [(_score1(ln, ident, r, relaxed), r["row"]) for r in pool]
            sc = [x for x in sc if x[0] > 0]
            if sc:
                top = max(s for s, _ in sc)
                rows.update(rn for s, rn in sc if s == top)
        if rows:
            return sorted(rows), relaxed
    return [], False


def _fmt(n) -> str:
    return f"{float(n):g}"


def _row_line(r: dict, *, nos, qty: float, full: bool, bal: float | None, billed_q: float, billed_n, lines: list[int],
              gid: str) -> dict:
    qty = _r3(qty)
    if full:
        fg_take, adjust, mode = r["qty"], _r3(qty - r["qty"]), "full"
    elif bal is not None:
        fg_take, adjust, mode = _r3(r["qty"] - bal), _r3(qty + bal - r["qty"]), "part"
    else:
        fg_take, adjust, mode = qty, 0.0, "part"
    return dict(row=r["row"], coil=r["coil"], width=r["width"], length=r["length"], fg_nos=r["nos"], fg_qty=r["qty"],
                nos=nos, qty=qty, billed_qty=_r3(billed_q), billed_nos=billed_n, partial=not full, mode=mode,
                fg_take=_r3(fg_take), adjust=adjust, bal_qty=None if (full or bal is None) else _r3(bal),
                billing_rows=sorted(set(lines)), group=gid)


def _alloc_group(gid: str, g_lines: list[dict], allowed: dict, rows_by: dict, relaxed: set, tol: float) -> dict:
    rows_all = sorted({rn for ln in g_lines for rn in allowed[ln["r"]]})
    P_b = sum(_line_nos(ln) or 0 for ln in g_lines)
    Q_b = _r3(sum(ln["qty"] or 0 for ln in g_lines))
    widths = sorted({str(rows_by[rn]["width"]) for rn in rows_all})
    g = dict(id=gid, coils=sorted({ln["coil"] for ln in g_lines if ln["coil"]}), width=g_lines[0]["width"], fg_widths=widths,
             billed_nos=P_b or None, billed_qty=Q_b, factor=None, leftover=None, alloc_all=None, notes=[])
    if any(ln["r"] in relaxed for ln in g_lines):
        g["notes"].append(f"Billed width {g_lines[0]['width']} vs FG width {', '.join(widths)} — matched as the same coil width")
    pcs_known = all(_line_nos(ln) for ln in g_lines) and all(_pcs(rows_by[rn]["nos"]) for rn in rows_all)
    if not pcs_known:
        return _weight_group(g, g_lines, rows_all, rows_by, Q_b)
    cap = {rn: float(rows_by[rn]["nos"]) for rn in rows_all}
    touched: list[int] = []
    assign: dict[int, list] = {ln["r"]: [] for ln in g_lines}
    done = set()
    for ln in g_lines:                       # pass 1: a line that is exactly one whole FG row (6 billed ↔ row of 6)
        n = _line_nos(ln)
        for rn in allowed[ln["r"]]:
            if rn not in touched and abs(cap[rn] - n) < 1e-3:
                assign[ln["r"]].append([rn, n])
                cap[rn] = 0.0
                touched.append(rn)
                done.add(ln["r"])
                break
    over = 0.0
    for ln in g_lines:                       # pass 2: fill rows piece by piece (open rows first, then row order)
        if ln["r"] in done:
            continue
        need = _line_nos(ln)
        while need > _E:
            opts = [rn for rn in allowed[ln["r"]] if cap[rn] > _E]
            if not opts:
                break
            rn = min(opts, key=lambda x: (x not in touched, abs(cap[x] - need) > 1e-3, x))
            take = min(cap[rn], need)
            assign[ln["r"]].append([rn, take])
            cap[rn] -= take
            need -= take
            if rn not in touched:
                touched.append(rn)
        over += need
    T = sorted(touched)
    P_T = sum(float(rows_by[rn]["nos"]) for rn in T)
    Q_T = _r3(sum(rows_by[rn]["qty"] for rn in T))
    left = {rn: cap[rn] for rn in T if cap[rn] > _E}
    left_n = sum(left.values())
    g.update(fg=[dict(row=rn, coil=rows_by[rn]["coil"], width=rows_by[rn]["width"], length=rows_by[rn]["length"],
                      nos=rows_by[rn]["nos"], qty=rows_by[rn]["qty"]) for rn in T], fg_nos=P_T, fg_qty=Q_T)
    per_row = {rn: dict(n=0.0, lines=[]) for rn in T}
    for ln in g_lines:
        for rn, pcs in assign[ln["r"]]:
            per_row[rn]["n"] += pcs
            per_row[rn]["lines"].append(ln["r"])
    if over > _E:
        mode = "over"
    elif left_n <= _E:
        mode = "exact"
    elif Q_T - Q_b <= tol + _TOL:
        mode = "spread"
    else:
        mode = "partial"
    g["mode"] = mode
    row_q = {rn: 0.0 for rn in T}
    bal: dict[int, float] = {}
    disp: dict[int, float] = {}
    if mode == "spread":
        # each billed line = exactly its billed qty, laid over its FG rows by pieces
        for ln in g_lines:
            ws = _split(ln["qty"] or 0, [pcs for _, pcs in assign[ln["r"]]]) if assign[ln["r"]] else []
            for (rn, _pcs_), w in zip(assign[ln["r"]], ws):
                row_q[rn] = _r3(row_q[rn] + w)
            disp[ln["r"]] = ln["qty"]
        lrows = [x for x in T if x in left]
        rem = _r3(Q_T - Q_b)
        if rem >= 0.001:
            # the leftover pieces keep what is left of the FG weight → FG balance stays exact
            sh = _split(rem, [left[rn] for rn in lrows])
            g["left_rule"] = "remaining"
            g["notes"].append(f"Billed {_fmt(P_b)} pcs {Q_b:.3f} MT go exactly as billed; FG has {_fmt(P_T)} pcs {Q_T:.3f} MT — "
                              f"the leftover {_fmt(left_n)} pc(s) keep the remaining {Q_T:.3f} − {Q_b:.3f} = {rem:.3f} MT")
        else:
            # billed as heavy as (or heavier than) the whole FG: the leftover pieces get the billed weight per piece
            per = Q_b / P_b if P_b else 0.0
            sh = _split(_r3(per * left_n), [left[rn] for rn in lrows])
            g["left_rule"] = "billed_pc"
            g["notes"].append(f"Billed {_fmt(P_b)} pcs {Q_b:.3f} MT go exactly as billed — that is already the whole FG weight "
                              f"{Q_T:.3f}, so the leftover {_fmt(left_n)} pc(s) get the billed weight per pc ({per:.4f} MT)")
        bal = {rn: sh[i] for i, rn in enumerate(lrows)}
        g["left_per_pc"] = round(sum(bal.values()) / left_n, 4) if left_n > _E else None
    elif mode == "over":
        rq = _split(Q_b, [float(rows_by[rn]["nos"]) for rn in T])
        row_q = {rn: rq[i] for i, rn in enumerate(T)}
        disp = {ln["r"]: ln["qty"] for ln in g_lines}
        g["notes"].append(f"Billed {_fmt(P_b)} pcs but the FG rows have only {_fmt(P_T)} — all of them go, the billed "
                          f"{Q_b:.3f} MT spread over their pieces")
    else:
        for ln in g_lines:
            ws = _split(ln["qty"] or 0, [pcs for _, pcs in assign[ln["r"]]]) if assign[ln["r"]] else []
            for (rn, _pcs_), w in zip(assign[ln["r"]], ws):
                row_q[rn] = _r3(row_q[rn] + w)
            disp[ln["r"]] = ln["qty"]
        if mode == "partial":
            bal = {rn: _r3(rows_by[rn]["qty"] * left[rn] / float(rows_by[rn]["nos"])) for rn in left}
            g["notes"].append(f"Billed {_fmt(P_b)} of {_fmt(P_T)} pcs and {Q_T - Q_b:.3f} MT lighter than the FG rows — the "
                              f"other {_fmt(left_n)} pc(s) stay pending at their FG weight")
        else:
            g["notes"].append(f"{_fmt(P_b)} pcs billed = {_fmt(P_T)} pcs in FG")
    alloc, alloc_all = [], []
    for rn in T:
        r = rows_by[rn]
        pr = per_row[rn]
        if rn in left and mode in ("spread", "partial"):
            alloc.append(_row_line(r, nos=_r3(pr["n"]), qty=row_q[rn], full=False, bal=bal[rn], billed_q=row_q[rn],
                                   billed_n=_r3(pr["n"]), lines=pr["lines"], gid=gid))
            alloc_all.append(_row_line(r, nos=r["nos"], qty=row_q[rn] + bal[rn], full=True, bal=None, billed_q=row_q[rn],
                                       billed_n=_r3(pr["n"]), lines=pr["lines"], gid=gid))
        else:
            ln_ = _row_line(r, nos=r["nos"], qty=row_q[rn], full=True, bal=None, billed_q=row_q[rn],
                            billed_n=_r3(pr["n"]), lines=pr["lines"], gid=gid)
            alloc.append(ln_)
            alloc_all.append(ln_)
    g["lines"] = [dict(r=ln["r"], coil=ln["coil"], width=ln["width"], length=ln["length"], nos=_line_nos(ln),
                       billed_qty=ln["qty"], qty=_r3(disp.get(ln["r"], ln["qty"] or 0)),
                       rows=[[rn, _r3(p)] for rn, p in assign[ln["r"]]]) for ln in g_lines]
    if left and mode in ("spread", "partial"):
        lq = _r3(sum(bal.values()))
        g["leftover"] = dict(nos=_r3(left_n), qty=lq, rows=sorted(left), per_row={str(rn): dict(nos=_r3(left[rn]), qty=bal[rn])
                                                                                    for rn in left})
        g["alloc_all"] = alloc_all
    g["alloc"] = alloc
    return g


def _weight_group(g: dict, g_lines: list[dict], rows_all: list[int], rows_by: dict, Q_b: float) -> dict:
    """Pieces not known on one side: whole rows by weight (all of them when the bill covers ≥ 80 %), the last one a part."""
    gid = g["id"]
    lines_r = [ln["r"] for ln in g_lines]
    Q_all = _r3(sum(rows_by[rn]["qty"] for rn in rows_all))
    alloc = []
    if Q_all <= _E:
        rows_take = rows_all
        ws = _split(Q_b, [1.0] * len(rows_all))
        alloc = [_row_line(rows_by[rn], nos=rows_by[rn]["nos"], qty=w, full=True, bal=None, billed_q=w, billed_n=None,
                           lines=lines_r, gid=gid) for rn, w in zip(rows_all, ws)]
    elif Q_b >= 0.8 * Q_all - _TOL:
        rows_take = rows_all
        ws = _split(Q_b, [rows_by[rn]["qty"] for rn in rows_all])
        alloc = [_row_line(rows_by[rn], nos=rows_by[rn]["nos"], qty=w, full=True, bal=None, billed_q=w, billed_n=None,
                           lines=lines_r, gid=gid) for rn, w in zip(rows_all, ws)]
    else:
        rows_take, rem = [], Q_b
        bn = sum(_line_nos(ln) or 0 for ln in g_lines) if all(_line_nos(ln) for ln in g_lines) else None
        for rn in rows_all:
            if rem <= _TOL:
                break
            r = rows_by[rn]
            rows_take.append(rn)
            if rem >= r["qty"] - _TOL:
                alloc.append(_row_line(r, nos=r["nos"], qty=r["qty"], full=True, bal=None, billed_q=r["qty"], billed_n=None,
                                       lines=lines_r, gid=gid))
                rem = _r3(rem - r["qty"])
            else:
                nos = bn if (bn and _pcs(r["nos"]) and bn < r["nos"] - 1e-3 and len(rows_take) == 1) else r["nos"]
                alloc.append(_row_line(r, nos=nos, qty=rem, full=False, bal=None, billed_q=rem, billed_n=bn,
                                       lines=lines_r, gid=gid))
                rem = 0.0
    g.update(mode="weight", alloc=alloc, lines=[dict(r=ln["r"], coil=ln["coil"], width=ln["width"], length=ln["length"],
                                                     nos=_line_nos(ln), billed_qty=ln["qty"], qty=ln["qty"], rows=[])
                                                for ln in g_lines],
             fg=[dict(row=rn, coil=rows_by[rn]["coil"], width=rows_by[rn]["width"], length=rows_by[rn]["length"],
                      nos=rows_by[rn]["nos"], qty=rows_by[rn]["qty"]) for rn in rows_take],
             fg_nos=sum(rows_by[rn]["nos"] or 0 for rn in rows_take) or None,
             fg_qty=_r3(sum(rows_by[rn]["qty"] for rn in rows_take)))
    g["notes"].append("Pieces not given on the bill or the FG rows — matched by weight")
    return g


def spread_tol() -> float:
    try:
        from .dispatch import tolerance_rules
        return float(tolerance_rules().get("pcs_spread", SPREAD_DEFAULT))
    except Exception:  # noqa: BLE001
        return SPREAD_DEFAULT


def match(block: dict, pending: list[dict], prefix: str | None, tol: float | None = None) -> dict:
    """Billed lines → proposed dispatch lines (one per pending FG row, whole or part), grouped per coil + width."""
    if tol is None:
        tol = spread_tol()
    by_base: dict[str, list] = {}
    for r in pending:
        by_base.setdefault(_rkeys(r)[1], []).append(r)
    rows_by = {r["row"]: r for r in pending}
    scrap = [ln for ln in block["lines"] if ln.get("scrap")]
    unmatched, live = [], []
    allowed: dict[int, list[int]] = {}
    relaxed: set[int] = set()
    for ln in block["lines"]:
        if ln.get("scrap") or ln["qty"] is None:
            continue
        rows, rel = _candidates(ln, _ids(ln["coil"], prefix), pending, by_base)
        if not rows:
            unmatched.append(ln)
            continue
        allowed[ln["r"]] = rows
        if rel:
            relaxed.add(ln["r"])
        live.append(ln)
    # groups: lines that share a candidate FG row are pooled (union-find over rows)
    parent: dict = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for ln in live:
        rs = allowed[ln["r"]]
        for rn in rs[1:]:
            parent[find(rs[0])] = find(rn)
    groups: dict = {}
    for ln in live:
        groups.setdefault(find(allowed[ln["r"]][0]), []).append(ln)
    out_groups = []
    for i, g_lines in enumerate(sorted(groups.values(), key=lambda gl: gl[0]["r"])):
        out_groups.append(_alloc_group(f"g{i + 1}", g_lines, allowed, rows_by, relaxed, tol))
    out = sorted((x for g in out_groups for x in g["alloc"]), key=lambda x: x["row"])
    billed_matched = _r3(sum(g["billed_qty"] for g in out_groups))
    return dict(lines=out, groups=out_groups, spread_tol=tol,
                unmatched=[dict(r=u["r"], coil=u["coil"], width=u["width"], length=u["length"], qty=u["qty"], desc=u["desc"],
                                nos=_line_nos(u)) for u in unmatched],
                scrap=[dict(r=x["r"], coil=x["coil"], qty=x["qty"], price=x["price"], desc=x.get("desc"), thick=x.get("thick"))
                       for x in scrap],
                scrap_qty=_r3(sum(x["qty"] or 0 for x in scrap)),
                billed=block["qty"], billed_fg=_r3(sum(x["qty"] or 0 for x in block["lines"] if not x.get("scrap"))),
                matched_fg=_r3(sum(x["fg_take"] for x in out)), final_qty=_r3(sum(x["qty"] for x in out)),
                adjust=_r3(sum(x["adjust"] for x in out)), billed_matched=billed_matched,
                leftover=dict(groups=sum(1 for g in out_groups if g["leftover"]),
                              nos=_r3(sum(g["leftover"]["nos"] for g in out_groups if g["leftover"])),
                              qty=_r3(sum(g["leftover"]["qty"] for g in out_groups if g["leftover"]))))


def block_customer(sheet: str) -> str | None:
    from ..config import CUSTOMERS
    t = norm(sheet)
    for x in CUSTOMERS:
        names = [x["code"], *x.get("aliases", []), *x.get("proc_names", [])]
        if any(norm(n) == t for n in names if n):
            return x["code"]
    return None


# =========================================================================== billing tables inside an email body
# "Job Work Billing details for NG" / "Billing Details for Genie" mails carry the table in the mail body (HTML), in the
# same layout as BILLING DETAILS.xlsx (Batch no / COIL … QTY … Challan), with the bill-to / vehicle / payment terms /
# charges lines above it. The table has no invoice number (the invoice is made from it).
_NUM_RX = re.compile(r"^-?\d+(?:\.\d+)?$")
_HDR_KEYS = [  # normalised label → field
    (re.compile(r"^bil+to"), "bill_to"), (re.compile(r"^shipto"), "ship_to"), (re.compile(r"^vehicle"), "vehicle"),
    (re.compile(r"^paymentterms?"), "payment_terms"), (re.compile(r"^dispatchfrom"), "dispatch_from"),
    (re.compile(r"^(trp|transporter|transport)$"), "transporter"), (re.compile(r"^po(no)?$"), "po"),
    (re.compile(r"^podate$"), "po_date"), (re.compile(r"^(invoice|inv)(no)?$"), "invoice"),
]


def _cell(text: str):
    t = re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()
    if not t:
        return None
    if len(t) > 150 or re.search(r"\b(regards|thanks)\b", t, re.I):    # mail signature that ended up in the table
        return None
    if _NUM_RX.match(t):
        f = float(t)
        return int(f) if f.is_integer() and abs(f) < 1e12 else f
    return t


def _html_grids(html: str) -> list[list[list]]:
    """Every innermost <table> as a cell grid (rowspan / colspan expanded like merged Excel cells: value top-left only)."""
    import lxml.html
    try:
        doc = lxml.html.fromstring(html)
    except Exception:  # noqa: BLE001 — empty / broken body
        return []
    grids = []
    for t in doc.iter("table"):
        if t.find(".//table") is not None:
            continue
        grid: list[list] = []
        span: dict[tuple[int, int], bool] = {}
        for ri, tr in enumerate(t.iter("tr")):
            row: list = []
            ci = 0
            for td in tr:
                if td.tag not in ("td", "th"):
                    continue
                while span.pop((ri, ci), False):
                    row.append(None)
                    ci += 1
                try:
                    cs = max(1, min(int(td.get("colspan") or 1), 30))
                    rs = max(1, min(int(td.get("rowspan") or 1), 200))
                except ValueError:
                    cs, rs = 1, 1
                row.append(_cell(td.text_content()))
                for k in range(1, cs):
                    row.append(None)
                for dr in range(1, rs):
                    for k in range(cs):
                        span[(ri + dr, ci + k)] = True
                ci += cs
            while span.pop((ri, ci), False):
                row.append(None)
                ci += 1
            grid.append(row[:30])
        if grid:
            grids.append(grid)
    return grids


def _header_info(rows: list[list]) -> dict:
    """bill-to / vehicle / terms / charges from the lines above the billing table."""
    out: dict = {"charges": []}
    for row in rows:
        vals = [str(v) for v in row if v not in (None, "")]
        if not vals:
            continue
        if len(vals) == 1:
            m = re.match(r"^(.*?[A-Za-z.])\s*[-:–]\s*(.*)$", vals[0])
            label, value = (m.group(1), m.group(2)) if m else (None, vals[0])
        else:
            label, value = vals[0], " ".join(vals[1:])
        value = re.sub(r"^[\s:–-]+", "", value or "").strip()
        value = value if re.search(r"\d\s*/-$", value) else value.rstrip(" -:")
        label = label.strip(" -:–") if label else label
        if label is None:
            out.setdefault("name", value)
            continue
        k = re.sub(r"[^a-z]", "", label.lower())
        field = next((f for rx, f in _HDR_KEYS if rx.search(k)), None)
        if field:
            if value and field not in out:
                out[field] = value
        elif "charge" in k or k == "total":
            amt = re.search(r"\d[\d,]*(?:\.\d+)?", value or "")
            out["charges"].append(dict(label=fs.clean(label).title(), text=value,
                                       amount=float(amt.group(0).replace(",", "")) if amt else None))
        elif value:
            out.setdefault("other", []).append(dict(label=fs.clean(label), value=value))
    if out.get("vehicle"):
        out["vehicle"] = re.sub(r"[\s-]+", "", out["vehicle"]).upper()
    return out


def parse_html(html: str, title: str = "Email") -> dict:
    """Billing tables in an email body → {blocks, header}. Blocks have the same shape as parse()'s."""
    blocks: list[dict] = []
    header: dict = {"charges": []}
    for grid in _html_grids(html or ""):
        before = len(blocks)
        _parse_grid(title, grid, blocks)
        if len(blocks) > before and not header.get("_found"):
            first = blocks[before]["row"]
            header = _header_info(grid[:first - 1])
            header["_found"] = True
    _finish(blocks)
    header.pop("_found", None)
    for b in blocks:                     # an email table: subtotal rows per coil → the block total is their sum
        b["total"] = round(sum(ln["qty"] or 0 for ln in b["lines"]), 3) if b["lines"] else b["total"]
    return dict(blocks=[b for b in blocks if b["lines"]], header=header)
