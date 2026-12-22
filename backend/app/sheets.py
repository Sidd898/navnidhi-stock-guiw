"""In-app Excel editor: read any worksheet of the session's live workbooks and edit cells like in Excel.

* Reading is windowed (rows start..start+count) so 10 000-row sheets open instantly; formats, fonts, fills,
  column widths, frozen panes and merged cells come from the workbook itself.
* Writing goes through rm.workbook.SheetBook (direct XML edit): every other byte, style and formula of the
  workbook stays exactly as it was. Formulas in edited rows are re-evaluated (app/formula.py) so the cached
  results the dashboards read stay right; Excel recalculates everything on open.
* Each save is checked against the value the user saw (no silent overwrite of a concurrent change), logged
  cell by cell in sheet_edits + History, and the dashboards / RM register follow in the background.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
import zipfile
from collections import OrderedDict
from datetime import date
from pathlib import Path

from lxml import etree
from openpyxl.utils import column_index_from_string

from . import activity, store, workspace
from .config import CUSTOMERS
from .formula import Evaluator, Unsupported
from . import sheetmodel
from .rm import db, workbook as wbk
from .xlsx_style import css, date_to_serial, display, parse_date_input, read_styles, serial_to_date

log = logging.getLogger("navnidhi.sheets")
M = wbk.M
NS_R = wbk.NS_R
PROC_CODE = "_PROCESSING"
BILL_CODE = "_BILLING"
MAX_WINDOW = 400
NUM_RX = re.compile(r"^[+-]?(\d{1,3}(,\d{2,3})+|\d+)?(\.\d+)?$")


class SheetError(Exception):
    def __init__(self, msg, status=400, extra=None):
        super().__init__(msg)
        self.status, self.extra = status, extra or {}


# ------------------------------------------------------------------ which workbooks exist
def _live_manifest() -> dict:
    p = workspace.data_dir() / "rm_workbooks" / "manifest.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _label(code: str) -> str:
    if code == PROC_CODE:
        return "Job Work Processing"
    if code == BILL_CODE:
        return "Billing details"
    c = next((x for x in CUSTOMERS if x["code"] == code), None)
    return c["name"] if c else code


def workbooks() -> list[dict]:
    out = []
    root = workspace.data_dir() / "rm_workbooks"
    for code, m in _live_manifest().items():
        p = root / code / (m.get("file") or "")
        if not m.get("file") or not p.is_file():
            continue
        out.append(dict(code=code, label=_label(code), file=m["file"], kind="processing" if code == PROC_CODE else "customer",
                        size=p.stat().st_size, modified=p.stat().st_mtime, source_id=m.get("source_id"),
                        writes=int(m.get("writes") or 0), sheets=_sheet_list(p), refreshing=code in _jobs_for()))
    try:
        from .rm import billing
        bm = billing._meta()
        if bm and bm.get("file"):
            bp = billing._bill_dir() / bm["file"]
            if bp.is_file():
                out.append(dict(code=BILL_CODE, label=_label(BILL_CODE), file=bm["file"], kind="billing", size=bp.stat().st_size,
                                modified=bp.stat().st_mtime, writes=0, sheets=_sheet_list(bp), refreshing=False))
    except Exception:  # noqa: BLE001
        pass
    # processing file first, then customers in the admin's order (catch-all market last), billing at the end —
    # this order gives the Alt+1…9 shortcuts of the editor: Processing, NG, Llabdhi, UB …
    from . import config
    regs = [c for c in config.CUSTOMERS if not c.get("catch_all")] + [c for c in config.CUSTOMERS if c.get("catch_all")]
    rank = {c["code"]: i for i, c in enumerate(regs)}
    out.sort(key=lambda w: (w["kind"] != "processing", w["kind"] == "billing", rank.get(w["code"], 999), w["label"]))
    return out


def _path_of(code: str) -> Path:
    if code == BILL_CODE:
        from .rm import billing
        bm = billing._meta() or {}
        p = billing._bill_dir() / (bm.get("file") or "")
    else:
        m = _live_manifest().get(code)
        if not m:
            raise SheetError(f"No workbook for {code} in this session", 404)
        p = workspace.data_dir() / "rm_workbooks" / code / m["file"]
    if not p.is_file():
        raise SheetError("Workbook file not found", 404)
    return p


def _lock(code: str, path: Path):
    from .rm import service as svc
    return wbk.file_lock(path) if code == BILL_CODE else svc._live_lock(code)


_sheet_cache: dict = {}


def _sheet_list(path: Path) -> list[dict]:
    st = path.stat()
    key = (str(path), st.st_mtime_ns)
    if key in _sheet_cache:
        return _sheet_cache[key]
    with zipfile.ZipFile(path) as z:
        wb = etree.fromstring(z.read("xl/workbook.xml"))
    out = []
    for sh in wb.find(M + "sheets"):
        out.append(dict(name=sh.get("name"), hidden=sh.get("state") in ("hidden", "veryHidden")))
    while len(_sheet_cache) > 64:
        del _sheet_cache[next(iter(_sheet_cache))]
    _sheet_cache[key] = out
    return out


# ------------------------------------------------------------------ cached read view of one sheet
LAST_CELL_RE = re.compile(rb'<c\b[^>]*?\sr="([A-Z]+)\d+"')


class _View:
    def __init__(self, path: Path, sheet: str, book: wbk.SheetBook | None = None, styles: list | None = None):
        self.path, self.sheet = Path(path), sheet
        self.book = book or wbk.SheetBook(path, sheet)
        if styles is None:
            with zipfile.ZipFile(path) as z:
                names = set(z.namelist())
                st = z.read("xl/styles.xml") if "xl/styles.xml" in names else None
                theme = z.read("xl/theme/theme1.xml") if "xl/theme/theme1.xml" in names else None
            styles = read_styles(st, theme)
        self.styles = styles
        self._derive()

    def fork(self) -> "_View":
        """A private copy for editing (no file read)."""
        return _View(self.path, self.sheet, self.book.clone(), self.styles)

    def after_save(self) -> "_View":
        """This (edited, just saved) view, refreshed to describe the new file."""
        self.book.after_save()
        self._derive()
        return self

    def _derive(self):
        self.nums = [r[0] for r in self.book.row_list]
        head, tail = self.book.head, self.book.tail
        self.cols = {}
        for m in re.finditer(rb"<col\b([^>]*)/?>", head):
            a = m.group(1)
            g = lambda k: (re.search(rb'\b' + k + rb'="([^"]*)"', a) or [None, None])[1]  # noqa: E731
            lo, hi = int(g(b"min") or 1), int(g(b"max") or 1)
            w = float(g(b"width") or 0) if g(b"width") else None
            hidden = g(b"hidden") in (b"1", b"true")
            style = g(b"style")
            for i in range(lo, min(hi, 300) + 1):
                self.cols[i] = dict(w=w, hidden=hidden, style=int(style) if style else None)
        dcw = re.search(rb'defaultColWidth="([\d.]+)"', head)
        bcw = re.search(rb'baseColWidth="([\d.]+)"', head)
        self.default_w = float(dcw.group(1)) if dcw else (float(bcw.group(1)) + 0.71 if bcw else 8.43)
        pane = re.search(rb"<pane\b([^>]*)/?>", head)
        self.frozen_rows = self.frozen_cols = 0
        if pane and b'frozen' in pane.group(1):
            ys = re.search(rb'ySplit="([\d.]+)"', pane.group(1))
            xs = re.search(rb'xSplit="([\d.]+)"', pane.group(1))
            self.frozen_rows = int(float(ys.group(1))) if ys else 0
            self.frozen_cols = int(float(xs.group(1))) if xs else 0
        self.merges = []
        for m in re.finditer(rb'<mergeCell\s+ref="([A-Z]+\d+):([A-Z]+\d+)"', tail):
            (c1, r1), (c2, r2) = wbk.split_ref(m.group(1).decode()), wbk.split_ref(m.group(2).decode())
            self.merges.append([r1, column_index_from_string(c1), r2, column_index_from_string(c2)])
        self.max_row = self.nums[-1] if self.nums else 0
        self.last_data = self.book.last_data_row()
        mc = 0
        dim = re.search(rb'<dimension\s+ref="[A-Z]+\d+:([A-Z]+)\d+"', head)
        if dim:
            mc = column_index_from_string(dim.group(1).decode())
        seen = set()
        for _, b in self.book.row_list[-200:] + self.book.row_list[:60]:
            k = b.rfind(b"<c ")                          # cells are in column order: the last one is the widest
            while k >= 0:
                cm = LAST_CELL_RE.match(b, k)
                if cm:
                    letters = cm.group(1)
                    if letters not in seen:
                        seen.add(letters)
                        mc = max(mc, column_index_from_string(letters.decode()))
                    break
                k = b.rfind(b"<c ", 0, k)
        self.max_col = max(mc, 1)

    def style(self, s) -> dict:
        try:
            return self.styles[int(s)] if s is not None else self.styles[0]
        except (IndexError, ValueError):
            return self.styles[0]

    def cell(self, c) -> dict:
        """value / display / edit text / formula of one <c> element."""
        t, s = c.get("t"), c.get("s")
        st = self.style(s)
        v = c.find(M + "v")
        value = None
        if t == "inlineStr":
            value = "".join(x.text or "" for x in c.iter(M + "t"))
        elif v is not None and v.text is not None:
            if t == "s":
                value = self.book._shared_string(int(v.text))
            elif t in ("str", "e"):
                value = wbk._unescape(v.text)
            elif t == "b":
                value = v.text in ("1", "true")
            else:
                try:
                    value = float(v.text)
                except ValueError:
                    value = v.text
        fx = self.book.formula_of(c)
        return dict(value=value, formula=fx, style=int(s) if s is not None else 0, display=display(value, st),
                    edit=fx or edit_text(value, st))

    def _live_today(self, num: int, raw: dict, cells: dict):
        """Show TODAY()-based formulas (TODAY, AGING = TODAY - date …) with today's value, like Excel on open.

        Only formulas that reference cells of the same row are re-evaluated; the file itself is untouched."""
        from .formula import references
        vals = {f"{k}{num}": x["value"] for k, x in raw.items()}
        volatile = set()
        for _ in range(3):
            for k, x in raw.items():
                fx = x["formula"]
                if not fx or f"{k}{num}" in volatile:
                    continue
                try:
                    refs = references(fx)
                except Exception:  # noqa: BLE001
                    continue
                if any(not r.endswith(str(num)) or not re.fullmatch(r"[A-Z]{1,3}" + str(num), r) for r in refs):
                    continue
                if "TODAY" in fx.upper() or refs & volatile:
                    volatile.add(f"{k}{num}")
                    try:
                        v = Evaluator(lambda r: vals.get(r), today=date.today()).eval_formula(fx)
                    except Exception:  # noqa: BLE001
                        continue
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        v = float(v)
                    vals[f"{k}{num}"] = v
                    cells[k][0] = display(v, self.style(x["style"]))

    def rows(self, start: int, count: int) -> list:
        import bisect
        i = bisect.bisect_left(self.nums, start)
        out = []
        end = start + count
        while i < len(self.nums) and self.nums[i] < end:
            num, b = self.book.row_list[i]
            if wbk.HAS_VALUE_RE.search(b) or b"<f" in b or b' s="' in b:
                row = self.book._parse(b)
                cells = {}
                raw = {}
                for c in row:
                    ref = c.get("r")
                    if not ref:
                        continue
                    col = re.match(r"[A-Z]+", ref).group(0)
                    d = self.cell(c)
                    if d["value"] is None and not d["formula"] and not d["style"]:
                        continue
                    cells[col] = [d["display"], d["edit"], 1 if d["formula"] else 0, d["style"],
                                  1 if isinstance(d["value"], float) else 0]
                    raw[col] = d
                if any(x["formula"] and "TODAY" in x["formula"].upper() for x in raw.values()):
                    self._live_today(num, raw, cells)
                if cells:
                    out.append([num, cells])
            i += 1
        return out


def edit_text(value, st: dict) -> str:
    """What the formula bar shows for a constant (dates as dd.mm.yyyy, numbers in full)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        if st.get("date"):
            dt = serial_to_date(value)
            if dt:
                return dt.strftime("%d.%m.%Y") if dt.hour == dt.minute == 0 else dt.strftime("%d.%m.%Y %H:%M")
        return str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(round(value, 10))
    return str(value)


