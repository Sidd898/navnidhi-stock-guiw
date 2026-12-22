"""Universal coil search & coil deep-view.

Every coil number in the snapshot (customer RM ledgers, plus processing / FG lines that do not link to any
customer coil) is parsed into a Navnidhi coil id (``L-478``, ``N-4654``, ``BH-63`` …) and a mill batch.
Free-form queries such as ``l478``, ``ng 456``, ``N4654``, ``478``, ``XY2607`` or a challan number are
normalised and matched against that index with a relevance score.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date

from .coils import parse_coil
from .config import QTY_TOL
from .engine import SEVERITY_ORDER, _proc_view, line_status
from .utils import norm, r3

_STRUCT = re.compile(r"^([A-Z][A-Z ]{0,24}?)[\s\-_./#:]*0*(\d{1,5})(?:[\s\-_./]*([A-Z]))?$")
_NUMBER = re.compile(r"^0*(\d{1,6})$")
_GENERIC_WORDS = {"WORK", "JOB", "JOBWORK", "MANUFACTURING", "STAINLESS", "ONE", "METAL", "STEEL", "STOCK", "MARKET",
                  "NAVNIDHI", "PVT", "LTD"}


# --------------------------------------------------------------------------- index
def _index(snap: dict) -> dict:
    if "_search" in snap:
        return snap["_search"]
    cx = snap["_coil"]
    custs, details = cx["custs"], snap["details"]
    worst: dict[str, str] = {}
    for x in snap["issues"]:
        k = x.get("coil_key")
        if k and (k not in worst or SEVERITY_ORDER[x["severity"]] < SEVERITY_ORDER[worst[k]]):
            worst[k] = x["severity"]

    entries: list[dict] = []
    prefix_count: dict[str, Counter] = defaultdict(Counter)
    for code, c in custs.items():
        for i, r in enumerate(c["rm"]):
            pc = parse_coil(r["coil"])
            row = details[code]["coils"][i]
            key = f"c:{code}:{i}"
            if pc["prefix"]:
                prefix_count[code][pc["prefix"]] += 1
            entries.append(dict(
                pc, key=key, kind="coil", customer=code, customer_name=c["entry"]["name"], coil=r["coil"],
                extra=[x for x in (norm(r.get("mother")), norm(r.get("challan"))) if len(x) >= 4],
                status=row["status"], stock=r3(row["rm"] + row["wip"] + row["fg"]), net=row["net"],
                disp=row["disp"], rm=row["rm"], wip=row["wip"], fg=row["fg"], scrap=row["scrap"],
                recv_date=row["recv_date"], sub=row["sub"], grade=row["grade"],
                size=_size(row["thick"], row["width"]), flags=len(row["flags"]), severity=worst.get(key),
            ))

    # processing lines that do not link to a customer coil
    orphan_proc: dict[str, list[dict]] = defaultdict(list)
    for x in cx["proc_rows"]:
        if not x["matched_coil"] and x["coil"]:
            orphan_proc[norm(x["coil"])].append(x)
    for n, rows in orphan_proc.items():
        key = f"p:{n}"
        cust = rows[0]["customer"]
        missing = cust.startswith("MISSING:")
        entries.append(dict(
            parse_coil(rows[0]["coil"]), key=key, kind="processing",
            customer=None if missing else cust,
            customer_name=(cust.split(":", 1)[1].title() if missing else custs[cust]["entry"]["name"]),
            coil=rows[0]["coil"], extra=[], status="PROCESSING ONLY", stock=r3(sum(r["wip"] for r in rows)),
            net=r3(max(r["input"] for r in rows)), disp=r3(sum(r["disp"] or 0 for r in rows)), rm=None,
            wip=r3(sum(r["wip"] for r in rows)), fg=None, scrap=None,
            recv_date=min((r["date"] for r in rows if r["date"]), default=None), sub=rows[0]["cus"],
            grade=rows[0]["grade"], size=_size(rows[0]["thick"], rows[0]["width"]), flags=0,
            severity=worst.get(key), lines=len(rows),
        ))

    # FG rows that do not link to an RM coil
    for code, c in custs.items():
        linked = {j for (cc, _), js in cx["fg_links"].items() if cc == code for j in js}
        groups: dict[str, list[dict]] = defaultdict(list)
        for j, fr in enumerate(c["fg"]):
            if j not in linked:
                groups[norm(fr["coil"])].append(fr)
        for n, rows in groups.items():
            key = f"f:{code}:{n}"
            pend = sum(r["qty"] for r in rows if r["status"] == "PENDING")
            entries.append(dict(
                parse_coil(rows[0]["coil"]), key=key, kind="fg", customer=code,
                customer_name=c["entry"]["name"], coil=rows[0]["coil"], extra=[], status="FG ONLY",
                stock=r3(pend), net=None, disp=r3(sum(r["qty"] for r in rows if r["status"] == "DISPATCHED")),
                rm=None, wip=None, fg=r3(pend), scrap=None,
                recv_date=min((r["process_date"] for r in rows if r["process_date"]), default=None), sub=None,
                grade=rows[0]["grade"], size=_size(rows[0]["thick"], rows[0]["width"]), flags=0,
                severity=worst.get(key), lines=len(rows),
            ))

    # customer name / code → dominant coil prefix ('LLABDHI 478' → L-478)
    alias: dict[str, set[str]] = defaultdict(set)
    for code, cnt in prefix_count.items():
        top = cnt.most_common(1)[0][0]
        e = custs[code]["entry"]
        for word in {code, *code.split(), *e["name"].upper().split(), *[a.upper() for a in e.get("aliases", [])]}:
            w = norm(word)
            if len(w) >= 2 and w not in _GENERIC_WORDS:
                alias[w].add(top)
    by_key = {e["key"]: e for e in entries}
    snap["_search"] = dict(entries=entries, alias=alias, by_key=by_key,
                           prefixes={e["prefix"] for e in entries if e["prefix"]})
    return snap["_search"]


def _size(t, w) -> str | None:
    t, w = (t or "").strip(), (w or "").strip()
    return f"{t} × {w}" if t and w else (t or w or None)


# --------------------------------------------------------------------------- query
def parse_query(q: str) -> dict:
    qs = re.sub(r"\s+", " ", (q or "").upper()).strip()
    out = dict(raw=q, normalized=norm(qs), prefix=None, num=None, suffix=None, kind="text")
    m = _STRUCT.match(qs)
    if m:
        out.update(prefix=m.group(1).strip(), num=int(m.group(2)), suffix=m.group(3) or "", kind="id")
    else:
        m = _NUMBER.match(qs)
        if m:
            out.update(num=int(m.group(1)), kind="number")
    if out["kind"] == "id":
        out["canonical"] = f"{out['prefix']}-{out['num']}" + (f"-{out['suffix']}" if out["suffix"] else "")
    elif out["kind"] == "number":
        out["canonical"] = f"*-{out['num']}"
    else:
        out["canonical"] = out["normalized"]
    return out


def _score(e: dict, pq: dict, prefixes: set[str]) -> tuple[int, str]:
    best, why = 0, ""

    def take(sc, reason):
        nonlocal best, why
        if sc > best:
            best, why = sc, reason

    if pq["kind"] == "id":
        for n_i, (p, n, sfx) in enumerate(e["ids"]):
            if p not in prefixes:
                continue
            primary = (p, n, sfx) == (e["prefix"], e["num"], e["suffix"])
            alias_pen = 0 if p == pq["prefix"] else 4
            if n == pq["num"]:
                if pq["suffix"] and pq["suffix"] != sfx:
                    continue
                sc = 100 if pq["suffix"] == sfx else 94
                take(sc - alias_pen - (0 if primary else 18), "Coil ID" if primary else "Linked coil ID")
            elif primary and not pq["suffix"] and str(n).startswith(str(pq["num"])):
                take(58 - min(len(str(n)) - len(str(pq["num"])), 4) * 3 - alias_pen, "ID starts with")
    elif pq["kind"] == "number":
        for p, n, sfx in e["ids"]:
            if n == pq["num"]:
                primary = (p, n, sfx) == (e["prefix"], e["num"], e["suffix"])
                take(76 if primary else 62, "Coil number")
    qn = pq["normalized"]
    if len(qn) >= 3:
        if qn == e["norm"]:
            take(100, "Exact coil number")
        elif e["batch_norm"] and qn == e["batch_norm"]:
            take(92, "Exact batch no.")
        elif e["batch_norm"] and e["batch_norm"].startswith(qn):
            take(64, "Batch starts with")
        elif qn in e["norm"]:
            take(52, "Contains")
        elif any(qn in x for x in e["extra"]):
            take(36, "Mother coil / challan")
    return best, why


def search(snap: dict, q: str, limit: int = 20, customer: str | None = None, status: str | None = None) -> dict:
    idx = _index(snap)
    pq = parse_query(q)
    if pq["kind"] == "text" and len(pq["normalized"]) < 2:
        return dict(query=pq, total=0, facets=[], results=[])
    prefixes: set[str] = set()
    if pq["kind"] == "id" and pq["prefix"] not in idx["prefixes"] and not idx["alias"].get(norm(pq["prefix"])):
        # 'XY2607' looks like PREFIX+NUMBER but no coil series uses that prefix → treat as batch text
        pq.update(kind="text", canonical=pq["normalized"], prefix=None, num=None, suffix=None)
    if pq["kind"] == "id":
        prefixes = {pq["prefix"]} | idx["alias"].get(norm(pq["prefix"]), set())
        pq["aliases"] = sorted(prefixes - {pq["prefix"]})
    hits = []
    for e in idx["entries"]:
        sc, why = _score(e, pq, prefixes)
        if sc <= 0:
            continue
        hits.append((sc, why, e))
    facets = Counter((e["customer"], e["customer_name"]) for _, _, e in hits)
    if customer:
        hits = [h for h in hits if h[2]["customer"] == customer]
    if status == "open":
        hits = [h for h in hits if (h[2]["stock"] or 0) > 0.0005]
    elif status == "closed":
        hits = [h for h in hits if h[2]["kind"] == "coil" and h[2]["status"] == "CLOSED"]
    elif status == "flagged":
        hits = [h for h in hits if h[2]["severity"]]
    hits.sort(key=lambda h: (-h[0], h[2]["kind"] != "coil", -(h[2]["stock"] or 0) > 0,
                             h[2]["customer_name"], h[2]["num"] or 0, h[2]["coil"]))
    results = [dict(score=sc, reason=why, **_public(e)) for sc, why, e in hits[:limit]]
    return dict(query=pq, total=len(hits), results=results,
                facets=[dict(code=c, name=n, count=k) for (c, n), k in facets.most_common()])


def _public(e: dict) -> dict:
    keep = ("key", "kind", "customer", "customer_name", "coil", "id", "batch", "display", "status", "stock", "net",
            "disp", "rm", "wip", "fg", "scrap", "recv_date", "sub", "grade", "size", "flags", "severity", "lines")
    return {k: e.get(k) for k in keep}


# --------------------------------------------------------------------------- deep view
def _fg_view(fr: dict, snap_d: date) -> dict:
    age = None
    if fr["status"] == "PENDING" and fr["process_date"]:
        age = (snap_d - date.fromisoformat(fr["process_date"])).days
    return dict(row=fr["row"], coil=fr["coil"], process_date=fr["process_date"], grade=fr["grade"],
                size=_size(fr["thick"], fr["width"]), length=fr["length"], nos=fr["nos"], qty=r3(fr["qty"]),
                status=fr["status"], dispatch_date=fr["dispatch_date"], dispatch_text=fr["dispatch_text"],
                invoice=fr.get("invoice"), age=age)


def _line_view(x: dict) -> dict:
    return dict(_proc_view(x), status=line_status(x), remarks=x.get("remarks"), cust_wo=x.get("cust_wo"))


def _timeline(recv: tuple | None, fg_rows: list[dict], lines: list[dict]) -> list[dict]:
    ev = []
    if recv and recv[0]:
        ev.append(dict(date=recv[0], type="received", title="Coil received", qty=recv[1], detail=recv[2]))
    for x in lines:
        if x["date"]:
            ev.append(dict(date=x["date"], type="plan", title=f"Planned · {x['status']}", qty=x["planned"],
                           detail=" · ".join(v for v in (x["condition"], x["wo"]) if v)))
    prod, disp = defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0, set()])
    for f in fg_rows:
        if f["process_date"]:
            prod[f["process_date"]][0] += f["qty"]
            prod[f["process_date"]][1] += 1
        if f["dispatch_date"]:
            d = disp[f["dispatch_date"]]
            d[0] += f["qty"]
            d[1] += 1
            if f["invoice"]:
                d[2].add(f["invoice"])
    for d, (q, n) in prod.items():
        ev.append(dict(date=d, type="fg", title="FG produced", qty=r3(q), detail=f"{n} FG row{'s' * (n > 1)}"))
    for d, (q, n, inv) in disp.items():
        ev.append(dict(date=d, type="dispatch", title="Dispatched", qty=r3(q),
                       detail=(f"Invoice {', '.join(sorted(inv))}" if inv else f"{n} FG row{'s' * (n > 1)}")))
    order = dict(received=0, plan=1, fg=2, dispatch=3)
    ev.sort(key=lambda e: (e["date"], order[e["type"]]))
    return ev


def _check(label, cust_v, other_v, other_label, note, hard=True, lower_ok=False, third=None):
    if other_v is None:
        return dict(label=label, customer=r3(cust_v) if cust_v is not None else None, other=None,
                    other_label=other_label, variance=None, status="n/a", note=note, third=third)
    var = r3(other_v - cust_v)
    status = ("match" if abs(var) <= QTY_TOL else "expected" if lower_ok and var < 0
              else "mismatch" if hard else "review")
    return dict(label=label, customer=r3(cust_v), other=r3(other_v), other_label=other_label, variance=var,
                status=status, note=note, third=third)


def coil_detail(snap: dict, key: str) -> dict | None:
    idx = _index(snap)
    e = idx["by_key"].get(key)
    if not e:
        return None
    cx = snap["_coil"]
    custs, snap_d = cx["custs"], date.fromisoformat(snap["date"])
    has_proc = snap["has_processing"]
    issues = [x for x in snap["issues"] if x.get("coil_key") == key]
    out = dict(key=key, kind=e["kind"], date=snap["date"], coil=e["coil"],
               identity=dict(id=e["id"], batch=e["batch"], display=e["display"],
                             ids=[f"{p}-{n}" + (f"-{s}" if s else "") for p, n, s in e["ids"]]),
               customer=None, status=e["status"], summary=None, ledger=None, checks=[], fg_rows=[], proc_lines=[],
               issues=issues, timeline=[], related=[],
               sources=dict(customer_file=None, processing_file=cx["proc_file"]))

    if e["kind"] == "coil":
        _, code, i = key.split(":", 2)
        i = int(i)
        c = custs[code]
        r = c["rm"][i]
        row = snap["details"][code]["coils"][i]
        fg_rows = [_fg_view(c["fg"][j], snap_d) for j in cx["fg_links"].get((code, i), [])]
        lines = [_line_view(cx["proc_rows"][k]) for k in cx["proc_links"].get((code, i), [])]
        fg_pend = sum(f["qty"] for f in fg_rows if f["status"] == "PENDING")
        fg_disp = sum(f["qty"] for f in fg_rows if f["status"] == "DISPATCHED")
        proc_wip = sum(x["wip"] for x in lines)
        proc_pend = sum(x["planned"] for x in lines if x["pending"])
        proc_disp = sum(x["disp"] or 0 for x in lines)
        bal = r["net"] - (r["disp"] + r["rm"] + r["wip"] + r["fg"] + r["scrap"])
        out.update(
            customer=dict(code=code, name=c["entry"]["name"], file=c["meta"]["filename"], file_id=c["meta"]["id"]),
            summary=row,
            ledger=dict(sheet_row=r["row"], recv_date=r["recv_date"], age=row["age"], grade=r["grade"],
                        thick=r["thick"], width=r["width"], length=r["length"], challan=r.get("challan") or None,
                        mother=r.get("mother") or None, point=r.get("point") or None, sub=r.get("sub") or None,
                        remarks=r["remarks"] or None, balance_diff=r3(bal), last_plan=row["last_plan"]),
            checks=[
                _check("WIP", r["wip"], proc_wip if has_proc else None, "Processing WIP",
                       "Customer RM-sheet WIP vs sum of WIP on this coil's processing lines."),
                _check("FG pending", r["fg"], fg_pend if c["has_fg"] else None, "FG sheet (no dispatch date)",
                       "RM-sheet 'Available Qty FG' vs FG-sheet rows without dispatch date."),
                _check("FG vs processing", r["fg"], proc_pend if has_proc else None, "Processing undispatched",
                       "Processing lines with WIP = 0 and blank DISPATCHED QTY.", hard=False),
                _check("Dispatched", r["disp"], proc_disp if has_proc else None, "Processing dispatched",
                       "Direct coil dispatches / transfers are not recorded in processing, so lower is expected.",
                       hard=False, lower_ok=True, third=r3(fg_disp) if c["has_fg"] else None),
                _check("Ledger balance", r["net"], r["net"] - bal, "Disp + RM + WIP + FG + Scrap",
                       "Net weight must equal the sum of all outflows and balances."),
            ],
            fg_rows=sorted(fg_rows, key=lambda f: (f["process_date"] or "", f["row"])),
            proc_lines=sorted(lines, key=lambda x: (x["date"] or "", x["row"])),
            timeline=_timeline((r["recv_date"], r3(r["net"]), f"Challan {r['challan']}" if r.get("challan") else
                                f"Net {r['net']:.3f} MT"), fg_rows, lines),
            fg_totals=dict(rows=len(fg_rows), pending=r3(fg_pend), dispatched=r3(fg_disp),
                           other=r3(sum(f["qty"] for f in fg_rows if f["status"] == "OTHER"))),
            proc_totals=dict(lines=len(lines), planned=r3(sum(x["planned"] for x in lines)), wip=r3(proc_wip),
                             pending=r3(proc_pend), disp=r3(proc_disp)),
        )
        out["sources"]["customer_file"] = c["meta"]["filename"]
    elif e["kind"] == "processing":
        n = key[2:]
        lines = [_line_view(x) for x in cx["proc_rows"] if not x["matched_coil"] and norm(x["coil"]) == n]
        lines.sort(key=lambda x: (x["date"] or "", x["row"]))
        if e["customer"]:
            c = custs[e["customer"]]
            out["customer"] = dict(code=e["customer"], name=c["entry"]["name"], file=c["meta"]["filename"],
                                   file_id=c["meta"]["id"])
        else:
            out["customer"] = dict(code=None, name=e["customer_name"], file=None, file_id=None)
        out.update(proc_lines=lines, timeline=_timeline(None, [], lines),
                   proc_totals=dict(lines=len(lines), planned=r3(sum(x["planned"] for x in lines)),
                                    wip=r3(sum(x["wip"] for x in lines)),
                                    pending=r3(sum(x["planned"] for x in lines if x["pending"])),
                                    disp=r3(sum(x["disp"] or 0 for x in lines))),
                   notice="This coil appears in the processing file but could not be linked to any coil in the "
                          "customer stock files.")
    else:  # fg-only
        _, code, n = key.split(":", 2)
        c = custs[code]
        linked = {j for (cc, _), js in cx["fg_links"].items() if cc == code for j in js}
        fg_rows = [_fg_view(fr, snap_d) for j, fr in enumerate(c["fg"]) if j not in linked and norm(fr["coil"]) == n]
        fg_rows.sort(key=lambda f: (f["process_date"] or "", f["row"]))
        out["customer"] = dict(code=code, name=c["entry"]["name"], file=c["meta"]["filename"], file_id=c["meta"]["id"])
        out["sources"]["customer_file"] = c["meta"]["filename"]
        out.update(fg_rows=fg_rows, timeline=_timeline(None, fg_rows, []),
                   fg_totals=dict(rows=len(fg_rows),
                                  pending=r3(sum(f["qty"] for f in fg_rows if f["status"] == "PENDING")),
                                  dispatched=r3(sum(f["qty"] for f in fg_rows if f["status"] == "DISPATCHED")),
                                  other=r3(sum(f["qty"] for f in fg_rows if f["status"] == "OTHER"))),
                   notice="These FG-sheet rows could not be linked to a coil in the customer's RM sheet.")

    # related: same coil id or same batch elsewhere (duplicates, mother/child coils, cross-customer entries)
    ids = set(e["ids"])
    rel = []
    for o in idx["entries"]:
        if o["key"] == key:
            continue
        same_id = bool(ids & set(o["ids"]))
        same_batch = len(e["batch_norm"]) >= 8 and len(o["batch_norm"]) >= 8 and (
            o["batch_norm"].startswith(e["batch_norm"]) or e["batch_norm"].startswith(o["batch_norm"]))
        if same_id or same_batch:
            rel.append(dict(_public(o), relation="Same coil ID" if same_id else "Same mill batch"))
    out["related"] = rel[:30]
    return out
