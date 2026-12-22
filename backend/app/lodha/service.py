"""Figures for the Lodha stock dashboard, computed from the stored workbooks of one stock date."""
from __future__ import annotations

import re
import threading
from collections import Counter, defaultdict
from datetime import date, timedelta

from . import parser, store
from .parser import EPS, aging, coil_key

_cache: dict[tuple, "Dataset"] = {}
_lock = threading.Lock()

AGING_BUCKETS = [(30, "0–30 d"), (60, "31–60 d"), (90, "61–90 d"), (180, "91–180 d"), (365, "181–365 d"), (10 ** 6, "> 1 year")]
THICK_BANDS = [(0.6, "≤ 0.6"), (1.0, "0.61–1.0"), (1.5, "1.01–1.5"), (2.0, "1.51–2.0"), (3.0, "2.01–3.0"), (99, "> 3.0")]
BOOK_ORDER = ["LODHA:LODHA", "LLP:KALAMBOLI", "LLP:MITA", "LLP:STEELEX", "LLP:HEMNIL",
              "PVT:LODHA", "PVT:KALAMBOLI", "PVT:MITA", "PVT:STEELEX", "PVT:RAMDEV"]
COMPANIES = {"LODHA": "Lodha main stock", "LLP": "Auto stock LLP", "PVT": "Auto stock PVT"}


def book_label(b: str) -> str:
    co, loc = b.split(":", 1)
    if b == "LODHA:LODHA":
        return "Lodha · main stock"
    return f"{co} · {loc.title()}"


def _bucket(v, bands):
    for lim, lab in bands:
        if v is not None and v <= lim:
            return lab
    return bands[-1][1]


def r3(x) -> float:
    return round(float(x or 0), 3)


class Dataset:
    def __init__(self, d: str | None):
        self.files = store.dataset_files(d)
        if not self.files:
            raise LookupError("No Lodha stock files uploaded yet")
        self.date = d or max(f["date"] for f in self.files)
        self.rm: list[dict] = []
        self.fg: list[dict] = []
        self.proc: list[dict] = []
        for f in self.files:
            p = store.load_parsed(f["id"])
            if f["kind"] == "processing":
                self.proc = p["rows"]
            else:
                self.rm += p["rm"]
                self.fg += p["fg"]
        for i, x in enumerate(self.rm):
            x["id"] = i
            x["open_qty"] = r3(x["rm"] + x["wip"] + x["fg"])
            x["open"] = x["open_qty"] > EPS
            x["age"] = aging(x["recv"], self.date)
            x["key"] = coil_key(x["coil"])
        for i, x in enumerate(self.fg):
            x["id"] = i
            x["age"] = aging(x["date"], self.date)
            x["key"] = coil_key(x["coil"])
            x["hold"] = bool(re.search(r"\bHOLD\b", f"{x['remark']} {x['physical']}", re.I))
        for i, x in enumerate(self.proc):
            x["id"] = i
            x["key"] = coil_key(x["coil"])
        self.books = sorted({x["book"] for x in self.rm} | {x["book"] for x in self.fg},
                            key=lambda b: (BOOK_ORDER.index(b) if b in BOOK_ORDER else 99, b))
        self._checks = None

    # ---------------------------------------------------------------- scope
    def scope(self, books: str | None):
        """books: None/'all', a company ('LODHA' / 'LLP' / 'PVT') or comma separated book ids."""
        if not books or books == "all":
            return set(self.books)
        out = set()
        for b in books.split(","):
            b = b.strip().upper()
            out |= {x for x in self.books if x == b or x.split(":")[0] == b}
        return out

    def file_info(self):
        return [dict(id=f["id"], kind=f["kind"], kind_label=f["kind_label"], name=f["name"], date=f["date"],
                     stale=f["date"] != self.date, uploaded_at=f["uploaded_at"], by=f.get("by_name") or f.get("by"))
                for f in self.files]


def dataset(d: str | None = None) -> Dataset:
    sig = (d,) + store.signature(d)
    with _lock:
        ds = _cache.get(sig)
        if ds is None:
            ds = Dataset(d)
            _cache.clear()           # one dataset in memory at a time
            _cache[sig] = ds
    return ds


