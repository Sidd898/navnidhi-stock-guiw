"""FG entry — finished goods out of WIP.

How slitting and CTL finished goods are booked in the real files (NG-1510, NG-1484, UB-170, NG-1079 …):

1. Customer FG sheet: one row per finished size of a processing line, appended at the bottom:
   PROCESS DATE = the day it came off the line, TODAY / AGING keep the sheet formulas, COIL NO. as written in the
   processing file, Grade, Thick, Width, Length, Nos, QTY = weighed finished weight, Cus = the customer
   (the J/W party for market coils), and for NG also PROCESS = the processing condition.
   * Slitting: Width = slit width, Length 'COIL', Nos = number of slit coils, QTY = weight; the balance strip is
     written as '<measured width>-BAL' (planned '50-BAL' came out as '40-BAL' on NG-1510).
   * CTL: Length = sheet length (2500), Nos = sheets per packet, one row per packet (a short end packet like
     length 894 × 1 is its own row).
2. Processing file: the line's WIP (column L) drops by the FG of all its rows together. CTL packets of one line can
   come in over several entries (5.000 planned → packet 2.500 → 2.500 left → packet 2.480): the line stays open
   until it is marked finished (default when the FG reaches the open WIP within 5 %); then WIP = 0 and the
   remainder is process scrap.
3. Customer RM sheet: WIP drops by the lines' WIP and Available Qty FG rises by the weighed FG; scrap is the sheet's
   own formula (Net − Dispatched − RM − FG − WIP), so planned-vs-actual difference becomes process scrap
   (NG-1510: WIP 2.554 → FG 2.554, scrap 0.020 = the work order's scrap line).
"""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from datetime import date

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from ..utils import norm
from . import db
from . import fgsheet as fs
from . import processing as proc
from . import service as svc
from . import workbook as wbk

log = logging.getLogger("navnidhi.fg")
TOL = 0.0005
r3 = fs.r3


# =========================================================================== reading
def _proc_rows(c) -> tuple[dict, int, dict, list[dict]]:
    with svc._live_lock(proc.PROC_CODE):
        lwp = proc.proc_live(c)
    if not lwp:
        raise HTTPException(409, "Upload the JOB WORK PROCESSING FILE first")
    hdr, cols, rows = fs.read_proc(lwp["path"], lwp["sheet"])
    return lwp, hdr, cols, rows


def _resolve_coils(c, texts: list[str], cus_by_text: dict[str, str]) -> dict[str, dict]:
    """coil text (processing / FG sheet) -> register row."""
    keys = {t: fs.coil_keys(t) for t in texts}
    norms = list({k[0] for k in keys.values() if k[0]})
    serials = list({k[1] for k in keys.values() if k[1]})
    regs = c.execute("SELECT * FROM rm_coils WHERE status<>'reversed' AND NOT legacy_dup AND "
                     "(coil_norm = ANY(%s) OR serial_key = ANY(%s))", (norms, serials)).fetchall()
    by_norm = {r["coil_norm"]: r for r in regs}
    by_serial = defaultdict(list)
    for r in regs:
        if r["serial_key"]:
            by_serial[r["serial_key"]].append(r)
    out = {}
    for t, (cn, sk, _) in keys.items():
        r = by_norm.get(cn)
        if not r and sk:
            cands = [x for x in by_serial.get(sk, []) if fs.coil_matches(t, x)]
            if len(cands) > 1:
                code, _ = proc.resolve_customer(c, cus_by_text.get(t, ""))
                cands = [x for x in cands if x["customer_code"] == code] or cands
            r = cands[0] if cands else None
        if r:
            out[t] = r
    return out


