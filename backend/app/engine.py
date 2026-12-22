"""Reconciliation & KPI engine.

For one snapshot date it combines the processing file with every customer ledger and produces:
  * customer KPIs (RM / WIP / FG / Dispatched / Scrap …) from the customer ledger,
  * processing KPIs (WIP, processed-pending-dispatch, dispatched) per customer,
  * a side-by-side comparison and a coil-level list of validation issues.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime

from . import coilnames, store
from .coils import CoilIndex, coil_keys
from .config import (CUSTOMERS, FG_AGING_WARN_DAYS, HIGH_SCRAP_PCT, QTY_TOL, RM_AGING_WARN_DAYS,
                     WEIGHT_GAIN_WARN_PCT)
from .utils import norm, r3

_cache: dict[tuple, dict] = {}
_SAME = object()

SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}

RULES = {
    "NO_PROCESSING_FILE": ("critical", "Processing file missing"),
    "WIP_MISMATCH": ("critical", "WIP mismatch vs processing"),
    "PROC_WIP_UNMATCHED": ("critical", "Processing WIP coil not in customer file"),
    "FG_LEDGER_MISMATCH": ("critical", "RM-sheet FG ≠ FG-sheet pending"),
    "NEGATIVE_VALUE": ("critical", "Negative stock value"),
    "MISSING_CUSTOMER_FILE": ("warning", "Customer file not uploaded"),
    "PROC_DISPATCH_NOT_UPDATED": ("warning", "Processing shows undispatched, customer shows closed"),
    "FG_NOT_IN_PROCESSING": ("warning", "Customer FG has no pending line in processing"),
    "BALANCE_BREAK": ("warning", "Ledger does not balance"),
    "WEIGHT_GAIN": ("warning", "Output weight exceeds input"),
    "DUPLICATE_COIL": ("warning", "Duplicate coil in RM sheet"),
    "FG_COIL_UNMATCHED": ("warning", "FG pending coil not in RM sheet"),
    "STALE_FILE": ("warning", "Workbook not recalculated on snapshot date"),
    "FILE_STRUCTURE": ("warning", "File structure warning"),
    "COIL_NAME_MISMATCH": ("warning", "Coil name differs from RM sheet"),
    "COIL_NAME_AMBIGUOUS": ("warning", "Coil name fits several RM coils"),
    "HIGH_SCRAP": ("info", "High scrap on closed coil"),
    "RM_AGING": ("info", f"RM older than {RM_AGING_WARN_DAYS} days"),
    "FG_AGING": ("info", f"FG pending longer than {FG_AGING_WARN_DAYS} days"),
}

AGING_BUCKETS = [(0, 15, "0–15 d"), (16, 30, "16–30 d"), (31, 60, "31–60 d"), (61, 90, "61–90 d"), (91, 10 ** 6, "90+ d")]


# --------------------------------------------------------------------------- helpers
def _registry() -> dict[str, dict]:
    return {c["code"]: c for c in CUSTOMERS}


def _tokens(s: str) -> list[str]:
    return re.findall(r"[A-Z0-9]+", str(s).upper())


def _name_match(cus: str, names: list[str]) -> bool:
    n, toks = norm(cus), _tokens(cus)
    for p in names:
        if not p:
            continue
        if norm(p) == n:
            return True
        pt = _tokens(p)
        if len(norm(p)) >= 4 and any(toks[i:i + len(pt)] == pt for i in range(len(toks) - len(pt) + 1)):
            return True
    return False


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def _bucket(age: int) -> str:
    for lo, hi, label in AGING_BUCKETS:
        if lo <= age <= hi:
            return label
    return AGING_BUCKETS[-1][2]


def _month_keys(end: date, n: int = 12) -> list[str]:
    y, m = end.year, end.month
    out = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


# --------------------------------------------------------------------------- public
def list_snapshots() -> list[dict]:
    by_date: dict[str, list] = defaultdict(list)
    for f in store.list_files():
        by_date[f["date"]].append(f)
    out = []
    for d, files in sorted(by_date.items(), reverse=True):
        out.append(dict(date=d, files=len(files),
                        has_processing=any(f["kind"] == "processing" for f in files),
                        customers=sorted(f["customer_code"] for f in files if f["kind"] == "customer")))
    return out


def get_snapshot(d: str) -> dict:
    files = store.files_for_date(d)
    if not files:
        raise KeyError(d)
    latest = d == max(f["date"] for f in store.list_files())
    from . import workspace
    key = (workspace.cache_key(), d, store.version(), _live_version() if latest else 0)
    if key not in _cache:
        for k in [k for k in _cache if k[0] == key[0]]:        # older versions of this session's snapshot
            del _cache[k]
        while len(_cache) >= 6:                                 # other users' sessions: keep a few, oldest out
            del _cache[next(iter(_cache))]
        _cache[key] = _build(d, files, live=_live_overlay() if latest else None)
    return _cache[key]


def _live_version() -> int:
    """Changes whenever an RM entry is created / edited / reversed (PostgreSQL), -1 if the DB is down."""
    try:
        from .rm import db as rmdb, service as rms
        return rms.live_version() if rmdb.available() else -1
    except Exception:  # noqa: BLE001
        return -1


def _live_overlay() -> dict | None:
    try:
        from .rm import db as rmdb, service as rms
        return rms.live_overlay() if rmdb.available() else None
    except Exception:  # noqa: BLE001
        return None


# --------------------------------------------------------------------------- core
def _build(d: str, files: list[dict], live: dict | None = None) -> dict:  # noqa: C901  (single orchestrating routine)
    snap = date.fromisoformat(d)
    reg = _registry()
    issues: list[dict] = []

    def issue(code, customer=None, coil=None, message="", expected=None, actual=None, source=None, key=None):
        sev, title = RULES[code]
        var = None
        if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
            var = r3(actual - expected)
        issues.append(dict(id=len(issues) + 1, severity=sev, code=code, title=title, customer=customer,
                           coil=coil, message=message, expected=None if expected is None else r3(expected),
                           actual=None if actual is None else r3(actual), variance=var, source=source,
                           coil_key=key))

    proc_meta = next((f for f in files if f["kind"] == "processing"), None)
    cust_metas = [f for f in files if f["kind"] == "customer"]

    # ---------------- load customer ledgers
    custs: dict[str, dict] = {}
    for f in cust_metas:
        p = store.load_parsed(f["id"])
        entry = reg.get(f["customer_code"]) or dict(code=f["customer_code"], name=f["customer_name"],
                                                     aliases=[f["customer_code"]], proc_names=[f["customer_code"]])
        rm_rows = list(p["rm"])
        if live and live.get(entry["code"]):
            # RM entries committed in the app after this workbook was produced (PostgreSQL register)
            known = {norm(r["coil"]) for r in rm_rows}
            rm_rows += [x for x in live[entry["code"]] if norm(x["coil"]) not in known]
        patch = dict(((live or {}).get("_plans") or {}).get("patches", {}).get(entry["code"]) or {})
        live_fg = (live or {}).get("_fg") or {}
        patch.update(live_fg.get("patches", {}).get(entry["code"]) or {})   # FG entries / dispatches posted in the app
        if patch:
            # Excel coils planned by a work order posted in the app (register values are newer than the file)
            rm_rows = [dict(r, **patch[norm(r["coil"])], planned_live=True) if norm(r["coil"]) in patch else r
                       for r in rm_rows]
        fg_rows = live_fg.get("fg", {}).get(entry["code"]) or p["fg"]      # live FG sheet once the app wrote to it
        custs[entry["code"]] = dict(meta=f, entry=entry, rm=rm_rows, fg=fg_rows, has_fg=p.get("has_fg", True),
                                    scrap=p.get("scrap", []), calc_date=p.get("calc_date"))
        for w in p.get("warnings", []):
            issue("FILE_STRUCTURE", entry["code"], message=w, source=f["filename"])
        if p.get("calc_date") and p["calc_date"] != d:
            lag = (snap - date.fromisoformat(p["calc_date"])).days
            issue("STALE_FILE", entry["code"],
                  message=f"Workbook TODAY() was last calculated on {date.fromisoformat(p['calc_date']):%d.%m.%Y} "
                          f"({abs(lag)} days {'before' if lag > 0 else 'after'} snapshot). Aging values inside the file may be outdated.",
                  source=f["filename"])

    # ---------------- coil index across all customers
    index = CoilIndex()
    for code, c in custs.items():
        local = CoilIndex()
        seen: dict[str, int] = {}
        for i, r in enumerate(c["rm"]):
            index.add(r["coil"], code, i)
            local.add(r["coil"], code, i)
            k = coil_keys(r["coil"])[-1]
            if k in seen:
                issue("DUPLICATE_COIL", code, r["coil"],
                      f"Coil appears more than once in the RM sheet (rows {c['rm'][seen[k]]['row']} and {r['row']}).",
                      source="Customer RM", key=f"c:{code}:{i}")
            else:
                seen[k] = i
        c["local"] = local

    # ---------------- per-coil accumulators
    agg = defaultdict(lambda: dict(proc_wip=0.0, proc_pending=0.0, proc_disp=0.0, proc_planned=0.0,
                                   proc_lines=0, last_plan=None, fg_pending=0.0, fg_disp=0.0, fg_aged=None))

    # FG register → RM coil
    fg_links: dict[tuple[str, int], list[int]] = defaultdict(list)
    fg_hit: dict[tuple[str, int], tuple[str, int]] = {}
    fg_how: dict[tuple[str, int], tuple[str, list]] = {}
    ambiguous: dict[tuple[str, str], dict] = {}          # (customer, written name) -> rows that fit several coils

    def rm_of(ref):
        return custs[ref[0]]["rm"][ref[1]]

    def note_ambiguous(code, written, where, row, cands):
        if cands and all((x["coil"] or "").strip() == written.strip() for x in cands):
            return                      # duplicate RM rows with this very name: the name itself is right
        a = ambiguous.setdefault((code, norm(written)), dict(customer=code, written=written.strip(), fg_rows=[],
                                                              proc_rows=[], candidates=cands))
        a["fg_rows" if where == "fg" else "proc_rows"].append(row)

    for code, c in custs.items():
        c["fg_unmatched_pending"] = 0.0
        for j, fr in enumerate(c["fg"]):
            hits = c["local"].lookup(fr["coil"])
            if len(hits) > 1:
                # the name fits several RM coils (e.g. two coils with serial NG-1515): exact name first, then evidence
                best, how, cands = coilnames.choose(fr, "fg", hits, rm_of)
                fg_how[(code, j)] = (how, cands)
                if best is None:
                    note_ambiguous(code, fr["coil"], "fg", fr.get("row"), cands)
                else:
                    hits = [best]
            elif hits:
                fg_how[(code, j)] = ("exact" if norm(rm_of(hits[0])["coil"]) == norm(fr["coil"]) else "serial", [])
            if hits:
                fg_links[hits[0]].append(j)
                fg_hit[(code, j)] = hits[0]
            if not hits:
                if fr["status"] == "PENDING":
                    c["fg_unmatched_pending"] += fr["qty"]
                    issue("FG_COIL_UNMATCHED", code, fr["coil"],
                          f"FG sheet row {fr['row']} has {fr['qty']:.3f} MT pending but the coil is not in the RM sheet.",
                          actual=fr["qty"], source="Customer FG", key=f"f:{code}:{norm(fr['coil'])}")
                continue
            a = agg[hits[0]]
            if fr["status"] == "PENDING":
                a["fg_pending"] += fr["qty"]
                pd_ = _d(fr["process_date"])
                if pd_ and (a["fg_aged"] is None or pd_ < a["fg_aged"]):
                    a["fg_aged"] = pd_
            elif fr["status"] == "DISPATCHED":
                a["fg_disp"] += fr["qty"]

    # ---------------- processing rows → customer / coil
    proc_rows: list[dict] = []
    proc_links: dict[tuple[str, int], list[int]] = defaultdict(list)
    proc_by_cust = defaultdict(lambda: dict(lines=0, planned=0.0, wip=0.0, wip_lines=0, pending=0.0,
                                            pending_lines=0, disp=0.0, cancelled=0, today_planned=0.0,
                                            unmatched_lines=0, last_plan=None))
    catch_all = next((code for code, c in custs.items() if c["entry"].get("catch_all")), None)

    def resolve_name(cus: str) -> str:
        for code, c in custs.items():
            if _name_match(cus, c["entry"].get("proc_names", [])):
                return code
        for code, e in reg.items():
            if code not in custs and _name_match(cus, e.get("proc_names", [])):
                return f"MISSING:{code}"
        if catch_all:
            return catch_all
        return f"MISSING:{cus or 'UNKNOWN'}"

    if proc_meta:
        pdata = store.load_parsed(proc_meta["id"])
        records = list(pdata["records"])
        extra = ((live or {}).get("_plans") or {}).get("proc") or []
        if extra:
            # processing lines of work orders posted in the app, unless the uploaded file already has them
            have = {(norm(r["wo"]), norm(r["coil"]), norm(r["width"]), round(r["planned"], 3)) for r in records}
            records += [x for x in extra if (norm(x["wo"]), norm(x["coil"]), norm(x["width"]), round(x["planned"], 3)) not in have]
        proc_patch = ((live or {}).get("_fg") or {}).get("proc") or {}
        if proc_patch:
            # processing lines closed by an FG entry (WIP 0) or dispatched (DISPATCHED QTY) in the app
            records = [dict(r, **proc_patch[k]) if (k := (norm(r["coil"]), norm(r["width"]), round(r["planned"], 3))) in proc_patch
                       else r for r in records]
        name_cache: dict[str, str] = {}
        for r in records:
            if r["cus"] not in name_cache:
                name_cache[r["cus"]] = resolve_name(r["cus"])
            name_code = name_cache[r["cus"]]
            cands: list[tuple[str, int]] = []
            for k in coil_keys(r["coil"]):
                for ref in index.map.get(k, []):
                    if ref not in cands:
                        cands.append(ref)
            if not cands:
                cands = index.lookup(r["coil"])
            pool = [c for c in cands if c[0] == name_code] or cands
            how, why = ("exact" if pool and norm(rm_of(pool[0])["coil"]) == norm(r["coil"]) else "serial"), []
            if len(pool) > 1:
                best, how, why = coilnames.choose(r, "proc", pool, rm_of)
                if best is None:
                    note_ambiguous(pool[0][0], r["coil"], "proc", r.get("row"), why)
                pool = [best] if best is not None else pool
            pick = pool[0] if pool else None
            cust = pick[0] if pick else name_code
            pending = r["disp"] is None and r["disp_text"] is None and r["wip"] <= 0 and r["planned"] > 0
            text_status = (r["disp_text"] or "").upper()
            row = dict(r, customer=cust, matched_coil=custs[pick[0]]["rm"][pick[1]]["coil"] if pick else None,
                       pending=pending, link_how=how if pick else None, link_cands=why)
            proc_rows.append(row)
            pc = proc_by_cust[cust]
            pc["lines"] += 1
            pc["planned"] += r["planned"]
            pc["wip"] += r["wip"]
            pc["disp"] += r["disp"] or 0.0
            if r["wip"] > 0:
                pc["wip_lines"] += 1
            if pending:
                pc["pending"] += r["planned"]
                pc["pending_lines"] += 1
            if "CANCEL" in text_status or "REPLAN" in text_status:
                pc["cancelled"] += 1
            if r["date"] == d:
                pc["today_planned"] += r["planned"]
            if r["date"] and (pc["last_plan"] is None or r["date"] > pc["last_plan"]):
                pc["last_plan"] = r["date"]
            if pick:
                proc_links[pick].append(len(proc_rows) - 1)
                a = agg[pick]
                a["proc_wip"] += r["wip"]
                a["proc_disp"] += r["disp"] or 0.0
                a["proc_planned"] += r["planned"]
                a["proc_lines"] += 1
                if pending:
                    a["proc_pending"] += r["planned"]
                if r["date"] and (a["last_plan"] is None or r["date"] > a["last_plan"]):
                    a["last_plan"] = r["date"]
            else:
                pc["unmatched_lines"] += 1
                if r["wip"] > 0 and not cust.startswith("MISSING:"):
                    issue("PROC_WIP_UNMATCHED", cust, r["coil"],
                          f"Processing row {r['row']} carries {r['wip']:.3f} MT WIP but this coil is not found in the customer file.",
                          expected=0.0, actual=r["wip"], source="Processing", key=f"p:{norm(r['coil'])}")
        # customers present in processing with WIP but no file
        for code, pc in proc_by_cust.items():
            if code.startswith("MISSING:") and pc["wip"] > QTY_TOL:
                issue("MISSING_CUSTOMER_FILE", code.split(":", 1)[1], None,
                      f"Processing file has {pc['wip']:.3f} MT WIP ({pc['wip_lines']} lines) for this customer but no customer file was uploaded for {snap:%d.%m.%Y}.",
                      actual=pc["wip"], source="Processing")
    else:
        issue("NO_PROCESSING_FILE", None, None,
              f"No JOB WORK PROCESSING file uploaded for {snap:%d.%m.%Y}. WIP / FG / dispatch comparison against processing is disabled.")

    has_proc = proc_meta is not None

    def fg_process(code: str, j: int, fr: dict) -> tuple[str, str]:
        """Processing condition of an FG packet: the FG sheet's own PROCESS / PACKING CONDITION column, else the
        PROCESSING CONDITION of the coil's processing line (same width first, then the latest plan)."""
        own = (fr.get("process") or fr.get("packing") or "").strip()
        if own:
            return own, "fg"
        hit = fg_hit.get((code, j))
        lines = [proc_rows[i] for i in proc_links.get(hit, [])] if hit else []
        lines = [x for x in lines if (x.get("condition") or "").strip()]
        if not lines:
            return "", ""
        w = norm(fr.get("width"))
        same = [x for x in lines if norm(x.get("width")) == w] or lines
        best = max(same, key=lambda x: x.get("date") or "")
        return best["condition"].strip(), "processing"

    # ---------------- per-customer KPIs & coil validation
    customers_out, details = [], {}
    for code, c in custs.items():
        k = dict(coils=0, open_coils=0, received=0.0, disp=0.0, rm=0.0, wip=0.0, fg=0.0, scrap=0.0,
                 scrap_closed=0.0, net_closed=0.0, rm_coils=0, wip_coils=0, fg_coils=0)
        rm_aging = defaultdict(float)
        coil_rows = []
        flags_by_idx = defaultdict(list)
        n_before = len(issues)

        for i, r in enumerate(c["rm"]):
            a = agg[(code, i)]
            k["coils"] += 1
            k["received"] += r["net"]
            k["disp"] += r["disp"]
            k["rm"] += r["rm"]
            k["wip"] += r["wip"]
            k["fg"] += r["fg"]
            k["scrap"] += r["scrap"]
            stock = r["rm"] + r["wip"] + r["fg"]
            is_open = stock > 0.0005
            k["open_coils"] += is_open
            k["rm_coils"] += r["rm"] > 0.0005
            k["wip_coils"] += r["wip"] > 0.0005
            k["fg_coils"] += r["fg"] > 0.0005
            if not is_open:
                k["scrap_closed"] += r["scrap"]
                k["net_closed"] += r["net"]
            rd = _d(r["recv_date"])
            age = max(0, (snap - rd).days) if rd else None
            if r["rm"] > 0.0005 and age is not None:
                rm_aging[_bucket(age)] += r["rm"]

            def flag(rule, *args, **kw):
                issue(rule, code, r["coil"], *args, key=f"c:{code}:{i}", **kw)
                flags_by_idx[i].append(rule)

            # 1. WIP vs processing (coil level)
            if has_proc and abs(r["wip"] - a["proc_wip"]) > QTY_TOL:
                flag("WIP_MISMATCH",
                     f"Customer RM sheet WIP {r['wip']:.3f} MT vs processing file WIP {a['proc_wip']:.3f} MT.",
                     expected=r["wip"], actual=a["proc_wip"], source="Customer RM ↔ Processing")
            # 2. RM-sheet FG vs FG-register pending
            if c["has_fg"] and abs(r["fg"] - a["fg_pending"]) > QTY_TOL:
                flag("FG_LEDGER_MISMATCH",
                     f"RM sheet 'Available Qty FG' = {r['fg']:.3f} MT but FG sheet shows {a['fg_pending']:.3f} MT without dispatch date.",
                     expected=r["fg"], actual=a["fg_pending"], source="Customer RM ↔ Customer FG")
            # 3. processing dispatch sync
            if has_proc:
                if a["proc_pending"] > QTY_TOL and r["fg"] <= QTY_TOL and r["wip"] <= QTY_TOL and a["fg_pending"] <= QTY_TOL:
                    flag("PROC_DISPATCH_NOT_UPDATED",
                         f"Processing file has {a['proc_pending']:.3f} MT processed with blank DISPATCHED QTY, "
                         f"but the customer file shows no FG/WIP for this coil.",
                         expected=0.0, actual=a["proc_pending"], source="Processing ↔ Customer")
                elif r["fg"] > QTY_TOL and a["proc_pending"] <= QTY_TOL:
                    flag("FG_NOT_IN_PROCESSING",
                         f"Customer file holds {r['fg']:.3f} MT FG but the processing file has no undispatched line for this coil.",
                         expected=r["fg"], actual=a["proc_pending"], source="Customer ↔ Processing")
            # 4. ledger arithmetic
            bal = r["net"] - (r["disp"] + r["rm"] + r["wip"] + r["fg"] + r["scrap"])
            if abs(bal) > QTY_TOL:
                flag("BALANCE_BREAK",
                     f"Net {r['net']:.3f} ≠ Dispatched + RM + WIP + FG + Scrap (difference {bal:.3f} MT).",
                     expected=r["net"], actual=r["net"] - bal, source="Customer RM")
            if min(r["disp"], r["rm"], r["wip"], r["fg"]) < -0.0005:
                flag("NEGATIVE_VALUE", "One of Dispatched / RM / WIP / FG is negative.", source="Customer RM")
            if r["net"] > 0 and r["scrap"] < 0 and (-r["scrap"] / r["net"] * 100) > WEIGHT_GAIN_WARN_PCT:
                flag("WEIGHT_GAIN",
                     f"Output exceeds input by {-r['scrap']:.3f} MT ({-r['scrap'] / r['net'] * 100:.1f}%).",
                     expected=r["net"], actual=r["net"] - r["scrap"], source="Customer RM")
            if not is_open and r["net"] > 0 and r["scrap"] / r["net"] * 100 > HIGH_SCRAP_PCT:
                flag("HIGH_SCRAP", f"Scrap {r['scrap']:.3f} MT = {r['scrap'] / r['net'] * 100:.1f}% of input.",
                     source="Customer RM")
            if r["rm"] > QTY_TOL and age is not None and age > RM_AGING_WARN_DAYS:
                flag("RM_AGING", f"{r['rm']:.3f} MT RM unprocessed for {age} days (received {rd:%d.%m.%Y}).",
                     source="Customer RM")
            if a["fg_pending"] > QTY_TOL and a["fg_aged"] and (snap - a["fg_aged"]).days > FG_AGING_WARN_DAYS:
                flag("FG_AGING", f"{a['fg_pending']:.3f} MT FG waiting since {a['fg_aged']:%d.%m.%Y} "
                                 f"({(snap - a['fg_aged']).days} days).", source="Customer FG")

            # 5. coil name: FG sheet / processing file must write the RM-sheet name exactly
            master = (r["coil"] or "").strip()
            fg_w = [c["fg"][j]["coil"] for j in fg_links.get((code, i), [])
                    if (c["fg"][j]["coil"] or "").strip() != master and fg_how.get((code, j), ("",))[0] != "ambiguous"]
            pr_w = [proc_rows[x]["coil"] for x in proc_links.get((code, i), [])
                    if (proc_rows[x]["coil"] or "").strip() != master and proc_rows[x].get("link_how") != "ambiguous"
                    and proc_rows[x].get("row")]
            if fg_w or pr_w:
                def _names(ws):
                    cnt = defaultdict(int)
                    for w in ws:
                        cnt[" ".join(w.split())] += 1
                    return ", ".join(f"'{k}'" + (f" ×{v}" if v > 1 else "") for k, v in list(cnt.items())[:3])
                parts = ([f"FG sheet writes {_names(fg_w)}"] if fg_w else []) + \
                        ([f"processing file writes {_names(pr_w)}"] if pr_w else [])
                flag("COIL_NAME_MISMATCH", f"RM sheet name is '{master}' but the " + " and the ".join(parts)
                     + ". The RM-sheet name is the correct one — use 'Fix coil names' to write it in FG and processing.", source="Customer RM ↔ FG / Processing")

            coil_rows.append(dict(
                idx=i, coil=r["coil"], sub=r.get("sub") or None, recv_date=r["recv_date"], age=age,
                grade=r["grade"], thick=r["thick"], width=r["width"], net=r3(r["net"]), disp=r3(r["disp"]),
                rm=r3(r["rm"]), wip=r3(r["wip"]), fg=r3(r["fg"]), scrap=r3(r["scrap"]),
                scrap_pct=round(r["scrap"] / r["net"] * 100, 2) if r["net"] else 0.0,
                status="OPEN" if is_open else "CLOSED", fg_sheet_pending=r3(a["fg_pending"]),
                proc_wip=r3(a["proc_wip"]), proc_pending=r3(a["proc_pending"]), proc_disp=r3(a["proc_disp"]),
                proc_lines=a["proc_lines"], last_plan=a["last_plan"], remarks=r["remarks"], flags=[],
                live=bool(r.get("live")), entry_id=r.get("entry_id"),
            ))
        for i, fl in flags_by_idx.items():
            coil_rows[i]["flags"] = sorted(set(fl), key=lambda x: SEVERITY_ORDER[RULES[x][0]])

        fg_pending_sheet = sum(fr["qty"] for fr in c["fg"] if fr["status"] == "PENDING")
        fg_disp_sheet = sum(fr["qty"] for fr in c["fg"] if fr["status"] == "DISPATCHED")
        fg_aging = defaultdict(float)
        for fr in c["fg"]:
            if fr["status"] == "PENDING" and fr["process_date"]:
                fg_aging[_bucket((snap - _d(fr["process_date"])).days)] += fr["qty"]
        pc = proc_by_cust.get(code)
        proc = None
        if has_proc:
            pc = pc or proc_by_cust[code]
            proc = dict(lines=pc["lines"], planned=r3(pc["planned"]), wip=r3(pc["wip"]), wip_lines=pc["wip_lines"],
                        pending=r3(pc["pending"]), pending_lines=pc["pending_lines"], disp=r3(pc["disp"]),
                        cancelled=pc["cancelled"], today_planned=r3(pc["today_planned"]),
                        unmatched_lines=pc["unmatched_lines"], last_plan=pc["last_plan"])

        def cmp_row(metric, cust_v, other_v, other_label, hard=True, fg_sheet=None, note="", lower_ok=False,
                    processing=_SAME):
            var = None if other_v is None else r3(other_v - cust_v)
            if other_v is None:
                status = "n/a"
            elif abs(var) <= QTY_TOL:
                status = "match"
            elif lower_ok and var < 0:
                status = "expected"
            else:
                status = "mismatch" if hard else "review"
            proc_v = other_v if processing is _SAME else processing
            return dict(metric=metric, customer=r3(cust_v), fg_sheet=None if fg_sheet is None else r3(fg_sheet),
                        processing=None if proc_v is None else r3(proc_v), variance=var, status=status,
                        basis=other_label, note=note)

        compare = [
            cmp_row("WIP", k["wip"], proc["wip"] if proc else None, "Processing WIP",
                    note="Customer RM-sheet WIP vs sum of processing WIP column."),
            cmp_row("FG (pending dispatch)", k["fg"], fg_pending_sheet if c["has_fg"] else None, "Customer FG sheet",
                    fg_sheet=fg_pending_sheet if c["has_fg"] else None, processing=None,
                    note="RM-sheet FG vs FG-sheet rows without dispatch date."),
            cmp_row("FG vs processing", k["fg"], proc["pending"] if proc else None, "Processing undispatched",
                    hard=False, note="Processing lines with WIP = 0 and blank DISPATCHED QTY (depends on processing-file hygiene)."),
            cmp_row("Dispatched", k["disp"], proc["disp"] if proc else None, "Processing dispatched", hard=False,
                    lower_ok=True,
                    fg_sheet=fg_disp_sheet if c["has_fg"] else None,
                    note="Processing does not record direct coil dispatches / transfers, so a gap is expected."),
        ]

        mine = issues[n_before:] + [x for x in issues[:n_before] if x["customer"] == code]
        counts = {s: sum(1 for x in mine if x["severity"] == s) for s in SEVERITY_ORDER}
        status = "critical" if counts["critical"] else "warning" if counts["warning"] else "ok"
        scrap_pct = (k["scrap_closed"] / k["net_closed"] * 100) if k["net_closed"] else 0.0
        kpi = dict(coils=k["coils"], open_coils=k["open_coils"], received=r3(k["received"]), disp=r3(k["disp"]),
                   rm=r3(k["rm"]), wip=r3(k["wip"]), fg=r3(k["fg"]), scrap=r3(k["scrap"]),
                   stock=r3(k["rm"] + k["wip"] + k["fg"]), rm_coils=k["rm_coils"], wip_coils=k["wip_coils"],
                   fg_coils=k["fg_coils"], scrap_pct=round(scrap_pct, 2), yield_pct=round(100 - scrap_pct, 2),
                   fg_sheet_pending=r3(fg_pending_sheet), fg_sheet_disp=r3(fg_disp_sheet),
                   scrap_dispatched=r3(sum(s["qty"] for s in c["scrap"])))
        customers_out.append(dict(code=code, name=c["entry"]["name"], file=c["meta"]["filename"],
                                  file_id=c["meta"]["id"], calc_date=c["calc_date"], kpi=kpi, proc=proc,
                                  compare=compare, issues=counts, status=status))

        # sub-customer breakdown (market ledger)
        subs = None
        if any(r.get("sub") for r in c["rm"]):
            sb = defaultdict(lambda: dict(coils=0, received=0.0, disp=0.0, rm=0.0, wip=0.0, fg=0.0, scrap=0.0))
            for r in c["rm"]:
                s = sb[r.get("sub") or "—"]
                s["coils"] += 1
                for f in ("disp", "rm", "wip", "fg", "scrap"):
                    s[f] += r[f]
                s["received"] += r["net"]
            subs = sorted(({"name": n, **{kk: (r3(v) if isinstance(v, float) else v) for kk, v in s.items()},
                            "stock": r3(s["rm"] + s["wip"] + s["fg"])} for n, s in sb.items()),
                          key=lambda x: (-x["stock"], -x["received"]))

        months = _month_keys(snap)
        disp_m = defaultdict(float)
        for fr in c["fg"]:
            if fr["status"] == "DISPATCHED" and fr["dispatch_date"]:
                disp_m[fr["dispatch_date"][:7]] += fr["qty"]
        recv_m = defaultdict(float)
        for r in c["rm"]:
            if r["recv_date"]:
                recv_m[r["recv_date"][:7]] += r["net"]
        details[code] = dict(
            coils=coil_rows,
            rm_aging=[dict(bucket=b[2], qty=r3(rm_aging.get(b[2], 0.0))) for b in AGING_BUCKETS],
            fg_aging=[dict(bucket=b[2], qty=r3(fg_aging.get(b[2], 0.0))) for b in AGING_BUCKETS],
            trend=[dict(month=m, dispatched=r3(disp_m.get(m, 0.0)), received=r3(recv_m.get(m, 0.0))) for m in months],
            subcustomers=subs,
            wip_lines=[_proc_view(x) for x in proc_rows if x["customer"] == code and x["wip"] > 0],
            fg_pending=[dict(coil=fr["coil"], process_date=fr["process_date"], grade=fr["grade"], thick=fr["thick"],
                             width=fr["width"], length=fr["length"], nos=fr["nos"], qty=r3(fr["qty"]),
                             age=(snap - _d(fr["process_date"])).days if fr["process_date"] else None,
                             process=(pp := fg_process(code, j, fr))[0], process_src=pp[1])
                        for j, fr in enumerate(c["fg"]) if fr["status"] == "PENDING"],
        )

    for a in ambiguous.values():
        where = ([f"{len(a['fg_rows'])} FG row(s)"] if a["fg_rows"] else []) + \
                ([f"{len(a['proc_rows'])} processing row(s)"] if a["proc_rows"] else [])
        issue("COIL_NAME_AMBIGUOUS", a["customer"], a["written"],
              f"'{a['written']}' ({' and '.join(where)}) fits {len(a['candidates'])} RM coils: "
              + ", ".join(x["coil"] for x in a["candidates"][:4])
              + ". The evidence (dates, weight, size) does not single one out — correct these rows by hand.",
              source="Customer RM ↔ FG / Processing", key=f"n:{a['customer']}:{norm(a['written'])}")

    customers_out.sort(key=lambda x: -x["kpi"]["received"])

    # ---------------- processing overview
    processing = None
    if has_proc:
        by_c = []
        for code, pc in sorted(proc_by_cust.items(), key=lambda kv: -kv[1]["wip"]):
            missing = code.startswith("MISSING:")
            nm = code.split(":", 1)[1] if missing else custs[code]["entry"]["name"]
            by_c.append(dict(code=code, name=nm, has_file=not missing, lines=pc["lines"], planned=r3(pc["planned"]),
                             wip=r3(pc["wip"]), wip_lines=pc["wip_lines"], pending=r3(pc["pending"]),
                             pending_lines=pc["pending_lines"], disp=r3(pc["disp"]), today_planned=r3(pc["today_planned"]),
                             last_plan=pc["last_plan"]))
        months = _month_keys(snap)
        pm = defaultdict(float)
        for x in proc_rows:
            if x["date"]:
                pm[x["date"][:7]] += x["planned"]
        status_counts = defaultdict(int)
        for x in proc_rows:
            status_counts[line_status(x)] += 1
        processing = dict(
            file=proc_meta["filename"], file_id=proc_meta["id"], stats=proc_meta.get("stats"),
            total_lines=len(proc_rows), wip=r3(sum(x["wip"] for x in proc_rows)),
            wip_lines=sum(1 for x in proc_rows if x["wip"] > 0),
            wip_coils=len({x["coil"] for x in proc_rows if x["wip"] > 0}),
            pending=r3(sum(x["planned"] for x in proc_rows if x["pending"])),
            today_planned=r3(sum(x["planned"] for x in proc_rows if x["date"] == d)),
            today_lines=sum(1 for x in proc_rows if x["date"] == d),
            by_customer=by_c,
            trend=[dict(month=m, planned=r3(pm.get(m, 0.0))) for m in months],
            status_counts=[dict(status=s, lines=n) for s, n in sorted(status_counts.items(), key=lambda kv: -kv[1])],
            wip_list=[_proc_view(x) for x in proc_rows if x["wip"] > 0],
            recent=[_proc_view(x) for x in sorted(proc_rows, key=lambda x: (x["date"] or "", x["row"]), reverse=True)[:150]],
        )

    # ---------------- totals
    tk = lambda f: r3(sum(c["kpi"][f] for c in customers_out))  # noqa: E731
    totals = dict(customers=len(customers_out), coils=sum(c["kpi"]["coils"] for c in customers_out),
                  open_coils=sum(c["kpi"]["open_coils"] for c in customers_out),
                  received=tk("received"), disp=tk("disp"), rm=tk("rm"), wip=tk("wip"), fg=tk("fg"),
                  scrap=tk("scrap"), stock=tk("stock"),
                  proc_wip=processing["wip"] if processing else None,
                  proc_pending=processing["pending"] if processing else None)
    wip_matched = sum(1 for c in customers_out if c["compare"][0]["status"] == "match")
    fg_matched = sum(1 for c in customers_out if c["compare"][1]["status"] in ("match", "n/a"))
    counts = {s: sum(1 for x in issues if x["severity"] == s) for s in SEVERITY_ORDER}
    checked = sum(c["kpi"]["coils"] for c in customers_out)
    flagged = len({(x["customer"], x["coil"]) for x in issues if x["coil"] and x["severity"] == "critical"})
    health = dict(issues=counts, wip_matched=wip_matched, fg_matched=fg_matched, customers=len(customers_out),
                  coil_accuracy=round((1 - flagged / checked) * 100, 2) if checked else None,
                  critical_coils=flagged)

    months = _month_keys(snap)
    disp_trend = []
    for m in months:
        row = {"month": m}
        for code, c in custs.items():
            row[code] = r3(sum(fr["qty"] for fr in c["fg"] if fr["status"] == "DISPATCHED"
                               and (fr["dispatch_date"] or "").startswith(m)))
        disp_trend.append(row)

    issues.sort(key=lambda x: (SEVERITY_ORDER[x["severity"]], x["customer"] or "", x["code"], x["coil"] or ""))
    return dict(
        date=d, generated_at=datetime.now().isoformat(timespec="seconds"), has_processing=has_proc,
        files=files, totals=totals, health=health, customers=customers_out, details=details,
        processing=processing, issues=issues, dispatch_trend=disp_trend,
        rules=[dict(code=k, severity=v[0], title=v[1]) for k, v in RULES.items()],
        missing_customers=[c["code"].split(":", 1)[1] for c in (processing or {}).get("by_customer", []) if not c["has_file"]],
        _coil=dict(custs=custs, fg_links=fg_links, proc_links=proc_links, proc_rows=proc_rows, fg_how=fg_how,
                   ambiguous=list(ambiguous.values()),
                   proc_file=proc_meta["filename"] if proc_meta else None),
    )


def line_status(x: dict) -> str:
    t = (x["disp_text"] or "").upper()
    return ("WIP" if x["wip"] > 0 else "Dispatched" if x["disp"] is not None and x["disp"] > 0
            else "Cancelled / Replan" if ("CANCEL" in t or "REPLAN" in t) else "Other status" if t
            else "Processed – not dispatched" if x["pending"] else "Zero / blank")


def _proc_view(x: dict) -> dict:
    return dict(row=x["row"], date=x["date"], coil=x["coil"], matched_coil=x["matched_coil"], cus=x["cus"],
                customer=x["customer"], grade=x["grade"], thick=x["thick"], width=x["width"], length=x["length"],
                input=r3(x["input"]), planned=r3(x["planned"]), wip=r3(x["wip"]),
                disp=None if x["disp"] is None else r3(x["disp"]), disp_text=x["disp_text"],
                condition=x["condition"], wo=x["wo"] or x["cust_wo"], pending=x["pending"])