def clear_cache():
    with _lock:
        _cache.clear()


# ==================================================================== summary
def _breakdown(rows, key, qty="open_qty", top=12):
    c = Counter()
    n = Counter()
    for x in rows:
        k = key(x) or "—"
        c[k] += x[qty]
        n[k] += 1
    items = [dict(name=k, qty=r3(v), count=n[k]) for k, v in c.most_common()]
    if len(items) > top:
        rest = items[top:]
        items = items[:top] + [dict(name=f"Others ({len(rest)})", qty=r3(sum(i["qty"] for i in rest)),
                                    count=sum(i["count"] for i in rest), other=True)]
    return items


def _grade(g: str) -> str:
    g = (g or "").strip().upper()
    return re.sub(r"\.0$", "", g)


def _week_start(iso: str) -> str:
    d = date.fromisoformat(iso)
    return (d - timedelta(days=d.weekday())).isoformat()


def summary(d: str | None, books: str | None = None) -> dict:
    ds = dataset(d)
    sc = ds.scope(books)
    rm_open = [x for x in ds.rm if x["book"] in sc and x["open"]]
    fg_stock = [x for x in ds.fg if x["book"] in sc and x["kind"] == "stock"]
    tot = dict(rm=r3(sum(x["rm"] for x in rm_open)), wip=r3(sum(x["wip"] for x in rm_open)),
               fg=r3(sum(x["fg"] for x in rm_open)))
    tot["total"] = r3(tot["rm"] + tot["wip"] + tot["fg"])
    tot["coils"] = len(rm_open)
    tot["rm_coils"] = sum(1 for x in rm_open if x["rm"] > EPS)
    tot["wip_coils"] = sum(1 for x in rm_open if x["wip"] > EPS)
    tot["fg_lines"] = len(fg_stock)
    tot["fg_sheet_qty"] = r3(sum(x["qty"] for x in fg_stock))
    tot["fg_hold"] = r3(sum(x["qty"] for x in fg_stock if x["hold"]))
    ref = ds.date

    # books
    books = []
    for b in ds.books:
        if b not in sc:
            continue
        ro = [x for x in ds.rm if x["book"] == b]
        op = [x for x in ro if x["open"]]
        fgb = [x for x in ds.fg if x["book"] == b]
        last_in = max((x["recv"] for x in ro if x["recv"] and x["recv"] <= ref), default=None)
        last_out = max((x["dispatch_date"] for x in fgb if x["kind"] == "dispatch" and x["dispatch_date"]
                        and x["dispatch_date"] <= ref), default=None)
        v = dict(book=b, label=book_label(b), company=b.split(":")[0], location=b.split(":")[1],
                 rm=r3(sum(x["rm"] for x in op)), wip=r3(sum(x["wip"] for x in op)), fg=r3(sum(x["fg"] for x in op)),
                 coils=len(op), history_coils=len(ro), fg_lines=sum(1 for x in fgb if x["kind"] == "stock"),
                 last_inward=last_in, last_dispatch=last_out)
        v["total"] = r3(v["rm"] + v["wip"] + v["fg"])
        v["active"] = v["total"] > EPS
        books.append(v)

    # aging of the open coils (by receive date) and of FG lying in stock (by process date)
    age_rm = Counter()
    for x in rm_open:
        age_rm[_bucket(x["age"], AGING_BUCKETS)] += x["open_qty"]
    age_fg = Counter()
    for x in fg_stock:
        age_fg[_bucket(x["age"], AGING_BUCKETS)] += x["qty"]
    aging_rows = [dict(bucket=lab, rm=r3(age_rm[lab]), fg=r3(age_fg[lab])) for _, lab in AGING_BUCKETS]

    # inward / processing / dispatch trend (last 12 weeks)
    start = _week_start(parser.days_before(ref, 7 * 11))
    weeks = []
    w = date.fromisoformat(start)
    while w.isoformat() <= ref:
        weeks.append(w.isoformat())
        w += timedelta(days=7)
    tin, tproc, tout = Counter(), Counter(), Counter()
    for x in ds.rm:
        if x["book"] in sc and x["recv"] and start <= x["recv"] <= ref:
            tin[_week_start(x["recv"])] += x["net"]
    for x in ds.fg:
        if x["book"] in sc and x["kind"] == "dispatch" and x["dispatch_date"] and start <= x["dispatch_date"] <= ref:
            tout[_week_start(x["dispatch_date"])] += x["qty"]
    proc_books = {b.split(":")[1] for b in sc}
    for x in ds.proc:
        if x["date"] and start <= x["date"] <= ref and _proc_in_scope(x, sc, proc_books):
            tproc[_week_start(x["date"])] += x["planned"]
    trend = [dict(week=wk, inward=r3(tin[wk]), processed=r3(tproc[wk]), dispatched=r3(tout[wk])) for wk in weeks]

    reserved = sorted([x for x in rm_open if re.search(r"\bRESERVE", x["remarks"], re.I)],
                      key=lambda x: -x["open_qty"])
    recent_in = sorted([x for x in ds.rm if x["book"] in sc and x["recv"] and x["recv"] >= parser.days_before(ref, 7)
                        and x["recv"] <= ref], key=lambda x: (x["recv"], x["row"]), reverse=True)
    last_proc_day = max((x["date"] for x in ds.proc if x["date"] and x["date"] <= ref
                         and _proc_in_scope(x, sc, proc_books)), default=None)
    proc_day = [x for x in ds.proc if x["date"] == last_proc_day and _proc_in_scope(x, sc, proc_books)]

    chk = checks(d)
    chk_counts = Counter(c["type"] for c in chk["items"] if c["book"] in sc or c["book"] == "*")

    return dict(
        date=ds.date, files=ds.file_info(), scope=sorted(sc), totals=tot, books=books,
        companies=[dict(id=k, label=v) for k, v in COMPANIES.items() if any(b.startswith(k + ":") for b in ds.books)],
        by_grade=_breakdown(rm_open, lambda x: _grade(x["grade"])),
        by_make=_breakdown(rm_open, lambda x: (x["make"] or "").strip("-— ").upper() or "Not given"),
        by_thick=[i for i in _breakdown(rm_open, lambda x: _bucket(x["thick"], THICK_BANDS), top=20)],
        by_finish=_breakdown(rm_open, lambda x: (x["finish"] or "").upper() or "—", top=8),
        by_point=_breakdown([x for x in rm_open if x["book"] == "LODHA:LODHA"], lambda x: (x["loc"] or "Not given").upper()[:20], top=6),
        aging=aging_rows,
        fg_by_customer=_breakdown(fg_stock, lambda x: (x["customer"] or "Not given").upper(), qty="qty", top=15),
        trend=trend,
        reserved=[_rm_view(x) for x in reserved[:25]], reserved_qty=r3(sum(x["open_qty"] for x in reserved)),
        reserved_count=len(reserved),
        recent_inward=[_rm_view(x) for x in recent_in[:30]], recent_inward_qty=r3(sum(x["net"] for x in recent_in)),
        recent_inward_count=len(recent_in),
        processing_day=dict(date=last_proc_day, lines=len(proc_day), planned=r3(sum(x["planned"] for x in proc_day)),
                            coils=len({x["key"] for x in proc_day}), wos=len({x["wo"] for x in proc_day}),
                            rows=[_proc_view(x) for x in proc_day[:40]]),
        oldest=[_rm_view(x) for x in sorted(rm_open, key=lambda x: -(x["age"] or 0))[:10]],
        checks=dict(chk_counts), checks_total=sum(chk_counts.values()),
    )


