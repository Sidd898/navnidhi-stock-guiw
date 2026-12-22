"""Work order → processing entries.

Workflow studied on the real files (JOB WORK PROCESSING FILE 14.11.2026, NG / UB / LLABDHI RM sheets and
the work orders NSL-1247 … NSL-1277):

1. Every finished size of the work order becomes one row of the processing file:
   DATE = work-order date, Customer W/O No. = customer reference, W/O NO. = "JOB WORK ORDER NSL- …",
   COIL NO., Input Coil Wt, GRADE, THICK, WIDTH × LENGTH, NOS, PLANNED QTY, WIP = PLANNED QTY (still on the
   floor), CUS NAME, LOCATION = process centre + location ("NSL LODHA"), PROCESSING CONDITION.
2. In the customer's RM sheet the input coil's row changes:
   Available Qty RM → 0 (or RM − consumed on a partial plan, e.g. UB-213: 9.872 in, 4.853 planned, 5.000 left),
   WIP += planned output (scrap lines excluded; NG-1507 2.526 + 0.104 = 2.630),
   Remarks += "PLAN dd.mm.yyyy" (joined with " / " when a remark exists: "PLAN 28.10.2026 / PLAN 02.11.2026").
   A re-plan of finished goods (NSL-1265 re-planned NSL-1254's 878 mm FG) takes the input from FG instead.
   Scrap stays the sheet's own formula: Net − Dispatched − RM − FG − WIP.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
from datetime import date, datetime
from pathlib import Path

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import store
from ..config import CUSTOMERS
from ..utils import norm
from . import db
from . import service as svc
from . import workbook as wbk
from .numbering import identity
from .template import evaluate
from .wo_parser import WorkOrderError, clean_coil, parse

log = logging.getLogger("navnidhi.processing")

PROC_CODE = "_PROCESSING"
def _wo_dir():
    """backend/data/sessions/<id>/work_orders — stored work-order files of the active session."""
    from .. import workspace
    return workspace.data_dir() / "work_orders"


def _staging():
    return _wo_dir() / "_staging"
TOL = 0.02
PROC_HEADERS = dict(date=r"DATE", cust_wo=r"CUSTOMER\s*W/?O\s*NO\.?", wo=r"W/?O\s*NO\.?", coil=r"COIL\s*NO\.?",
                    input=r"INPUT\s*COIL\s*WT\.?", grade=r"GRADE", thick=r"THICK(NESS)?", width=r"WIDTH",
                    length=r"LENGTH", nos=r"NOS\.?", planned=r"PLANNED\s*QTY", wip=r"WIP", disp=r"DISPATCHED\s*QTY",
                    cus=r"CUS(TOMER)?\s*NAME", location=r"LOCATION", condition=r"PROCESSING\s*CONDITION",
                    pvc=r"PVC\s*REMARKS?")


def _r3(x) -> float:
    return round(float(x or 0), 3)


def _f(x):
    return float(x) if x is not None else None


def plan_remark(d: date) -> str:
    return f"PLAN {d:%d.%m.%Y}"


def _has_token(remarks: str | None, token: str) -> bool:
    return re.sub(r"\s+", " ", token) in re.sub(r"\s+", " ", (remarks or "").upper())


def join_remark(old: str | None, token: str) -> str:
    old = (old or "").strip()
    if not old:
        return token
    if _has_token(old, token):
        return old
    return f"{old} / {token}"


# =========================================================================== processing workbook (live copy)
def latest_processing_file() -> dict | None:
    files = [f for f in store.list_files() if f["kind"] == "processing"]
    return max(files, key=lambda f: (f["date"], f.get("uploaded_at") or "")) if files else None


def _proc_sheet(f: dict) -> str:
    try:
        return store.load_parsed(f["id"]).get("sheet") or "Sheet1"
    except Exception:  # noqa: BLE001
        return "Sheet1"


def proc_columns(book: wbk.SheetBook) -> tuple[int, dict[str, str]]:
    """(header row, key -> column letter) from the processing sheet's own header."""
    from openpyxl.utils import get_column_letter
    for num, _ in book.row_list[:10]:
        texts = {get_column_letter(i): (book.text_at(get_column_letter(i), num) or "").strip().upper()
                 for i in range(1, 30)}
        if not any("COIL NO" in t for t in texts.values()) or not any("PLANNED" in t for t in texts.values()):
            continue
        cols = {}
        for key, rx in PROC_HEADERS.items():
            for col, t in texts.items():
                if t and re.fullmatch(rx, t) and col not in cols.values():
                    if key == "wo" and "CUSTOMER" in t:
                        continue
                    cols[key] = col
                    break
        missing = [k for k in ("date", "wo", "coil", "planned", "wip", "cus") if k not in cols]
        if missing:
            raise wbk.WorkbookError(f"processing sheet header misses {', '.join(missing)}")
        return num, cols
    raise wbk.WorkbookError("processing sheet header (COIL NO. / PLANNED QTY) not found")


def proc_live(c, skip_wo: int | None = None) -> dict | None:
    """Live copy of the processing file (backend/data/rm_workbooks/_PROCESSING/<file>). Caller holds the lock."""
    f = latest_processing_file()
    if not f:
        return None
    folder = svc._live_dir() / PROC_CODE
    path = folder / f["filename"]
    man = svc._live_manifest()
    m = man.get(PROC_CODE)
    if m and m.get("source_id") == f["id"] and path.exists():
        return dict(file=f, path=path, meta=m, sheet=m.get("sheet") or _proc_sheet(f))
    folder.mkdir(parents=True, exist_ok=True)
    if m and m.get("file") and (folder / m["file"]).exists() and m["file"] != f["filename"]:
        arch = folder / "previous"
        arch.mkdir(exist_ok=True)
        os.replace(folder / m["file"], arch / f"{datetime.now():%Y%m%d-%H%M%S} {m['file']}")
    sheet = _proc_sheet(f)
    tmp = folder / f".{f['filename']}.seed"
    shutil.copyfile(store.original_path(f), tmp)
    reapplied = 0
    wos = c.execute("SELECT * FROM work_orders WHERE status='posted' ORDER BY id").fetchall()
    wos = [w for w in wos if w["id"] != skip_wo]
    if wos:
        book = wbk.SheetBook(tmp, sheet)
        hdr, cols = proc_columns(book)
        for w in wos:
            lines = c.execute("SELECT * FROM processing_lines WHERE wo_id=%s AND status='active' ORDER BY line_no",
                              (w["id"],)).fetchall()
            texts = book.column_texts(cols["wo"], start=hdr + 1)
            present = [n for n, t in texts.items() if norm(t) == norm(w["wo_text"])]
            if present:                       # the uploaded file already carries this work order
                for ln, n in zip(lines, present):
                    c.execute("UPDATE processing_lines SET wb_file=%s, wb_row=%s WHERE id=%s", (f["id"], n, ln["id"]))
                continue
            for ln in lines:
                n = book.append(_proc_cells(book, cols, ln))
                c.execute("UPDATE processing_lines SET wb_file=%s, wb_row=%s WHERE id=%s", (f["id"], n, ln["id"]))
                reapplied += 1
            c.execute("UPDATE work_orders SET proc_file=%s WHERE id=%s", (f["id"], w["id"]))
        book.save()
    os.replace(tmp, path)
    m = dict(customer=PROC_CODE, file=f["filename"], path=str(path.relative_to(svc._live_dir().parent.parent)),
             source_id=f["id"], source_file=f["filename"], snapshot=f["date"], sheet=sheet,
             created_at=datetime.now().isoformat(timespec="seconds"), reapplied=reapplied, last_write=None, writes=0)
    man[PROC_CODE] = m
    svc._save_live_manifest(man)
    log.info("live processing workbook created from %s (%d work-order lines re-applied)", f["filename"], reapplied)
    return dict(file=f, path=path, meta=m, sheet=sheet)


