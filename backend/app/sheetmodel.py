"""Fast, cached read model of one worksheet for the in-app Excel editor.

The old reader parsed every row with lxml and walked every <c> element in Python — fine for small sheets, but a
5 MB workbook whose rows carry formatting out to column XFD (16 384 cells per row) took ~10 s per 200 rows, and
search / filters re-read the whole sheet after every edit.

This module scans the row XML with byte regexes instead:
* cells past column KN (300, the editor's limit) are cut off before scanning,
* shared formulas are translated with one cached Translator per formula group,
* the whole sheet becomes {row: {col: [display, edit, is_formula, style, is_number]}} once per file version,
* after an edit only the touched rows are re-scanned (patch) — the rest of the model is reused, so search, filters
  and scrolling stay instant while you work.
The output is identical to the old reader (sheets._View.rows), which is kept as the reference implementation.
"""
from __future__ import annotations

import bisect
import re
import threading
from collections import OrderedDict
from datetime import date

from openpyxl.formula.translate import Translator

from .rm import workbook as wbk
from .xlsx_style import display

COL_LIMIT = 300                                   # editor shows at most 300 columns (A … KN)
CELL_RE = re.compile(rb'<c\b([^>]*?)(?:/>|>(.*?)</c>)', re.S)
ATTR_R = re.compile(rb'\sr="([A-Z]+)(\d+)"')
ATTR_T = re.compile(rb'\st="(\w+)"')
ATTR_S = re.compile(rb'\ss="(\d+)"')
F_RE = re.compile(rb'<f\b([^>]*?)(?:/>|>(.*?)</f>)', re.S)
F_T = re.compile(rb'\st="(\w+)"')
F_SI = re.compile(rb'\ssi="(\d+)"')
V_RE = re.compile(rb'<v(?:\s[^>]*)?>(.*?)</v>', re.S)
T_RE = re.compile(rb'<t\b[^>]*?(?:/>|>(.*?)</t>)', re.S)
CUT_RE = re.compile(rb'<c\b[^>]*?\sr="(?:K[O-Z]|[L-Z][A-Z]|[A-Z]{3})\d')   # first cell right of column KN
TODAY_RX = re.compile(r"TODAY", re.I)
SENTINEL = 1048577                                  # a row number no real reference can have
REF_IN_FX = re.compile(r"(?<![A-Za-z0-9_.$])(\$?[A-Z]{1,3}\$?)(\d+)(?![\d(A-Za-z_!])")

# formula shape (refs of the own row replaced by SENTINEL) -> (same_row, columns read, uses TODAY, ast) — shared by
# every model, so "=TODAY()-B5", "=TODAY()-B6" … are tokenized and parsed once
_shapes: dict[str, tuple] = {}


def _shape(fx: str, num: int) -> tuple[str, tuple]:
    from .formula import Parser, references, tokenize
    sn = str(num)
    key = REF_IN_FX.sub(lambda m: m.group(1) + (str(SENTINEL) if m.group(2) == sn else m.group(2)), fx)
    info = _shapes.get(key)
    if info is None:
        refs = references(key)
        same = all(r.endswith(str(SENTINEL)) and re.fullmatch(r"[A-Z]{1,3}" + str(SENTINEL), r) for r in refs)
        cols = frozenset(r[:-len(str(SENTINEL))] for r in refs)
        try:
            ast = Parser(tokenize(key[1:] if key.startswith("=") else key)).parse() if same else None
        except Exception:  # noqa: BLE001
            ast, same = None, False
        info = (same, cols, bool(TODAY_RX.search(key)), ast)
        if len(_shapes) > 20000:
            _shapes.clear()
        _shapes[key] = info
    return key, info


def _unesc(b: bytes) -> str:
    s = b.decode("utf-8", "replace")
    return wbk._unescape(s) if "&" in s else s