def _proc_in_scope(x, sc, locs) -> bool:
    if len(sc) >= 8:                         # all books — every processing line counts
        return True
    loc = x["loc"]
    if loc in ("NEO", "NE0"):
        loc = "LODHA"
    if loc in ("1539", "1556", "1443", "1266"):
        loc = "KALAMBOLI"
    return loc in locs and any(b.startswith("LLP:") or b == "LODHA:LODHA" for b in sc)


# ==================================================================== row views
def _rm_view(x) -> dict:
    return {k: x.get(k) for k in ("id", "book", "coil", "alt", "recv", "age", "make", "invoice", "grade", "thick", "width",
                                  "length", "finish", "coating", "edge", "net", "disp", "rm", "wip", "fg", "scrap",
                                  "open_qty", "open", "remarks", "loc", "physical", "closed_mark", "row", "sheet")} | {
        "book_label": book_label(x["book"])}


def _fg_view(x) -> dict:
    return {k: x.get(k) for k in ("id", "book", "coil", "alt", "date", "age", "grade", "finish", "thick", "width", "length",
                                  "nos", "qty", "customer", "dispatch", "dispatch_date", "kind", "remark", "hold", "loc",
                                  "row", "sheet")} | {"book_label": book_label(x["book"])}


def _proc_view(x) -> dict:
    return {k: x.get(k) for k in ("id", "date", "wo", "coil", "net", "grade", "thick", "width", "length", "slits", "planned",
                                  "wip", "dispatched", "customer", "loc", "process", "remark", "row")}