_views: "OrderedDict[tuple, _View]" = OrderedDict()
_views_lock = threading.Lock()


def _vkey(path: Path, sheet: str) -> tuple:
    st = path.stat()
    return (str(path), st.st_mtime_ns, st.st_size, sheet)


def _put_view(key: tuple, v: _View):
    with _views_lock:
        for k in [k for k in _views if k[0] == key[0] and k[3] == key[3]]:
            del _views[k]
        _views[key] = v
        while len(_views) > 6:
            _views.popitem(last=False)


def _mkey(code: str, sheet: str) -> tuple:
    return _vkey(_path_of(code), sheet) + (date.today().isoformat(),)   # TODAY() formulas change at midnight


def model(code: str, sheet: str) -> sheetmodel.SheetModel:
    """The cached read model (every display / edit text of the sheet) for the current file version."""
    return sheetmodel.get(_mkey(code, sheet), lambda: view(code, sheet))


def prebuild(code: str, sheet: str):
    """Build the model in the background (opening a sheet) so the first filter / find is instant."""
    try:
        key = _mkey(code, sheet)
    except (SheetError, OSError):
        return
    if sheetmodel.cached(key) is not None or sheetmodel.is_building(key):
        return
    def run():
        try:
            time.sleep(0.25)            # let the requests that open the sheet (meta + first rows) answer first
            model(code, sheet)
        except Exception:  # noqa: BLE001
            log.debug("model prebuild failed for %s/%s", code, sheet, exc_info=True)
    threading.Thread(target=run, name=f"sheet-model-{code}", daemon=True).start()