class SheetModel:
    """All displayable cells of one sheet. Built from a SheetBook (+ the view's style table)."""

    def __init__(self, view, rows: dict | None = None):
        self.view = view                  # sheets._View: styles, book, geometry
        self.book = view.book
        self._tr: dict[str, Translator | None] = {}
        self.rows: dict[int, dict] = {} if rows is None else rows
        self.nums: list[int] = sorted(self.rows) if rows is not None else []
        self._display_cache = None        # {row: {col: display}} for find / filter (rebuilt lazily)
        self._disp: dict = {}             # (value, style) -> (display, edit)
        self._today = date.today()
        self.built_on = self._today
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ building
    def build(self):
        out = {}
        for num, b in self.book.row_list:
            cells = self.scan_row(num, b)
            if cells:
                out[num] = cells
        self.rows = out
        self.nums = sorted(out)
        self._display_cache = None
        self._upper = None
        return self

    def _master(self, si: str):
        return self.book._master(si)

    def _translator(self, si: str):
        if si not in self._tr:
            m = self._master(si)
            self._tr[si] = Translator("=" + m[1], origin=m[0]) if m else None
        return self._tr[si]

    def scan_row(self, num: int, b: bytes) -> dict:
        if not (wbk.HAS_VALUE_RE.search(b) or b"<f" in b or b' s="' in b):
            return {}
        from .sheets import edit_text
        cut = CUT_RE.search(b)
        if cut:
            b = b[:cut.start()]
        v = self.view
        cells, raw = {}, {}
        has_today = False
        for m in CELL_RE.finditer(b):
            attrs, inner = m.group(1), m.group(2)
            rm = ATTR_R.search(attrs)
            if not rm:
                continue
            col = rm.group(1).decode()
            sm = ATTR_S.search(attrs)
            s = int(sm.group(1)) if sm else 0
            if not inner:                                   # <c r=".." s=".."/> — formatting only
                if s:
                    cells[col] = ["", "", 0, s, 0]
                    raw[col] = dict(value=None, formula=None, style=s)
                continue
            tm = ATTR_T.search(attrs)
            t = tm.group(1).decode() if tm else None
            value = None
            if t == "inlineStr":
                value = "".join(_unesc(x.group(1) or b"") for x in T_RE.finditer(inner))
            else:
                vm = V_RE.search(inner)
                if vm is not None and vm.group(1) != b"":
                    txt = vm.group(1)
                    if t == "s":
                        try:
                            value = self.book._shared_string(int(txt))
                        except ValueError:
                            value = None
                    elif t in ("str", "e"):
                        value = _unesc(txt)
                    elif t == "b":
                        value = txt in (b"1", b"true")
                    else:
                        try:
                            value = float(txt)
                        except ValueError:
                            value = _unesc(txt)
            fx = None
            fm = F_RE.search(inner)
            if fm is not None:
                fa = fm.group(1)
                ft = F_T.search(fa)
                ft = ft.group(1) if ft else None
                if ft != b"array":
                    if fm.group(2):
                        fx = "=" + _unesc(fm.group(2))
                    elif ft == b"shared":
                        si = F_SI.search(fa)
                        tr = self._translator(si.group(1).decode()) if si else None
                        if tr is not None:
                            fx = tr.translate_formula(f"{col}{num}")
            if value is None and not fx and not s:
                continue
            dk = (value, s)
            dd = self._disp.get(dk) if not isinstance(value, bool) else None
            if dd is None:
                st = v.style(s)
                dd = (display(value, st), edit_text(value, st))
                if not isinstance(value, bool):
                    self._disp[dk] = dd
            cells[col] = [dd[0], fx or dd[1], 1 if fx else 0, s, 1 if isinstance(value, float) else 0]
            raw[col] = dict(value=value, formula=fx, style=s)
            if fx and not has_today and TODAY_RX.search(fx):
                has_today = True
        if has_today:
            self._live_today(num, raw, cells)
        return cells

    def _live_today(self, num: int, raw: dict, cells: dict):
        """TODAY()-based formulas of the row (Aging = TODAY - date …) show today's value, like Excel on open.

        Same rule as sheets._View._live_today (only formulas reading their own row), with parsed formula shapes cached."""
        from .formula import Evaluator, XLError, _flat
        vals = {k: x["value"] for k, x in raw.items()}
        ev = Evaluator(lambda r: vals.get(r[:-len(str(SENTINEL))] if r.endswith(str(SENTINEL)) else None), today=self._today)
        volatile = set()
        for _ in range(3):
            for k, x in raw.items():
                fx = x["formula"]
                if not fx or k in volatile:
                    continue
                _, (same, cols, today, ast) = _shape(fx, num)
                if not same or ast is None:
                    continue
                if today or (cols & volatile):
                    volatile.add(k)
                    try:
                        try:
                            val = ev.ev(ast)
                        except XLError as e:
                            val = e.code
                        except ZeroDivisionError:
                            val = "#DIV/0!"
                        if isinstance(val, list):
                            val = next(iter(_flat(val)), None)
                    except Exception:  # noqa: BLE001
                        continue
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        val = float(val)
                    vals[k] = val
                    cells[k][0] = display(val, self.view.style(x["style"]))

    # ------------------------------------------------------------------ reading
    def window(self, start: int, count: int) -> list:
        i = bisect.bisect_left(self.nums, start)
        end = start + count
        out = []
        while i < len(self.nums) and self.nums[i] < end:
            n = self.nums[i]
            out.append([n, self.rows[n]])
            i += 1
        return out

    def display_map(self) -> dict:
        """{row: {col: display}} without blanks — what find and the filters look at."""
        dc = self._display_cache
        if dc is None:
            dc = {n: {k: x[0] for k, x in cells.items() if x[0] not in (None, "")} for n, cells in self.rows.items()}
            self._display_cache = dc
        return dc

    def upper_map(self) -> dict:
        """{row: {col: (DISPLAY, FORMULA or None)}} upper-cased once, for find."""
        um = getattr(self, "_upper", None)
        if um is None:
            um = {}
            for n, cells in self.rows.items():
                um[n] = {k: ((x[0] or "").upper(), x[1].upper() if x[2] and x[1] else None)
                         for k, x in cells.items() if x[0] or x[2]}
            self._upper = um
        return um

    # ------------------------------------------------------------------ after an edit
    def patched(self, view, touched: set[int] | None) -> "SheetModel":
        """A model for the edited book: touched rows re-scanned, every other row reused as is."""
        nm = SheetModel(view, dict(self.rows))
        nm._tr = {}                                        # shared formula masters may have changed
        if touched is None:
            return nm.build()
        for n in touched:
            i = view.book._index(n)
            cells = nm.scan_row(n, view.book.row_list[i][1]) if i is not None else {}
            if cells:
                nm.rows[n] = cells
            else:
                nm.rows.pop(n, None)
        nm.nums = sorted(nm.rows)
        return nm