def ensure_proc_live():
    try:
        with svc._live_lock(PROC_CODE):
            with db.tx() as c:
                proc_live(c)
    except Exception:  # noqa: BLE001
        log.exception("live processing workbook failed")


def proc_workbook_file():
    with svc._live_lock(PROC_CODE):
        with db.tx() as c:
            lw = proc_live(c)
        if not lw:
            raise HTTPException(404, "No processing file uploaded yet")
        return lw["file"]["filename"], lw["path"].read_bytes()


def _proc_cells(book: wbk.SheetBook, cols: dict[str, str], ln: dict) -> dict[str, dict]:
    def num_or_text(v):
        if v is None or v == "":
            return dict(value=None, formula_ok=False)
        try:
            return dict(value=float(v), kind="n", formula_ok=False)
        except (TypeError, ValueError):
            return dict(value=str(v), kind="s", formula_ok=False)
    pd_ = ln["plan_date"]
    pd_ = date.fromisoformat(pd_) if isinstance(pd_, str) else pd_
    vals = dict(date=dict(value=wbk.serial(pd_), kind="n", formula_ok=False),
                cust_wo=dict(value=ln.get("cust_wo") or None, kind="s", formula_ok=False),
                wo=dict(value=ln.get("wo_text"), kind="s", formula_ok=False),
                coil=dict(value=ln["coil_no"], kind="s", formula_ok=False),
                input=num_or_text(_f(ln.get("input_wt"))), grade=num_or_text(ln.get("grade")),
                thick=num_or_text(_f(ln.get("thick"))), width=num_or_text(ln.get("width")),
                length=num_or_text(ln.get("length")), nos=num_or_text(_f(ln.get("nos"))),
                planned=dict(value=_f(ln["planned"]), kind="n", formula_ok=False),
                wip=dict(value=_f(ln["wip"]), kind="n", formula_ok=False),
                disp=dict(value=None, formula_ok=False),
                cus=dict(value=ln.get("cus_name"), kind="s", formula_ok=False),
                location=dict(value=ln.get("location"), kind="s", formula_ok=False),
                condition=dict(value=ln.get("condition") or None, kind="s", formula_ok=False),
                pvc=dict(value=ln.get("pvc_remarks") or None, kind="s", formula_ok=False))
    out = {cols[k]: v for k, v in vals.items() if k in cols}
    # every other styled column of the template row stays empty (never copy a hand-typed formula)
    style = book.row_el(book.last_data_row())
    for cel in (style if style is not None else []):
        col = wbk.split_ref(cel.get("r"))[0]
        out.setdefault(col, dict(value=None, formula_ok=False))
    return out


# =========================================================================== customer & coil resolution
def resolve_customer(c, text: str) -> tuple[str | None, str | None]:
    """Work-order CUSTOMER -> (customer code, market party)."""
    t = norm(text)
    for x in CUSTOMERS:
        names = [x["code"], *x.get("aliases", []), *x.get("proc_names", [])]
        if any(norm(n) == t for n in names if n):
            return x["code"], None
    p = c.execute("SELECT customer_code, name FROM parties WHERE upper(regexp_replace(name,'[^A-Za-z0-9]','','g'))=%s "
                  "LIMIT 1", (t,)).fetchone()
    if p:
        return p["customer_code"], p["name"]
    return None, None


def find_coil(c, coil: str, code: str | None, lock: bool = False):
    ident = identity(coil)
    cn = ident["coil_norm"] or norm(coil)
    sfx = " FOR UPDATE" if lock else ""
    base = "SELECT * FROM rm_coils WHERE status<>'reversed' AND "
    order = " ORDER BY (customer_code=%s) DESC, legacy_dup, id DESC LIMIT 2"
    r = c.execute(base + "coil_norm=%s" + order + sfx, (cn, code or "")).fetchall()
    if not r and ident["serial_key"]:
        r = c.execute(base + "serial_key=%s AND NOT legacy_dup" + (" AND customer_code=%s" if code else "") + order + sfx,
                      ((ident["serial_key"], code, code) if code else (ident["serial_key"], ""))).fetchall()
    if not r and len(cn) >= 6:
        r = c.execute(base + "(batch_norm=%s OR coil_norm LIKE %s)" + order + sfx, (cn, cn + "%", code or "")).fetchall()
    if not r:
        return None, "not_found"
    if len(r) > 1 and r[0]["customer_code"] == r[1]["customer_code"] and r[0]["coil_norm"] != cn and not r[0]["legacy_dup"] \
            and not r[1]["legacy_dup"]:
        return r[0], "ambiguous"
    return r[0], "ok"


# =========================================================================== RM effect of one input coil
def effect(r: dict, consumed: float, outputs: float, wo_date: date, formulas: dict) -> dict:
    rm0, wip0, fg0 = float(r["avail_rm"]), float(r["wip"]), float(r["avail_fg"])
    net, disp = float(r["net_wt"]), float(r["dispatched"])
    full = rm0 - consumed <= max(TOL, 0.01 * consumed)     # the coil's whole remaining RM is planned
    take_rm = rm0 if full else consumed
    need = consumed - take_rm
    take_fg = min(fg0, need) if need > TOL else 0.0
    short = need - take_fg if need > TOL else 0.0
    rm1, fg1, wip1 = _r3(rm0 - take_rm), _r3(fg0 - take_fg), _r3(wip0 + outputs)
    vals = dict(net_wt=net, dispatched=disp, avail_rm=rm1, avail_fg=fg1, wip=wip1,
                scrap_adjust=float(r["scrap_adjust"] or 0))
    scrap1 = _r3(evaluate(formulas["scrap"]["expr"], vals)) if "scrap" in formulas else _r3(net - disp - rm1 - fg1 - wip1)
    vals["scrap"] = scrap1
    bal1 = _r3(evaluate(formulas["bal_scrap"]["expr"], vals)) if "bal_scrap" in formulas else None
    token = plan_remark(wo_date)
    return dict(take_rm=_r3(take_rm), take_fg=_r3(take_fg), short=_r3(short), full=full,
                before=dict(avail_rm=_r3(rm0), wip=_r3(wip0), avail_fg=_r3(fg0), dispatched=_r3(disp), net_wt=_r3(net),
                            scrap=_r3(r["scrap"]), bal_scrap=_f(r.get("bal_scrap")), remarks=r["remarks"]),
                after=dict(avail_rm=rm1, wip=wip1, avail_fg=fg1, dispatched=_r3(disp), net_wt=_r3(net), scrap=scrap1,
                           bal_scrap=bal1, remarks=join_remark(r["remarks"], token)),
                token=token)