def queue(customer: str | None = None, q: str | None = None) -> dict:
    """Coils with work in progress: processing rows whose WIP is still open, grouped per coil."""
    with db.tx() as c:
        lwp, hdr, cols, rows = _proc_rows(c)
        open_rows = [r for r in rows if r["wip"] > TOL]
        texts = sorted({r["coil"] for r in open_rows})
        regs = _resolve_coils(c, texts, {r["coil"]: r["cus"] for r in open_rows})
        groups: dict = {}
        for r in open_rows:
            reg = regs.get(r["coil"])
            key = reg["id"] if reg else "?" + norm(r["coil"])
            g = groups.setdefault(key, dict(coil_id=reg["id"] if reg else None, coil_no=reg["coil_no"] if reg else r["coil"],
                                            customer=reg["customer_code"] if reg else None,
                                            party=(reg["party_name"] if reg else None) or None, cus=r["cus"],
                                            grade=r["grade"], thick=r["thick"], wos=[], plan_date=r["date"], lines=0,
                                            wip=0.0, planned=0.0, rows=[], reg=reg))
            g["lines"] += 1
            g["wip"] += r["wip"]
            g["planned"] += r["planned"]
            g["rows"].append(r["row"])
            if r["wo"] and r["wo"] not in g["wos"]:
                g["wos"].append(r["wo"])
            if r["date"] and (not g["plan_date"] or r["date"] < g["plan_date"]):
                g["plan_date"] = r["date"]
        today = date.today()
        out = []
        for g in groups.values():
            reg = g.pop("reg")
            if not g["customer"]:
                g["customer"], _ = proc.resolve_customer(c, g["cus"])
            g["wip"], g["planned"] = r3(g["wip"]), r3(g["planned"])
            g["rm_wip"] = r3(reg["wip"]) if reg else None
            g["rm_fg"] = r3(reg["avail_fg"]) if reg else None
            g["days"] = (today - date.fromisoformat(g["plan_date"])).days if g["plan_date"] else None
            g["wo_short"] = [_wo_short(w) for w in g["wos"]]
            flags = []
            if not reg:
                flags.append("not_in_register")
            elif abs(float(reg["wip"]) - g["wip"]) > 0.01:
                flags.append("rm_wip_differs")
            g["flags"] = flags
            out.append(g)
    if customer:
        out = [g for g in out if (g["customer"] or "") == customer.upper()]
    if q:
        k = norm(q)
        out = [g for g in out if k in norm(g["coil_no"]) or any(k in norm(w) for w in g["wos"])]
    out.sort(key=lambda g: (g["plan_date"] or "", g["coil_no"]), reverse=True)
    custs = Counter(g["customer"] or "?" for g in out)
    with db.conn() as c:
        k = c.execute("SELECT count(*) FILTER (WHERE status='posted') AS posted, "
                      "count(*) FILTER (WHERE status='posted' AND created_at::date=current_date) AS today, "
                      "coalesce(sum(actual) FILTER (WHERE status='posted'),0) AS fg_made "
                      "FROM fg_batches").fetchone()
    return dict(rows=out, kpis=dict(coils=len(out), wip=r3(sum(g["wip"] for g in out)),
                                    lines=sum(g["lines"] for g in out), posted=k["posted"], today=k["today"],
                                    fg_made=r3(k["fg_made"])),
                customers=dict(custs), processing_file=lwp["file"]["filename"])


def _wo_short(w: str) -> str:
    m = re.search(r"NSL\s*-?\s*(\d+)", w or "", re.I)
    return f"NSL-{m.group(1)}" if m else (w or "")


def coil_view(coil_id: int) -> dict:
    """Everything the FG form needs for one coil."""
    with db.tx() as c:
        reg = c.execute("SELECT * FROM rm_coils WHERE id=%s", (coil_id,)).fetchone()
        if not reg:
            raise HTTPException(404, "Coil not found")
        lwp, hdr, pcols, rows = _proc_rows(c)
        mine = [r for r in rows if fs.coil_matches(r["coil"], reg)]
        fgv = fs.read_customer_fg(c, reg["customer_code"])
    fg_rows = [x for x in (fgv["rows"] if fgv else []) if fs.coil_matches(x["coil"], reg)]
    cols = fgv["cols"] if fgv else {}
    return dict(coil=_reg_view(reg), proc=mine, fg=fg_rows,
                layout=dict(sheet=(fgv or {}).get("sheet"), columns=cols,
                            optional=[k for k in ("process", "packing", "remarks") if k in cols]),
                cus=_cus_value(reg, fgv, mine), processing_file=lwp["file"]["filename"])


def _reg_view(r: dict) -> dict:
    return dict(id=r["id"], coil_no=r["coil_no"], customer_code=r["customer_code"], party_name=r["party_name"],
                grade=r["grade"], thick=fs.num(r["thick"]), width=fs.num(r["width"]), source=r["source"],
                recv_date=r["recv_date"].isoformat() if r["recv_date"] else None, **fs.rm_state(r))


def _cus_value(reg: dict, fgv: dict | None, prows: list[dict]) -> str:
    """Text for the FG 'Cus' column, following the sheet: the J/W party for market coils, else the usual value."""
    if reg.get("party_name"):
        return reg["party_name"].upper()
    vals = [x["cus"] for x in (fgv["rows"] if fgv else [])[-200:] if x["cus"]]
    if vals:
        return Counter(vals).most_common(1)[0][0]
    return reg["customer_code"]


# =========================================================================== evaluate (preview + post)
def _clean_lines(payload: dict) -> list[dict]:
    out = []
    for i, ln in enumerate(payload.get("lines") or []):
        out.append(dict(index=i, proc_row=int(ln["proc_row"]) if ln.get("proc_row") not in (None, "") else None,
                        width=fs.width_text(ln.get("width")) if fs.clean(ln.get("width")) else "",
                        length=fs.clean(ln.get("length")).upper() or "COIL", nos=fs.num(ln.get("nos")),
                        qty=fs.num(ln.get("qty")), process=fs.clean(ln.get("process")).upper() or None,
                        packing=fs.clean(ln.get("packing")).upper() or None,
                        remarks=fs.clean(ln.get("remarks")).upper() or None))
    return out


def finish_tolerance(open_wip: float) -> float:
    """FG this close to the open WIP finishes the line by default (the rest is process loss)."""
    return max(0.02, 0.05 * open_wip)


