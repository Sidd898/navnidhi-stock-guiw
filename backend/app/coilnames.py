"""Coil-name consistency: the customer RM sheet holds the master name of every coil; the FG sheet and the
JOB WORK PROCESSING file should write exactly the same text.

Rule: whatever name the RM sheet holds for a coil is the correct one. Any FG-sheet or processing-file row of that coil
whose text is not the same as the RM name is renamed to the RM name — no comparison of which file has "more
detail"; the FG sheet and processing file never decide the name.

The only thing worked out is *which* RM coil a row belongs to. A written name can fit several RM coils — the NG RM sheet has two coils with serial NG-1515
(``…-VN260501100260-001`` received 14.11 and ``…-H6YEBOOFE`` received 21.11). The row is then matched by evidence
(:func:`choose`): plan / process date against the receipt date, PLAN date in the RM remarks, input weight against
the net weight, thickness, grade, width and whether the coil was processed at all. Only a clear winner is used;
otherwise the row is left for review and never renamed automatically.

:func:`plan` builds the per-customer list of renames (the preview), :func:`apply` writes the accepted ones into the
app's live copies of the customer workbook (FG sheet) and the processing file, logs every cell in History and
re-reads both files so the dashboards and the reconciliation follow at once.
"""
from __future__ import annotations

import logging
import re
import uuid
from collections import defaultdict
from datetime import date

from .utils import norm

log = logging.getLogger("navnidhi.coilnames")

MARGIN = 2.0                      # evidence: the best RM coil must beat the next one by this many points
_SERIAL_ONLY = re.compile(r"^\(?[A-Z]{1,8}\s*-\s*\d{1,5}\)?$")