# =========================================================================== preview (parse + match + effects)
def _stage(content: bytes, filename: str) -> str:
    sha = hashlib.sha256(content).hexdigest()[:24]
    _staging().mkdir(parents=True, exist_ok=True)
    (_staging() / f"{sha}.xlsx").write_bytes(content)
    (_staging() / f"{sha}.json").write_text(json.dumps(dict(filename=filename, at=datetime.now().isoformat())), encoding="utf-8")
    return sha


def _staged(token: str) -> tuple[bytes, str]:
    if not re.fullmatch(r"[0-9a-f]{24}", token or ""):
        raise HTTPException(400, "Invalid upload token")
    p = _staging() / f"{token}.xlsx"
    if not p.exists():
        raise HTTPException(410, "The uploaded work order expired — upload it again")
    meta = json.loads((_staging() / f"{token}.json").read_text(encoding="utf-8"))
    return p.read_bytes(), meta["filename"]


def preview_upload(content: bytes, filename: str) -> dict:
    if not filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(415, f"{filename}: upload the work order as .xlsx")
    token = _stage(content, filename)
    try:
        wo = parse(content, filename)
    except WorkOrderError as exc:
        return dict(token=token, filename=filename, ok=False, errors=[str(exc)], warnings=[], wo=None)
    with db.conn() as c:
        res = evaluate_wo(c, wo)
    return dict(token=token, filename=filename, **res)


def evaluate_wo(c, wo: dict, lock: bool = False, overrides: dict | None = None) -> dict:
    errors: list[str] = []
    warnings: list[str] = list(wo["warnings"])
    wo_date = date.fromisoformat(wo["wo_date"])
    today = date.today()
    if wo_date > today:
        errors.append(f"Work order date {wo_date:%d.%m.%Y} is in the future")
    elif (today - wo_date).days > 60:
        warnings.append(f"Work order is dated {wo_date:%d.%m.%Y} ({(today - wo_date).days} days ago)")
    dup = c.execute("SELECT id, created_at FROM work_orders WHERE wo_key=%s AND status='posted'", (wo["wo_key"],)).fetchone()
    if dup:
        errors.append(f"{wo['wo_key']} is already posted (#{dup['id']} on {dup['created_at']:%d.%m.%Y %H:%M})")
    code, party = resolve_customer(c, wo["customer"])
    # already typed into the processing file by hand?
    in_file = _rows_in_processing_file(c, wo["wo_text"])
    if in_file and not dup:
        errors.append(f"{wo['wo_key']} is already in the processing file (rows {in_file[0]}–{in_file[-1]})")
    overrides = overrides or {}
    coils_out, seen = [], set()
    tpl_cache: dict[str, dict] = {}
    for i, wc in enumerate(wo["coils"]):
        r, how = find_coil(c, wc["coil"], code, lock=lock)
        item = dict(index=i, coil=wc["coil"], coil_raw=wc["coil_raw"], wo=dict(
            location=wc["location"], grade=wc["grade"], thick=wc["thick"], width=wc["width"], coil_wt=wc["coil_wt"],
            plan=wc["plan"], point=wc["point"], notes=wc["notes"]),
            outputs_total=wc["outputs_total"], scrap_total=wc["scrap_total"], consumed=wc["consumed"],
            scrap_lines=[dict(qty=s["qty"]) for s in wc["scrap"]], errors=[], warnings=[], info=[])
        lines = []
        for j, ln in enumerate(wc["lines"]):
            ov = overrides.get(f"{i}:{j}") or {}
            nos = ov.get("nos", ln["nos"])
            lines.append(dict(ln, index=j, nos=float(nos) if nos not in (None, "") else None,
                              pvc_remarks=(ov.get("pvc_remarks") or "").strip().upper() or None))
        item["lines"] = lines
        if not r:
            item["errors"].append(f"Coil {wc['coil']} not found in the {code or wo['customer']} RM register")
            coils_out.append(item)
            continue
        if r["id"] in seen:
            item["errors"].append(f"Coil {r['coil_no']} appears twice in this work order")
        seen.add(r["id"])
        if how == "ambiguous":
            item["warnings"].append(f"Several register coils match {wc['coil']} — using {r['coil_no']}")
        if code and r["customer_code"] != code:
            item["warnings"].append(f"{r['coil_no']} belongs to {r['customer_code']}, the work order says {wo['customer']}")
        tpl = tpl_cache.get(r["customer_code"]) or svc.current_template(c, r["customer_code"])
        tpl_cache[r["customer_code"]] = tpl
        eff = effect(r, wc["consumed"], wc["outputs_total"], wo_date, tpl["formulas"])
        b = eff["before"]
        if b["avail_rm"] <= TOL and b["avail_fg"] <= TOL:
            item["errors"].append(f"{r['coil_no']} has no available RM or FG (RM {b['avail_rm']:.3f}, WIP {b['wip']:.3f}, "
                                  f"FG {b['avail_fg']:.3f}, dispatched {b['dispatched']:.3f} MT)")
        if eff["short"] > TOL:
            item["warnings"].append(f"Planned {wc['consumed']:.3f} MT is {eff['short']:.3f} MT more than the coil's available "
                                    f"RM + FG — scrap will go negative")
        if eff["take_fg"] > TOL:
            item["info"].append(f"Re-plan: {eff['take_fg']:.3f} MT taken from FG")
        if not eff["full"]:
            item["info"].append(f"Partial plan — {eff['after']['avail_rm']:.3f} MT stays in RM")
        if b["wip"] > TOL:
            item["info"].append(f"Already {b['wip']:.3f} MT in WIP from an earlier plan")
        if eff["full"] and b["avail_rm"] > TOL and abs(wc["coil_wt"] - b["avail_rm"]) > max(0.01, 0.005 * b["avail_rm"]):
            item["warnings"].append(f"Coil weight in the work order {wc['coil_wt']:.3f} MT ≠ available RM {b['avail_rm']:.3f} MT")
        if wc["thick"] and r["thick"] is not None and abs(float(r["thick"]) - wc["thick"]) > 0.001:
            item["warnings"].append(f"Thickness {wc['thick']:g} in the work order ≠ {float(r['thick']):g} in the RM register")
        if wc["grade"] and r["grade"] and norm(wc["grade"]) != norm(r["grade"]):
            item["warnings"].append(f"Grade {wc['grade']} in the work order ≠ {r['grade']} in the RM register")
        if _has_token(r["remarks"], eff["token"]):
            item["warnings"].append(f"Remarks already contain '{eff['token']}' — check this plan is not entered twice")
        if not lines:
            item["errors"].append("No finished sizes under this coil")
        item.update(register=dict(id=r["id"], coil_no=r["coil_no"], customer_code=r["customer_code"],
                                  party_name=r["party_name"], source=r["source"], recv_date=r["recv_date"].isoformat()
                                  if r["recv_date"] else None, grade=r["grade"], thick=_f(r["thick"]),
                                  width=_f(r["width"]), version=r["version"], wb_row=r.get("wb_row"),
                                  source_row=r.get("source_row")),
                    take_rm=eff["take_rm"], take_fg=eff["take_fg"], before=eff["before"], after=eff["after"],
                    remark=eff["token"], full=eff["full"], sheet=tpl["sheet"].strip())
        coils_out.append(item)
    if not code:
        codes = {x["register"]["customer_code"] for x in coils_out if x.get("register")}
        if len(codes) == 1:
            code = codes.pop()
        else:
            errors.append(f"Customer '{wo['customer']}' is not a known customer or market party")
    for x in coils_out:
        errors += [f"{x['coil']}: {e}" for e in x["errors"]]
    centre = (wo.get("process_centre") or "").upper()
    for x in coils_out:
        loc = (x["wo"]["location"] or "").upper()
        x["location"] = loc if (not centre or loc.startswith(centre)) else f"{centre} {loc}".strip()
    totals = dict(wo["totals"], take_rm=_r3(sum(x.get("take_rm", 0) for x in coils_out)),
                  take_fg=_r3(sum(x.get("take_fg", 0) for x in coils_out)),
                  wip_added=_r3(sum(x["outputs_total"] for x in coils_out if x.get("register"))))
    head = {k: wo[k] for k in ("wo_key", "wo_num", "fy", "wo_text", "customer_ref", "customer", "wo_date",
                               "customer_date", "process_centre", "cutter", "instructions", "tolerances", "filename")}
    return dict(ok=not errors, errors=errors, warnings=warnings, customer_code=code, party=party, wo=head,
                coils=coils_out, totals=totals, processing_file=_proc_target())