def evaluate(c, payload: dict, lock: bool = False) -> dict:
    errors, warnings, info = [], [], []
    try:
        coil_id = int(payload.get("coil_id"))
    except (TypeError, ValueError):
        raise HTTPException(422, "coil_id is required") from None
    reg = c.execute("SELECT * FROM rm_coils WHERE id=%s" + (" FOR UPDATE" if lock else ""), (coil_id,)).fetchone()
    if not reg or reg["status"] == "reversed":
        raise HTTPException(404, "Coil not found in the RM register")
    code = reg["customer_code"]
    tpl = svc.current_template(c, code)
    try:
        pdate = date.fromisoformat(payload.get("process_date") or date.today().isoformat())
    except ValueError:
        raise HTTPException(422, "process_date must be YYYY-MM-DD") from None
    if pdate > date.today():
        errors.append(f"Process date {fs.dmy(pdate)} is in the future")
    lwp, hdr, pcols, rows = _proc_rows(c)
    by_row = {r["row"]: r for r in rows}
    lines = _clean_lines(payload)
    if not lines:
        errors.append("Add at least one finished size")
    closing: dict[int, dict] = {}
    for ln in lines:
        tag = f"Line {ln['index'] + 1}"
        if not ln["width"]:
            errors.append(f"{tag}: width is required")
        if ln["qty"] is None or ln["qty"] <= 0:
            errors.append(f"{tag}: finished weight (QTY) must be more than 0")
        elif ln["qty"] > 40:
            errors.append(f"{tag}: {ln['qty']:.3f} MT is not a plausible weight for one FG row")
        if ln["nos"] is not None and ln["nos"] <= 0:
            errors.append(f"{tag}: Nos must be more than 0")
        if ln["length"] != "COIL" and fs.num(ln["length"]) is None:
            errors.append(f"{tag}: length must be COIL or a number (mm)")
        pr = ln["proc_row"]
        if pr is None:
            continue
        r = by_row.get(pr)
        if not r:
            errors.append(f"{tag}: processing row {pr} no longer exists — reload the coil")
            continue
        if not fs.coil_matches(r["coil"], reg):
            errors.append(f"{tag}: processing row {pr} is coil {r['coil']}, not {reg['coil_no']}")
            continue
        if r["wip"] <= TOL and pr not in closing:
            errors.append(f"{tag}: processing row {pr} ({r['width']} × {r['length']}) has no WIP left — FG already made")
            continue
        closing[pr] = r
    # ---- per processing line: FG of all its rows together is taken off the line's open WIP (packet after packet)
    finish_in = {}
    for k, v in (payload.get("finish") or {}).items():
        try:
            finish_in[int(k)] = bool(v)
        except (TypeError, ValueError):
            pass
    fg_by_row: dict[int, float] = defaultdict(float)
    for ln in lines:
        if ln["proc_row"] in closing:
            fg_by_row[ln["proc_row"]] += ln["qty"] or 0
    line_state: dict[int, dict] = {}
    for pr, r in closing.items():
        made = r3(fg_by_row[pr])
        open_wip = r3(r["wip"])
        auto = made >= open_wip - finish_tolerance(open_wip)
        fin = finish_in.get(pr, auto)
        if made > open_wip + TOL:
            fin = True                                    # more than the open WIP: the line is certainly finished
        taken = open_wip if fin else made
        line_state[pr] = dict(row=pr, plan=r3(r["planned"]), open_wip=open_wip, made_before=r3(max(0.0, r["planned"] - open_wip)),
                              fg=made, finish=fin, auto_finish=auto, taken=r3(taken),
                              wip_after=0.0 if fin else r3(open_wip - made),
                              scrap=r3(open_wip - made) if fin else 0.0)
    planned = r3(sum(x["taken"] for x in line_state.values()))
    actual = r3(sum(ln["qty"] or 0 for ln in lines))
    before = fs.rm_state(reg)
    wip1 = r3(before["wip"] - planned)
    if wip1 < -0.005:
        warnings.append(f"RM sheet WIP is {before['wip']:.3f} MT but the processing rows hold {planned:.3f} MT — "
                        f"WIP will be set to 0")
    wip1 = max(0.0, wip1) if wip1 < 0.005 else wip1
    if abs(wip1) < TOL:
        wip1 = 0.0
    fg1 = r3(before["avail_fg"] + actual)
    vals = dict(before, wip=wip1, avail_fg=fg1)
    scrap1, bal1 = fs.scrap_after(tpl, vals)
    after = dict(vals, scrap=scrap1, bal_scrap=bal1 if bal1 is not None else before.get("bal_scrap"))
    loss = r3(sum(x["scrap"] for x in line_state.values()))
    free_fg = r3(sum(ln["qty"] or 0 for ln in lines if ln["proc_row"] not in closing))
    if closing:
        for x in line_state.values():
            r = closing[x["row"]]
            tag = f"Row {x['row']} ({r['width']} × {r['length']})"
            if x["fg"] > x["open_wip"] + max(0.01, 0.03 * x["open_wip"]):
                warnings.append(f"{tag}: FG {x['fg']:.3f} MT is {x['fg'] - x['open_wip']:.3f} MT more than its open WIP "
                                f"{x['open_wip']:.3f} MT — check the weights")
            elif x["finish"] and x["scrap"] > max(0.02, 0.08 * x["open_wip"]):
                warnings.append(f"{tag}: finished with {x['scrap']:.3f} MT ({x['scrap'] / x['open_wip'] * 100:.1f}%) "
                                f"less than planned — it goes to scrap")
            elif not x["finish"]:
                info.append(f"{tag}: {x['fg']:.3f} MT of {x['open_wip']:.3f} MT — {x['wip_after']:.3f} MT stays in WIP "
                            f"for the next packets")
        if loss > TOL:
            info.append(f"Process loss {loss:.3f} MT goes to scrap")
    else:
        if lines:
            warnings.append("No processing line is closed — the FG is added without taking anything out of WIP")
    if scrap1 < -0.01:
        warnings.append(f"Scrap becomes negative ({scrap1:.3f} MT) — finished weight is more than the coil can give")
    plan_dates = sorted(r["date"] for r in closing.values() if r["date"])
    if plan_dates and pdate.isoformat() < plan_dates[0]:
        warnings.append(f"Process date {fs.dmy(pdate)} is before the plan date {fs.dmy(date.fromisoformat(plan_dates[0]))}")
    left = [r for r in rows if fs.coil_matches(r["coil"], reg) and r["wip"] > TOL and
            (r["row"] not in closing or not line_state[r["row"]]["finish"])]
    if left and closing:
        stay = sum(line_state[r["row"]]["wip_after"] if r["row"] in line_state else r["wip"] for r in left)
        info.append(f"{len(left)} processing line(s) of this coil stay in WIP ({stay:.3f} MT)")
    # already in the FG sheet?
    fgv = fs.read_customer_fg(c, code)
    existing = [x for x in (fgv["rows"] if fgv else []) if fs.coil_matches(x["coil"], reg)]
    for ln in lines:
        dup = next((x for x in existing if x["status"] == "PENDING" and fs.same_width(x["width"], ln["width"])
                    and ln["qty"] is not None and abs(x["qty"] - ln["qty"]) <= TOL), None)
        if dup:
            warnings.append(f"Line {ln['index'] + 1}: FG sheet row {dup['row']} already has {dup['width']} × {dup['qty']:.3f} MT "
                            f"for this coil — check it is not entered twice")
    if fgv is None or not fgv.get("sheet"):
        errors.append(f"The {code} workbook has no FG sheet")
    for ln in lines:
        r = closing.get(ln["proc_row"]) if ln["proc_row"] else None
        ln["coil_text"] = (r["coil"] if r else reg["coil_no"]).strip()
        ln["grade"] = (r["grade"] if r and r["grade"] else reg["grade"]) or None
        ln["thick"] = fs.num(r["thick"]) if r and fs.num(r["thick"]) is not None else fs.num(reg["thick"])
        ln["process"] = ln["process"] or ((r["condition"] or None) if r else None)
        ln["planned_line"] = r["wip"] if r else None
    if free_fg > TOL:
        info.append(f"{free_fg:.3f} MT is not linked to a processing line — added to FG without taking it out of WIP")
    return dict(ok=not errors, errors=errors, warnings=warnings, info=info, coil=_reg_view(reg), customer_code=code,
                process_date=pdate.isoformat(), lines=lines,
                closing=[dict(row=r["row"], coil=r["coil"], width=r["width"], length=r["length"], nos=r["nos"],
                              planned=r["planned"], wip=r["wip"], wo=r["wo"], date=r["date"],
                              **{k: line_state[r["row"]][k] for k in ("fg", "finish", "auto_finish", "taken", "wip_after",
                                                                       "scrap", "made_before", "open_wip")})
                         for r in closing.values()],
                totals=dict(planned=planned, actual=actual, loss=loss, rows=len(lines), proc_lines=len(closing),
                            finished=sum(1 for x in line_state.values() if x["finish"]),
                            kept_open=sum(1 for x in line_state.values() if not x["finish"]),
                            wip_left=r3(sum(x["wip_after"] for x in line_state.values()))),
                before=before, after=after, cus=_cus_value(reg, fgv, list(closing.values())),
                sheet=(fgv or {}).get("sheet"), rm_sheet=tpl["sheet"].strip(),
                layout=sorted((fgv or {}).get("cols", {}).keys()))