def view(code: str, sheet: str) -> _View:
    path = _path_of(code)
    key = _vkey(path, sheet)
    with _views_lock:
        v = _views.get(key)
        if v:
            _views.move_to_end(key)
            return v
    try:
        v = _View(path, sheet)
    except wbk.WorkbookError as exc:
        raise SheetError(str(exc), 404) from None
    _put_view(key, v)
    return v


def _col_px(v: _View, i: int) -> int:
    c = v.cols.get(i) or {}
    if c.get("hidden"):
        return 0
    w = c.get("w") or v.default_w
    return max(24, min(600, int(w * 7 + 5)))


def sheet_meta(code: str, sheet: str | None = None) -> dict:
    if not sheet:
        lst = [x for x in _sheet_list(_path_of(code)) if not x.get("hidden")] or _sheet_list(_path_of(code))
        tpl = _template(code) if not code.startswith("_") else None
        names = [x["name"] for x in lst]
        sheet = tpl["sheet"] if tpl and tpl.get("sheet") in names else (names[0] if names else "")
    v = view(code, sheet)
    path = _path_of(code)
    ncols = min(max(v.max_col + 3, 12), 300)
    hdr = header_row_guess(code, sheet, v)
    prebuild(code, sheet)
    return dict(code=code, label=_label(code), file=path.name, sheet=sheet, sheets=_sheet_list(path),
                max_row=v.max_row, last_data_row=v.last_data, max_col=v.max_col, ncols=ncols,
                grid_rows=min(1_048_576, max(v.last_data + 200, 60)),
                widths=[_col_px(v, i) for i in range(1, ncols + 1)], frozen_rows=v.frozen_rows, frozen_cols=v.frozen_cols,
                merges=v.merges[:2000], styles=[css(s) for s in v.styles], header_row=hdr,
                filter_row=filter_row_guess(code, sheet, v, hdr),
                version=f"{path.stat().st_mtime_ns}-{path.stat().st_size}", rm_sheet=_is_rm_sheet(code, sheet))