# =========================================================================== matching
def _f(v) -> float | None:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _d(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


def _plan_dates(remarks: str | None) -> set[date]:
    out = set()
    for m in re.finditer(r"PLAN\D{0,3}(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", remarks or "", re.I):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            out.add(date(y + 2000 if y < 100 else y, mo, d))
        except ValueError:
            pass
    return out


def evidence(x: dict, r: dict, kind: str) -> tuple[float, list[str]]:
    """How well a processing row (kind 'proc') or FG row (kind 'fg') fits RM coil `r`: (score, reasons)."""
    s, why = 0.0, []
    when = _d(x.get("date") if kind == "proc" else x.get("process_date"))
    recv = _d(r.get("recv_date"))
    verb = "planned" if kind == "proc" else "processed"
    if when and recv:
        if when < recv:
            s -= 5
            why.append(f"{verb} {when:%d.%m.%Y}, before this coil was received ({recv:%d.%m.%Y})")
        else:
            s += 1
            why.append(f"received {recv:%d.%m.%Y}, before the {'plan' if kind == 'proc' else 'process'} date")
    if when and when in _plan_dates(r.get("remarks")):
        s += 3
        why.append(f"RM remark says PLAN {when:%d.%m.%Y}")
    if kind == "proc":
        inp, net = x.get("input") or 0, r.get("net") or 0
        if inp and net:
            if abs(inp - net) <= 0.02:
                s += 3
                why.append(f"input weight {inp:.3f} MT = net weight")
            elif abs(inp - net) > 0.2:
                s -= 1
                why.append(f"input weight {inp:.3f} MT ≠ net weight {net:.3f} MT")
    t1, t2 = _f(x.get("thick")), _f(r.get("thick"))
    if t1 and t2:
        if abs(t1 - t2) <= 0.015:
            s += 1
        elif abs(t1 - t2) > 0.1:
            s -= 2
            why.append(f"thickness {t1:g} ≠ {t2:g}")
    g1, g2 = norm(x.get("grade")), norm(r.get("grade"))
    if g1 and g2:
        s += 0.5 if g1 == g2 else -1
    w1, w2 = _f(x.get("width")), _f(r.get("width"))
    if w1 and w2 and w1 > w2 + 1:
        s -= 3
        why.append(f"width {w1:g} is wider than the coil ({w2:g})")
    net = r.get("net") or 0
    if net > 0 and (r.get("rm") or 0) >= net - 0.001 and not ((r.get("wip") or 0) or (r.get("fg") or 0) or (r.get("disp") or 0)):
        s -= 2
        why.append("coil is still fully in RM (never processed)")
    return s, why


def choose(x: dict, kind: str, refs: list, rm_of) -> tuple[object | None, str, list[dict]]:
    """Pick the RM coil a written row refers to among candidate refs.

    Returns (ref or None, how, candidates) — how: 'exact' (same name ignoring spaces/punctuation), 'unique',
    'evidence' (clear winner by :func:`evidence`) or 'ambiguous' (ref None)."""
    w = norm(x.get("coil"))
    exact = [ref for ref in refs if norm(rm_of(ref)["coil"]) == w]
    if len(exact) == 1:
        return exact[0], "exact", []
    pool = exact or list(refs)
    if len(pool) == 1:
        return pool[0], "unique", []
    scored = sorted(((evidence(x, rm_of(ref), kind), ref) for ref in pool), key=lambda t: -t[0][0])
    cands = [dict(coil=rm_of(ref)["coil"], row=rm_of(ref).get("row"), score=round(sc, 1), why=why)
             for (sc, why), ref in scored]
    best, second = scored[0][0][0], scored[1][0][0]
    if best > 0 and best - second >= MARGIN:
        return scored[0][1], "evidence", cands
    return None, "ambiguous", cands


def same_text(a: str | None, b: str | None) -> bool:
    return (a or "").strip() == (b or "").strip()


# =========================================================================== plan (preview)
def _latest_snapshot():
    from . import engine, store
    files = store.list_files()
    if not files:
        raise LookupError("No files uploaded in this session")
    d = max(f["date"] for f in files)
    return engine.get_snapshot(d)


def plan(code: str | None = None, snap: dict | None = None) -> dict:
    """Renames that make FG-sheet and processing-file coil names equal to the RM-sheet name.

    code None -> summary for every customer; otherwise the full per-coil list for that customer."""
    snap = snap or _latest_snapshot()
    co = snap["_coil"]
    custs, proc_rows = co["custs"], co["proc_rows"]
    fg_how = co.get("fg_how", {})
    out_c = {}
    for cc, c in custs.items():
        if code and cc != code:
            continue
        groups = {}

        def grp(i):
            r = c["rm"][i]
            if i not in groups:
                groups[i] = dict(key=r["coil"].strip(), rm_coil=r["coil"].strip(), rm_row=r.get("row"),
                                 recv_date=r.get("recv_date"), grade=r.get("grade"), thick=r.get("thick"),
                                 width=r.get("width"), net=r.get("net"), live=bool(r.get("live")),
                                 fg=[], proc=[], how=set(), why=[])
            return groups[i]

        for (owner, i), js in co["fg_links"].items():
            if owner != cc:
                continue
            master = c["rm"][i]["coil"].strip()
            for j in js:
                fr = c["fg"][j]
                how, cands = fg_how.get((cc, j), ("unique", []))
                if same_text(fr["coil"], master) or how == "ambiguous" or not fr.get("row"):
                    continue
                g = grp(i)
                g["fg"].append(dict(row=fr["row"], old=fr["coil"], qty=fr.get("qty"), status=fr.get("status")))
                g["how"].add(how)
                if how == "evidence" and not g["why"]:
                    g["why"] = cands[0]["why"]
        for (owner, i), idxs in co["proc_links"].items():
            if owner != cc:
                continue
            master = c["rm"][i]["coil"].strip()
            for x in idxs:
                pr = proc_rows[x]
                how = pr.get("link_how") or "unique"
                if same_text(pr["coil"], master) or how == "ambiguous" or not pr.get("row"):
                    continue
                g = grp(i)
                g["proc"].append(dict(row=pr["row"], old=pr["coil"], date=pr.get("date"), width=pr.get("width"),
                                      wo=pr.get("wo") or pr.get("cust_wo")))
                g["how"].add(how)
                if how == "evidence" and not g["why"]:
                    g["why"] = (pr.get("link_cands") or [{}])[0].get("why", [])
        coils = []
        for g in sorted(groups.values(), key=lambda g: (g["rm_row"] or 10 ** 9)):
            g["how"] = "evidence" if "evidence" in g["how"] else "exact" if g["how"] == {"exact"} else "serial"
            g["old_names"] = sorted({x["old"] for x in g["fg"] + g["proc"]}, key=len)
            coils.append(g)
        review = [dict(a) for a in co.get("ambiguous", []) if a["customer"] == cc]
        out_c[cc] = dict(code=cc, name=c["entry"].get("name") or cc, coils=coils, review=review,
                         fg_cells=sum(len(g["fg"]) for g in coils), proc_cells=sum(len(g["proc"]) for g in coils),
                         fg_sheet=(store_sheets(c) or {}).get("fg"))
    if code:
        if code not in out_c:
            raise LookupError(f"No customer file for {code} in this snapshot")
        res = out_c[code]
        res.update(date=snap["date"], proc_file=co.get("proc_file"))
        return res
    return dict(date=snap["date"], proc_file=co.get("proc_file"),
                customers=[dict(code=v["code"], name=v["name"], coils=len(v["coils"]), fg_cells=v["fg_cells"],
                                proc_cells=v["proc_cells"], review=len(v["review"]))
                           for v in out_c.values() if v["coils"] or v["review"]])


def store_sheets(c: dict) -> dict | None:
    try:
        from . import store
        return store.load_parsed(c["meta"]["id"]).get("sheets")
    except Exception:  # noqa: BLE001
        return None


# =========================================================================== apply
class FixError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


def _write(code: str, sheet: str | None, col_of, changes: list[dict], user: dict, batch: str) -> dict:
    """Rename coil cells in one live workbook. changes: [{row, old, new}]. Skips cells that no longer hold the
    previewed text (someone edited them since) and reports them."""
    from . import sheets
    from .rm import workbook as wbk
    if not changes:
        return dict(done=0, skipped=[], sheet=sheet, file=None)
    path = sheets._path_of(code)
    done, skipped, log_rows = 0, [], []
    with sheets._lock(code, path):
        book = wbk.SheetBook(path, sheet)
        col = col_of(book)
        for ch in sorted(changes, key=lambda x: x["row"]):
            cur = book.text_at(col, ch["row"])
            if norm(cur) != norm(ch["old"]) or not norm(cur):
                skipped.append(dict(row=ch["row"], expected=ch["old"], current=cur or ""))
                continue
            if same_text(cur, ch["new"]):
                continue
            book.set_cells(ch["row"], {col: dict(value=ch["new"], kind="s")})
            done += 1
            log_rows.append((f"{col}{ch['row']}", cur, ch["new"]))
        if done:
            book.save()
            sheets._touch_manifest(code, done)
    if log_rows:
        try:
            from .rm import db
            with db.tx() as c:
                with c.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO sheet_edits(user_id, username, workbook, file_name, sheet, cell, old_value, new_value, batch) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        [(user.get("id"), user.get("username"), code, path.name, sheet, ref, (o or "")[:500], (n or "")[:500], batch)
                         for ref, o, n in log_rows])
        except Exception:  # noqa: BLE001
            log.exception("coil-name edit log failed")
    return dict(done=done, skipped=skipped, sheet=sheet, file=path.name, cells=log_rows)