def _match(q: str, *fields) -> bool:
    if not q:
        return True
    qk = coil_key(q)
    hay = " ".join(str(f or "") for f in fields).upper()
    return all(t in hay for t in q.upper().split()) or (len(qk) >= 3 and qk in coil_key(hay))


def _num_between(v, lo, hi) -> bool:
    if lo is None and hi is None:
        return True
    if v is None:
        return False
    return (lo is None or v >= lo - 1e-9) and (hi is None or v <= hi + 1e-9)


# ==================================================================== lists
def rm_list(d, books=None, status="open", q="", grade="", make="", aging_bucket="", thick_min=None, thick_max=None,
            stage="", limit=3000):
    ds = dataset(d)
    sc = ds.scope(books)
    out = []
    for x in ds.rm:
        if x["book"] not in sc:
            continue
        if status == "open" and not x["open"]:
            continue
        if status == "closed" and x["open"]:
            continue
        if stage and not x.get(stage, 0) > EPS:
            continue
        if grade and _grade(x["grade"]) != grade.upper():
            continue
        if make and (x["make"] or "Not given").upper() != make.upper() and not (make == "Not given" and not x["make"]):
            continue
        if aging_bucket and _bucket(x["age"], AGING_BUCKETS) != aging_bucket:
            continue
        if not _num_between(x["thick"], thick_min, thick_max):
            continue
        if not _match(q, x["coil"], x["alt"], x["grade"], x["make"], x["invoice"], x["remarks"], x["finish"]):
            continue
        out.append(x)
    out.sort(key=lambda x: (x["recv"] or "", x["row"]), reverse=True)
    tot = dict(rm=r3(sum(x["rm"] for x in out)), wip=r3(sum(x["wip"] for x in out)), fg=r3(sum(x["fg"] for x in out)),
               net=r3(sum(x["net"] for x in out)), count=len(out))
    tot["open_qty"] = r3(tot["rm"] + tot["wip"] + tot["fg"])
    grades = sorted({_grade(x["grade"]) for x in ds.rm if x["book"] in sc and x["open"] and x["grade"]})
    makes = sorted({(x["make"] or "").upper() for x in ds.rm if x["book"] in sc and x["open"] and x["make"]})
    return dict(date=ds.date, rows=[_rm_view(x) for x in out[:limit]], total=tot, truncated=len(out) > limit,
                grades=grades, makes=makes, aging_buckets=[b for _, b in AGING_BUCKETS])