def rows(code: str, sheet: str, start: int, count: int) -> dict:
    start, count = max(1, int(start)), max(1, min(int(count), MAX_WINDOW))
    m = sheetmodel.cached(_mkey(code, sheet))
    if m is None:
        # model still building (first moments after opening): scan just this window with the same fast scanner
        prebuild(code, sheet)
        return dict(start=start, count=count, rows=sheetmodel.window_of(view(code, sheet), start, count))
    return dict(start=start, count=count, rows=m.window(start, count))


_DATEISH = re.compile(r"^\d{1,2}[./-]\d{1,2}[./-]\d{2,4}$")


def filter_row_guess(code: str, sheet: str, v: _View, hdr: int | None) -> int | None:
    """The sheet's own heading row — where Excel's AutoFilter drop-downs go (Ctrl+Shift+L on the data).
    Known RM / processing sheets use their template header; any other sheet: the row among the first 25 with
    the most text headings (≥ 3), followed by data. Ties → the lower row (two-row headings filter on the lower)."""
    if hdr:
        return hdr
    try:
        win = rows(code, sheet, 1, 25)["rows"]
    except Exception:  # noqa: BLE001
        return None
    best, best_n = None, 0
    for n, cells in win:
        texts = nums = 0
        for x in cells.values():
            d = str(x[0] or "").strip()
            if not d:
                continue
            if x[4] or _DATEISH.match(d) or NUM_RX.match(d.replace(" ", "")):
                nums += 1
            elif not x[2]:
                texts += 1
        if nums >= 2:
            break                             # first data row: the heading is above it
        if texts >= 3 and texts >= best_n:
            best, best_n = n, texts
    if best is None or (v.last_data or 0) < best:
        return None
    return best


def header_row_guess(code: str, sheet: str, v: _View) -> int | None:
    tpl = _template(code)
    if tpl and tpl.get("sheet", "").strip() == sheet.strip():
        return int(tpl.get("header_row") or 1)
    if code == PROC_CODE:
        try:
            from .rm import processing as proc
            return proc.proc_columns(v.book)[0]
        except Exception:  # noqa: BLE001
            return None
    return None


def _template(code: str) -> dict | None:
    if code.startswith("_"):
        return None
    try:
        from .rm import service as svc
        with db.conn() as c:
            return svc.current_template(c, code)
    except Exception:  # noqa: BLE001
        return None


def _is_rm_sheet(code: str, sheet: str) -> bool:
    tpl = _template(code)
    return bool(tpl and tpl.get("sheet", "").strip() == sheet.strip())


# ------------------------------------------------------------------ search
def find(code: str, sheet: str, q: str, limit: int = 300) -> list[dict]:
    q = (q or "").strip().upper()
    if not q:
        return []
    m = model(code, sheet)
    up = m.upper_map()
    out = []
    for num in m.nums:
        for col, (disp_u, fx_u) in up[num].items():
            if q in disp_u or (fx_u and q in fx_u):
                out.append(dict(ref=f"{col}{num}", row=num, col=col, display=m.rows[num][col][0]))
                if len(out) >= limit:
                    return out
    return out


# ------------------------------------------------------------------ Excel-style filters
def _all_display(code: str, sheet: str) -> dict:
    """{row: {col: display}} of the whole sheet (cached with the model, rebuilt whenever the file changes)."""
    return model(code, sheet).display_map()


def _norm_val(x) -> str:
    return " ".join(str(x or "").split())


def _flt_match(val: str, f: dict) -> bool:
    val = _norm_val(val)
    if f.get("values") is not None or f.get("blanks") is not None:
        if not val:
            return bool(f.get("blanks"))
        return val in f["_set"]
    txt = _norm_val(f.get("text")).upper()
    if not txt:
        return True
    u = val.upper()
    op = f.get("op") or "contains"
    if op == "equals":
        return u == txt
    if op == "begins":
        return u.startswith(txt)
    if op == "ends":
        return u.endswith(txt)
    if op == "not":
        return txt not in u
    if op in ("gt", "lt", "ge", "le"):
        try:
            a, b = float(val.replace(",", "")), float(txt.replace(",", ""))
        except ValueError:
            return False
        return {"gt": a > b, "lt": a < b, "ge": a >= b, "le": a <= b}[op]
    return txt in u


