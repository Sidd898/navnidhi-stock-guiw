"""Navnidhi Market job-work: dashboard for occasional, walk-in parties.

The market ledger mixes many small parties in one workbook. Its "J/W Customer" column is the master party
name. FG-register rows and processing lines are assigned to a party through the coil link first,
and only fall back to fuzzy name matching (FG "Cus" / processing "CUS NAME") when the coil cannot be linked.
"""
from __future__ import annotations

import difflib
from collections import Counter, defaultdict
from datetime import date

from .coils import parse_coil
from .config import RM_AGING_WARN_DAYS
from .engine import SEVERITY_ORDER, _month_keys, line_status
from .utils import norm, r3

RECENT_DAYS = 90          # activity inside this window counts as "recent"
UNASSIGNED = "UNASSIGNED"
_NOISE = ("PVTLTD", "PRIVATELIMITED", "LTD", "AND", "CO")


def market_code(snap: dict) -> str | None:
    custs = snap["_coil"]["custs"]
    return next((code for code, c in custs.items() if c["entry"].get("catch_all")), None)


def _pk(name: str) -> str:
    k = norm(name)
    for n in _NOISE:
        if k.endswith(n) and len(k) > len(n) + 3:
            k = k[: -len(n)]
    return k


class _Resolver:
    """Maps free-text party names from FG / processing sheets to master party names."""

    def __init__(self, parties: list[str], prefixes: dict[str, str]):
        self.parties = parties
        self.keys = {p: _pk(p) for p in parties}
        self.prefixes = prefixes                      # coil prefix -> party ('KA' -> KINGSTON ALLOYS)
        self.cache: dict[str, str | None] = {}

    def __call__(self, raw: str) -> str | None:
        raw = (raw or "").strip()
        if not raw:
            return None
        if raw in self.cache:
            return self.cache[raw]
        k = _pk(raw)
        hit = next((p for p, pk in self.keys.items() if pk == k), None)
        if not hit and k in self.prefixes:
            hit = self.prefixes[k]
        if not hit and len(k) >= 5:
            cands = [p for p, pk in self.keys.items() if len(pk) >= 5 and (pk.startswith(k) or k.startswith(pk))]
            if len(cands) == 1:
                hit = cands[0]
            elif cands:
                hit = max(cands, key=lambda p: difflib.SequenceMatcher(None, self.keys[p], k).ratio())
        if not hit:
            best, score = None, 0.0
            for p, pk in self.keys.items():
                r = difflib.SequenceMatcher(None, pk, k).ratio()
                if r > score:
                    best, score = p, r
            if score >= 0.84:
                hit = best
        self.cache[raw] = hit
        return hit