def preview(payload: dict) -> dict:
    with db.tx() as c:
        return evaluate(c, payload)


# =========================================================================== post
def post(payload: dict, user: dict) -> dict:
    wb = svc._WriteBack()
    try:
        return _post(payload, user, wb)
    except BaseException:
        wb.rollback()
        raise
    finally:
        wb.release()


def _cell(v, numeric_ok=True) -> dict:
    if v is None or v == "":
        return dict(value=None, formula_ok=False)
    f = fs.num(v) if numeric_ok else None
    if f is not None:
        return dict(value=f, kind="n", formula_ok=False)
    return dict(value=str(v), kind="s", formula_ok=False)


def fg_cells(fg: wbk.SheetBook, cols: dict, hdr: int, ln: dict, pdate: date, cus: str, n_next: int,
             date_style: str | None, plain: bool) -> dict:
    vals = dict(process_date=dict(value=wbk.serial(pdate), kind="n", formula_ok=False),
                coil=dict(value=ln["coil_text"], kind="s", formula_ok=False), grade=_cell(ln.get("grade")),
                thick=_cell(ln.get("thick")), width=_cell(ln["width"]), length=_cell(ln["length"]),
                nos=_cell(ln.get("nos")), qty=dict(value=ln["qty"], kind="n", formula_ok=False),
                cus=dict(value=cus, kind="s", formula_ok=False), process=_cell(ln.get("process"), False),
                packing=_cell(ln.get("packing"), False), remarks=_cell(ln.get("remarks"), False),
                disp_date=dict(value=None, formula_ok=False), invoice=dict(value=None, formula_ok=False))
    out = {cols[k]: v for k, v in vals.items() if k in cols}
    today = date.today()
    if plain:                                # empty FG sheet: write the formulas the other customers' FG sheets use
        if "process_date" in cols and date_style:
            out[cols["process_date"]]["style"] = date_style
        if "today" in cols:
            out[cols["today"]] = dict(formula="=TODAY()", cached=wbk.serial(today), style=date_style)
        if "aging" in cols and "today" in cols and "process_date" in cols:
            out[cols["aging"]] = dict(formula=f"={cols['today']}{n_next}-{cols['process_date']}{n_next}",
                                      cached=(today - pdate).days)
    else:
        if "today" in cols:
            out[cols["today"]] = dict(cached=wbk.serial(today))
        if "aging" in cols:
            out[cols["aging"]] = dict(cached=(today - pdate).days)
        style = fg.row_el(fg.last_data_row())
        for cel in (style if style is not None else []):
            col = wbk.split_ref(cel.get("r"))[0]
            if col not in (cols.get("today"), cols.get("aging")):
                out.setdefault(col, dict(value=None, formula_ok=False))
    return out