def fg_list(d, books=None, status="stock", q="", customer="", grade="", limit=3000):
    ds = dataset(d)
    sc = ds.scope(books)
    out = []
    for x in ds.fg:
        if x["book"] not in sc:
            continue
        if status == "stock" and x["kind"] != "stock":
            continue
        if status == "hold" and not (x["kind"] == "stock" and x["hold"]):
            continue
        if status in ("dispatch", "transfer", "replan", "scrap") and x["kind"] != status:
            continue
        if customer and (x["customer"] or "Not given").upper() != customer.upper():
            continue
        if grade and _grade(x["grade"]) != grade.upper():
            continue
        if not _match(q, x["coil"], x["alt"], x["customer"], x["grade"], x["remark"], x["dispatch"]):
            continue
        out.append(x)
    out.sort(key=lambda x: (x["date"] or "", x["row"]), reverse=True)
    customers = sorted({(x["customer"] or "Not given").upper() for x in ds.fg if x["book"] in sc and x["kind"] == "stock"})
    grades = sorted({_grade(x["grade"]) for x in ds.fg if x["book"] in sc and x["kind"] == "stock" and x["grade"]})
    return dict(date=ds.date, rows=[_fg_view(x) for x in out[:limit]], truncated=len(out) > limit,
                total=dict(qty=r3(sum(x["qty"] for x in out)), count=len(out),
                           nos=int(sum(x["nos"] or 0 for x in out)),
                           coils=len({x["key"] for x in out})), customers=customers, grades=grades)


def processing_list(d, q="", loc="", process="", wip_only=False, date_from=None, date_to=None, limit=3000):
    ds = dataset(d)
    out = []
    for x in ds.proc:
        if wip_only and not x["wip"] > EPS:
            continue
        if loc and x["loc"] != loc.upper():
            continue
        if process and x["process"] != process.upper():
            continue
        if date_from and (not x["date"] or x["date"] < date_from):
            continue
        if date_to and (not x["date"] or x["date"] > date_to):
            continue
        if not _match(q, x["coil"], x["wo"], x["customer"], x["grade"]):
            continue
        out.append(x)
    out.sort(key=lambda x: (x["date"] or "", x["row"]), reverse=True)
    daily = Counter()
    ref = ds.date
    for x in ds.proc:
        if x["date"] and parser.days_before(ref, 29) <= x["date"] <= ref:
            daily[x["date"]] += x["planned"]
    days = []
    cur = date.fromisoformat(parser.days_before(ref, 29))
    while cur.isoformat() <= ref:
        days.append(dict(date=cur.isoformat(), planned=r3(daily[cur.isoformat()])))
        cur += timedelta(days=1)
    locs = Counter(x["loc"] for x in ds.proc if x["loc"])
    procs = Counter(x["process"] for x in ds.proc if x["process"])
    wip_by_loc = Counter()
    for x in ds.proc:
        if x["wip"] > EPS:
            wip_by_loc[x["loc"] or "—"] += x["wip"]
    return dict(date=ds.date, rows=[_proc_view(x) for x in out[:limit]], truncated=len(out) > limit,
                total=dict(planned=r3(sum(x["planned"] for x in out)), wip=r3(sum(x["wip"] for x in out)),
                           dispatched=r3(sum(x["dispatched"] for x in out)), count=len(out),
                           coils=len({x["key"] for x in out}), wos=len({x["wo"] for x in out})),
                daily=days, locations=[k for k, _ in locs.most_common(15)], processes=[k for k, _ in procs.most_common()],
                wip_by_loc=[dict(name=k, qty=r3(v)) for k, v in wip_by_loc.most_common()],
                has_file=bool(ds.proc))