def filter_rows(code: str, sheet: str, start: int, filters: list[dict], values_for: str | None = None,
                limit_values: int = 2000) -> dict:
    """Rows (start..last data row) that pass every column filter, like Excel's AutoFilter, plus — for the column
    whose dropdown is open — its distinct values among the rows that pass the *other* filters."""
    v = view(code, sheet)
    data = _all_display(code, sheet)
    start = max(1, int(start or 1))
    end = max(v.last_data or 0, start)
    flts = []
    for f in filters or []:
        col = str(f.get("col") or "").upper()
        if not re.fullmatch(r"[A-Z]{1,3}", col):
            continue
        f = dict(f, col=col)
        if f.get("values") is not None:
            f["_set"] = {_norm_val(x) for x in f["values"]}
        flts.append(f)
    rows_ok, counts, blanks, base = [], {}, 0, 0
    vf = (values_for or "").upper() or None
    for n in range(start, end + 1):
        cells = data.get(n) or {}
        fails = [f["col"] for f in flts if not _flt_match(cells.get(f["col"], ""), f)]
        if not fails:
            rows_ok.append(n)
        if vf and (not fails or fails == [vf]):
            base += 1
            val = _norm_val(cells.get(vf, ""))
            if val:
                counts[val] = counts.get(val, 0) + 1
            else:
                blanks += 1
    out = dict(rows=rows_ok, total=end - start + 1, start=start, end=end, shown=len(rows_ok))
    if vf:
        def key(kv):
            t = kv[0].replace(",", "")
            try:
                return (0, float(t), "")
            except ValueError:
                pass
            m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", kv[0])
            if m:
                return (1, float(f"{int(m[3]) % 100:02d}{int(m[2]):02d}{int(m[1]):02d}"), "")
            return (2, 0.0, kv[0].upper())
        vals = sorted(counts.items(), key=key)
        out["values"] = [dict(v=k, n=c) for k, c in vals[:limit_values]]
        out["values_total"] = len(vals)
        out["blanks"] = blanks
        out["base"] = base
    return out


# ------------------------------------------------------------------ editing
def _spec_for(book: wbk.SheetBook, v: _View, col: str, n: int, text: str, cur_style: int | None,
              m: sheetmodel.SheetModel | None = None) -> tuple[dict, str]:
    """(set_cells spec, kind) for what the user typed."""
    t = (text or "").strip() if not (text or "").startswith(" ") else text
    if t == "":
        return dict(value=None), "clear"
    if t.startswith("="):
        if len(t) == 1:
            raise SheetError(f"{col}{n}: an empty formula")
        return dict(formula=t), "formula"
    st = v.style(cur_style)
    d = parse_date_input(t)
    if d is not None:
        spec = dict(value=date_to_serial(d), kind="n")
        if not st.get("date"):
            ds = _date_style_in_column(v, col, n, m)
            if ds is None:
                return dict(value=t, kind="s"), "text"
            spec["style"] = ds
        return spec, "date"
    plain = t.replace(" ", "")
    if NUM_RX.match(plain) and any(ch.isdigit() for ch in plain):
        return dict(value=float(plain.replace(",", "")), kind="n"), "number"
    if re.fullmatch(r"[+-]?\d+(\.\d+)?%", plain):
        return dict(value=float(plain[:-1]) / 100, kind="n"), "number"
    return dict(value=t, kind="s"), "text"


def _date_style_in_column(v: _View, col: str, near: int, m: sheetmodel.SheetModel | None = None) -> int | None:
    if m is not None:
        import bisect
        i = bisect.bisect_left(m.nums, near - 400)
        while i < len(m.nums) and m.nums[i] <= near + 400:
            c = m.rows[m.nums[i]].get(col)
            if c is not None and c[3] and v.style(c[3]).get("date"):
                return int(c[3])
            i += 1
        return None
    for num, b in v.book.row_list:
        if abs(num - near) > 400:
            continue
        m = re.search(rb'<c\b[^>]*?\sr="' + col.encode() + rb'\d+"[^>]*?\ss="(\d+)"', b)
        if m and v.style(int(m.group(1))).get("date"):
            return int(m.group(1))
    return None


def _cell_state(book: wbk.SheetBook, v: _View, col: str, n: int, m: sheetmodel.SheetModel | None = None) -> dict:
    if m is not None and column_index_from_string(col) <= sheetmodel.COL_LIMIT:
        x = (m.rows.get(n) or {}).get(col)
        if x is None:
            return dict(value=None, formula=None, style=None, edit="", exists=False)
        return dict(value=None, formula=x[1] if x[2] else None, style=x[3], edit=x[1], exists=True)
    c = book._cell_el(col, n)
    if c is None:
        return dict(value=None, formula=None, style=None, edit="", exists=False)
    d = v.cell(c)
    d["exists"] = True
    return d