def shift_fg_refs(c, code: str, n: int):
    """An FG-sheet row was deleted: every stored reference below it moves up one."""
    c.execute("UPDATE fg_rows SET wb_row=wb_row-1 WHERE customer_code=%s AND wb_row>%s AND status<>'reversed'", (code, n))
    c.execute("UPDATE dispatch_lines SET fg_row=fg_row-1 WHERE customer_code=%s AND fg_row>%s", (code, n))
    c.execute("UPDATE dispatch_lines SET remainder_row=remainder_row-1 WHERE customer_code=%s AND remainder_row>%s",
              (code, n))


def shift_proc_refs(c, file_id: str, n: int):
    """A processing-file row was deleted (work order reversed): references below it move up one."""
    c.execute("UPDATE fg_proc_lines SET wb_row=wb_row-1 WHERE wb_file=%s AND wb_row>%s AND status='active'", (file_id, n))
    c.execute("UPDATE dispatch_lines SET proc_row=proc_row-1 WHERE proc_row>%s AND dispatch_id IN "
              "(SELECT id FROM dispatches WHERE status='posted')", (n,))


def _post(payload: dict, user: dict, wb: svc._WriteBack) -> dict:
    with db.tx() as c:
        c.execute("SELECT pg_advisory_xact_lock(hashtext('fg_dispatch'))")
        res = evaluate(c, payload, lock=True)
        if not res["ok"]:
            raise HTTPException(422, dict(message="FG entry cannot be posted", errors=res["errors"]))
        code = res["customer_code"]
        reg = c.execute("SELECT * FROM rm_coils WHERE id=%s", (res["coil"]["id"],)).fetchone()
        pdate = date.fromisoformat(res["process_date"])
        try:
            lw, book, fg, tpl, hdr, cols = fs.open_customer(c, wb, code)
        except wbk.WorkbookError as exc:
            raise HTTPException(500, f"Not posted — could not open the {code} workbook: {exc}") from exc
        a, b = res["after"], res["before"]
        # ---------------- batch
        batch = c.execute(
            "INSERT INTO fg_batches(customer_code, coil_id, coil_no, process_date, planned, actual, rows_count, note, "
            "before, after, wb_file, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (code, reg["id"], reg["coil_no"], pdate, res["totals"]["planned"], res["totals"]["actual"], len(res["lines"]),
             fs.clean(payload.get("note")) or None, Jsonb(b), Jsonb(a), lw["file"]["id"], user["id"])).fetchone()["id"]
        # ---------------- FG sheet rows
        rm_cols = {f["key"]: f["column"] for f in tpl["fields"]}
        last = fg.last_data_row()
        plain = last <= hdr
        date_style = None
        if plain:
            n_rm0 = svc._locate(book, tpl, reg["coil_no"], reg.get("wb_row") or reg.get("source_row"))
            if "recv_date" in rm_cols and n_rm0:
                date_style = book.cell_style(rm_cols["recv_date"], n_rm0)
        written = []
        for i, ln in enumerate(res["lines"], start=1):
            n_next = fg.last_data_row() + 1
            preformatted = plain and i == 1 and fg.row_el(n_next) is not None and \
                any(cel.get("s") for cel in fg.row_el(n_next))
            n = fg.append(fg_cells(fg, cols, hdr, ln, pdate, res["cus"], n_next,
                                   None if preformatted else date_style, plain and i == 1),
                          plain=plain and i == 1)
            c.execute("INSERT INTO fg_rows(batch_id, customer_code, line_no, coil_no, process_date, grade, thick, width, "
                      "length, nos, qty, cus, process, packing, remarks, proc_row, wb_file, wb_row) "
                      "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                      (batch, code, i, ln["coil_text"], pdate, ln.get("grade"), ln.get("thick"), ln["width"], ln["length"],
                       ln.get("nos"), ln["qty"], res["cus"], ln.get("process"), ln.get("packing"), ln.get("remarks"),
                       ln["proc_row"], lw["file"]["id"], n))
            written.append(n)
        # ---------------- RM sheet row
        n_rm = svc._locate(book, tpl, reg["coil_no"], reg.get("wb_row") if reg["source"] == "entry" else reg.get("source_row"))
        if n_rm is None:
            raise HTTPException(409, dict(message=f"Not posted — coil {reg['coil_no']} was not found in the {code} RM sheet",
                                          errors=[f"{reg['coil_no']}: row not found in the RM sheet"]))
        cells = {}
        if "wip" in rm_cols:
            cells[rm_cols["wip"]] = dict(value=a["wip"], kind="n")
        if "avail_fg" in rm_cols:
            cells[rm_cols["avail_fg"]] = dict(value=a["avail_fg"], kind="n")
        cells.update(fs.rm_scrap_cells(book, tpl, n_rm, a))
        book.set_cells(n_rm, cells)
        c.execute("UPDATE fg_batches SET rm_row=%s WHERE id=%s", (n_rm, batch))
        # ---------------- processing file: the finished lines leave WIP
        closed = []
        if res["closing"]:
            lwp, pbook = proc._open_proc(c, wb)
            if pbook is None:
                raise HTTPException(409, "Not posted — upload the JOB WORK PROCESSING FILE first")
            phdr, pcols = proc.proc_columns(pbook)
            for r in res["closing"]:
                n = fs.locate_proc(pbook, pcols, r["row"], r["coil"], r["width"], r["planned"])
                if n is None:
                    raise HTTPException(409, f"Not posted — processing row {r['row']} ({r['coil']} {r['width']}) moved; reload")
                pbook.set_cells(n, {pcols["wip"]: dict(value=r["wip_after"], kind="n")})
                c.execute("INSERT INTO fg_proc_lines(batch_id, wb_file, wb_row, coil_text, width, planned, wip_before, "
                          "wip_after) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                          (batch, lwp["file"]["id"], n, r["coil"], r["width"], r["planned"], r["wip"], r["wip_after"]))
                closed.append(n)
            wb.touch.append((proc.PROC_CODE, "FG closed WIP", ",".join(map(str, closed))))
        # ---------------- register + ledger
        c.execute("UPDATE rm_coils SET wip=%s, avail_fg=%s, scrap=%s, bal_scrap=%s, version=version+1, updated_by=%s, "
                  "updated_at=now() WHERE id=%s",
                  (a["wip"], a["avail_fg"], a["scrap"], a["bal_scrap"] if a.get("bal_scrap") is not None else reg["bal_scrap"],
                   user["id"], reg["id"]))
        c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_wip, d_fg, d_scrap, ref, note, created_by) "
                  "VALUES (%s,%s,'FG',%s,%s,%s,%s,%s,%s)",
                  (reg["id"], code, r3(a["wip"] - b["wip"]), r3(a["avail_fg"] - b["avail_fg"]), r3(a["scrap"] - b["scrap"]),
                   f"FG#{batch}", f"FG entry {fs.dmy(pdate)} · {len(written)} row(s) · {res['totals']['actual']:.3f} MT", user["id"]))
        wb.touch.append((code, "FG added", f"{written[0]}–{written[-1]}"))
        excel = dict(fg=dict(file=lw["file"]["filename"], sheet=res["sheet"], rows=[written[0], written[-1]], count=len(written),
                             download=f"/api/rm/customers/{code}/workbook"),
                     rm=dict(sheet=tpl["sheet"].strip(), row=n_rm), processing=dict(rows=closed, download="/api/processing/workbook"))
        svc.audit(c, user, "post", "fg_entry", batch, code,
                  after=dict(coil_no=reg["coil_no"], process_date=res["process_date"], totals=res["totals"],
                             sizes=[f"{ln['width']} × {ln['length']}" for ln in res["lines"]]),
                  diff=dict(excel=excel, before=b, after=a))
        svc.bump_live(c)
        out = dict(batch=_batch_row(c, batch), excel=excel, totals=res["totals"])
        wb.save()
        return out