# ==================================================================== one coil
def coil(d, no: str) -> dict:
    ds = dataset(d)
    k = coil_key(no)
    if not k:
        return dict(found=False)

    def hit(x):
        return x["key"] == k or (x.get("alt") and coil_key(x["alt"]) == k)

    rm = [x for x in ds.rm if hit(x)]
    if not rm:      # FG / processing coil numbers sometimes carry an old number in brackets: 'N-299 ( NL-717 )'
        rm = [x for x in ds.rm if len(k) >= 6 and (k in x["key"] or x["key"] in k and len(x["key"]) >= 6)]
    keys = {x["key"] for x in rm} | {k}
    fg = [x for x in ds.fg if x["key"] in keys or hit(x)]
    pr = [x for x in ds.proc if x["key"] in keys]
    events = []
    for x in rm:
        if x["recv"]:
            events.append(dict(date=x["recv"], kind="inward", text=f"Received in {book_label(x['book'])} — {x['net']:.3f} MT"
                               + (f" ({x['make']})" if x["make"] else "")))
    for x in pr:
        if x["date"]:
            events.append(dict(date=x["date"], kind="processing",
                               text=f"{x['process'] or 'Processing'} {x['wo']} — {x['planned']:.3f} MT for {x['customer'] or '—'}"
                               + (f" · WIP {x['wip']:.3f}" if x["wip"] > EPS else "")))
    for x in fg:
        if x["kind"] != "stock" and (x["dispatch_date"] or x["date"]):
            events.append(dict(date=x["dispatch_date"] or x["date"], kind=x["kind"],
                               text=f"{x['kind'].title()} {x['qty']:.3f} MT — {x['customer'] or ''} {x['dispatch']}".strip()))
    events.sort(key=lambda e: e["date"])
    return dict(found=bool(rm or fg or pr), query=no, date=ds.date, rm=[_rm_view(x) for x in rm],
                fg=[_fg_view(x) for x in fg], processing=[_proc_view(x) for x in pr], events=events[-200:],
                totals=dict(net=r3(sum(x["net"] for x in rm)), rm=r3(sum(x["rm"] for x in rm)),
                            wip=r3(sum(x["wip"] for x in rm)), fg=r3(sum(x["fg"] for x in rm)),
                            fg_stock_lines=sum(1 for x in fg if x["kind"] == "stock"),
                            fg_stock_qty=r3(sum(x["qty"] for x in fg if x["kind"] == "stock")),
                            dispatched=r3(sum(x["qty"] for x in fg if x["kind"] == "dispatch"))))


def search(d, q: str, limit=12) -> dict:
    ds = dataset(d)
    qk = coil_key(q)
    if len(qk) < 2:
        return dict(results=[])
    seen, out = set(), []
    for x in sorted(ds.rm, key=lambda x: (not x["open"], -(x["recv"] or "0000").__len__())):
        if qk in x["key"] or (x["alt"] and qk in coil_key(x["alt"])):
            if x["key"] in seen:
                continue
            seen.add(x["key"])
            out.append(dict(coil=x["coil"], book=x["book"], book_label=book_label(x["book"]), grade=x["grade"], thick=x["thick"],
                            width=x["width"], open=x["open"], open_qty=x["open_qty"], recv=x["recv"], source="RM"))
            if len(out) >= limit:
                break
    if len(out) < limit:
        for x in ds.fg:
            if qk in x["key"] and x["key"] not in seen:
                seen.add(x["key"])
                out.append(dict(coil=x["coil"], book=x["book"], book_label=book_label(x["book"]), grade=x["grade"],
                                thick=x["thick"], width=x["width"], open=x["kind"] == "stock", open_qty=x["qty"],
                                recv=x["date"], source="FG"))
                if len(out) >= limit:
                    break
    out.sort(key=lambda r: (not r["open"], not r["coil"].upper().startswith(q.upper())))
    return dict(results=out)


