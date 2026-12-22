"""Customer business analysis: long-horizon view of one regular customer's job work.

Everything is derived from the same snapshot that powers the customer dashboard (customer RM sheet, FG register
and the JOB WORK PROCESSING file), so the numbers reconcile with the stock pages. Nothing is estimated or invented:
when a figure cannot be computed from the files it is returned as ``None`` and the UI shows a dash.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date
from statistics import mean, median

from .config import FG_AGING_WARN_DAYS, RM_AGING_WARN_DAYS
from .engine import SEVERITY_ORDER, line_status
from .utils import r3, to_num

AGE_BUCKETS = [(0, 15, "0–15 d"), (16, 30, "16–30 d"), (31, 60, "31–60 d"), (61, 90, "61–90 d"), (91, 10**6, "90+ d")]
TAT_BUCKETS = [(0, 2, "0–2 d"), (3, 7, "3–7 d"), (8, 15, "8–15 d"), (16, 30, "16–30 d"), (31, 60, "31–60 d"), (61, 10**6, "60+ d")]
WIDTH_BUCKETS = [(0, 299.99, "< 300"), (300, 599.99, "300–599"), (600, 999.99, "600–999"), (1000, 1249.99, "1000–1249"),
                 (1250, 1250.99, "1250"), (1251, 10**6, "> 1250")]
RECENT = 90
CANCELLED = "Cancelled / Replan"

# Operation vocabulary seen in the processing file's CONDITION column (free text joined with "+").
_OPS = [
    ("Slitting", re.compile(r"\b[WN]?S(?:LI?T|TL)\b|\bSLIT")),
    ("Cut to length", re.compile(r"\b[WN]?C(?:TL|LT)\b")),
    ("PVC lamination", re.compile(r"PVC|\bPE\b")),
    ("No.4 polish", re.compile(r"\bN\s?0?\.?\s?4\b|\bNO\.?\s?4\b")),
    ("Rewinding", re.compile(r"REWIND")),
    ("Printing", re.compile(r"PRINT")),
]
_PVC_REMOVE = re.compile(r"REMOVE\s+PVC|PVC\s+REMOVE")
_PACK = [
    ("Wooden box", re.compile(r"WOOD")),
    ("Pallet", re.compile(r"PALLET")),
    ("Metal packing", re.compile(r"METAL\s*PACK")),
    ("Loose", re.compile(r"LOO+SE")),
    ("Drum", re.compile(r"DRUM")),
    ("Normal packing", re.compile(r"NO?R?MAL\s+PACK|NALA\s+PACK|\bPACKING\b")),
]
_WO_NO = re.compile(r"NSL-?\s*(\d+)")


# ----------------------------------------------------------------------------------------------- helpers
def _bucket(v: float, buckets) -> str:
    for lo, hi, label in buckets:
        if lo <= v <= hi:
            return label
    return buckets[-1][2]


def _d(s: str | None) -> date | None:
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def _months_between(first: str, last: str) -> list[str]:
    y, m = int(first[:4]), int(first[5:7])
    ly, lm = int(last[:4]), int(last[5:7])
    out = []
    while (y, m) <= (ly, lm):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def _stats(vals: list[int]) -> dict:
    if not vals:
        return dict(n=0, median=None, avg=None, p90=None, dist=[dict(bucket=b[2], count=0) for b in TAT_BUCKETS])
    s = sorted(vals)
    dist = Counter(_bucket(v, TAT_BUCKETS) for v in s)
    return dict(n=len(s), median=round(median(s), 1), avg=round(mean(s), 1), p90=s[min(len(s) - 1, int(len(s) * 0.9))],
                dist=[dict(bucket=b[2], count=dist.get(b[2], 0)) for b in TAT_BUCKETS])


def _thick_label(t) -> str | None:
    v = to_num(t)
    if not v:
        return None
    return f"{v:g}"


def _ops(condition: str) -> list[str]:
    t = (condition or "").upper()
    ops = [name for name, rx in _OPS if rx.search(_PVC_REMOVE.sub("", t) if name == "PVC lamination" else t)]
    if _PVC_REMOVE.search(t):
        ops.append("PVC removal")
    return ops


def _packing(condition: str) -> str | None:
    t = (condition or "").upper()
    return next((name for name, rx in _PACK if rx.search(t)), None)


def _wo_key(x: dict) -> str | None:
    raw = x["wo"] or x["cust_wo"]
    if not raw:
        return None
    m = _WO_NO.search(raw)
    return f"NSL-{int(m.group(1))}" if m else re.sub(r"[^A-Z0-9]", "", raw.upper())


def _top(counter: dict, n: int, coils: Counter | None = None) -> list[dict]:
    items = sorted(counter.items(), key=lambda kv: -kv[1])
    out = [dict(name=k, qty=r3(v), coils=(coils or {}).get(k)) for k, v in items[:n]]
    rest = items[n:]
    if rest:
        out.append(dict(name="Other", qty=r3(sum(v for _, v in rest)), coils=sum((coils or {}).get(k, 0) for k, _ in rest) if coils else None))
    return out


def _chg(now: float, before: float) -> float | None:
    if before <= 0.0005:
        return None
    return round((now - before) / before * 100, 1)


# ----------------------------------------------------------------------------------------------- main
def customer_analysis(snap: dict, code: str) -> dict | None:
    cust = next((x for x in snap["customers"] if x["code"] == code), None)
    if not cust:
        return None
    cx = snap["_coil"]
    c = cx["custs"][code]
    det = snap["details"][code]
    coil_rows = det["coils"]
    snap_d = date.fromisoformat(snap["date"])
    k = cust["kpi"]

    # ---- processing lines of this customer (exclude cancelled / re-planned lines from volumes)
    lines = [(i, x) for i, x in enumerate(cx["proc_rows"]) if x["customer"] == code]
    live_lines = [(i, x) for i, x in lines if line_status(x) != CANCELLED]
    first_plan: dict[int, date] = {}
    for (cc, idx), ks in cx["proc_links"].items():
        if cc != code:
            continue
        ds = [d for d in (_d(cx["proc_rows"][j]["date"]) for j in ks) if d]
        if ds:
            first_plan[idx] = min(ds)

    # ---- monthly ledger over the whole history
    M = defaultdict(lambda: dict(received=0.0, dispatched=0.0, processed=0.0, coils_in=0, lots=set(), wos=set(),
                                 invoices=set(), proc_lines=0, scrap=0.0, closed_net=0.0))
    for r in coil_rows:
        if r["recv_date"]:
            m = M[r["recv_date"][:7]]
            m["received"] += r["net"]
            m["coils_in"] += 1
            m["lots"].add(r["recv_date"])
        if r["status"] == "CLOSED" and r["last_plan"] and r["net"] > 0:
            m = M[r["last_plan"][:7]]
            m["scrap"] += r["scrap"]
            m["closed_net"] += r["net"]
    fg_disp = [f for f in c["fg"] if f["status"] == "DISPATCHED" and f["dispatch_date"]]
    for f in fg_disp:
        m = M[f["dispatch_date"][:7]]
        m["dispatched"] += f["qty"]
        if f.get("invoice"):
            m["invoices"].add(f["invoice"].strip().upper())
    for _, x in live_lines:
        if x["date"]:
            m = M[x["date"][:7]]
            m["processed"] += x["planned"]
            m["proc_lines"] += 1
            w = _wo_key(x)
            if w:
                m["wos"].add(w)
    monthly = []
    if M:
        for key in _months_between(min(M), max(max(M), snap["date"][:7])):
            v = M.get(key)
            if v is None:
                monthly.append(dict(month=key, received=0, dispatched=0, processed=0, coils_in=0, lots=0, work_orders=0,
                                    invoices=0, proc_lines=0, yield_pct=None, scrap=0, net_flow=0))
                continue
            monthly.append(dict(month=key, received=r3(v["received"]), dispatched=r3(v["dispatched"]), processed=r3(v["processed"]),
                                coils_in=v["coils_in"], lots=len(v["lots"]), work_orders=len(v["wos"]), invoices=len(v["invoices"]),
                                proc_lines=v["proc_lines"], scrap=r3(v["scrap"]),
                                yield_pct=round(100 - v["scrap"] / v["closed_net"] * 100, 2) if v["closed_net"] > 0.5 else None,
                                net_flow=r3(v["received"] - v["dispatched"])))

    # ---- inward lots (one per receipt date)
    lots = defaultdict(lambda: dict(coils=0, net=0.0, open=0.0, challans=set(), grades=Counter(), points=set(), open_coils=0))
    for r in coil_rows:
        if not r["recv_date"]:
            continue
        L = lots[r["recv_date"]]
        L["coils"] += 1
        L["net"] += r["net"]
        bal = max(0.0, r["rm"]) + max(0.0, r["wip"]) + max(0.0, r["fg"])
        L["open"] += bal
        L["open_coils"] += 1 if r["status"] == "OPEN" else 0
        L["grades"][r["grade"] or "—"] += r["net"]
        raw = c["rm"][r["idx"]]
        if raw.get("challan"):
            L["challans"].add(str(raw["challan"]).strip())
        if raw.get("point"):
            L["points"].add(str(raw["point"]).strip())
    inward = []
    for dte, v in sorted(lots.items(), reverse=True):
        inward.append(dict(date=dte, coils=v["coils"], net=r3(v["net"]), open=r3(v["open"]), open_coils=v["open_coils"],
                           cleared_pct=round(100 - v["open"] / v["net"] * 100, 1) if v["net"] > 0 else None,
                           challans=sorted(v["challans"]), grades=[g for g, _ in v["grades"].most_common(3)],
                           points=sorted(v["points"]), age=(snap_d - date.fromisoformat(dte)).days))
    lot_dates = sorted(date.fromisoformat(x["date"]) for x in inward)
    gaps = [(b - a).days for a, b in zip(lot_dates, lot_dates[1:])]
    lot_sizes = [x["net"] for x in inward]
    lot_size_dist = Counter()
    for s in lot_sizes:
        lot_size_dist["< 10 MT" if s < 10 else "10–25 MT" if s < 25 else "25–50 MT" if s < 50 else "50–100 MT" if s < 100 else "100+ MT"] += 1
    lot_size_order = ["< 10 MT", "10–25 MT", "25–50 MT", "50–100 MT", "100+ MT"]

    # ---- pending work aging (RM by receipt, WIP by plan date, FG by process date)
    pend = {b[2]: dict(bucket=b[2], rm=0.0, wip=0.0, fg=0.0) for b in AGE_BUCKETS}
    for r in coil_rows:
        if r["rm"] > 0.0005:
            pend[_bucket(r["age"] or 0, AGE_BUCKETS)]["rm"] += r["rm"]
    wip_lines = []
    for x in det["wip_lines"]:
        age = (snap_d - _d(x["date"])).days if _d(x["date"]) else None
        pend[_bucket(age or 0, AGE_BUCKETS)]["wip"] += x["wip"]
        wip_lines.append(dict(coil=x["coil"], date=x["date"], age=age, wip=r3(x["wip"]), planned=r3(x["planned"]),
                              size=f"{x['thick']} × {x['width']}" + (f" × {x['length']}" if x["length"] and str(x["length"]).upper() != "COIL" else ""),
                              condition=x["condition"], wo=x["wo"]))
    for f in det["fg_pending"]:
        pend[_bucket(f["age"] or 0, AGE_BUCKETS)]["fg"] += f["qty"]
    pending_aging = [dict(bucket=v["bucket"], rm=r3(v["rm"]), wip=r3(v["wip"]), fg=r3(v["fg"])) for v in pend.values()]
    open_rm = sorted((r for r in coil_rows if r["rm"] > 0.0005), key=lambda r: -(r["age"] or 0))
    oldest_rm = [dict(coil=r["coil"], key=f"c:{code}:{r['idx']}", recv_date=r["recv_date"], age=r["age"], grade=r["grade"],
                      size=f"{r['thick']} × {r['width']}", rm=r3(r["rm"]), net=r3(r["net"])) for r in open_rm[:10]]
    oldest_fg = sorted(det["fg_pending"], key=lambda f: -(f["age"] or 0))[:10]
    oldest_fg = [dict(coil=f["coil"], process_date=f["process_date"], age=f["age"], grade=f["grade"], qty=r3(f["qty"]), nos=f["nos"],
                      size=f"{f['thick']} × {f['width']}" + (f" × {f['length']}" if f["length"] and str(f["length"]).upper() != "COIL" else ""))
                 for f in oldest_fg]
    wip_lines.sort(key=lambda x: -(x["age"] or 0))
    top_open = sorted((r for r in coil_rows if r["status"] == "OPEN"),
                      key=lambda r: -(max(0, r["rm"]) + max(0, r["wip"]) + max(0, r["fg"])))[:10]
    top_open = [dict(coil=r["coil"], key=f"c:{code}:{r['idx']}", recv_date=r["recv_date"], age=r["age"], grade=r["grade"],
                     size=f"{r['thick']} × {r['width']}", net=r3(r["net"]), rm=r3(r["rm"]), wip=r3(r["wip"]), fg=r3(r["fg"]),
                     open=r3(max(0, r["rm"]) + max(0, r["wip"]) + max(0, r["fg"]))) for r in top_open]
    rm_old = sum(r["rm"] for r in open_rm if (r["age"] or 0) > RM_AGING_WARN_DAYS)
    rm_old_n = sum(1 for r in open_rm if (r["age"] or 0) > RM_AGING_WARN_DAYS)
    fg_old = sum(f["qty"] for f in det["fg_pending"] if (f["age"] or 0) > FG_AGING_WARN_DAYS)
    fg_old_n = sum(1 for f in det["fg_pending"] if (f["age"] or 0) > FG_AGING_WARN_DAYS)

    # ---- material mix
    grade, grade_n, thick, thick_n, width = Counter(), Counter(), Counter(), Counter(), Counter()
    width_n = Counter()
    for r in coil_rows:
        g = (r["grade"] or "—").strip() or "—"
        grade[g] += r["net"]
        grade_n[g] += 1
        t = _thick_label(r["thick"])
        if t:
            thick[t] += r["net"]
            thick_n[t] += 1
        w = to_num(r["width"])
        if w:
            b = _bucket(w, WIDTH_BUCKETS)
            width[b] += r["net"]
            width_n[b] += 1
    width_mix = [dict(name=b[2], qty=r3(width.get(b[2], 0)), coils=width_n.get(b[2], 0)) for b in WIDTH_BUCKETS if width.get(b[2])]
    thick_mix = sorted(_top(thick, 10, thick_n), key=lambda x: (x["name"] == "Other", float(x["name"]) if x["name"] != "Other" else 0))

    # ---- process mix (processing file)
    ops, ops_n, pack, form = Counter(), Counter(), Counter(), Counter()
    out_w = Counter()
    for _, x in live_lines:
        found = _ops(x["condition"]) or (["Cut to length"] if str(x["length"]).upper() not in ("COIL", "", "NONE") else ["Slitting"])
        for o in found:
            ops[o] += x["planned"]
            ops_n[o] += 1
        p = _packing(x["condition"])
        if p:
            pack[p] += x["planned"]
        form["Sheets / cut lengths" if str(x["length"]).upper() not in ("COIL", "", "NONE") else "Slit / coil form"] += x["planned"]
        w = to_num(x["width"])
        if w:
            out_w["< 50" if w < 50 else "50–99" if w < 100 else "100–299" if w < 300 else "300–599" if w < 600 else "600–999" if w < 1000 else "1000+"] += x["planned"]
    processed_total = sum(x["planned"] for _, x in live_lines)
    process_mix = [dict(name=k_, qty=r3(v), lines=ops_n[k_], share=round(v / processed_total * 100, 1) if processed_total else None)
                   for k_, v in ops.most_common()]
    packing_mix = [dict(name=k_, qty=r3(v)) for k_, v in pack.most_common()]
    form_mix = [dict(name=k_, qty=r3(v)) for k_, v in form.most_common()]
    out_width_order = ["< 50", "50–99", "100–299", "300–599", "600–999", "1000+"]
    output_width = [dict(name=b, qty=r3(out_w[b])) for b in out_width_order if out_w.get(b)]
    line_status_mix = Counter(line_status(x) for _, x in lines)

    # ---- turnaround
    recv_to_plan, recv_to_plan_by_month = [], defaultdict(list)
    for r in coil_rows:
        fp, rd = first_plan.get(r["idx"]), _d(r["recv_date"])
        if fp and rd and fp >= rd:
            d_ = (fp - rd).days
            recv_to_plan.append(d_)
            recv_to_plan_by_month[r["recv_date"][:7]].append(d_)
    proc_to_disp, proc_to_disp_by_month = [], defaultdict(list)
    for f in fg_disp:
        pd_, dd = _d(f["process_date"]), _d(f["dispatch_date"])
        if pd_ and dd and dd >= pd_:
            d_ = (dd - pd_).days
            proc_to_disp.append(d_)
            proc_to_disp_by_month[f["dispatch_date"][:7]].append(d_)
    tat_trend = []
    for m in monthly[-12:]:
        a, b = recv_to_plan_by_month.get(m["month"]), proc_to_disp_by_month.get(m["month"])
        tat_trend.append(dict(month=m["month"], recv_to_plan=round(median(a), 1) if a else None,
                              proc_to_disp=round(median(b), 1) if b else None))
    cutoff = snap_d.toordinal() - RECENT
    rtp_recent = []
    for r in coil_rows:
        fp, rd = first_plan.get(r["idx"]), _d(r["recv_date"])
        if fp and rd and rd.toordinal() >= cutoff and fp >= rd:
            rtp_recent.append((fp - rd).days)

    # ---- dispatch behaviour
    inv = defaultdict(float)
    inv_date = {}
    for f in fg_disp:
        if f.get("invoice"):
            key = f["invoice"].strip().upper()
            inv[key] += f["qty"]
            inv_date[key] = max(inv_date.get(key, ""), f["dispatch_date"])
    weekday = Counter(date.fromisoformat(d_).weekday() for d_ in inv_date.values())
    wd_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    dispatch = dict(invoices=len(inv), avg_invoice=r3(mean(inv.values())) if inv else None,
                    max_invoice=r3(max(inv.values())) if inv else None,
                    weekday=[dict(day=wd_names[i], count=weekday.get(i, 0)) for i in range(7)],
                    last_dispatch=max((f["dispatch_date"] for f in fg_disp), default=None))

    # ---- windows: last 90 days vs the 90 before
    def window(lo: int, hi: int) -> dict:
        def inr(s):
            d_ = _d(s)
            return d_ is not None and lo < snap_d.toordinal() - d_.toordinal() <= hi
        return dict(received=r3(sum(r["net"] for r in coil_rows if inr(r["recv_date"]))),
                    dispatched=r3(sum(f["qty"] for f in fg_disp if inr(f["dispatch_date"]))),
                    processed=r3(sum(x["planned"] for _, x in live_lines if inr(x["date"]))),
                    lots=len({r["recv_date"] for r in coil_rows if inr(r["recv_date"])}),
                    work_orders=len({_wo_key(x) for _, x in live_lines if inr(x["date"]) and _wo_key(x)}))
    now_w, prev_w = window(-1, RECENT), window(RECENT, 2 * RECENT)
    windows = dict(days=RECENT, current=now_w, previous=prev_w,
                   change={k_: _chg(now_w[k_], prev_w[k_]) for k_ in now_w})

    # ---- share of Navnidhi's business (last 12 months of receipts, all customers)
    tot12, mine12 = Counter(), 0.0
    for cc, dd in snap["details"].items():
        for r in dd["coils"]:
            rd = _d(r["recv_date"])
            if rd and 0 <= (snap_d - rd).days <= 365:
                tot12[cc] += r["net"]
    mine12 = tot12.get(code, 0.0)
    total12 = sum(tot12.values())
    rank = sorted(tot12, key=lambda x: -tot12[x]).index(code) + 1 if code in tot12 else None
    share = dict(received_12m=r3(mine12), total_12m=r3(total12), pct=round(mine12 / total12 * 100, 1) if total12 else None,
                 rank=rank, customers=len(tot12),
                 by_customer=[dict(code=cc, qty=r3(v), me=cc == code) for cc, v in tot12.most_common()])

    # ---- exceptions
    iss = [x for x in snap["issues"] if x["customer"] == code]
    sev = Counter(x["severity"] for x in iss)
    by_title = Counter((x["code"], x["title"], x["severity"]) for x in iss)
    issues = dict(total=len(iss), by_severity={s: sev.get(s, 0) for s in sorted(SEVERITY_ORDER, key=SEVERITY_ORDER.get)},
                  top=[dict(code=c_, title=t, severity=s, count=n) for (c_, t, s), n in
                       sorted(by_title.items(), key=lambda kv: (SEVERITY_ORDER[kv[0][2]], -kv[1]))[:8]])

    # ---- headline KPIs
    recv_dates = sorted(r["recv_date"] for r in coil_rows if r["recv_date"])
    active_months = sum(1 for m in monthly if m["received"] or m["dispatched"] or m["processed"])
    wo_all = {_wo_key(x) for _, x in live_lines if _wo_key(x)}
    kpi = dict(
        received=k["received"], dispatched=k["disp"], coils=k["coils"], open_coils=k["open_coils"],
        rm=k["rm"], wip=k["wip"], fg=k["fg"], stock=k["stock"], scrap=k["scrap"], yield_pct=k["yield_pct"],
        lots=len(inward), avg_lot=r3(mean(lot_sizes)) if lot_sizes else None,
        avg_coil=r3(k["received"] / k["coils"]) if k["coils"] else None,
        lot_gap_median=median(gaps) if gaps else None,
        processed=r3(processed_total), proc_lines=len(live_lines), work_orders=len(wo_all),
        cancelled_lines=line_status_mix.get(CANCELLED, 0),
        first_receipt=recv_dates[0] if recv_dates else None, last_receipt=recv_dates[-1] if recv_dates else None,
        last_plan=cust["proc"]["last_plan"] if cust.get("proc") else None, last_dispatch=dispatch["last_dispatch"],
        days_since_receipt=max(0, (snap_d - date.fromisoformat(recv_dates[-1])).days) if recv_dates else None,
        active_months=active_months, months=len(monthly),
        avg_monthly_received=r3(sum(m["received"] for m in monthly[-12:]) / min(12, len(monthly))) if monthly else None,
        avg_monthly_dispatched=r3(sum(m["dispatched"] for m in monthly[-12:]) / min(12, len(monthly))) if monthly else None,
        recv_to_plan_median=_stats(recv_to_plan)["median"], proc_to_disp_median=_stats(proc_to_disp)["median"],
        cover_days=round(k["stock"] / (now_w["dispatched"] / RECENT)) if now_w["dispatched"] > 0 else None,
    )

    out = dict(
        date=snap["date"], customer=dict(code=code, name=cust["name"], file=cust["file"], file_id=cust["file_id"], status=cust.get("status")),
        kpi=kpi, monthly=monthly, inward=inward,
        lots=dict(gap_median=kpi["lot_gap_median"], gap_avg=round(mean(gaps), 1) if gaps else None,
                  size_dist=[dict(bucket=b, count=lot_size_dist.get(b, 0)) for b in lot_size_order],
                  largest=max(inward, key=lambda x: x["net"]) if inward else None),
        pending=dict(aging=pending_aging, oldest_rm=oldest_rm, oldest_fg=oldest_fg, wip_lines=wip_lines[:10],
                     rm_old=r3(rm_old), rm_old_coils=rm_old_n, fg_old=r3(fg_old), fg_old_rows=fg_old_n,
                     rm_warn=RM_AGING_WARN_DAYS, fg_warn=FG_AGING_WARN_DAYS, top_open=top_open),
        mix=dict(grade=_top(grade, 8, grade_n), thickness=thick_mix, width=width_mix, process=process_mix,
                 packing=packing_mix, form=form_mix, output_width=output_width,
                 line_status=[dict(name=k_, count=v) for k_, v in line_status_mix.most_common()]),
        turnaround=dict(recv_to_plan=_stats(recv_to_plan), proc_to_disp=_stats(proc_to_disp), trend=tat_trend,
                        recv_to_plan_recent=round(median(rtp_recent), 1) if rtp_recent else None),
        dispatch=dispatch, windows=windows, share=share, issues=issues,
    )
    out["insights"] = _insights(out)
    return out


# ----------------------------------------------------------------------------------------------- insights
def _days(v) -> str:
    return f"{v:g} day" + ("" if v == 1 else "s")


def _f(v: float, d: int = 1) -> str:
    return f"{v:,.{d}f}"


def _insights(a: dict) -> list[dict]:
    """Plain-language observations generated from the computed figures (rule based, no guessing)."""
    k, w, out = a["kpi"], a["windows"], []
    name = a["customer"]["name"]

    ch = w["change"]["received"]
    cur, prev = w["current"]["received"], w["previous"]["received"]
    if ch is not None:
        tone = "good" if ch >= 10 else "bad" if ch <= -25 else "warn" if ch <= -10 else "info"
        verb = "up" if ch >= 0 else "down"
        out.append(dict(tone=tone, title=f"Inward {verb} {abs(ch):.0f}% in the last {w['days']} days",
                        text=f"{_f(cur)} MT received across {w['current']['lots']} lots vs {_f(prev)} MT in the {w['days']} days before."))
    elif cur > 0:
        out.append(dict(tone="good", title="Fresh business", text=f"{_f(cur)} MT received in the last {w['days']} days with no receipts in the period before."))

    flow = w["current"]["received"] - w["current"]["dispatched"]
    if w["current"]["received"] or w["current"]["dispatched"]:
        tol = max(5.0, 0.05 * max(w["current"]["received"], w["current"]["dispatched"]))
        if flow > tol:
            out.append(dict(tone="warn", title="Stock is building up",
                            text=f"Received {_f(w['current']['received'])} MT but dispatched {_f(w['current']['dispatched'])} MT in the last {w['days']} days. That is {_f(flow)} MT more on the floor."))
        elif flow < -tol:
            out.append(dict(tone="good", title="Stock is being cleared",
                            text=f"Dispatches ({_f(w['current']['dispatched'])} MT) ran ahead of receipts ({_f(w['current']['received'])} MT) in the last {w['days']} days."))
        else:
            out.append(dict(tone="info", title="Inflow and outflow are balanced",
                            text=f"Receipts ({_f(w['current']['received'])} MT) and dispatches ({_f(w['current']['dispatched'])} MT) are within {_f(tol)} MT of each other over the last {w['days']} days."))

    p = a["pending"]
    if p["rm_old_coils"]:
        out.append(dict(tone="bad" if p["rm_old"] > 20 else "warn", title=f"{p['rm_old_coils']} coil{'s' if p['rm_old_coils'] != 1 else ''} waiting more than {p['rm_warn']} days",
                        text=f"{_f(p['rm_old'], 3)} MT of raw material has not been planned for over {p['rm_warn']} days. Oldest: {p['oldest_rm'][0]['coil']} ({p['oldest_rm'][0]['age']} d)."))
    if p["fg_old_rows"]:
        out.append(dict(tone="warn", title=f"{_f(p['fg_old'], 3)} MT finished goods older than {p['fg_warn']} days",
                        text=f"{p['fg_old_rows']} FG register rows are processed but not dispatched for over {p['fg_warn']} days. Worth a follow-up with {name}."))

    t = a["turnaround"]
    if t["recv_to_plan"]["median"] is not None:
        rec = t["recv_to_plan_recent"]
        trend = ""
        if rec is not None and t["recv_to_plan"]["median"]:
            diff = rec - t["recv_to_plan"]["median"]
            trend = f" Recent lots: {_days(rec)} ({'faster' if diff < 0 else 'slower'})." if abs(diff) >= 1 else f" Recent lots: {_days(rec)}."
        out.append(dict(tone="info", title=f"Coils are planned {_days(t['recv_to_plan']['median'])} after receipt (median)",
                        text=f"Based on {t['recv_to_plan']['n']:,} coils; 90% are planned within {_days(t['recv_to_plan']['p90'])}.{trend}"))
    if t["proc_to_disp"]["median"] is not None:
        out.append(dict(tone="info", title=f"Finished goods leave in {_days(t['proc_to_disp']['median'])} (median)",
                        text=f"From processing date to dispatch across {t['proc_to_disp']['n']:,} FG rows; 90% within {_days(t['proc_to_disp']['p90'])}."))

    g = a["mix"]["grade"]
    if g and k["received"]:
        top = g[0]
        out.append(dict(tone="info", title=f"Grade {top['name']} makes up {top['qty'] / k['received'] * 100:.0f}% of material",
                        text=", ".join(f"{x['name']} {x['qty'] / k['received'] * 100:.0f}%" for x in g[:4]) + " by received weight."))
    pm = a["mix"]["process"]
    if pm:
        out.append(dict(tone="info", title=f"Mostly {pm[0]['name'].lower()} work",
                        text=" · ".join(f"{x['name']} {x['share']:.0f}%" for x in pm[:4] if x["share"] is not None) + " of processed tonnage (one line can involve several operations)."))

    if k["lot_gap_median"] is not None:
        overdue = k["days_since_receipt"] is not None and k["days_since_receipt"] > max(3 * k["lot_gap_median"], 14)
        out.append(dict(tone="warn" if overdue else "info",
                        title=f"A new lot roughly every {_days(k['lot_gap_median'])}",
                        text=f"Average lot {_f(k['avg_lot'], 2)} MT. Last receipt " + ("today" if not k["days_since_receipt"] else f"{k['days_since_receipt']} day{'s' if k['days_since_receipt'] != 1 else ''} ago") + (", well beyond the usual rhythm." if overdue else ".")))

    yl = [m for m in a["monthly"][-6:] if m["yield_pct"] is not None]
    if k["yield_pct"] is not None and yl:
        last = yl[-1]["yield_pct"]
        out.append(dict(tone="good" if k["yield_pct"] >= 98.5 else "warn", title=f"Yield {k['yield_pct']:.2f}% on closed coils",
                        text=f"Scrap {_f(k['scrap'], 3)} MT overall; most recent month with closures ({yl[-1]['month']}) ran at {last:.2f}%."))

    s = a["share"]
    if s["pct"] is not None and s["rank"]:
        out.append(dict(tone="info", title=f"#{s['rank']} of {s['customers']} customers by inward",
                        text=f"{s['pct']:.1f}% of all material Navnidhi received in the last 12 months ({_f(s['received_12m'])} MT)."))

    if k["cover_days"] is not None and k["stock"] > 0:
        out.append(dict(tone="info", title=f"About {_days(k['cover_days'])} of stock on hand",
                        text=f"{_f(k['stock'], 3)} MT open (RM + WIP + FG) at the last {w['days']} days' dispatch rate of {_f(w['current']['dispatched'] / w['days'], 2)} MT/day."))

    crit = a["issues"]["by_severity"].get("critical", 0)
    if crit:
        out.append(dict(tone="bad", title=f"{crit} critical exception{'s' if crit != 1 else ''} to reconcile",
                        text="Ledger figures disagree between the customer file and the processing / FG sheets. See the Exceptions tab on the customer page."))
    return out