# =========================================================================== reverse
def reverse(bid: int, reason: str, user: dict) -> dict:
    reason = (reason or "").strip()
    if len(reason) < 4:
        raise HTTPException(422, dict(message="A reason is required", errors=["Reason is required"]))
    wb = svc._WriteBack()
    try:
        return _reverse(bid, reason, user, wb)
    except BaseException:
        wb.rollback()
        raise
    finally:
        wb.release()


def _reverse(bid: int, reason: str, user: dict, wb: svc._WriteBack) -> dict:
    with db.tx() as c:
        c.execute("SELECT pg_advisory_xact_lock(hashtext('fg_dispatch'))")
        bt = c.execute("SELECT * FROM fg_batches WHERE id=%s FOR UPDATE", (bid,)).fetchone()
        if not bt:
            raise HTTPException(404, "FG entry not found")
        if bt["status"] != "posted":
            raise HTTPException(400, "FG entry is already reversed")
        rows = c.execute("SELECT * FROM fg_rows WHERE batch_id=%s ORDER BY wb_row DESC NULLS LAST", (bid,)).fetchall()
        if any(r["status"] == "dispatched" for r in rows):
            raise HTTPException(409, "Some of these FG rows are already dispatched — reverse the dispatch first")
        later = c.execute("SELECT id FROM fg_batches WHERE coil_id=%s AND id>%s AND status='posted' LIMIT 1",
                          (bt["coil_id"], bid)).fetchone()
        if later:
            raise HTTPException(409, f"A later FG entry (#{later['id']}) exists for this coil — reverse it first")
        reg = c.execute("SELECT * FROM rm_coils WHERE id=%s FOR UPDATE", (bt["coil_id"],)).fetchone()
        a, b = bt["after"], bt["before"]
        moved = [f for f in ("avail_rm", "wip", "avail_fg", "dispatched") if abs(float(reg[f]) - float(a[f])) > TOL]
        if moved:
            raise HTTPException(409, f"{reg['coil_no']} changed after this FG entry ({', '.join(moved)}) — "
                                     "it can no longer be reversed automatically")
        code = bt["customer_code"]
        lw, book, fg, tpl, hdr, cols = fs.open_customer(c, wb, code)
        removed = []
        for r in rows:                                   # bottom-up so row numbers stay valid
            n = fs.locate_fg(fg, cols, r["wb_row"], r["coil_no"], float(r["qty"]))
            if n:
                fg.delete(n)
                shift_fg_refs(c, code, n)
                removed.append(n)
        c.execute("UPDATE fg_rows SET status='reversed', wb_row=NULL WHERE batch_id=%s", (bid,))
        rm_cols = {f["key"]: f["column"] for f in tpl["fields"]}
        n_rm = svc._locate(book, tpl, reg["coil_no"], bt["rm_row"])
        if n_rm:
            cells = {}
            if "wip" in rm_cols:
                cells[rm_cols["wip"]] = dict(value=b["wip"], kind="n")
            if "avail_fg" in rm_cols:
                cells[rm_cols["avail_fg"]] = dict(value=b["avail_fg"], kind="n")
            cells.update(fs.rm_scrap_cells(book, tpl, n_rm, b))
            book.set_cells(n_rm, cells)
        plines = c.execute("SELECT * FROM fg_proc_lines WHERE batch_id=%s AND status='active'", (bid,)).fetchall()
        restored = []
        if plines:
            lwp, pbook = proc._open_proc(c, wb)
            if pbook is not None:
                phdr, pcols = proc.proc_columns(pbook)
                for p in plines:
                    n = fs.locate_proc(pbook, pcols, p["wb_row"], p["coil_text"], p["width"],
                                       float(p["planned"]) if p["planned"] is not None else None)
                    if n:
                        pbook.set_cells(n, {pcols["wip"]: dict(value=float(p["wip_before"]), kind="n")})
                        restored.append(n)
            c.execute("UPDATE fg_proc_lines SET status='reversed' WHERE batch_id=%s", (bid,))
        c.execute("UPDATE rm_coils SET wip=%s, avail_fg=%s, scrap=%s, bal_scrap=%s, version=version+1, updated_by=%s, "
                  "updated_at=now() WHERE id=%s",
                  (b["wip"], b["avail_fg"], b["scrap"], b.get("bal_scrap") if b.get("bal_scrap") is not None else reg["bal_scrap"],
                   user["id"], reg["id"]))
        c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_wip, d_fg, d_scrap, ref, note, created_by) "
                  "VALUES (%s,%s,'FG_REVERSAL',%s,%s,%s,%s,%s,%s)",
                  (reg["id"], code, r3(float(b["wip"]) - float(a["wip"])), r3(float(b["avail_fg"]) - float(a["avail_fg"])),
                   r3(float(b["scrap"]) - float(a["scrap"])), f"FG#{bid}", f"Reversed: {reason}", user["id"]))
        c.execute("UPDATE fg_batches SET status='reversed', reversed_by=%s, reversed_at=now(), reversal_reason=%s WHERE id=%s",
                  (user["id"], reason, bid))
        wb.touch.append((code, "FG reversed", ",".join(map(str, removed))))
        excel = dict(fg=dict(removed=len(removed), rows=sorted(removed)), rm=dict(row=n_rm), processing=dict(rows=restored))
        svc.audit(c, user, "reverse", "fg_entry", bid, code, before=dict(coil_no=reg["coil_no"]), reason=reason,
                  diff=dict(excel=excel))
        svc.bump_live(c)
        out = dict(batch=_batch_row(c, bid), excel=excel)
        wb.save()
        return out