def _proc_target() -> dict | None:
    f = latest_processing_file()
    return dict(file_id=f["id"], filename=f["filename"], download="/api/processing/workbook") if f else None


_wo_cache: dict = {}


def _wo_index(path: Path, sheet: str) -> dict[str, list[int]]:
    """norm(W/O NO.) -> rows of the processing file, cached per file version."""
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key not in _wo_cache:
        book = wbk.SheetBook(path, sheet)
        hdr, cols = proc_columns(book)
        idx: dict[str, list[int]] = {}
        for n, t in book.column_texts(cols["wo"], start=hdr + 1).items():
            idx.setdefault(norm(t), []).append(n)
        _wo_cache.clear()
        _wo_cache[key] = idx
    return _wo_cache[key]


def _rows_in_processing_file(c, wo_text: str) -> list[int]:
    """Rows of the live processing file that already carry this W/O NO. (typed in by hand)."""
    try:
        with svc._live_lock(PROC_CODE):
            lw = proc_live(c)
            if not lw:
                return []
            index = _wo_index(lw["path"], lw["sheet"])
            mine = {r["wb_row"] for r in c.execute(
                "SELECT pl.wb_row FROM processing_lines pl JOIN work_orders w ON w.id=pl.wo_id "
                "WHERE w.status='posted' AND pl.status='active' AND pl.wb_file=%s", (lw["file"]["id"],)).fetchall()}
            return [n for n in index.get(norm(wo_text), []) if n not in mine]
    except wbk.WorkbookError:
        return []


# =========================================================================== post
def post(token: str, user: dict, overrides: dict | None = None) -> dict:
    content, filename = _staged(token)
    try:
        wo = parse(content, filename)
    except WorkOrderError as exc:
        raise HTTPException(422, dict(message=str(exc), errors=[str(exc)])) from exc
    wb = svc._WriteBack()
    try:
        return _post(wo, content, filename, user, overrides or {}, wb)
    except BaseException:
        wb.rollback()
        raise
    finally:
        wb.release()


def _open_proc(c, wb: svc._WriteBack):
    lock = svc._live_lock(PROC_CODE)
    if lock not in wb.locks:
        lock.acquire()
        wb.locks.append(lock)
    c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("wb:" + PROC_CODE,))
    lw = proc_live(c)
    if not lw:
        return None, None
    book = wbk.SheetBook(lw["path"], lw["sheet"])
    wb.books.append(book)
    return lw, book


def _rm_cells(book: wbk.SheetBook, tpl: dict, n: int, after: dict, before: dict, outputs: float, take_fg: float) -> dict:
    cols = {f["key"]: f["column"] for f in tpl["fields"]}
    out = {}
    if "avail_rm" in cols:
        out[cols["avail_rm"]] = dict(value=after["avail_rm"], kind="n")
    if "wip" in cols:
        old, fx = book.cell_value(cols["wip"], n)
        add = wbk._num_text(outputs)
        if fx:
            out[cols["wip"]] = dict(formula=f"{fx}+{add}", cached=after["wip"])
        elif isinstance(old, float) and abs(old) > 0.0005:
            out[cols["wip"]] = dict(formula=f"={wbk._num_text(old)}+{add}", cached=after["wip"])
        else:
            out[cols["wip"]] = dict(value=after["wip"], kind="n")
    if take_fg > 0.0005 and "avail_fg" in cols:
        out[cols["avail_fg"]] = dict(value=after["avail_fg"], kind="n")
    if "remarks" in cols:
        out[cols["remarks"]] = dict(value=after["remarks"], kind="s")
    for key in ("scrap", "bal_scrap"):
        if key in cols and after.get(key) is not None:
            _, fx = book.cell_value(cols[key], n)
            out[cols[key]] = dict(cached=after[key]) if fx else dict(value=after[key], kind="n")
    return out