def apply_changes(code: str, sheet: str, changes: list[dict], user: dict, force: bool = False) -> dict:  # noqa: C901
    if not changes:
        raise SheetError("Nothing to save")
    if len(changes) > 5000:
        raise SheetError("Too many cells in one save (max 5000)")
    path = _path_of(code)
    parsed = []
    for ch in changes:
        ref = str(ch.get("ref") or "").upper().strip()
        m = re.fullmatch(r"([A-Z]{1,3})(\d{1,7})", ref)
        if not m:
            raise SheetError(f"Bad cell reference {ref!r}")
        col, n = m.group(1), int(m.group(2))
        if column_index_from_string(col) > 300 or n > 1_048_576:
            raise SheetError(f"{ref} is outside the editable area")
        parsed.append(dict(ref=ref, col=col, row=n, input=str(ch.get("input") if ch.get("input") is not None else ""),
                           old=ch.get("old")))
    batch = uuid.uuid4().hex[:10]
    with _lock(code, path):
        # the cached view / model of the current file (checked by mtime + size under the write lock) — edited on a
        # private copy, so readers never see a half-made change and nothing is re-read from disk
        v = view(code, sheet).fork()
        m0 = model(code, sheet)
        book = v.book
        conflicts = []
        for p in parsed:
            cur = _cell_state(book, v, p["col"], p["row"], m0)
            p["before"] = cur
            if p["old"] is not None and str(p["old"]) != (cur["edit"] or ""):
                conflicts.append(dict(ref=p["ref"], expected=p["old"], current=cur["edit"] or ""))
        if conflicts and not force:
            raise SheetError("Some cells were changed by someone else since you opened the sheet", 409,
                             dict(conflicts=conflicts[:50]))
        last = book.last_data_row()
        touched_rows = set()
        log_rows = []
        for p in sorted(parsed, key=lambda x: (x["row"], column_index_from_string(x["col"]))):
            col, n = p["col"], p["row"]
            cur = p["before"]
            if (p["input"] or "") == (cur["edit"] or "") and not force:
                continue
            spec, kind = _spec_for(book, v, col, n, p["input"], cur.get("style"), m0)
            if book._index(n) is None or (not wbk.HAS_VALUE_RE.search(book.row_list[book._index(n)][1])
                                          and n > last):
                if kind == "clear":
                    continue
                if n == last + 1 and last >= 1:
                    # typing on the first empty row below the data continues the table (styles + row formulas)
                    book.append({col: spec})
                    last = n
                elif book._index(n) is None:
                    above = book.row_el(max(1, min(n - 1, last))) if last else None
                    book._put_row(n, book._build_row(n, above, {col: spec}))
                    book._ranges(old_last=last, new_last=max(last, n))
                    book.dirty = True
                    last = max(last, n)
                else:
                    book.set_cells(n, {col: spec})
            else:
                if kind == "clear" and not cur["exists"]:
                    continue
                book.set_cells(n, {col: spec})
            touched_rows.add(n)
            log_rows.append((p["ref"], cur["edit"] or "", p["input"]))
        if not log_rows:
            return dict(saved=0, rows=[], version=f"{path.stat().st_mtime_ns}-{path.stat().st_size}")
        recalc = _recalc_rows(book, v, touched_rows)
        book.save()
        nv = v.after_save()
        nkey = _vkey(path, sheet)
        _put_view(nkey, nv)
        nm = m0.patched(nv, touched_rows)
        sheetmodel.put(nkey + (date.today().isoformat(),), nm)
        _touch_manifest(code, len(log_rows))
    _log(code, path.name, sheet, log_rows, user, batch, recalc)
    schedule_refresh(code, sheet)
    lo, hi = min(touched_rows), max(touched_rows)
    return dict(saved=len(log_rows), recalculated=recalc["done"], not_recalculated=recalc["skipped"][:20],
                rows=nm.window(lo, hi - lo + 1) if hi - lo < MAX_WINDOW else nm.window(lo, MAX_WINDOW),
                max_row=nv.max_row, last_data_row=nv.last_data, version=f"{path.stat().st_mtime_ns}-{path.stat().st_size}")