# ------------------------------------------------------------------ cache: one model per (file version, sheet)
_models: "OrderedDict[tuple, SheetModel]" = OrderedDict()
_models_lock = threading.Lock()
_building: dict[tuple, threading.Event] = {}


def get(key: tuple, make_view) -> SheetModel:
    """Model for key=(path, mtime_ns, size, sheet); built once (concurrent callers wait for the same build)."""
    with _models_lock:
        m = _models.get(key)
        if m is not None:
            _models.move_to_end(key)
            return m
        ev = _building.get(key)
        owner = ev is None
        if owner:
            ev = _building[key] = threading.Event()
    if not owner:
        ev.wait(120)
        with _models_lock:
            m = _models.get(key)
        if m is not None:
            return m
    try:
        m = SheetModel(make_view()).build()
        put(key, m)
        return m
    finally:
        if owner:
            with _models_lock:
                _building.pop(key, None)
            ev.set()


def put(key: tuple, m: SheetModel):
    with _models_lock:
        for k in [k for k in _models if k[0] == key[0] and k[3] == key[3] and k != key]:
            del _models[k]                                 # older versions of the same sheet
        _models[key] = m
        _models.move_to_end(key)
        while len(_models) > 12:
            _models.popitem(last=False)


def peek(path: str, sheet: str) -> tuple | None:
    """(key, model) of the newest cached model of a sheet, whatever its version."""
    with _models_lock:
        for k in reversed(_models):
            if k[0] == path and k[3] == sheet:
                return k, _models[k]
    return None


def cached(key: tuple) -> SheetModel | None:
    """The model for exactly this key if it is already built (never builds or waits)."""
    with _models_lock:
        return _models.get(key)


def is_building(key: tuple) -> bool:
    with _models_lock:
        return key in _building


def window_of(view, start: int, count: int) -> list:
    """Rows start … start+count-1 of a view, scanned directly (same output as SheetModel.window)."""
    tmp = SheetModel(view)
    rl = view.book.row_list
    i = bisect.bisect_left(view.nums, start)
    end = start + count
    out = []
    while i < len(rl) and rl[i][0] < end:
        cells = tmp.scan_row(rl[i][0], rl[i][1])
        if cells:
            out.append([rl[i][0], cells])
        i += 1
    return out