def _post(wo: dict, content: bytes, filename: str, user: dict, overrides: dict, wb: svc._WriteBack) -> dict:
    with db.tx() as c:
        c.execute("SELECT pg_advisory_xact_lock(hashtext('work_orders'))")
        res = evaluate_wo(c, wo, lock=True, overrides=overrides)
        if not res["ok"]:
            raise HTTPException(422, dict(message="The work order cannot be posted", errors=res["errors"]))
        wo_date = date.fromisoformat(wo["wo_date"])
        sha = hashlib.sha256(content).hexdigest()
        _wo_dir().mkdir(parents=True, exist_ok=True)
        fpath = _wo_dir() / f"{wo['wo_num']} - {re.sub(r'[^A-Za-z0-9 ._()-]', '_', filename)}"
        fpath.write_bytes(content)
        code = res["customer_code"]
        w = c.execute(
            "INSERT INTO work_orders(wo_key, wo_num, fy, wo_text, customer_ref, customer_code, customer_text, wo_date, "
            "process_centre, cutter, instructions, filename, file_sha, file_path, parsed, totals, created_by) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (wo["wo_key"], wo["wo_num"], wo["fy"], wo["wo_text"], wo["customer_ref"], code, wo["customer"], wo_date,
             wo["process_centre"], " · ".join(x for x in (wo["cutter"].get("code"), wo["cutter"].get("name")) if x) or None,
             " | ".join(wo["instructions"]) or None, filename, sha, str(fpath.relative_to(_wo_dir().parent).as_posix()),
             Jsonb(json.loads(json.dumps(wo, default=str))), Jsonb(res["totals"]), user["id"])).fetchone()
        # ---------------- RM register + customer RM sheets
        rm_rows, excel_rm = [], []
        books: dict[str, tuple] = {}
        for x in res["coils"]:
            reg = x["register"]
            r = c.execute("SELECT * FROM rm_coils WHERE id=%s FOR UPDATE", (reg["id"],)).fetchone()
            a, b = x["after"], x["before"]
            row = c.execute("UPDATE rm_coils SET avail_rm=%s, wip=%s, avail_fg=%s, scrap=%s, bal_scrap=%s, remarks=%s, "
                            "version=version+1, updated_by=%s, updated_at=now() WHERE id=%s RETURNING *",
                            (a["avail_rm"], a["wip"], a["avail_fg"], a["scrap"],
                             a["bal_scrap"] if a["bal_scrap"] is not None else r["bal_scrap"], a["remarks"], user["id"],
                             r["id"])).fetchone()
            c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_rm, d_wip, d_fg, d_scrap, ref, note, created_by) "
                      "VALUES (%s,%s,'PLAN',%s,%s,%s,%s,%s,%s,%s)",
                      (r["id"], r["customer_code"], -x["take_rm"], x["outputs_total"], -x["take_fg"],
                       _r3(a["scrap"] - b["scrap"]), wo["wo_key"],
                       f"Work order {wo['wo_key']} · {x['remark']} · {len(x['lines'])} sizes", user["id"]))
            woc = c.execute("INSERT INTO work_order_coils(wo_id, coil_id, coil_text, customer_code, input_wt, outputs_total, "
                            "scrap_total, take_rm, take_fg, remark, before, after) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                            "RETURNING id", (w["id"], r["id"], x["coil"], r["customer_code"], x["wo"]["coil_wt"],
                                             x["outputs_total"], x["scrap_total"], x["take_rm"], x["take_fg"], x["remark"],
                                             Jsonb(b), Jsonb(a))).fetchone()["id"]
            x["woc_id"] = woc
            # sheet row
            cc = r["customer_code"]
            if cc not in books:
                tpl = svc.current_template(c, cc)
                try:
                    lw, book = wb.open(c, cc, tpl)
                except wbk.WorkbookError as exc:
                    raise HTTPException(500, f"Not posted — could not open the {cc} workbook: {exc}") from exc
                books[cc] = (lw, book, tpl)
            lw, book, tpl = books[cc]
            n = None
            if book is not None:
                n = svc._locate(book, tpl, r["coil_no"], r.get("wb_row") if r["source"] == "entry" else None)
                if n is None and r["source"] == "excel" and r.get("source_row"):
                    n = svc._locate(book, tpl, r["coil_no"], r["source_row"])
            if n is None:
                raise HTTPException(409, dict(message=f"Not posted — coil {r['coil_no']} was not found in the {cc} RM sheet "
                                                      f"({lw['file']['filename'] if lw else 'no workbook'})",
                                              errors=[f"{r['coil_no']}: row not found in the RM sheet"]))
            book.set_cells(n, _rm_cells(book, tpl, n, a, b, x["outputs_total"], x["take_fg"]))
            c.execute("UPDATE work_order_coils SET wb_file=%s, wb_row=%s WHERE id=%s", (lw["file"]["id"], n, woc))
            wb.touch.append((cc, "planned", n))
            excel_rm.append(dict(coil=r["coil_no"], customer=cc, file=lw["file"]["filename"], sheet=tpl["sheet"].strip(),
                                 row=n, download=f"/api/rm/customers/{cc}/workbook"))
            rm_rows.append(row)
        # ---------------- processing file
        lwp, pbook = _open_proc(c, wb)
        if pbook is None:
            raise HTTPException(409, dict(message="Not posted — upload the JOB WORK PROCESSING FILE first",
                                          errors=["No processing file uploaded"]))
        hdr, cols = proc_columns(pbook)
        written, line_no = [], 0
        cus_name = (res["party"] or wo["customer"]).upper()
        for x in res["coils"]:
            for ln in x["lines"]:
                line_no += 1
                rec = dict(plan_date=wo_date, cust_wo=wo["customer_ref"] or None, wo_text=wo["wo_text"], coil_no=x["register"]["coil_no"],
                           input_wt=x["wo"]["coil_wt"], grade=x["wo"]["grade"] or None, thick=x["wo"]["thick"],
                           width=ln["width"], length=ln["length"], nos=ln["nos"], planned=ln["qty"], wip=ln["qty"],
                           cus_name=cus_name, location=x["location"] or None, condition=ln["condition"] or None,
                           pvc_remarks=ln.get("pvc_remarks"))
                n = pbook.append(_proc_cells(pbook, cols, rec))
                c.execute("INSERT INTO processing_lines(wo_id, wo_coil_id, coil_id, line_no, plan_date, cust_wo, wo_text, coil_no, "
                          "input_wt, grade, thick, width, length, nos, planned, wip, cus_name, location, condition, pvc_remarks, "
                          "wb_file, wb_row) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                          (w["id"], x["woc_id"], x["register"]["id"], line_no, wo_date, rec["cust_wo"], rec["wo_text"],
                           rec["coil_no"], rec["input_wt"], rec["grade"], rec["thick"], rec["width"], rec["length"], rec["nos"],
                           rec["planned"], rec["wip"], rec["cus_name"], rec["location"], rec["condition"], rec["pvc_remarks"],
                           lwp["file"]["id"], n))
                written.append(n)
        c.execute("UPDATE work_orders SET proc_file=%s WHERE id=%s", (lwp["file"]["id"], w["id"]))
        wb.touch.append((PROC_CODE, "added", f"{written[0]}–{written[-1]}"))
        excel = dict(processing=dict(file=lwp["file"]["filename"], sheet=lwp["sheet"], rows=[written[0], written[-1]],
                                     count=len(written), download="/api/processing/workbook"), rm=excel_rm)
        summary = dict(wo_key=wo["wo_key"], wo_date=wo["wo_date"], customer=code, customer_ref=wo["customer_ref"],
                       coils=[dict(coil=x["register"]["coil_no"], take_rm=x["take_rm"], take_fg=x["take_fg"],
                                   wip_added=x["outputs_total"], remark=x["remark"]) for x in res["coils"]],
                       lines=len(written), totals=res["totals"])
        svc.audit(c, user, "post", "work_order", w["id"], code, after=summary, diff=dict(excel=excel))
        svc.bump_live(c)
        out = dict(work_order=_wo_row(c, w["id"]), excel=excel, totals=res["totals"])
        wb.save()
        return out


# =========================================================================== reverse
def reverse(wid: int, reason: str, user: dict) -> dict:
    reason = (reason or "").strip()
    if len(reason) < 4:
        raise HTTPException(422, dict(message="A reason is required to reverse a work order", errors=["Reason is required"]))
    wb = svc._WriteBack()
    try:
        return _reverse(wid, reason, user, wb)
    except BaseException:
        wb.rollback()
        raise
    finally:
        wb.release()