def delete_rows(code: str, sheet: str, rows_: list[int], user: dict) -> dict:
    """Excel's Delete Row: the rows go away and the rows below move up (their formulas follow)."""
    rows_ = sorted({int(n) for n in rows_ if int(n) >= 1}, reverse=True)
    if not rows_:
        raise SheetError("No rows selected")
    if len(rows_) > 500:
        raise SheetError("Delete at most 500 rows at a time")
    path = _path_of(code)
    batch = uuid.uuid4().hex[:10]
    with _lock(code, path):
        v = view(code, sheet).fork()
        book = v.book
        hdr = header_row_guess(code, sheet, v) or 0
        if _is_rm_sheet(code, sheet) and any(n <= hdr for n in rows_):
            raise SheetError(f"Row {hdr} holds the column headings of the RM sheet and cannot be deleted")
        last = book.last_data_row()
        log_rows = []
        for n in rows_:
            if n > last or book._index(n) is None:
                continue
            row = book.row_el(n)
            text = " | ".join(d["display"] for d in (v.cell(c) for c in row) if d["display"])[:480] if row is not None else ""
            book.delete(n)
            last -= 1
            log_rows.append((f"ROW {n}", text, "(row deleted)"))
        if not log_rows:
            raise SheetError("Those rows are empty")
        book.save()
        nv = v.after_save()
        nkey = _vkey(path, sheet)
        _put_view(nkey, nv)
        _touch_manifest(code, len(log_rows))
    _log(code, path.name, sheet, log_rows, user, batch, dict(done=0), verb="Deleted")
    schedule_refresh(code, sheet)
    prebuild(code, sheet)                       # rows moved up: the model is rebuilt in the background
    return dict(deleted=len(log_rows), max_row=nv.max_row, last_data_row=nv.last_data,
                version=f"{path.stat().st_mtime_ns}-{path.stat().st_size}")


def _recalc_rows(book: wbk.SheetBook, v: _View, rows_: set[int]) -> dict:
    """Re-evaluate the formulas of the edited rows (two passes for chains inside a row)."""
    done, skipped = set(), {}

    def get(ref):
        col, n = wbk.split_ref(ref)
        c = book._cell_el(col, n)
        if c is None:
            return None
        val, _ = book.cell_value(col, n)
        if c.get("t") == "b":
            return val in ("1", 1.0, True)
        return val

    ev = Evaluator(get, today=date.today())
    for _ in range(2):
        for n in sorted(rows_):
            row = book.row_el(n)
            if row is None:
                continue
            updates = {}
            for c in row:
                fx = book.formula_of(c)
                if not fx:
                    continue
                col = re.match(r"[A-Z]+", c.get("r")).group(0)
                try:
                    val = ev.eval_formula(fx)
                except (Unsupported, RecursionError, ValueError, IndexError, TypeError) as exc:
                    skipped[f"{col}{n}"] = str(exc)[:80]
                    continue
                if isinstance(val, bool):
                    val = 1.0 if val else 0.0
                updates[col] = dict(cached=val)      # keeps the formula, refreshes the stored result
                done.add(f"{col}{n}")
            if updates:
                book.set_cells(n, updates)
    return dict(done=len(done), skipped=[dict(ref=k, reason=r) for k, r in skipped.items()])


def _touch_manifest(code: str, n: int):
    if code == BILL_CODE:
        return
    from .rm import service as svc
    man = svc._live_manifest()
    if code in man:
        from datetime import datetime
        man[code].update(last_write=datetime.now().isoformat(timespec="seconds"), last_action=f"edited {n} cell(s)",
                         writes=int(man[code].get("writes") or 0) + 1,
                         manual_edits=int(man[code].get("manual_edits") or 0) + n)
        svc._save_live_manifest(man)


def _log(code, fname, sheet, rows_, user, batch, recalc, verb="Edited"):
    try:
        with db.tx() as c:
            with c.cursor() as cur:
                cur.executemany("INSERT INTO sheet_edits(user_id, username, workbook, file_name, sheet, cell, old_value, new_value, batch) "
                                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                                [(user.get("id"), user.get("username"), code, fname, sheet, ref, old[:500], new[:500], batch)
                                 for ref, old, new in rows_])
    except Exception:  # noqa: BLE001
        log.exception("sheet edit log failed")
    if verb == "Deleted":
        shown = ", ".join(f"{ref.title()} ({old[:60] or 'empty'})" for ref, old, _ in rows_[:4])
        what = f"Deleted {len(rows_)} row(s) in {fname} › {sheet.strip()}: {shown}"
    else:
        shown = ", ".join(f"{ref}: {old or '∅'} → {new or '∅'}" for ref, old, new in rows_[:6])
        what = f"Edited {len(rows_)} cell(s) in {fname} › {sheet.strip()}: {shown}"
    more = f" (+{len(rows_) - (4 if verb == 'Deleted' else 6)} more)" if len(rows_) > (4 if verb == "Deleted" else 6) else ""
    activity.record("workbook", "row_delete" if verb == "Deleted" else "cell_edit", f"{what}{more}"[:500],
                    user=user, customer=None if code.startswith("_") else code, entity="sheet", entity_id=f"{code}:{sheet.strip()}",
                    details=dict(batch=batch, cells=[dict(ref=r, old=o, new=n) for r, o, n in rows_[:200]],
                                 recalculated=recalc["done"]))


def history(code: str, limit: int = 100) -> list[dict]:
    rows_ = db.all_("SELECT id, at, username, sheet, cell, old_value, new_value, batch FROM sheet_edits "
                    "WHERE workbook=%s ORDER BY id DESC LIMIT %s", (code, limit))
    return [dict(r, at=r["at"].isoformat()) for r in rows_]