def apply(code: str, keys: list[str], user: dict) -> dict:
    """Write the accepted renames (keys = RM coil names chosen in the preview). The plan is rebuilt from the
    current files, so only renames that are still valid are written."""
    from . import activity, sheets, store
    from .rm import fgsheet as fs, processing as proc
    keys = {k.strip() for k in keys or [] if k and k.strip()}
    if not keys:
        raise FixError("Select at least one coil to fix")
    p = plan(code)
    chosen = [g for g in p["coils"] if g["key"] in keys]
    if not chosen:
        raise FixError("Nothing to fix any more — the names were already changed. Refresh the preview.", 409)
    batch = uuid.uuid4().hex[:10]
    fg_changes = [dict(row=x["row"], old=x["old"], new=g["rm_coil"]) for g in chosen for x in g["fg"]]
    proc_changes = [dict(row=x["row"], old=x["old"], new=g["rm_coil"]) for g in chosen for x in g["proc"]]

    fg_res = dict(done=0, skipped=[], cells=[])
    if fg_changes:
        path = sheets._path_of(code)
        fg_sheet = fs.fg_sheet_name(path)
        if not fg_sheet:
            raise FixError(f"No FG sheet in the {code} workbook")
        fg_res = _write(code, fg_sheet, lambda b: fs.fg_layout(b)[1]["coil"], fg_changes, user, batch)
    proc_res = dict(done=0, skipped=[], cells=[])
    if proc_changes:
        pmeta = next((f for f in store.files_for_date(p["date"]) if f["kind"] == "processing"), None)
        psheet = store.load_parsed(pmeta["id"]).get("sheet") if pmeta else None
        proc_res = _write(sheets.PROC_CODE, psheet, lambda b: proc.proc_columns(b)[1]["coil"], proc_changes, user, batch)

    # dashboards + reconciliation read the edited files from now on
    if fg_res["done"]:
        sheets.refresh_from_live(code, {fg_res["sheet"]})
    if proc_res["done"]:
        sheets.refresh_from_live(sheets.PROC_CODE, {proc_res["sheet"]})

    fixed = [g["rm_coil"] for g in chosen]
    msg = (f"Fixed coil names for {code}: {len(fixed)} coil(s), {fg_res['done']} FG-sheet cell(s), "
           f"{proc_res['done']} processing-file cell(s) now match the RM sheet")
    examples = list(dict.fromkeys(f"{' '.join((o or '').split())} → {n}" for _, o, n in fg_res["cells"] + proc_res["cells"]))[:5]
    activity.record("workbook", "coil_name_fix", (msg + (": " + "; ".join(examples) if examples else ""))[:500],
                    user=user, customer=code, entity="coil_names", entity_id=code,
                    details=dict(batch=batch, coils=fixed[:300],
                                 fg=[dict(ref=r, old=o, new=n) for r, o, n in fg_res["cells"][:300]],
                                 processing=[dict(ref=r, old=o, new=n) for r, o, n in proc_res["cells"][:300]],
                                 skipped=fg_res["skipped"][:50] + proc_res["skipped"][:50]))
    return dict(ok=True, message=msg, coils=len(fixed), fg_cells=fg_res["done"], proc_cells=proc_res["done"],
                skipped=[dict(where="FG sheet", **s) for s in fg_res["skipped"]]
                + [dict(where="Processing file", **s) for s in proc_res["skipped"]], batch=batch)