def _reverse(wid: int, reason: str, user: dict, wb: svc._WriteBack) -> dict:
    with db.tx() as c:
        c.execute("SELECT pg_advisory_xact_lock(hashtext('work_orders'))")
        w = c.execute("SELECT * FROM work_orders WHERE id=%s FOR UPDATE", (wid,)).fetchone()
        if not w:
            raise HTTPException(404, "Work order not found")
        if w["status"] != "posted":
            raise HTTPException(400, "Work order is already reversed")
        wocs = c.execute("SELECT * FROM work_order_coils WHERE wo_id=%s ORDER BY id", (wid,)).fetchall()
        # every coil must still be exactly as this work order left it (no later plan / dispatch on top)
        for k in wocs:
            r = c.execute("SELECT * FROM rm_coils WHERE id=%s FOR UPDATE", (k["coil_id"],)).fetchone()
            a = k["after"]
            later = c.execute("SELECT w.wo_key FROM work_order_coils k JOIN work_orders w ON w.id=k.wo_id "
                              "WHERE k.coil_id=%s AND k.id>%s AND w.status='posted' LIMIT 1", (k["coil_id"], k["id"])).fetchone()
            if later:
                raise HTTPException(409, f"{r['coil_no']} was planned again by {later['wo_key']} — reverse that work order first")
            moved = [f for f in ("avail_rm", "wip", "avail_fg", "dispatched") if abs(float(r[f]) - float(a[f])) > 0.0005]
            fgb = c.execute("SELECT id FROM fg_batches WHERE coil_id=%s AND status='posted' AND created_at>%s "
                            "ORDER BY id LIMIT 1", (k["coil_id"], w["created_at"])).fetchone()
            if fgb:
                raise HTTPException(409, dict(message="Work order cannot be reversed",
                                              errors=[f"FG is already entered for {r['coil_no']} (FG entry #{fgb['id']}) — "
                                                      "reverse the FG entry first"]))
            if moved or r["status"] == "reversed":
                raise HTTPException(409, f"{r['coil_no']} changed after this work order ({', '.join(moved) or r['status']}) — "
                                         "it can no longer be reversed automatically")
        excel_rm = []
        books: dict[str, tuple] = {}
        for k in wocs:
            r = c.execute("SELECT * FROM rm_coils WHERE id=%s", (k["coil_id"],)).fetchone()
            b = k["before"]
            c.execute("UPDATE rm_coils SET avail_rm=%s, wip=%s, avail_fg=%s, scrap=%s, bal_scrap=%s, remarks=%s, "
                      "version=version+1, updated_by=%s, updated_at=now() WHERE id=%s",
                      (b["avail_rm"], b["wip"], b["avail_fg"], b["scrap"],
                       b["bal_scrap"] if b.get("bal_scrap") is not None else r["bal_scrap"], b["remarks"], user["id"], r["id"]))
            c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_rm, d_wip, d_fg, d_scrap, ref, note, created_by) "
                      "VALUES (%s,%s,'PLAN_REVERSAL',%s,%s,%s,%s,%s,%s,%s)",
                      (r["id"], r["customer_code"], k["take_rm"], -k["outputs_total"], k["take_fg"],
                       _r3(float(b["scrap"]) - float(k["after"]["scrap"])), w["wo_key"], f"Reversed: {reason}", user["id"]))
            cc = r["customer_code"]
            if cc not in books:
                tpl = svc.current_template(c, cc)
                lw, book = wb.open(c, cc, tpl)
                books[cc] = (lw, book, tpl)
            lw, book, tpl = books[cc]
            n = svc._locate(book, tpl, r["coil_no"], k["wb_row"]) if book else None
            if n:
                cols = {f["key"]: f["column"] for f in tpl["fields"]}
                cells = {}
                if "avail_rm" in cols:
                    cells[cols["avail_rm"]] = dict(value=b["avail_rm"], kind="n")
                if "wip" in cols:
                    _, fx = book.cell_value(cols["wip"], n)
                    add = "+" + wbk._num_text(k["outputs_total"])
                    if fx and fx.endswith(add) and len(fx) > len(add) + 1:
                        rest = fx[: -len(add)]
                        cells[cols["wip"]] = (dict(value=float(rest[1:]), kind="n") if re.fullmatch(r"=-?[\d.]+", rest)
                                              else dict(formula=rest, cached=b["wip"]))
                    else:
                        cells[cols["wip"]] = dict(value=b["wip"], kind="n")
                if k["take_fg"] and float(k["take_fg"]) > 0.0005 and "avail_fg" in cols:
                    cells[cols["avail_fg"]] = dict(value=b["avail_fg"], kind="n")
                if "remarks" in cols:
                    cells[cols["remarks"]] = dict(value=b["remarks"] or None, kind="s")
                for key in ("scrap", "bal_scrap"):
                    if key in cols and b.get(key) is not None:
                        _, fx = book.cell_value(cols[key], n)
                        cells[cols[key]] = dict(cached=b[key]) if fx else dict(value=b[key], kind="n")
                book.set_cells(n, cells)
                wb.touch.append((cc, "plan reversed", n))
            excel_rm.append(dict(coil=r["coil_no"], customer=cc, row=n, restored=bool(n)))
        # processing rows: delete from the bottom up so row numbers stay valid
        lines = c.execute("SELECT * FROM processing_lines WHERE wo_id=%s AND status='active' ORDER BY wb_row DESC NULLS LAST",
                          (wid,)).fetchall()
        removed = []
        lwp, pbook = _open_proc(c, wb)
        rows_of_wo = [ln["wb_row"] for ln in lines if ln["wb_row"] and lwp and ln["wb_file"] == lwp["file"]["id"]]
        if rows_of_wo:
            done = c.execute("SELECT b.id, b.coil_no FROM fg_proc_lines p JOIN fg_batches b ON b.id=p.batch_id "
                             "WHERE p.status='active' AND p.wb_file=%s AND p.wb_row = ANY(%s) LIMIT 1",
                             (lwp["file"]["id"], rows_of_wo)).fetchone()
            if done:
                raise HTTPException(409, dict(message="Work order cannot be reversed",
                                              errors=[f"FG is already entered for {done['coil_no']} (FG entry #{done['id']}) — "
                                                      "reverse the FG entry first"]))
        if pbook is not None:
            from .fg import shift_proc_refs
            hdr, cols = proc_columns(pbook)
            k_wo = norm(w["wo_text"])
            for ln in lines:
                n = ln["wb_row"] if ln["wb_file"] == lwp["file"]["id"] else None
                if n and norm(pbook.text_at(cols["wo"], n) or "") == k_wo and \
                        norm(pbook.text_at(cols["coil"], n) or "") == norm(ln["coil_no"]):
                    pbook.delete(n)
                    c.execute("UPDATE processing_lines SET wb_row=wb_row-1 WHERE wb_file=%s AND wb_row>%s AND status='active'",
                              (lwp["file"]["id"], n))
                    shift_proc_refs(c, lwp["file"]["id"], n)
                    removed.append(n)
            if removed:
                wb.touch.append((PROC_CODE, "deleted", f"{min(removed)}–{max(removed)}"))
        c.execute("UPDATE processing_lines SET status='reversed', wb_row=NULL WHERE wo_id=%s", (wid,))
        c.execute("UPDATE work_orders SET status='reversed', reversed_by=%s, reversed_at=now(), reversal_reason=%s WHERE id=%s",
                  (user["id"], reason, wid))
        excel = dict(processing=dict(removed=len(removed), rows=sorted(removed)), rm=excel_rm)
        svc.audit(c, user, "reverse", "work_order", wid, w["customer_code"], before=dict(wo_key=w["wo_key"]),
                  reason=reason, diff=dict(excel=excel, coils=len(wocs), lines=len(lines)))
        svc.bump_live(c)
        out = dict(work_order=_wo_row(c, wid), excel=excel)
        wb.save()
        return out