# ==================================================================== data checks
def checks(d) -> dict:
    ds = dataset(d)
    if ds._checks is not None:
        return ds._checks
    items = []
    # 1. FG on the RM sheet vs FG lines still in stock on the FG sheet — per coil, per book
    for b in ds.books:
        rmfg = defaultdict(float)
        names = {}
        for x in ds.rm:
            if x["book"] == b and x["fg"] > EPS:
                rmfg[x["key"]] += x["fg"]
                names[x["key"]] = x["coil"]
        fgs = defaultdict(float)
        for x in ds.fg:
            if x["book"] == b and x["kind"] == "stock":
                fgs[x["key"]] += x["qty"]
                names.setdefault(x["key"], x["coil"])
        for k in set(rmfg) | set(fgs):
            a, f = rmfg.get(k, 0.0), fgs.get(k, 0.0)
            if abs(a - f) > 0.02:
                items.append(dict(type="fg_mismatch", severity="warning" if min(a, f) > EPS else "review", book=b,
                                  coil=names[k], rm_sheet=r3(a), fg_sheet=r3(f), diff=r3(a - f),
                                  text=f"RM sheet says FG {a:.3f} MT, FG sheet has {f:.3f} MT in stock"))
    # 2. WIP on the RM sheet vs WIP in the processing file — per coil (only when a processing file is loaded)
    if ds.proc:
        pw = defaultdict(float)
        pnames = {}
        for x in ds.proc:
            if x["wip"] > EPS:
                pw[x["key"]] += x["wip"]
                pnames[x["key"]] = x["coil"]
        rw = defaultdict(float)
        rb = {}
        for x in ds.rm:
            if x["wip"] > EPS:
                rw[x["key"]] += x["wip"]
                rb[x["key"]] = (x["book"], x["coil"])
        for k in set(pw) | set(rw):
            a, p = rw.get(k, 0.0), pw.get(k, 0.0)
            if abs(a - p) > 0.02:
                b, name = rb.get(k, ("*", pnames.get(k, k)))
                items.append(dict(type="wip_mismatch", severity="warning" if min(a, p) > EPS else "review", book=b, coil=name,
                                  rm_sheet=r3(a), processing=r3(p), diff=r3(a - p),
                                  text=f"RM sheet WIP {a:.3f} MT, processing file WIP {p:.3f} MT"))
    # 3. marked CLOSED but stock still shown
    for x in ds.rm:
        if x["closed_mark"] and x["open"]:
            items.append(dict(type="closed_with_stock", severity="warning", book=x["book"], coil=x["coil"],
                              rm_sheet=x["open_qty"], text=f"Marked CLOSED but {x['open_qty']:.3f} MT still open (row {x['row']})"))
    # 4. the same coil number open twice in one book
    seen = defaultdict(list)
    for x in ds.rm:
        if x["open"]:
            seen[(x["book"], x["key"])].append(x)
    for (b, k), xs in seen.items():
        if not k:
            items.append(dict(type="no_coil", severity="review", book=b, coil="(no coil no.)",
                              rm_sheet=r3(sum(x["open_qty"] for x in xs)),
                              text=f"{len(xs)} open row(s) without a coil number: rows " + ", ".join(str(x["row"]) for x in xs[:12])))
            continue
        if len(xs) > 1:
            items.append(dict(type="duplicate_coil", severity="review", book=b, coil=xs[0]["coil"],
                              rm_sheet=r3(sum(x["open_qty"] for x in xs)),
                              text=f"Open on {len(xs)} rows: " + ", ".join(str(x["row"]) for x in xs)))
    # 5. negative balances
    for x in ds.rm:
        if min(x["rm"], x["wip"], x["fg"]) < -EPS:
            items.append(dict(type="negative", severity="critical", book=x["book"], coil=x["coil"], rm_sheet=x["open_qty"],
                              text=f"Negative balance on row {x['row']} (RM {x['rm']}, WIP {x['wip']}, FG {x['fg']})"))
    # 6. sheet balance: net − dispatched − RM − WIP − FG − scrap should be 0
    for x in ds.rm:
        if x["open"]:
            bal = x["net"] - x["disp"] - x["rm"] - x["wip"] - x["fg"] - x["scrap"]
            if abs(bal) > 0.05:
                items.append(dict(type="balance", severity="review", book=x["book"], coil=x["coil"], rm_sheet=x["open_qty"],
                                  diff=r3(bal), text=f"Net {x['net']:.3f} − dispatched − RM − WIP − FG − scrap leaves {bal:.3f} MT"))
    order = {"critical": 0, "warning": 1, "review": 2}
    items.sort(key=lambda c: (order.get(c["severity"], 3), c["type"], -abs(c.get("diff") or c.get("rm_sheet") or 0)))
    for c in items:
        c["book_label"] = book_label(c["book"]) if c["book"] != "*" else "Processing file only"
    ds._checks = dict(date=ds.date, items=items, counts=dict(Counter(c["type"] for c in items)))
    return ds._checks


CHECK_LABELS = {
    "fg_mismatch": "FG: RM sheet vs FG sheet",
    "wip_mismatch": "WIP: RM sheet vs processing file",
    "closed_with_stock": "Marked CLOSED but stock left",
    "duplicate_coil": "Same coil open twice",
    "negative": "Negative balance",
    "balance": "Row does not balance",
    "no_coil": "Open stock without a coil number",
}
