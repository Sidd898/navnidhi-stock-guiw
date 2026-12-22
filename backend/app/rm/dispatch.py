"""Dispatch — an invoice takes finished goods out of FG.

How a dispatch is booked in the real files (NG-1105 on invoice 169, NG-1466 on 489, LLABDHI on 490 …):

1. Customer FG sheet: each dispatched row gets Dispatch Date (a real date in NG, text 'dd.mm.yyyy' elsewhere) and
   Dispatch Invoice No. 'NS/JW/26-27/489'. When only part of a row goes, the row is split: the dispatched part keeps
   the invoice and the balance stays as its own pending row (NG-1466 85 mm: 0.527 on /489, 0.292 still pending).
2. Customer RM sheet: Dispatched Qty grows by the FG weight, typed as a running sum ('=3.972+0.77' = two invoices),
   Available Qty FG drops by the same weight; scrap is the sheet formula and does not move.
3. Processing file: DISPATCHED QTY (column M) of the processing line that made the FG gets the dispatched weight.

The billing tables (BILLING DETAILS.xlsx, see billing.py) list what an invoice billed per coil / packet; a table can
be loaded straight into a dispatch: its lines are matched to the customer's pending FG rows.
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict
from datetime import date

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from ..config import CUSTOMERS
from ..utils import norm
from . import billing as bill
from . import db
from . import fgsheet as fs
from . import processing as proc
from . import service as svc
from . import workbook as wbk
from .fg import _proc_rows, _reg_view, _resolve_coils, shift_fg_refs

log = logging.getLogger("navnidhi.dispatch")
TOL = 0.0005
r3 = fs.r3


def _codes(c) -> list[str]:
    return [r["code"] for r in c.execute("SELECT code FROM customers WHERE active ORDER BY code").fetchall()]


# =========================================================================== invoice index (all customers)
def invoice_index(c) -> dict:
    """(fy, number) -> [{customer, row, coil, qty, date}] from every live FG sheet."""
    idx: dict = defaultdict(list)
    for code in _codes(c):
        try:
            v = fs.read_customer_fg(c, code)
        except wbk.WorkbookError:
            continue
        for r in (v["rows"] if v else []):
            p = fs.parse_invoice(r["invoice"])
            if p:
                idx[(p[0], p[1])].append(dict(customer=code, row=r["row"], coil=r["coil"], qty=r["qty"],
                                              date=r["dispatch_date"], text=r["invoice"]))
    return idx


def next_invoice(c, fy: str, idx: dict | None = None) -> int:
    idx = idx if idx is not None else invoice_index(c)
    nums = [n for (f, n) in idx if f == fy]
    d = c.execute("SELECT max(invoice_no) AS m FROM dispatches WHERE fy=%s AND status='posted'", (fy,)).fetchone()
    if d and d["m"]:
        nums.append(int(d["m"]))
    b = bill.current()
    if b:
        nums += [x["invoice"] for x in bill.parse(b["path"]) if x["invoice"] and x["fy"] == fy]
    return (max(nums) + 1) if nums else 1


# =========================================================================== pending FG
def _series_prefix(rows: list[dict]) -> str | None:
    pre = Counter(fs.coil_keys(r["coil"])[1].split("-")[0] for r in rows if fs.coil_keys(r["coil"])[1])
    return pre.most_common(1)[0][0] if pre else None


def pending(customer: str) -> dict:
    code = customer.upper()
    with db.tx() as c:
        v = fs.read_customer_fg(c, code)
        if v is None:
            raise HTTPException(404, f"No stock workbook uploaded for {code}")
        rows = [dict(r) for r in v["rows"] if r["status"] == "PENDING" and r["qty"] > TOL]
        regs = _resolve_coils(c, sorted({r["coil"] for r in rows}), {})
        app_rows = {r["wb_row"]: r["batch_id"] for r in c.execute(
            "SELECT wb_row, batch_id FROM fg_rows WHERE customer_code=%s AND status='pending' AND wb_row IS NOT NULL",
            (code,)).fetchall()}
        today = date.today()
        for r in rows:
            reg = regs.get(r["coil"])
            r["coil_id"] = reg["id"] if reg else None
            r["coil_no"] = reg["coil_no"] if reg else None
            r["party"] = reg["party_name"] if reg else None
            r["days"] = (today - date.fromisoformat(r["process_date"])).days if r["process_date"] else None
            r["fg_batch"] = app_rows.get(r["row"])
        fy = fs.fy_of(today)
        idx = invoice_index(c)
        nxt = next_invoice(c, fy, idx)
        last = sorted(((n, x) for (f, n), xs in idx.items() if f == fy for x in xs if x["customer"] == code),
                      key=lambda t: t[0])
    return dict(customer=code, sheet=v["sheet"], rows=rows, total=r3(sum(r["qty"] for r in rows)),
                coils=len({r["coil"] for r in rows}), fy=fy, next_invoice=nxt,
                last_invoice=(last[-1][1]["text"] if last else None),
                date_kind=v["date_kind"][0], columns=v["cols"],
                sample_invoice=fs.invoice_text(nxt, fy, v["recent"]), tolerance=tolerance_rules())


# =========================================================================== evaluate
# Excess dispatch (invoice weight above the FG rows): the extra weight is coil scrap going out with the invoice.
EXCESS_RULES = dict(
    big_coil=10.0,      # MT net weight: from here a bigger excess is normal …
    big_limit=1.0,      # … up to this much without a remark; more gives a warning (allowed, never blocked)
    small_warn=0.5,     # smaller coils (e.g. 5 MT): warn from this much excess, never block
)


# Weight tolerance per FG row (the FG weights come from the production reports, the billed weight is the weighed one):
# the dispatch takes the billed weight and the difference is a scrap adjustment —
#   more billed than FG (+): the extra comes out of the coil's scrap   → green up to plus_warn, yellow to plus_danger, red above
#   less billed than FG (−): the FG weight was too high, it goes back to scrap → green to minus_warn, yellow to minus_danger, red
# Red is allowed only with an explicit confirmation (confirm_danger).
TOLERANCE_DEFAULT = dict(plus_warn=0.400, plus_danger=0.500, minus_warn=0.250, minus_danger=0.300,
                         # billing → FG: fewer pieces billed than the FG rows hold, but the weight within this much of the FG
                         # weight → the billed weight is spread over all FG pieces (billed ÷ FG pcs per piece)
                         pcs_spread=0.200)
_TOL_KEY = "dispatch_tolerance"


def tolerance_rules(c=None) -> dict:
    import json
    try:
        if c is None:
            with db.tx() as c2:
                raw = db.meta_get(c2, _TOL_KEY, shared=True)
        else:
            raw = db.meta_get(c, _TOL_KEY, shared=True)
        v = json.loads(raw) if raw else {}
    except Exception:  # noqa: BLE001
        v = {}
    out = dict(TOLERANCE_DEFAULT)
    for k in out:
        if isinstance(v.get(k), (int, float)) and v[k] >= 0:
            out[k] = round(float(v[k]), 3)
    return out


def save_tolerance(payload: dict, user: dict) -> dict:
    import json
    vals = {}
    for k in TOLERANCE_DEFAULT:
        x = fs.num(payload.get(k))
        if x is None or x < 0 or x > 50:
            raise HTTPException(422, f"{k}: enter a weight in MT between 0 and 50")
        vals[k] = round(x, 3)
    if vals["plus_danger"] < vals["plus_warn"] or vals["minus_danger"] < vals["minus_warn"]:
        raise HTTPException(422, "The red limit must be at least the yellow limit")
    with db.tx() as c:
        old = tolerance_rules(c)
        db.meta_set(c, _TOL_KEY, json.dumps(vals), shared=True)
        svc.audit(c, user, "settings", "dispatch_tolerance", 0, None, before=old, after=vals)
    return vals


def tol_level(diff: float, R: dict) -> str:
    """ok · warn · danger for a scrap adjustment (final dispatch qty − FG qty, MT)."""
    if diff > TOL:
        return "danger" if diff > R["plus_danger"] + TOL else "warn" if diff > R["plus_warn"] + TOL else "ok"
    if diff < -TOL:
        d = -diff
        return "danger" if d > R["minus_danger"] + TOL else "warn" if d > R["minus_warn"] + TOL else "ok"
    return "ok"


def excess_rule(net_wt: float, excess: float) -> dict:
    R = EXCESS_RULES
    if (net_wt or 0) >= R["big_coil"]:
        if excess > R["big_limit"] + TOL:
            return dict(level="warn", text=f"More than the usual {R['big_limit']:.3f} MT excess for a coil of "
                                          f"{R['big_coil']:g} MT and more (this coil: {net_wt:.3f} MT net) — check the weights (allowed)")
        return dict(level="ok", text=f"Within the {R['big_limit']:.3f} MT allowed for a {net_wt:.3f} MT coil")
    if excess >= R["small_warn"] - TOL:
        return dict(level="warn", text=f"{excess:.3f} MT is {R['small_warn']:.3f} MT or more for a {net_wt:.3f} MT coil "
                                      "— check the weights (allowed)")
    return dict(level="ok", text=f"Below the {R['small_warn']:.3f} MT check for a {net_wt:.3f} MT coil")


def excess_dispatched(c, coil_id: int) -> float:
    """Excess already dispatched on this coil by earlier (posted) app dispatches."""
    v = c.execute("SELECT coalesce(sum(l.qty - l.orig_qty), 0) AS x FROM dispatch_lines l JOIN dispatches d ON d.id=l.dispatch_id "
                  "WHERE d.status='posted' AND l.coil_id=%s AND l.full_row AND l.qty > l.orig_qty", (coil_id,)).fetchone()
    return r3(float(v["x"] or 0))


def evaluate(c, payload: dict, lock: bool = False) -> dict:
    errors, warnings, info = [], [], []
    danger: list[str] = []
    R = tolerance_rules(c)
    code = (payload.get("customer") or "").upper()
    if not code:
        raise HTTPException(422, "customer is required")
    try:
        ddate = date.fromisoformat(payload.get("dispatch_date") or date.today().isoformat())
    except ValueError:
        raise HTTPException(422, "dispatch_date must be YYYY-MM-DD") from None
    if ddate > date.today():
        errors.append(f"Dispatch date {fs.dmy(ddate)} is in the future")
    try:
        inv_no = int(str(payload.get("invoice_no") or "").strip())
    except ValueError:
        inv_no = None
    if not inv_no or inv_no <= 0:
        errors.append("Invoice number is required (e.g. 507)")
        inv_no = 0
    fy = fs.fy_of(ddate)
    v = fs.read_customer_fg(c, code)
    if v is None or not v.get("sheet"):
        raise HTTPException(404, f"No FG sheet for {code}")
    inv_text = fs.clean(payload.get("invoice_text")).upper() or fs.invoice_text(inv_no, fy, v["recent"])
    p = fs.parse_invoice(inv_text)
    if not p:
        errors.append(f"Invoice text '{inv_text}' is not in the NS/JW/yy-yy/number form")
    elif p[1] != inv_no:
        errors.append(f"Invoice text {inv_text} does not carry invoice number {inv_no}")
    elif p[0] != fy:
        warnings.append(f"Invoice text {inv_text} is for FY {p[0]} but the dispatch date is in FY {fy}")
    # invoice already used?
    idx = invoice_index(c)
    used = idx.get((p[0] if p else fy, inv_no), [])
    others = sorted({x["customer"] for x in used if x["customer"] != code})
    if others:
        errors.append(f"Invoice {inv_no} ({p[0] if p else fy}) is already used for {', '.join(others)}")
    elif used:
        warnings.append(f"{code} FG sheet already has {len(used)} row(s) on invoice {inv_text} "
                        f"({r3(sum(x['qty'] for x in used)):.3f} MT) — these rows are added to it")
    nxt = next_invoice(c, fy, idx)
    if inv_no and not used and inv_no > nxt + 30:
        warnings.append(f"Invoice {inv_no} is far above the next free number {nxt}")
    by_row = {r["row"]: r for r in v["rows"]}
    lines_in = payload.get("lines") or []
    if not lines_in:
        errors.append("Select at least one FG row")
    seen = set()
    lines = []
    for i, ln in enumerate(lines_in):
        try:
            rn = int(ln.get("row"))
        except (TypeError, ValueError):
            errors.append(f"Line {i + 1}: FG row is required")
            continue
        tag = f"FG row {rn}"
        if rn in seen:
            errors.append(f"{tag} is selected twice")
            continue
        seen.add(rn)
        r = by_row.get(rn)
        if not r:
            errors.append(f"{tag} not found in the {v['sheet']} sheet — reload")
            continue
        if r["status"] != "PENDING":
            errors.append(f"{tag} ({r['coil']}) is already {('dispatched on ' + r['invoice']) if r['invoice'] else r['status'].lower()}")
            continue
        q = fs.num(ln.get("qty"))
        q = r["qty"] if q is None else r3(q)
        nos = fs.num(ln.get("nos"))
        nos = r["nos"] if nos is None else nos
        if q <= 0:
            errors.append(f"{tag}: dispatch quantity must be more than 0")
            continue
        mode = str(ln.get("mode") or "").lower()
        bal = fs.num(ln.get("bal_qty")) if mode == "part" else None
        if bal is not None:
            # part dispatch whose balance row gets its own weight (billing spread: remaining pcs × billed weight per pc)
            bal = r3(bal)
            if bal < 0:
                errors.append(f"{tag}: the balance weight cannot be negative")
                continue
            if bal > r["qty"] + TOL:
                errors.append(f"{tag}: the balance weight {bal:.3f} is more than the row's {r['qty']:.3f} MT")
                continue
            if nos is not None and r["nos"] is not None and nos >= r["nos"] - 0.001:
                errors.append(f"{tag}: a part dispatch must leave pieces on the balance row (Nos {nos:g} of {r['nos']:g})")
                continue
            if r["process_date"] and ddate.isoformat() < r["process_date"]:
                warnings.append(f"{tag}: dispatch date is before the process date {fs.dmy(date.fromisoformat(r['process_date']))}")
            adj = r3(q + bal - r["qty"])
            lvl = tol_level(adj, R) if adj else "ok"
            if adj:
                what = (f"{adj:+.3f} MT: {q:.3f} dispatched + {bal:.3f} balance vs FG {r['qty']:.3f}"
                        + (" — the extra comes out of the coil's scrap" if adj > 0 else " — the difference goes back to scrap"))
                if lvl == "danger":
                    lim = R["plus_danger"] if adj > 0 else R["minus_danger"]
                    danger.append(f"{tag} ({r['coil']}): {what} — more than the {lim:.3f} MT red limit")
                elif lvl == "warn":
                    lim = R["plus_warn"] if adj > 0 else R["minus_warn"]
                    warnings.append(f"{tag} ({r['coil']}): {what} — above the {lim:.3f} MT yellow limit")
            billed = (ln.get("billing") or {}).get("qty") if isinstance(ln.get("billing"), dict) else None
            lines.append(dict(index=i, row=rn, coil=r["coil"], width=r["width"], length=r["length"], fg_nos=r["nos"],
                              fg_qty=r["qty"], nos=nos, qty=q, partial=True, excess=max(adj, 0.0), short=max(-adj, 0.0),
                              adjust=adj, tol=lvl, mode="part", billed_qty=fs.num(billed), fg_taken=r3(r["qty"] - bal),
                              rem_nos=(r3(r["nos"] - nos) if (r["nos"] is not None and nos is not None) else None),
                              rem_qty=bal, bal_qty=bal, billing=ln.get("billing")))
            continue
        excess = r3(q - r["qty"]) if q > r["qty"] + TOL else 0.0
        # "full": the whole FG row goes at a lower (weighed / billed) weight — the FG weight was too high, the rest is scrap
        short = r3(r["qty"] - q) if (not excess and mode == "full" and q < r["qty"] - TOL) else 0.0
        if short:
            nos = r["nos"]
        if nos is not None and r["nos"] is not None and nos > r["nos"] + 0.001:
            errors.append(f"{tag}: Nos {nos:g} is more than the row's {r['nos']:g}")
            continue
        partial = not excess and not short and (q < r["qty"] - TOL or (nos is not None and r["nos"] is not None and nos < r["nos"] - 0.001))
        if partial and q >= r["qty"] - TOL:
            errors.append(f"{tag}: a part dispatch needs a smaller quantity than the row's {r['qty']:.3f} MT")
            continue
        if partial and nos is not None and r["nos"] is not None and nos >= r["nos"] - 0.001 and r["nos"] > 1:
            warnings.append(f"{tag}: part weight but all {r['nos']:g} nos — the balance row keeps 0 nos")
        if r["process_date"] and ddate.isoformat() < r["process_date"]:
            warnings.append(f"{tag}: dispatch date is before the process date {fs.dmy(date.fromisoformat(r['process_date']))}")
        adj = r3(q - r["qty"]) if (excess or short) else 0.0
        lvl = tol_level(adj, R) if adj else "ok"
        if adj:
            what = (f"{adj:+.3f} MT: billed {q:.3f} vs FG {r['qty']:.3f}"
                    + (" — the extra comes out of the coil's scrap" if adj > 0 else " — the difference goes back to scrap"))
            if lvl == "danger":
                lim = R["plus_danger"] if adj > 0 else R["minus_danger"]
                danger.append(f"{tag} ({r['coil']}): {what} — more than the {lim:.3f} MT red limit")
            elif lvl == "warn":
                lim = R["plus_warn"] if adj > 0 else R["minus_warn"]
                warnings.append(f"{tag} ({r['coil']}): {what} — above the {lim:.3f} MT yellow limit")
        billed = (ln.get("billing") or {}).get("qty") if isinstance(ln.get("billing"), dict) else None
        lines.append(dict(index=i, row=rn, coil=r["coil"], width=r["width"], length=r["length"], fg_nos=r["nos"],
                          fg_qty=r["qty"], nos=nos, qty=q, partial=partial, excess=excess, short=short, adjust=adj,
                          tol=lvl, mode="part" if partial else "full", billed_qty=fs.num(billed),
                          fg_taken=r["qty"] if (excess or short) else q,
                          rem_nos=(r3(r["nos"] - nos) if (partial and r["nos"] is not None and nos is not None) else None),
                          rem_qty=r3(r["qty"] - q) if partial else 0.0, billing=ln.get("billing")))
    # register coils
    regs = _resolve_coils(c, sorted({ln["coil"] for ln in lines}), {})
    tpl = svc.current_template(c, code)
    coils: dict[int, dict] = {}
    for ln in lines:
        reg = regs.get(ln["coil"])
        if not reg:
            errors.append(f"FG row {ln['row']}: coil {ln['coil']} is not in the RM register")
            continue
        if lock:
            reg = c.execute("SELECT * FROM rm_coils WHERE id=%s FOR UPDATE", (reg["id"],)).fetchone()
        ln["coil_id"] = reg["id"]
        ln["coil_no"] = reg["coil_no"]
        k = coils.setdefault(reg["id"], dict(reg=reg, qty=0.0, fg=0.0, excess=0.0, rows=[]))
        k["qty"] += ln["qty"]
        k["fg"] += ln["fg_taken"]
        k["excess"] += ln["excess"] - ln["short"]       # net per coil: a lighter row offsets a heavier one
        k["rows"].append(ln["row"])
    out_coils = []
    for cid, k in coils.items():
        reg = k["reg"]
        b = fs.rm_state(reg)
        q = r3(k["qty"])
        fg_q = r3(k["fg"])
        fg1 = r3(b["avail_fg"] - fg_q)
        if fg1 < -0.005:
            warnings.append(f"{reg['coil_no']}: RM sheet FG is {b['avail_fg']:.3f} MT, less than the {fg_q:.3f} MT of FG "
                            "dispatched — FG will be set to 0")
            fg1 = 0.0
        fg1 = 0.0 if abs(fg1) < 0.005 and fg1 < 0 else fg1
        vals = dict(b, avail_fg=fg1, dispatched=r3(b["dispatched"] + q))
        scrap1, bal1 = fs.scrap_after(tpl, vals)
        a = dict(vals, scrap=scrap1, bal_scrap=bal1 if bal1 is not None else b.get("bal_scrap"))
        ex = max(r3(k["excess"]), 0.0)
        ex_rule = None
        if ex > TOL:
            ex_before = excess_dispatched(c, cid)
            ex_rule = excess_rule(b["net_wt"], r3(ex_before + ex))
            msg = (f"{reg['coil_no']}: {ex:.3f} MT more than its FG rows is dispatched — it comes out of the coil's scrap "
                   f"(scrap {b['scrap']:.3f} → {scrap1:.3f} MT)")
            if ex_before > TOL:
                msg += f"; with earlier invoices {ex_before + ex:.3f} MT excess on this coil"
            row_flagged = any(x["tol"] != "ok" for x in lines if x.get("coil_id") == cid)
            if ex_rule["level"] == "block":
                errors.append(f"{msg}. {ex_rule['text']}")
            elif ex_rule["level"] == "warn" and not row_flagged:
                warnings.append(f"{msg}. {ex_rule['text']}")
            else:
                info.append(f"{msg}. {ex_rule['text']}")
            if scrap1 < -0.005:
                warnings.append(f"{reg['coil_no']}: scrap becomes negative ({scrap1:.3f} MT) — more is dispatched than the "
                                f"coil's net weight {b['net_wt']:.3f} MT")
        out_coils.append(dict(coil_id=cid, coil_no=reg["coil_no"], qty=q, fg_qty=fg_q, excess=ex, excess_rule=ex_rule,
                              rows=k["rows"], before=b, after=a,
                              closes=fg1 <= TOL and b["wip"] <= TOL and b["avail_rm"] <= TOL))
    # processing lines that made these FG rows (for DISPATCHED QTY)
    try:
        lwp, phdr, pcols, prow = _proc_rows(c)
    except HTTPException:
        prow = []
    used_proc: dict[int, float] = defaultdict(float)
    for ln in lines:
        reg = coils.get(ln.get("coil_id"), {}).get("reg")
        if not reg:
            continue
        cands = [r for r in prow if fs.coil_matches(r["coil"], reg) and not r["disp_text"]
                 and (r["wip"] <= TOL or r["wip"] < r["planned"] - TOL)]          # finished, or FG made on it so far
        exact = [r for r in cands if fs.same_width(r["width"], ln["width"])]
        if not exact and fs.is_bal(ln["width"]):
            exact = [r for r in cands if fs.is_bal(r["width"])]
        pick = None
        for r in exact:
            done = (r["disp"] or 0) + used_proc[r["row"]]
            if done < r["planned"] * 1.2 + 0.01:
                pick = r
                break
        pick = pick or (exact[0] if exact else None)
        if pick:
            used_proc[pick["row"]] += ln["qty"]
            ln["proc"] = dict(row=pick["row"], coil=pick["coil"], width=pick["width"], planned=pick["planned"],
                              disp_before=pick["disp"], disp_after=r3((pick["disp"] or 0) + used_proc[pick["row"]]))
        else:
            ln["proc"] = None
            info.append(f"FG row {ln['row']}: no processing line found for {ln['coil']} {ln['width']} — DISPATCHED QTY not filled")
    total = r3(sum(ln["qty"] for ln in lines))
    billing = payload.get("billing") or None
    if billing and billing.get("qty") is not None:
        diff = r3(total - float(billing["qty"]))
        if abs(diff) > 0.005:
            info.append(f"FG weight {total:.3f} MT vs {float(billing['qty']):.3f} MT billed for these rows (difference {diff:+.3f} MT)")
    return dict(ok=not errors and bool(lines), errors=errors, warnings=warnings, danger=danger, info=info, customer=code, fy=fy,
                invoice_no=inv_no, invoice_text=inv_text, dispatch_date=ddate.isoformat(), lines=lines, coils=out_coils,
                tolerance=R,
                totals=dict(qty=total, rows=len(lines), coils=len(out_coils), partial=sum(1 for ln in lines if ln["partial"]),
                            fg=r3(sum(ln["fg_taken"] for ln in lines)), excess=r3(sum(ln["excess"] for ln in lines)),
                            short=r3(sum(ln["short"] for ln in lines)), adjust=r3(sum(ln["adjust"] for ln in lines)),
                            adjusted=sum(1 for ln in lines if ln["adjust"]),
                            warn=sum(1 for ln in lines if ln["tol"] == "warn"), danger=sum(1 for ln in lines if ln["tol"] == "danger")),
                next_invoice=nxt, sheet=v["sheet"], date_kind=v["date_kind"][0], billing=billing)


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


def _fg_values(fg: wbk.SheetBook, cols: dict, rn: int) -> dict:
    """Cells of an FG row as constants (for the balance row of a part dispatch)."""
    out = {}
    for key, col in cols.items():
        if key in ("today", "aging"):
            continue
        val, _ = fg.cell_value(col, rn)
        if val is None or val == "":
            out[col] = dict(value=None, formula_ok=False)
        elif isinstance(val, float):
            out[col] = dict(value=val, kind="n", formula_ok=False)
        else:
            out[col] = dict(value=val, kind="s", formula_ok=False)
    return out


def _post(payload: dict, user: dict, wb: svc._WriteBack) -> dict:
    with db.tx() as c:
        c.execute("SELECT pg_advisory_xact_lock(hashtext('fg_dispatch'))")
        res = evaluate(c, payload, lock=True)
        if not res["ok"]:
            raise HTTPException(422, dict(message="Dispatch cannot be posted", errors=res["errors"] or ["Nothing selected"]))
        if res["danger"] and not payload.get("confirm_danger"):
            raise HTTPException(422, dict(message="Red weight differences need your confirmation",
                                          errors=res["danger"][:10]))
        code = res["customer"]
        ddate = date.fromisoformat(res["dispatch_date"])
        try:
            lw, book, fg, tpl, hdr, cols = fs.open_customer(c, wb, code)
        except wbk.WorkbookError as exc:
            raise HTTPException(500, f"Not posted — could not open the {code} workbook: {exc}") from exc
        kind, dstyle = fs.dispatch_date_style(fg, hdr, cols)
        billing = res.get("billing")
        d = c.execute("INSERT INTO dispatches(customer_code, invoice_no, fy, invoice_text, dispatch_date, source, billing, "
                      "totals, note, wb_file, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                      (code, res["invoice_no"], res["fy"], res["invoice_text"], ddate, "billing" if billing else "manual",
                       Jsonb(billing) if billing else None, Jsonb(res["totals"]), fs.clean(payload.get("note")) or None,
                       lw["file"]["id"], user["id"])).fetchone()["id"]
        # ---------------- FG sheet
        marked, appended = [], []
        for ln in res["lines"]:
            rn = fs.locate_fg(fg, cols, ln["row"], ln["coil"], ln["fg_qty"])
            if rn is None:
                raise HTTPException(409, f"Not posted — FG row {ln['row']} ({ln['coil']}) changed; reload")
            prev = {k: fg.cell_spec(cols[k], rn) for k in ("disp_date", "invoice", "nos", "qty") if k in cols}
            cells = {}
            if kind == "n":
                cells[cols["disp_date"]] = dict(value=wbk.serial(ddate), kind="n", **({"style": dstyle} if dstyle else {}))
            else:
                cells[cols["disp_date"]] = dict(value=fs.dmy(ddate), kind="s")
            if "invoice" in cols:
                cells[cols["invoice"]] = dict(value=res["invoice_text"], kind="s")
            rem_row = None
            if ln["partial"]:
                prev["_rem_qty"] = ln["rem_qty"]          # the reversal finds the balance row by this weight
                balance = _fg_values(fg, cols, rn)
                balance[cols["qty"]] = dict(value=ln["rem_qty"], kind="n", formula_ok=False)
                if "nos" in cols and ln["rem_nos"] is not None:
                    balance[cols["nos"]] = dict(value=ln["rem_nos"], kind="n", formula_ok=False)
                balance[cols["disp_date"]] = dict(value=None, formula_ok=False)
                if "invoice" in cols:
                    balance[cols["invoice"]] = dict(value=None, formula_ok=False)
                today = date.today()
                if "today" in cols:
                    balance[cols["today"]] = dict(cached=wbk.serial(today))
                pdv, _ = fg.cell_value(cols["process_date"], rn) if "process_date" in cols else (None, None)
                if "aging" in cols and isinstance(pdv, float):
                    balance[cols["aging"]] = dict(cached=(today - fs.from_serial(pdv)).days if fs.from_serial(pdv) else None)
                cells[cols["qty"]] = dict(value=ln["qty"], kind="n")
                if "nos" in cols and ln["nos"] is not None:
                    cells[cols["nos"]] = dict(value=ln["nos"], kind="n")
            if not ln["partial"] and abs(ln["adjust"]) > TOL:
                # the FG row takes the billed weight (the production-report weight was an estimate)
                cells[cols["qty"]] = dict(value=ln["qty"], kind="n")
                prev["_adjusted"] = True
                prev["_fg_qty"] = ln["fg_qty"]
            fg.set_cells(rn, cells)
            if ln["partial"]:
                rem_row = fg.append(balance, style_from=rn)
                appended.append(rem_row)
            marked.append(rn)
            app_row = c.execute("SELECT id FROM fg_rows WHERE customer_code=%s AND wb_row=%s AND status='pending'",
                                (code, rn)).fetchone()
            if app_row:
                c.execute("UPDATE fg_rows SET status='dispatched', dispatch_id=%s WHERE id=%s", (d, app_row["id"]))
            ln["_db"] = dict(fg_row=rn, fg_row_id=app_row["id"] if app_row else None, prev=prev, remainder_row=rem_row)
        # ---------------- RM rows
        rm_cols = {f["key"]: f["column"] for f in tpl["fields"]}
        rm_rows = []
        for k in res["coils"]:
            reg = c.execute("SELECT * FROM rm_coils WHERE id=%s", (k["coil_id"],)).fetchone()
            n = svc._locate(book, tpl, reg["coil_no"], reg.get("wb_row") if reg["source"] == "entry" else reg.get("source_row"))
            if n is None:
                raise HTTPException(409, dict(message=f"Not posted — coil {reg['coil_no']} was not found in the {code} RM sheet",
                                              errors=[f"{reg['coil_no']}: row not found in the RM sheet"]))
            a, b = k["after"], k["before"]
            cells = {}
            if "dispatched" in rm_cols:
                cells[rm_cols["dispatched"]] = fs.add_term(book, rm_cols["dispatched"], n, k["qty"], a["dispatched"])
            if "avail_fg" in rm_cols:
                cells[rm_cols["avail_fg"]] = dict(value=a["avail_fg"], kind="n")
            cells.update(fs.rm_scrap_cells(book, tpl, n, a))
            book.set_cells(n, cells)
            c.execute("UPDATE rm_coils SET dispatched=%s, avail_fg=%s, scrap=%s, bal_scrap=%s, version=version+1, "
                      "updated_by=%s, updated_at=now() WHERE id=%s",
                      (a["dispatched"], a["avail_fg"], a["scrap"],
                       a["bal_scrap"] if a.get("bal_scrap") is not None else reg["bal_scrap"], user["id"], reg["id"]))
            c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_fg, d_disp, d_scrap, ref, note, created_by) "
                      "VALUES (%s,%s,'DISPATCH',%s,%s,%s,%s,%s,%s)",
                      (reg["id"], code, r3(a["avail_fg"] - b["avail_fg"]), r3(a["dispatched"] - b["dispatched"]),
                       r3(a["scrap"] - b["scrap"]), res["invoice_text"],
                       f"Invoice {res['invoice_text']} · {fs.dmy(ddate)} · {len(k['rows'])} FG row(s)", user["id"]))
            c.execute("INSERT INTO dispatch_coils(dispatch_id, coil_id, coil_no, qty, before, after, rm_row) "
                      "VALUES (%s,%s,%s,%s,%s,%s,%s)", (d, reg["id"], reg["coil_no"], k["qty"], Jsonb(b), Jsonb(a), n))
            rm_rows.append(n)
        # ---------------- processing file DISPATCHED QTY
        proc_rows = []
        with_proc = [ln for ln in res["lines"] if ln.get("proc")]
        if with_proc:
            lwp, pbook = proc._open_proc(c, wb)
            if pbook is not None:
                phdr, pcols = proc.proc_columns(pbook)
                for ln in with_proc:
                    pr = ln["proc"]
                    n = fs.locate_proc(pbook, pcols, pr["row"], pr["coil"], pr["width"], pr["planned"])
                    if n is None:
                        ln["proc"] = None
                        continue
                    prev = pbook.cell_spec(pcols["disp"], n)
                    old, _ = pbook.cell_value(pcols["disp"], n)
                    new = r3((old if isinstance(old, float) else 0.0) + ln["qty"])
                    pbook.set_cells(n, {pcols["disp"]: dict(value=new, kind="n")})
                    ln["_db"].update(proc_row=n, proc_prev=prev)
                    proc_rows.append(n)
                if proc_rows:
                    wb.touch.append((proc.PROC_CODE, "dispatch qty", ",".join(map(str, proc_rows))))
        for ln in res["lines"]:
            x = ln["_db"]
            c.execute("INSERT INTO dispatch_lines(dispatch_id, customer_code, coil_id, coil_no, fg_row, fg_row_id, width, length, "
                      "nos, qty, orig_nos, orig_qty, full_row, remainder_row, prev, proc_row, proc_prev, billing) "
                      "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                      (d, code, ln.get("coil_id"), ln["coil"], x["fg_row"], x["fg_row_id"], ln["width"], ln["length"],
                       ln["nos"], ln["qty"], ln["fg_nos"], ln["fg_qty"], not ln["partial"], x["remainder_row"],
                       Jsonb(x["prev"]), x.get("proc_row"), Jsonb(x["proc_prev"]) if x.get("proc_prev") else None,
                       Jsonb(ln["billing"]) if ln.get("billing") else None))
        wb.touch.append((code, f"dispatch {res['invoice_text']}", ",".join(map(str, marked))))
        excel = dict(fg=dict(file=lw["file"]["filename"], sheet=res["sheet"], rows=marked, balance_rows=appended,
                             download=f"/api/rm/customers/{code}/workbook"),
                     rm=dict(sheet=tpl["sheet"].strip(), rows=rm_rows), processing=dict(rows=proc_rows))
        svc.audit(c, user, "post", "dispatch", d, code,
                  after=dict(invoice=res["invoice_text"], dispatch_date=res["dispatch_date"], totals=res["totals"],
                             coils=[k["coil_no"] for k in res["coils"]], billing=bool(billing)),
                  diff=dict(excel=excel))
        svc.bump_live(c)
        out = dict(dispatch=_disp_row(c, d), excel=excel, totals=res["totals"])
        wb.save()
        return out


# =========================================================================== reverse
def reverse(did: int, reason: str, user: dict) -> dict:
    reason = (reason or "").strip()
    if len(reason) < 4:
        raise HTTPException(422, dict(message="A reason is required", errors=["Reason is required"]))
    wb = svc._WriteBack()
    try:
        return _reverse(did, reason, user, wb)
    except BaseException:
        wb.rollback()
        raise
    finally:
        wb.release()


def _reverse(did: int, reason: str, user: dict, wb: svc._WriteBack) -> dict:
    with db.tx() as c:
        c.execute("SELECT pg_advisory_xact_lock(hashtext('fg_dispatch'))")
        d = c.execute("SELECT * FROM dispatches WHERE id=%s FOR UPDATE", (did,)).fetchone()
        if not d:
            raise HTTPException(404, "Dispatch not found")
        if d["status"] != "posted":
            raise HTTPException(400, "Dispatch is already reversed")
        code = d["customer_code"]
        dcoils = c.execute("SELECT * FROM dispatch_coils WHERE dispatch_id=%s ORDER BY id", (did,)).fetchall()
        for k in dcoils:
            reg = c.execute("SELECT * FROM rm_coils WHERE id=%s FOR UPDATE", (k["coil_id"],)).fetchone()
            moved = [f for f in ("dispatched", "avail_fg") if abs(float(reg[f]) - float(k["after"][f])) > TOL]
            if moved:
                raise HTTPException(409, f"{reg['coil_no']} changed after this dispatch ({', '.join(moved)}) — reverse the later "
                                         "entries first")
        lines = c.execute("SELECT * FROM dispatch_lines WHERE dispatch_id=%s ORDER BY id", (did,)).fetchall()
        lw, book, fg, tpl, hdr, cols = fs.open_customer(c, wb, code)
        # balance rows first (bottom-up), then restore the dispatched rows
        removed = []
        for ln in sorted([x for x in lines if x["remainder_row"]], key=lambda x: -x["remainder_row"]):
            rem_q = (ln["prev"] or {}).get("_rem_qty")
            rem_q = r3(float(rem_q)) if isinstance(rem_q, (int, float)) else r3(float(ln["orig_qty"]) - float(ln["qty"]))
            n = fs.locate_fg(fg, cols, ln["remainder_row"], ln["coil_no"], rem_q)
            if n is None:
                raise HTTPException(409, f"The balance row of FG row {ln['fg_row']} ({ln['coil_no']}) changed — it can no "
                                         "longer be reversed automatically")
            if fs.clean(fg.text_at(cols["disp_date"], n)):
                raise HTTPException(409, f"The balance row {n} of {ln['coil_no']} is dispatched — reverse that dispatch first")
            fg.delete(n)
            shift_fg_refs(c, code, n)
            removed.append(n)
        lines = c.execute("SELECT * FROM dispatch_lines WHERE dispatch_id=%s ORDER BY id", (did,)).fetchall()
        restored = []
        for ln in lines:
            row_q = float(ln["orig_qty"]) if ln["full_row"] and ln["orig_qty"] is not None else float(ln["qty"])
            if (ln["prev"] or {}).get("_adjusted"):          # the FG row was set to the billed weight
                row_q = float(ln["qty"])
            n = fs.locate_fg(fg, cols, ln["fg_row"], ln["coil_no"], row_q, d["invoice_text"])
            if n is None:
                raise HTTPException(409, f"FG row {ln['fg_row']} ({ln['coil_no']}) no longer carries invoice {d['invoice_text']}")
            cells = {cols[k]: spec for k, spec in (ln["prev"] or {}).items() if k in cols}
            fg.set_cells(n, cells)
            restored.append(n)
            if ln["fg_row_id"]:
                c.execute("UPDATE fg_rows SET status='pending', dispatch_id=NULL WHERE id=%s", (ln["fg_row_id"],))
        rm_cols = {f["key"]: f["column"] for f in tpl["fields"]}
        for k in dcoils:
            reg = c.execute("SELECT * FROM rm_coils WHERE id=%s", (k["coil_id"],)).fetchone()
            a, b = k["after"], k["before"]
            n = svc._locate(book, tpl, reg["coil_no"], k["rm_row"])
            if n:
                cells = {}
                if "dispatched" in rm_cols:
                    cells[rm_cols["dispatched"]] = fs.remove_term(book, rm_cols["dispatched"], n, float(k["qty"]), b["dispatched"])
                if "avail_fg" in rm_cols:
                    cells[rm_cols["avail_fg"]] = dict(value=b["avail_fg"], kind="n")
                cells.update(fs.rm_scrap_cells(book, tpl, n, b))
                book.set_cells(n, cells)
            c.execute("UPDATE rm_coils SET dispatched=%s, avail_fg=%s, scrap=%s, bal_scrap=%s, version=version+1, "
                      "updated_by=%s, updated_at=now() WHERE id=%s",
                      (b["dispatched"], b["avail_fg"], b["scrap"],
                       b.get("bal_scrap") if b.get("bal_scrap") is not None else reg["bal_scrap"], user["id"], reg["id"]))
            c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_fg, d_disp, d_scrap, ref, note, created_by) "
                      "VALUES (%s,%s,'DISPATCH_REVERSAL',%s,%s,%s,%s,%s,%s)",
                      (reg["id"], code, r3(float(b["avail_fg"]) - float(a["avail_fg"])),
                       r3(float(b["dispatched"]) - float(a["dispatched"])), r3(float(b["scrap"]) - float(a["scrap"])),
                       d["invoice_text"], f"Reversed: {reason}", user["id"]))
        proc_lines = [x for x in lines if x["proc_row"]]
        prow_done = []
        if proc_lines:
            lwp, pbook = proc._open_proc(c, wb)
            if pbook is not None:
                phdr, pcols = proc.proc_columns(pbook)
                for ln in proc_lines:
                    n = ln["proc_row"]
                    if norm(pbook.text_at(pcols["coil"], n) or "") and fs.coil_keys(pbook.text_at(pcols["coil"], n) or "")[1] == \
                            fs.coil_keys(ln["coil_no"])[1]:
                        old, _ = pbook.cell_value(pcols["disp"], n)
                        rest = r3((old if isinstance(old, float) else 0.0) - float(ln["qty"]))
                        spec = ln["proc_prev"] if (ln["proc_prev"] and abs(rest - (fs.num((ln["proc_prev"] or {}).get("value")) or 0)) < 0.002) \
                            else (dict(value=rest, kind="n") if rest > TOL else dict(value=None))
                        pbook.set_cells(n, {pcols["disp"]: spec})
                        prow_done.append(n)
        c.execute("UPDATE dispatches SET status='reversed', reversed_by=%s, reversed_at=now(), reversal_reason=%s WHERE id=%s",
                  (user["id"], reason, did))
        wb.touch.append((code, f"dispatch {d['invoice_text']} reversed", ",".join(map(str, restored))))
        excel = dict(fg=dict(restored=restored, removed=removed), processing=dict(rows=prow_done))
        svc.audit(c, user, "reverse", "dispatch", did, code, before=dict(invoice=d["invoice_text"]), reason=reason,
                  diff=dict(excel=excel))
        svc.bump_live(c)
        out = dict(dispatch=_disp_row(c, did), excel=excel)
        wb.save()
        return out


# =========================================================================== register
def _disp_row(c, did: int) -> dict:
    r = c.execute("SELECT d.*, u.username AS created_by_name, u2.username AS reversed_by_name FROM dispatches d "
                  "LEFT JOIN users u ON u.id=d.created_by LEFT JOIN users u2 ON u2.id=d.reversed_by WHERE d.id=%s",
                  (did,)).fetchone()
    if not r:
        raise HTTPException(404, "Dispatch not found")
    return svc.jsonable(r)


def list_dispatches(q: str | None = None, customer: str | None = None, status: str | None = None, limit: int = 300) -> dict:
    where, p = ["true"], []
    if q:
        where.append("(d.invoice_text ILIKE %s OR d.invoice_no::text=%s OR EXISTS (SELECT 1 FROM dispatch_lines l "
                     "WHERE l.dispatch_id=d.id AND l.coil_no ILIKE %s))")
        p += [f"%{q}%", q.strip(), f"%{q}%"]
    if customer:
        where.append("d.customer_code=%s")
        p.append(customer.upper())
    if status in ("posted", "reversed"):
        where.append("d.status=%s")
        p.append(status)
    with db.conn() as c:
        rows = c.execute(f"SELECT d.id, d.customer_code, d.invoice_no, d.fy, d.invoice_text, d.dispatch_date, d.source, d.totals, "
                         f"d.status, d.created_at, d.reversed_at, d.reversal_reason, u.username AS created_by_name, "
                         f"(d.billing->>'mail_id')::bigint AS mail_id, "
                         f"(SELECT string_agg(DISTINCT l.coil_no, ', ') FROM dispatch_lines l WHERE l.dispatch_id=d.id) AS coils "
                         f"FROM dispatches d LEFT JOIN users u ON u.id=d.created_by WHERE {' AND '.join(where)} "
                         f"ORDER BY d.id DESC LIMIT %s", p + [limit]).fetchall()
        k = c.execute("SELECT count(*) FILTER (WHERE status='posted') AS posted, "
                      "count(*) FILTER (WHERE status='reversed') AS reversed, "
                      "coalesce(sum((totals->>'qty')::numeric) FILTER (WHERE status='posted'),0) AS qty "
                      "FROM dispatches").fetchone()
    return dict(rows=[svc.jsonable(r) for r in rows], kpis=svc.jsonable(k))


def detail(did: int) -> dict:
    with db.conn() as c:
        d = _disp_row(c, did)
        lines = c.execute("SELECT * FROM dispatch_lines WHERE dispatch_id=%s ORDER BY id", (did,)).fetchall()
        coils = c.execute("SELECT * FROM dispatch_coils WHERE dispatch_id=%s ORDER BY id", (did,)).fetchall()
        ledger = c.execute("SELECT l.*, r.coil_no FROM stock_ledger l JOIN rm_coils r ON r.id=l.coil_id WHERE l.ref=%s "
                           "AND l.movement IN ('DISPATCH','DISPATCH_REVERSAL') AND l.coil_id = ANY(%s) "
                           "AND l.created_at >= %s::timestamptz - interval '2 seconds' "
                           "AND (%s::timestamptz IS NULL OR l.created_at <= %s::timestamptz + interval '2 seconds') ORDER BY l.id",
                           (d["invoice_text"], [k["coil_id"] for k in coils], d["created_at"], d["reversed_at"],
                            d["reversed_at"])).fetchall()
    return dict(dispatch=d, lines=[svc.jsonable(x) for x in lines], coils=[svc.jsonable(x) for x in coils],
                ledger=[svc.jsonable(x) for x in ledger],
                downloads=dict(customer=f"/api/rm/customers/{d['customer_code']}/workbook", processing="/api/processing/workbook"),
                can=dict(reverse=d["status"] == "posted"))


# =========================================================================== billing tables
def _wip_rows(c) -> list[dict]:
    """Processing lines still in WIP (FG not entered yet) with their coil keys."""
    try:
        _, _, _, rows = _proc_rows(c)
    except HTTPException:
        return []
    out = []
    for r in rows:
        if r["wip"] > TOL and r["disp_text"] is None:
            out.append(dict(r, _keys=fs.coil_keys(r["coil"])))
    return out


def _in_wip(line: dict, wip: list[dict], prefix: str | None) -> dict | None:
    """The processing line (still in WIP) a billed line is waiting for — same coil and the same width."""
    for r in wip:
        if bill.line_hits(line, r, prefix):
            return dict(row=r["row"], coil=r["coil"], width=r["width"], wip=r["wip"], wo=r["wo"])
    return None


def _fg_by_row(c, code: str, cache: dict) -> dict:
    if code not in cache:
        try:
            v = fs.read_customer_fg(c, code)
        except wbk.WorkbookError:
            v = None
        cache[code] = {r["row"]: dict(r) for r in (v["rows"] if v else [])}
    return cache[code]


def _entry(r: dict) -> dict:
    return dict(row=r["row"], coil=r["coil"], thick=r.get("thick"), width=r.get("width"), length=r.get("length"),
                nos=r.get("nos"), qty=r["qty"], process_date=r.get("process_date"),
                dispatch_date=r.get("dispatch_date"), invoice=r.get("invoice") or r.get("text") or "")


def _done_info(c, blk: dict, code: str | None, idx: dict, posted: dict, fg_cache: dict, spread: float,
               coils: bool = False) -> dict | None:
    """Is this billing table already invoiced? → {how, rows (FG entries), invoices, dispatch_id, qty} or None.
      invoice  its invoice number is written in the customer's FG sheet (the usual case)
      posted   a dispatch with its invoice number was posted in the app
      coils    no invoice match, but every billed line is found in FG rows already dispatched (same coil + width,
               about the billed weight) — the table was invoiced under another / no number and is still in the file"""
    if not code:
        return None
    did = posted.get((blk["fy"], blk["invoice"])) if blk["invoice"] else None
    byrow = _fg_by_row(c, code, fg_cache)
    if blk["invoice"]:
        hits = [x for x in idx.get((blk["fy"], blk["invoice"]), []) if x["customer"] == code]
        if hits:
            rows = [_entry(byrow.get(x["row"]) or x) for x in hits]
            return dict(how="invoice", rows=rows, invoices=sorted({r["invoice"] for r in rows if r["invoice"]}),
                        dispatch_id=did, qty=r3(sum(r["qty"] for r in rows)))
        if did:
            return dict(how="posted", rows=[], invoices=[f"NS/JW/{blk['fy']}/{blk['invoice']}"], dispatch_id=did, qty=None)
    if not coils:                  # only asked for tables none of whose lines match a pending FG row
        return None
    disp = [r for r in byrow.values() if r["status"] == "DISPATCHED" and r["qty"] > TOL]
    billed = [ln for ln in blk["lines"] if ln["qty"] is not None and not ln.get("scrap")]
    if not disp or not billed:
        return None
    m = bill.match(blk, disp, _series_prefix(disp), spread)
    if not m["lines"] or m["unmatched"]:
        return None
    if abs(m["matched_fg"] - m["billed_fg"]) > max(0.5, 0.03 * m["billed_fg"]):
        return None
    rows = [_entry(byrow[x["row"]]) for x in m["lines"] if x["row"] in byrow]
    rows = list({r["row"]: r for r in rows}.values())
    return dict(how="coils", rows=rows, invoices=sorted({r["invoice"] for r in rows if r["invoice"]}),
                dispatch_id=did, qty=r3(sum(r["qty"] for r in rows)))


def billing_overview(customer: str | None = None) -> dict:
    b = bill.current()
    if not b:
        return dict(file=None, blocks=[], summary={})
    blocks = bill.parse(b["path"])
    with db.tx() as c:
        idx = invoice_index(c)
        posted = {(r["fy"], r["invoice_no"]): r["id"] for r in c.execute(
            "SELECT id, fy, invoice_no FROM dispatches WHERE status='posted'").fetchall()}
        pend_cache: dict[str, list] = {}
        fg_cache: dict = {}
        wip = _wip_rows(c)
        spread = tolerance_rules(c)["pcs_spread"]
        out = []
        for blk in blocks:
            code = bill.block_customer(blk["sheet"])
            if customer and code != customer.upper():
                continue
            item = dict(id=blk["id"], sheet=blk["sheet"], customer=code, invoice=blk["invoice"], fy=blk["fy"],
                        invoice_text=f"NS/JW/{blk['fy']}/{blk['invoice']}" if blk["invoice"] else None, row=blk["row"],
                        lines=len(blk["lines"]), qty=blk["qty"], total=blk["total"], unit=blk["unit"],
                        challans=blk["challans"], challan_date=blk["challan_date"], descs=blk["descs"][:3],
                        coils=sorted({ln["coil"] for ln in blk["lines"] if ln["coil"] and not ln.get("scrap")
                                    and not ln["coil"].upper().startswith("TOTAL")})[:12],
                        dispatch_id=posted.get((blk["fy"], blk["invoice"])))
            done = _done_info(c, blk, code, idx, posted, fg_cache, spread)
            if not done and not blk["invoice"]:
                done = _done_info(c, blk, code, idx, posted, fg_cache, spread, coils=True)
            if done:
                fq = done["qty"]
                item.update(status="dispatched", done_how=done["how"], done_invoices=done["invoices"],
                            dispatch_id=done["dispatch_id"] or item["dispatch_id"],
                            fg_rows=len(done["rows"]), fg_qty=fq, diff=r3(fq - blk["qty"]) if fq is not None else None,
                            fg_date=max((x["dispatch_date"] for x in done["rows"] if x["dispatch_date"]), default=None))
            elif not blk["invoice"]:
                item.update(status="no_invoice")
            elif not code:
                item.update(status="unknown_customer")
            else:
                if code not in pend_cache:
                    v = fs.read_customer_fg(c, code)
                    pend_cache[code] = [dict(r) for r in (v["rows"] if v else []) if r["status"] == "PENDING" and r["qty"] > TOL]
                pre = _series_prefix(pend_cache[code])
                m = bill.match(blk, pend_cache[code], pre, spread)
                ok = len([x for x in blk["lines"] if x["qty"] is not None]) - len(m["unmatched"]) - len(m["scrap"])
                in_wip = sum(1 for u in m["unmatched"] if _in_wip(u, wip, pre))
                status = "ready" if m["lines"] and not m["unmatched"] else ("partial" if m["lines"] else "unmatched")
                if m["unmatched"] and in_wip == len(m["unmatched"]):
                    status = "awaiting_fg"
                if status == "unmatched":
                    done = _done_info(c, blk, code, idx, posted, fg_cache, spread, coils=True)
                    if done:
                        item.update(status="dispatched", done_how=done["how"], done_invoices=done["invoices"],
                                    fg_rows=len(done["rows"]), fg_qty=done["qty"], diff=r3(done["qty"] - blk["qty"]),
                                    fg_date=max((x["dispatch_date"] for x in done["rows"] if x["dispatch_date"]), default=None))
                        out.append(item)
                        continue
                item.update(status=status, wip_lines=in_wip,
                            matched_lines=ok, fg_rows=len(m["lines"]), fg_qty=m["matched_fg"], scrap_qty=m["scrap_qty"],
                            unmatched_lines=len(m["unmatched"]),
                            diff=r3(m["matched_fg"] - m["billed_fg"]) if m["lines"] else None)
            out.append(item)
    summ = Counter(x["status"] for x in out)
    return dict(file=dict(name=b["original"], uploaded_at=b["uploaded_at"], tables=b["tables"], sheets=b["sheets"]),
                blocks=out, summary=dict(summ), customers=dict(Counter(x["customer"] or "?" for x in out)))


def billing_block(block_id: str) -> dict:
    """One billing table with its lines and the proposed dispatch (matched pending FG rows)."""
    b = bill.current()
    if not b:
        raise HTTPException(404, "Upload BILLING DETAILS.xlsx first")
    blk = next((x for x in bill.parse(b["path"]) if x["id"] == block_id), None)
    if not blk:
        raise HTTPException(404, "Billing table not found — the billing file may have changed")
    code = bill.block_customer(blk["sheet"])
    with db.tx() as c:
        v = fs.read_customer_fg(c, code) if code else None
        pend = [dict(r) for r in (v["rows"] if v else []) if r["status"] == "PENDING" and r["qty"] > TOL]
        pre = _series_prefix(pend)
        m = bill.match(blk, pend, pre, tolerance_rules(c)["pcs_spread"]) if code else \
            dict(lines=[], groups=[], unmatched=[], scrap=[], scrap_qty=0, billed=blk["qty"], billed_fg=blk["qty"],
                 matched_fg=0, billed_matched=0)
        wip = _wip_rows(c) if m["unmatched"] else []
        for u in m["unmatched"]:
            u["in_wip"] = _in_wip(u, wip, pre)
        idx = invoice_index(c)
        already = [x for x in idx.get((blk["fy"], blk["invoice"]), [])] if blk["invoice"] else []
        posted = {(r["fy"], r["invoice_no"]): r["id"] for r in c.execute(
            "SELECT id, fy, invoice_no FROM dispatches WHERE status='posted'").fetchall()}
        done = _done_info(c, blk, code, idx, posted, {}, tolerance_rules(c)["pcs_spread"])
        if not done and not m["lines"]:
            done = _done_info(c, blk, code, idx, posted, {}, tolerance_rules(c)["pcs_spread"], coils=True)
    return dict(done=done, block=dict(id=blk["id"], sheet=blk["sheet"], customer=code, invoice=blk["invoice"], fy=blk["fy"], row=blk["row"],
                           unit=blk["unit"], qty=blk["qty"], total=blk["total"], header=blk["header"], lines=blk["lines"],
                           challans=blk["challans"], challan_date=blk["challan_date"]),
                proposal=m, already=already)