# =========================================================================== re-apply after a newer upload
def reapply_rm_plans(c, code: str, tpl: dict, book: wbk.SheetBook, f: dict) -> int:
    """Called while a customer's live copy is re-created from a newly uploaded workbook.

    Posted plans the new workbook does not carry yet (its row lacks the 'PLAN dd.mm.yyyy' remark) are applied
    again — to the register (if the Excel sync reset the coil) and to the sheet row.
    """
    plans = c.execute("SELECT k.*, w.wo_key, w.wo_date FROM work_order_coils k JOIN work_orders w ON w.id=k.wo_id "
                      "WHERE w.status='posted' AND k.customer_code=%s ORDER BY k.id", (code,)).fetchall()
    n_done = 0
    rcols = {fl["key"]: fl["column"] for fl in tpl["fields"]}
    by_coil: dict[int, dict] = {}
    for k in plans:
        r = c.execute("SELECT * FROM rm_coils WHERE id=%s FOR UPDATE", (k["coil_id"],)).fetchone()
        if not r or r["status"] == "reversed":
            continue
        if not _has_token(r["remarks"], k["remark"]):          # the sync reset the coil to the new workbook's values
            eff = effect(r, float(k["outputs_total"]) + float(k["scrap_total"]), float(k["outputs_total"]),
                         k["wo_date"], tpl["formulas"])
            a = eff["after"]
            c.execute("UPDATE rm_coils SET avail_rm=%s, wip=%s, avail_fg=%s, scrap=%s, remarks=%s, version=version+1, "
                      "updated_at=now() WHERE id=%s", (a["avail_rm"], a["wip"], a["avail_fg"], a["scrap"], a["remarks"], r["id"]))
            c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_rm, d_wip, d_fg, d_scrap, ref, note) "
                      "VALUES (%s,%s,'PLAN',%s,%s,%s,%s,%s,%s)",
                      (r["id"], code, -eff["take_rm"], k["outputs_total"], -eff["take_fg"],
                       _r3(a["scrap"] - eff["before"]["scrap"]), k["wo_key"],
                       f"Re-applied after new upload of {f['filename']}"))
            c.execute("UPDATE work_order_coils SET before=%s, after=%s, take_rm=%s, take_fg=%s WHERE id=%s",
                      (Jsonb(eff["before"]), Jsonb(a), eff["take_rm"], eff["take_fg"], k["id"]))
            r = c.execute("SELECT * FROM rm_coils WHERE id=%s", (r["id"],)).fetchone()
        n = svc._locate(book, tpl, r["coil_no"], k["wb_row"])
        if not n:
            continue
        c.execute("UPDATE work_order_coils SET wb_file=%s, wb_row=%s WHERE id=%s", (f["id"], n, k["id"]))
        by_coil.setdefault(r["id"], dict(row=n, adds=[]))["adds"].append(float(k["outputs_total"]))
        by_coil[r["id"]]["row"] = n
    # sheet rows: bring each planned coil's row in line with the register (the new file may carry none, some or all plans)
    for cid, info in by_coil.items():
        r = c.execute("SELECT * FROM rm_coils WHERE id=%s", (cid,)).fetchone()
        n = info["row"]
        after = dict(avail_rm=_r3(r["avail_rm"]), wip=_r3(r["wip"]), avail_fg=_r3(r["avail_fg"]), scrap=_r3(r["scrap"]),
                     bal_scrap=_f(r["bal_scrap"]), remarks=r["remarks"] or "")
        cur = {key: book.cell_value(rcols[key], n) for key in ("avail_rm", "wip", "avail_fg") if key in rcols}
        cur_rem = book.text_at(rcols["remarks"], n) if "remarks" in rcols else ""
        same = all(abs((v[0] if isinstance(v[0], float) else 0.0) - after[key]) < 0.0005 for key, v in cur.items())
        if same and (cur_rem or "").strip() == after["remarks"].strip():
            continue
        cells = {}
        for key in ("avail_rm", "avail_fg"):
            if key in cur:
                cells[rcols[key]] = dict(value=after[key], kind="n")
        if "wip" in cur:
            old, fx = cur["wip"]
            old = old if isinstance(old, float) else 0.0
            delta = _r3(after["wip"] - old)
            adds = None
            for i in range(len(info["adds"])):              # the plans this file is missing = a suffix of the plan list
                if abs(sum(info["adds"][i:]) - delta) < 0.0005:
                    adds = info["adds"][i:]
                    break
            if abs(delta) < 0.0005:
                pass                                         # WIP already right — keep the cell (and its formula) as is
            elif adds and (fx or abs(old) > 0.0005 or len(adds) > 1):
                base = fx if fx else (f"={wbk._num_text(old)}" if abs(old) > 0.0005 else "=")
                terms = "+".join(wbk._num_text(x) for x in adds)
                cells[rcols["wip"]] = dict(formula=(base + "+" + terms) if base != "=" else "=" + terms, cached=after["wip"])
            else:
                cells[rcols["wip"]] = dict(value=after["wip"], kind="n")
        if "remarks" in rcols:
            cells[rcols["remarks"]] = dict(value=after["remarks"], kind="s")
        for key in ("scrap", "bal_scrap"):
            if key in rcols and after.get(key) is not None:
                _, fx = book.cell_value(rcols[key], n)
                cells[rcols[key]] = dict(cached=after[key]) if fx else dict(value=after[key], kind="n")
        book.set_cells(n, cells)
        n_done += 1
    return n_done


def has_posted_plans(c, code: str) -> bool:
    return bool(c.execute("SELECT 1 FROM work_order_coils k JOIN work_orders w ON w.id=k.wo_id WHERE w.status='posted' "
                          "AND k.customer_code=%s LIMIT 1", (code,)).fetchone())