# =========================================================================== register
def _batch_row(c, bid: int) -> dict:
    r = c.execute("SELECT b.*, u.username AS created_by_name, u2.username AS reversed_by_name FROM fg_batches b "
                  "LEFT JOIN users u ON u.id=b.created_by LEFT JOIN users u2 ON u2.id=b.reversed_by WHERE b.id=%s",
                  (bid,)).fetchone()
    if not r:
        raise HTTPException(404, "FG entry not found")
    return svc.jsonable(r)


def list_batches(q: str | None = None, customer: str | None = None, status: str | None = None, limit: int = 300) -> dict:
    where, p = ["true"], []
    if q:
        where.append("(b.coil_no ILIKE %s OR EXISTS (SELECT 1 FROM fg_rows f WHERE f.batch_id=b.id AND f.coil_no ILIKE %s))")
        p += [f"%{q}%", f"%{q}%"]
    if customer:
        where.append("b.customer_code=%s")
        p.append(customer.upper())
    if status in ("posted", "reversed"):
        where.append("b.status=%s")
        p.append(status)
    with db.conn() as c:
        rows = c.execute(f"SELECT b.id, b.customer_code, b.coil_id, b.coil_no, b.process_date, b.planned, b.actual, b.rows_count, "
                         f"b.status, b.created_at, b.reversed_at, b.reversal_reason, u.username AS created_by_name, "
                         f"(SELECT string_agg(f.width || ' × ' || coalesce(f.length,''), ', ' ORDER BY f.line_no) FROM fg_rows f "
                         f"WHERE f.batch_id=b.id) AS sizes, "
                         f"(SELECT count(*) FROM fg_rows f WHERE f.batch_id=b.id AND f.status='dispatched') AS dispatched_rows "
                         f"FROM fg_batches b LEFT JOIN users u ON u.id=b.created_by WHERE {' AND '.join(where)} "
                         f"ORDER BY b.id DESC LIMIT %s", p + [limit]).fetchall()
    return dict(rows=[svc.jsonable(r) for r in rows])