# ------------------------------------------------------------------ dashboards + RM register follow the edit
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def _jobs_for() -> set[str]:
    sid = workspace.cache_key()
    return {k.split("|", 1)[1] for k, j in _jobs.items() if k.startswith(sid + "|") and j.get("running")}


def schedule_refresh(code: str, sheet: str):
    if code == BILL_CODE:
        return
    key = f"{workspace.cache_key()}|{code}"
    with _jobs_lock:
        j = _jobs.setdefault(key, dict(running=False, again=False, sheets=set()))
        j["sheets"].add(sheet.strip())
        if j["running"]:
            j["again"] = True
            return
        j["running"] = True
    workspace.spawn(_refresh_loop, key, code, name=f"sheet-refresh-{code}")


def _refresh_loop(key: str, code: str):
    try:
        time.sleep(1.2)                 # let a burst of edits (typing down a column) settle into one refresh
        while True:
            with _jobs_lock:
                j = _jobs[key]
                j["again"] = False
                sheets_ = set(j["sheets"])
                j["sheets"].clear()
            try:
                refresh_from_live(code, sheets_)
            except Exception:  # noqa: BLE001
                log.exception("refresh after sheet edit failed for %s", code)
            with _jobs_lock:
                if not _jobs[key]["again"]:
                    _jobs[key]["running"] = False
                    return
            time.sleep(0.3)
    finally:
        with _jobs_lock:
            _jobs[key]["running"] = False


def refresh_from_live(code: str, sheets_: set[str] | None = None):
    """Re-read the edited live workbook: dashboards use it from now on; RM sheet edits update the RM register."""
    from . import offload
    from .rm import service as svc
    man = svc._live_manifest()
    m = man.get(code)
    if not m:
        return
    path = workspace.data_dir() / "rm_workbooks" / code / m["file"]
    # the heavy reads run in the helper process: the editor stays responsive while the dashboards catch up
    parsed = offload.run(offload.parse_file, str(path), code == PROC_CODE)
    store.save_live_parsed(m["source_id"], parsed)
    if code != PROC_CODE and (sheets_ is None or any(s == (_template(code) or {}).get("sheet", "").strip() for s in sheets_)):
        try:
            svc.sync_from_live(code, rows=offload.run(offload.detect_rows, str(path), code))
        except Exception:  # noqa: BLE001
            log.exception("RM register update from the edited %s workbook failed", code)
    store.bump_version()
    try:
        with db.tx() as c:
            svc.bump_live(c)
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ coil info (search → edit)
def coil_row(key: str) -> dict:
    """The RM-sheet row of a coil in its customer's live workbook, as labelled fields for the edit form."""
    from .rm import service as svc
    from .rm.numbering import identity
    ident = identity(key)
    r = db.one("SELECT id, customer_code, coil_no FROM rm_coils WHERE coil_norm=%s AND status<>'reversed' "
               "ORDER BY legacy_dup, id DESC LIMIT 1", (ident["coil_norm"],))
    if not r:
        r = db.one("SELECT id, customer_code, coil_no FROM rm_coils WHERE upper(coil_no)=upper(%s) AND status<>'reversed' "
                   "ORDER BY id DESC LIMIT 1", (key.strip(),))
    if not r:
        raise SheetError(f"Coil {key} is not in the RM register of this session", 404)
    code = r["customer_code"]
    tpl = _template(code)
    if not tpl:
        raise SheetError(f"No RM template for {code} yet", 404)
    sheet = tpl["sheet"]
    v = view(code, sheet)
    col = svc._coil_col(tpl)
    hdr = int(tpl.get("header_row") or 1)
    n = v.book.find_row(col, r["coil_no"], start=hdr + 1)
    if not n:
        raise SheetError(f"Coil {r['coil_no']} was not found in the {sheet.strip()} sheet of the live workbook", 404)
    headers = {}
    hrow = v.book.row_el(hdr)
    for c in (hrow if hrow is not None else []):
        d = v.cell(c)
        if d["display"]:
            headers[re.match(r"[A-Z]+", c.get("r")).group(0)] = d["display"].strip()
    row = v.book.row_el(n)
    cells = {re.match(r"[A-Z]+", c.get("r")).group(0): v.cell(c) for c in (row if row is not None else [])}
    fields = []
    for col_l in sorted(set(headers) | set(cells), key=column_index_from_string):
        if col_l not in headers and not (cells.get(col_l) or {}).get("display"):
            continue
        d = cells.get(col_l) or dict(display="", edit="", formula=None, style=0, value=None)
        st = v.style(d.get("style"))
        fields.append(dict(col=col_l, ref=f"{col_l}{n}", header=headers.get(col_l) or f"Column {col_l}",
                           display=d["display"], edit=d["edit"], formula=bool(d["formula"]),
                           kind="date" if st.get("date") else ("number" if isinstance(d.get("value"), float) else "text"),
                           key=col_l == col))
    return dict(code=code, label=_label(code), coil=r["coil_no"], coil_id=r["id"], file=_path_of(code).name, sheet=sheet,
                row=n, header_row=hdr, fields=fields, version=f"{_path_of(code).stat().st_mtime_ns}")