# =========================================================================== reads
def _wo_row(c, wid: int) -> dict:
    w = c.execute("SELECT w.*, u.username AS created_by_name, u2.username AS reversed_by_name, "
                  "(SELECT count(*) FROM work_order_coils k WHERE k.wo_id=w.id) AS coil_count, "
                  "(SELECT count(*) FROM processing_lines p WHERE p.wo_id=w.id) AS line_count "
                  "FROM work_orders w LEFT JOIN users u ON u.id=w.created_by LEFT JOIN users u2 ON u2.id=w.reversed_by "
                  "WHERE w.id=%s", (wid,)).fetchone()
    if not w:
        raise HTTPException(404, "Work order not found")
    out = svc.jsonable(w)
    out.pop("parsed", None)
    return out


def list_wos(q: str | None = None, customer: str | None = None, status: str | None = None, limit: int = 200) -> dict:
    where, p = ["true"], []
    if q:
        where.append("(upper(w.wo_key) LIKE %s OR upper(coalesce(w.customer_ref,'')) LIKE %s OR EXISTS (SELECT 1 FROM "
                     "work_order_coils k JOIN rm_coils r ON r.id=k.coil_id WHERE k.wo_id=w.id AND r.coil_norm LIKE %s))")
        p += [f"%{q.upper()}%", f"%{q.upper()}%", f"%{norm(q)}%"]
    if customer:
        where.append("w.customer_code=%s")
        p.append(customer.upper())
    if status in ("posted", "reversed"):
        where.append("w.status=%s")
        p.append(status)
    wsql = " AND ".join(where)
    with db.conn() as c:
        rows = c.execute(f"SELECT w.id, w.wo_key, w.wo_text, w.customer_ref, w.customer_code, w.customer_text, w.wo_date, "
                         f"w.status, w.totals, w.filename, w.created_at, w.reversed_at, w.reversal_reason, "
                         f"u.username AS created_by_name, "
                         f"(SELECT string_agg(r.coil_no, ', ' ORDER BY k.id) FROM work_order_coils k JOIN rm_coils r ON "
                         f"r.id=k.coil_id WHERE k.wo_id=w.id) AS coils "
                         f"FROM work_orders w LEFT JOIN users u ON u.id=w.created_by WHERE {wsql} "
                         f"ORDER BY w.id DESC LIMIT %s", p + [limit]).fetchall()
        k = c.execute("SELECT count(*) FILTER (WHERE status='posted') AS posted, "
                      "count(*) FILTER (WHERE status='reversed') AS reversed, "
                      "coalesce(sum((totals->>'wip_added')::numeric) FILTER (WHERE status='posted'),0) AS wip_added, "
                      "coalesce(sum((totals->>'take_rm')::numeric) FILTER (WHERE status='posted'),0) AS rm_planned, "
                      "coalesce(sum((totals->>'lines')::int) FILTER (WHERE status='posted'),0) AS lines, "
                      "coalesce(sum((totals->>'coils')::int) FILTER (WHERE status='posted'),0) AS coils "
                      "FROM work_orders").fetchone()
    return dict(rows=[svc.jsonable(r) for r in rows], kpis=svc.jsonable(k), processing_file=_proc_target())


def detail(wid: int) -> dict:
    with db.conn() as c:
        w = _wo_row(c, wid)
        coils = c.execute("SELECT k.*, r.coil_no, r.customer_code AS coil_customer, r.avail_rm, r.wip, r.avail_fg, r.remarks, "
                          "r.source FROM work_order_coils k JOIN rm_coils r ON r.id=k.coil_id WHERE k.wo_id=%s ORDER BY k.id",
                          (wid,)).fetchall()
        lines = c.execute("SELECT * FROM processing_lines WHERE wo_id=%s ORDER BY line_no", (wid,)).fetchall()
        ledger = c.execute("SELECT l.*, r.coil_no FROM stock_ledger l JOIN rm_coils r ON r.id=l.coil_id "
                           "WHERE l.ref=%s AND l.movement IN ('PLAN','PLAN_REVERSAL') AND l.coil_id = ANY(%s) ORDER BY l.id",
                           (w["wo_key"], [k["coil_id"] for k in coils])).fetchall()
        parsed = c.execute("SELECT parsed FROM work_orders WHERE id=%s", (wid,)).fetchone()["parsed"]
    sheets = {}
    for k in coils:
        sheets.setdefault(k["customer_code"], f"/api/rm/customers/{k['customer_code']}/workbook")
    return dict(work_order=w, coils=[svc.jsonable(k) for k in coils], lines=[svc.jsonable(x) for x in lines],
                ledger=[svc.jsonable(x) for x in ledger],
                header=dict(instructions=parsed.get("instructions"), tolerances=parsed.get("tolerances"),
                            cutter=parsed.get("cutter"), process_centre=parsed.get("process_centre"),
                            customer_date=parsed.get("customer_date")),
                downloads=dict(processing="/api/processing/workbook", rm=sheets, original=f"/api/processing/work-orders/{wid}/file"),
                can=dict(reverse=w["status"] == "posted"))


def original_file(wid: int) -> tuple[str, bytes]:
    w = db.one("SELECT filename, file_path FROM work_orders WHERE id=%s", (wid,))
    if not w:
        raise HTTPException(404, "Work order not found")
    from .. import workspace
    rel = re.sub(r"^(backend/)?data/", "", (w["file_path"] or "").replace("\\", "/"))
    p = workspace.data_dir() / rel
    if not p.exists():
        raise HTTPException(404, "Original work order file is missing")
    return w["filename"], p.read_bytes()


# =========================================================================== dashboard overlay
def overlay() -> dict:
    """Current register values of planned Excel coils + processing lines not in the uploaded processing file."""
    patches: dict[str, dict] = {}
    for r in db.all_("SELECT DISTINCT ON (r.id) r.customer_code, r.coil_no, r.avail_rm, r.wip, r.avail_fg, r.scrap, r.remarks "
                     "FROM rm_coils r JOIN work_order_coils k ON k.coil_id=r.id JOIN work_orders w ON w.id=k.wo_id "
                     "WHERE w.status='posted' AND r.source='excel' AND r.status<>'reversed'"):
        patches.setdefault(r["customer_code"], {})[norm(r["coil_no"])] = dict(
            rm=float(r["avail_rm"]), wip=float(r["wip"]), fg=float(r["avail_fg"]), scrap=float(r["scrap"]),
            remarks=r["remarks"] or "")
    proc = []
    for p in db.all_("SELECT p.*, w.customer_code FROM processing_lines p JOIN work_orders w ON w.id=p.wo_id "
                     "WHERE w.status='posted' AND p.status='active' ORDER BY p.wo_id, p.line_no"):
        proc.append(dict(row=p["wb_row"], date=p["plan_date"].isoformat(), cust_wo=p["cust_wo"] or "", wo=p["wo_text"] or "",
                         coil=p["coil_no"], input=float(p["input_wt"] or 0), grade=p["grade"] or "",
                         thick=f"{float(p['thick']):g}" if p["thick"] is not None else "", width=p["width"] or "",
                         length=p["length"] or "", planned=float(p["planned"]), wip=float(p["wip"]), disp=None,
                         disp_text=None, cus=(p["cus_name"] or "").upper(), condition=p["condition"] or "",
                         remarks=p["pvc_remarks"] or "", live=True, wo_id=p["wo_id"]))
    return dict(patches=patches, proc=proc)