def build_market(snap: dict) -> dict | None:
    if "_market" in snap:
        return snap["_market"]
    code = market_code(snap)
    if not code:
        snap["_market"] = None
        return None
    cx = snap["_coil"]
    c = cx["custs"][code]
    snap_d = date.fromisoformat(snap["date"])
    coil_rows = snap["details"][code]["coils"]
    months = _month_keys(snap_d)

    # ---- master parties from the RM ledger
    party_of_idx: dict[int, str] = {}
    prefix_votes: dict[str, Counter] = defaultdict(Counter)
    for i, r in enumerate(c["rm"]):
        p = (r.get("sub") or "").strip() or UNASSIGNED
        party_of_idx[i] = p
        pref = parse_coil(r["coil"])["prefix"]
        if pref and pref != "N":                      # 'N-' is the generic inward series
            prefix_votes[norm(pref)][p] += 1
    parties = sorted({p for p in party_of_idx.values() if p != UNASSIGNED})
    prefixes = {k: v.most_common(1)[0][0] for k, v in prefix_votes.items() if v.most_common(1)[0][1] >= 1}
    resolve = _Resolver(parties, prefixes)

    def blank():
        return dict(coils=[], fg=[], lines=[], issues=[], aliases=Counter(), prefixes=Counter())
    P: dict[str, dict] = defaultdict(blank)
    for i, p in party_of_idx.items():
        P[p]["coils"].append(i)
        pref = parse_coil(c["rm"][i]["coil"])["prefix"]
        if pref:
            P[p]["prefixes"][pref] += 1

    # ---- FG rows: coil link first, then name
    fg_party: dict[int, tuple[str, str]] = {}
    for (cc, i), js in cx["fg_links"].items():
        if cc == code:
            for j in js:
                fg_party[j] = (party_of_idx[i], "coil")
    for j, fr in enumerate(c["fg"]):
        p, how = fg_party.get(j) or (resolve(fr["cus"]) or UNASSIGNED, "name")
        P[p]["fg"].append((j, how))
        if fr["cus"] and norm(fr["cus"]) != norm(p):
            P[p]["aliases"][fr["cus"].strip().upper()] += 1

    # ---- processing lines attributed to the market ledger
    proc_rows = cx["proc_rows"]
    linked_proc = {}
    for (cc, i), ks in cx["proc_links"].items():
        if cc == code:
            for k in ks:
                linked_proc[k] = party_of_idx[i]
    for k, x in enumerate(proc_rows):
        if x["customer"] != code:
            continue
        p = linked_proc.get(k) or resolve(x["cus"]) or UNASSIGNED
        P[p]["lines"].append(k)
        if x["cus"] and norm(x["cus"]) != norm(p):
            P[p]["aliases"][x["cus"].strip().upper()] += 1

    # ---- issues per party
    for x in snap["issues"]:
        if x["customer"] != code or not x.get("coil_key", "") or not x["coil_key"].startswith(f"c:{code}:"):
            continue
        i = int(x["coil_key"].rsplit(":", 1)[1])
        P[party_of_idx[i]]["issues"].append(x)

    # ---- per-party metrics
    out_parties, all_open = [], []
    monthly = {m: dict(month=m, received=0.0, dispatched=0.0, parties=set(), new=0) for m in months}
    first_seen: dict[str, str] = {}
    for p, d in P.items():
        rows = [coil_rows[i] for i in d["coils"]]
        fgs = [c["fg"][j] for j, _ in d["fg"]]
        lines = [proc_rows[k] for k in d["lines"]]
        net = sum(r["net"] for r in rows)
        rm = sum(r["rm"] for r in rows)
        wip = sum(r["wip"] for r in rows)
        fg = sum(r["fg"] for r in rows)
        disp = sum(r["disp"] for r in rows)
        scrap = sum(r["scrap"] for r in rows)
        closed = [r for r in rows if r["status"] == "CLOSED"]
        net_closed = sum(r["net"] for r in closed)
        scrap_pct = (sum(r["scrap"] for r in closed) / net_closed * 100) if net_closed else None
        recv_dates = sorted({r["recv_date"] for r in rows if r["recv_date"]})
        disp_dates = sorted({f["dispatch_date"] for f in fgs if f["dispatch_date"]})
        plan_dates = sorted({x["date"] for x in lines if x["date"]})
        last_activity = max([*recv_dates[-1:], *disp_dates[-1:], *plan_dates[-1:]], default=None)
        idle = (snap_d - date.fromisoformat(last_activity)).days if last_activity else None
        stock = rm + wip + fg
        open_rows = [r for r in rows if r["status"] == "OPEN"]
        oldest = max((r["age"] for r in open_rows if r["age"] is not None), default=None)
        fg_pend = sum(f["qty"] for f in fgs if f["status"] == "PENDING")
        lots = len(recv_dates)
        sev = Counter(x["severity"] for x in d["issues"])
        status = ("holding" if stock > 0.0005 else "recent" if idle is not None and idle <= RECENT_DAYS
                  else "dormant")
        frequency = "one-time" if lots <= 1 else "occasional" if lots <= 3 else "regular"
        if recv_dates and p != UNASSIGNED:
            first_seen[p] = recv_dates[0]
        for r in rows:
            m = (r["recv_date"] or "")[:7]
            if m in monthly:
                monthly[m]["received"] += r["net"]
                monthly[m]["parties"].add(p)
        for f in fgs:
            m = (f["dispatch_date"] or "")[:7]
            if f["status"] == "DISPATCHED" and m in monthly:
                monthly[m]["dispatched"] += f["qty"]
        for r in open_rows:
            all_open.append(dict(party=p, key=f"c:{code}:{r['idx']}", coil=r["coil"], **_ident(r["coil"]),
                                 recv_date=r["recv_date"], age=r["age"], rm=r["rm"], wip=r["wip"], fg=r["fg"],
                                 stock=r3(r["rm"] + r["wip"] + r["fg"]), grade=r["grade"],
                                 size=f"{r['thick']} × {r['width']}" if r["thick"] else None,
                                 flags=r["flags"]))
        out_parties.append(dict(
            name=p, coils=len(rows), open_coils=len(open_rows), lots=lots,
            first_inward=recv_dates[0] if recv_dates else None, last_inward=recv_dates[-1] if recv_dates else None,
            last_dispatch=disp_dates[-1] if disp_dates else None, last_plan=plan_dates[-1] if plan_dates else None,
            last_activity=last_activity, idle_days=idle, status=status, frequency=frequency,
            received=r3(net), disp=r3(disp), rm=r3(rm), wip=r3(wip), fg=r3(fg), scrap=r3(scrap), stock=r3(stock),
            scrap_pct=None if scrap_pct is None else round(scrap_pct, 2),
            fg_sheet_pending=r3(fg_pend), fg_rows=len(fgs), fg_by_name=sum(1 for _, how in d["fg"] if how == "name"),
            proc_lines=len(lines), proc_wip=r3(sum(x["wip"] for x in lines)),
            proc_pending=r3(sum(x["planned"] for x in lines if x["pending"])),
            oldest_open_age=oldest, issues=dict(critical=sev["critical"], warning=sev["warning"], info=sev["info"]),
            series=[k for k, _ in d["prefixes"].most_common(3)],
            aliases=[a for a, _ in d["aliases"].most_common(4)],
        ))
    for p, d0 in first_seen.items():
        m = d0[:7]
        if m in monthly:
            monthly[m]["new"] += 1
    out_parties.sort(key=lambda x: (x["name"] == UNASSIGNED, -x["stock"], x["idle_days"] if x["idle_days"] is not None else 10 ** 6))
    real = [x for x in out_parties if x["name"] != UNASSIGNED]
    all_open.sort(key=lambda x: -(x["age"] or 0))

    # concentration: received in the last 12 months by party
    window = months[0]
    rec12 = Counter()
    for p, d in P.items():
        for i in d["coils"]:
            r = coil_rows[i]
            if (r["recv_date"] or "") >= window:
                rec12[p] += r["net"]
    top = rec12.most_common(8)
    rest = sum(rec12.values()) - sum(v for _, v in top)
    concentration = [dict(name=n, received=r3(v)) for n, v in top] + ([dict(name="Others", received=r3(rest))] if rest > 0.0005 else [])

    def tot(f):
        return r3(sum(x[f] for x in out_parties))
    closed_net = sum(r["net"] for r in coil_rows if r["status"] == "CLOSED")
    closed_scrap = sum(r["scrap"] for r in coil_rows if r["status"] == "CLOSED")
    summary = dict(
        parties=len(real),
        holding=sum(1 for x in real if x["status"] == "holding"),
        recent=sum(1 for x in real if x["status"] == "recent"),
        dormant=sum(1 for x in real if x["status"] == "dormant"),
        one_time=sum(1 for x in real if x["frequency"] == "one-time"),
        occasional=sum(1 for x in real if x["frequency"] == "occasional"),
        regular=sum(1 for x in real if x["frequency"] == "regular"),
        new_90d=sum(1 for x in real if x["first_inward"] and (snap_d - date.fromisoformat(x["first_inward"])).days <= RECENT_DAYS),
        coils=len(coil_rows), open_coils=sum(1 for r in coil_rows if r["status"] == "OPEN"),
        received=tot("received"), disp=tot("disp"), rm=tot("rm"), wip=tot("wip"), fg=tot("fg"), scrap=tot("scrap"),
        stock=tot("stock"), fg_sheet_pending=tot("fg_sheet_pending"),
        scrap_pct=round(closed_scrap / closed_net * 100, 2) if closed_net else None,
        received_12m=r3(sum(rec12.values())),
        aged_stock=r3(sum(x["stock"] for x in all_open if (x["age"] or 0) > RM_AGING_WARN_DAYS)),
        aged_coils=sum(1 for x in all_open if (x["age"] or 0) > RM_AGING_WARN_DAYS),
        unassigned_fg=next((x["fg_rows"] for x in out_parties if x["name"] == UNASSIGNED), 0),
        unassigned_lines=next((x["proc_lines"] for x in out_parties if x["name"] == UNASSIGNED), 0),
    )
    res = dict(
        code=code, name=c["entry"]["name"], file=c["meta"]["filename"], file_id=c["meta"]["id"], date=snap["date"],
        summary=summary, parties=out_parties, open_coils=all_open, concentration=concentration,
        monthly=[dict(month=m["month"], received=r3(m["received"]), dispatched=r3(m["dispatched"]),
                      parties=len(m["parties"] - {UNASSIGNED}), new=m["new"]) for m in monthly.values()],
        aging_days=RM_AGING_WARN_DAYS, recent_days=RECENT_DAYS,
        _P=P, _party_of_idx=party_of_idx,
    )
    snap["_market"] = res
    return res