def detail(bid: int) -> dict:
    with db.conn() as c:
        b = _batch_row(c, bid)
        rows = c.execute("SELECT * FROM fg_rows WHERE batch_id=%s ORDER BY line_no", (bid,)).fetchall()
        plines = c.execute("SELECT * FROM fg_proc_lines WHERE batch_id=%s ORDER BY wb_row", (bid,)).fetchall()
        ledger = c.execute("SELECT l.*, r.coil_no FROM stock_ledger l JOIN rm_coils r ON r.id=l.coil_id WHERE l.ref=%s "
                           "ORDER BY l.id", (f"FG#{bid}",)).fetchall()
        reg = c.execute("SELECT * FROM rm_coils WHERE id=%s", (b["coil_id"],)).fetchone()
    can = b["status"] == "posted" and not any(r["status"] == "dispatched" for r in rows)
    return dict(batch=b, rows=[svc.jsonable(r) for r in rows], proc_lines=[svc.jsonable(p) for p in plines],
                ledger=[svc.jsonable(x) for x in ledger], coil=_reg_view(reg) if reg else None,
                downloads=dict(customer=f"/api/rm/customers/{b['customer_code']}/workbook", processing="/api/processing/workbook"),
                can=dict(reverse=can))


# =========================================================================== dashboard overlay
def overlay() -> dict:
    """What FG entries / dispatches changed after the uploaded snapshot, for the dashboards (engine).

    fg      -> {customer: FG register rows read from the live workbook (parser shape)}
    patches -> {customer: {coil norm: register values}} for coils an FG entry or dispatch touched
    proc    -> {(coil norm, width norm, planned): {wip, disp, disp_text}} for processing lines they touched
    """
    from ..utils import norm as _n
    out = dict(fg={}, patches={}, proc={})
    with db.conn() as c:
        codes = [r["customer_code"] for r in c.execute(
            "SELECT customer_code FROM fg_batches UNION SELECT customer_code FROM dispatches").fetchall()]
        if not codes:
            return out
        for code in codes:
            v = fs.read_customer_fg(c, code)
            if not v or not v.get("sheet"):
                continue
            out["fg"][code] = [dict(row=r["row"], coil=r["coil"], process_date=r["process_date"], grade=r["grade"],
                                    thick=r["thick"], width=r["width"], length=r["length"],
                                    nos=f"{r['nos']:g}" if r["nos"] is not None else "", qty=r["qty"], cus=r["cus"],
                                    status=r["status"], dispatch_date=r["dispatch_date"], dispatch_text=r["dispatch_text"],
                                    invoice=r["invoice"], process=r.get("process") or "", packing=r.get("packing") or "",
                                    live=True) for r in v["rows"]]
        for r in c.execute("SELECT r.* FROM rm_coils r WHERE r.id IN (SELECT coil_id FROM fg_batches WHERE status='posted' "
                           "UNION SELECT coil_id FROM dispatch_coils k JOIN dispatches d ON d.id=k.dispatch_id "
                           "WHERE d.status='posted')").fetchall():
            out["patches"].setdefault(r["customer_code"], {})[_n(r["coil_no"])] = dict(
                rm=float(r["avail_rm"]), wip=float(r["wip"]), fg=float(r["avail_fg"]), disp=float(r["dispatched"]),
                scrap=float(r["scrap"]), remarks=r["remarks"] or "")
        rows = {x["wb_row"] for x in c.execute("SELECT wb_row FROM fg_proc_lines WHERE status='active'").fetchall()}
        rows |= {x["proc_row"] for x in c.execute("SELECT l.proc_row FROM dispatch_lines l JOIN dispatches d ON "
                                                  "d.id=l.dispatch_id WHERE d.status='posted' AND l.proc_row IS NOT NULL")}
        rows.discard(None)
        if rows:
            try:
                _, _, _, prow = _proc_rows(c)
            except HTTPException:
                prow = []
            for r in prow:
                if r["row"] in rows:
                    out["proc"][(_n(r["coil"]), _n(r["width"]), round(r["planned"], 3))] = dict(
                        wip=r["wip"], disp=r["disp"], disp_text=r["disp_text"])
    return out