def _ident(raw: str) -> dict:
    pc = parse_coil(raw)
    return dict(id=pc["id"], batch=pc["batch"], display=pc["display"])


def public_market(m: dict) -> dict:
    return {k: v for k, v in m.items() if not k.startswith("_")}


def party_detail(snap: dict, name: str) -> dict | None:
    m = build_market(snap)
    if not m or name not in m["_P"]:
        return None
    d = m["_P"][name]
    cx = snap["_coil"]
    code = m["code"]
    c = cx["custs"][code]
    snap_d = date.fromisoformat(snap["date"])
    coil_rows = snap["details"][code]["coils"]
    summary = next(x for x in m["parties"] if x["name"] == name)
    coils = [dict(coil_rows[i], key=f"c:{code}:{i}", **_ident(coil_rows[i]["coil"])) for i in d["coils"]]
    fg = []
    for j, how in d["fg"]:
        fr = c["fg"][j]
        fg.append(dict(row=fr["row"], coil=fr["coil"], process_date=fr["process_date"], grade=fr["grade"],
                       size=f"{fr['thick']} × {fr['width']}" if fr["thick"] else fr["width"], length=fr["length"],
                       nos=fr["nos"], qty=r3(fr["qty"]), status=fr["status"], dispatch_date=fr["dispatch_date"],
                       dispatch_text=fr["dispatch_text"], invoice=fr.get("invoice"), cus=fr["cus"], linked_by=how,
                       age=(snap_d - date.fromisoformat(fr["process_date"])).days
                       if fr["status"] == "PENDING" and fr["process_date"] else None))
    fg.sort(key=lambda x: (x["process_date"] or "", x["row"]), reverse=True)
    lines = []
    for k in d["lines"]:
        x = cx["proc_rows"][k]
        lines.append(dict(row=x["row"], date=x["date"], coil=x["coil"], cus=x["cus"], matched_coil=x["matched_coil"],
                          grade=x["grade"], thick=x["thick"], width=x["width"], length=x["length"],
                          input=r3(x["input"]), planned=r3(x["planned"]), wip=r3(x["wip"]),
                          disp=None if x["disp"] is None else r3(x["disp"]), disp_text=x["disp_text"],
                          condition=x["condition"], wo=x["wo"] or x["cust_wo"], status=line_status(x)))
    lines.sort(key=lambda x: (x["date"] or "", x["row"]), reverse=True)
    # monthly activity across the party's whole history
    act = defaultdict(lambda: dict(received=0.0, dispatched=0.0))
    for r in coils:
        if r["recv_date"]:
            act[r["recv_date"][:7]]["received"] += r["net"]
    for f in fg:
        if f["status"] == "DISPATCHED" and f["dispatch_date"]:
            act[f["dispatch_date"][:7]]["dispatched"] += f["qty"]
    activity = [dict(month=k, received=r3(v["received"]), dispatched=r3(v["dispatched"])) for k, v in sorted(act.items())]
    # inward lots (one per receipt date)
    lots = defaultdict(lambda: dict(coils=0, net=0.0, challans=set()))
    for r in coils:
        if r["recv_date"]:
            L = lots[r["recv_date"]]
            L["coils"] += 1
            L["net"] += r["net"]
            ch = c["rm"][r["idx"]].get("challan")
            if ch:
                L["challans"].add(ch)
    inward = [dict(date=k, coils=v["coils"], net=r3(v["net"]), challans=sorted(v["challans"])) for k, v in sorted(lots.items(), reverse=True)]
    issues = sorted(d["issues"], key=lambda x: (SEVERITY_ORDER[x["severity"]], x["coil"] or ""))
    return dict(date=snap["date"], market=dict(code=code, name=m["name"], file=m["file"]), party=summary,
                coils=coils, fg_rows=fg, proc_lines=lines, activity=activity, inward=inward, issues=issues)
