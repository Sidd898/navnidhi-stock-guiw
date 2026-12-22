"""Write RM entries back into the customer's stored Excel workbook (the app's copy).

The sheet XML is edited directly instead of round-tripping through openpyxl, because openpyxl
drops the cached results of *every* formula cell on save — other readers (pandas, the dashboard
parser, mobile viewers) would then see blanks for Aging / Scrap on all existing rows. Editing the
XML keeps every existing byte of the workbook intact and only touches the rows we own:

* a new row copies the row height and per-column cell styles of the last data row,
* formula columns (TODAY, Aging, Scrap, Bal scrap …) get the last row's formula translated to the
  new row (shared formulas are resolved through their master cell), with a cached result so the
  value shows even in viewers that never recalculate,
* the workbook is flagged ``fullCalcOnLoad`` and its calcChain is dropped, so Excel recomputes on open,
* the sheet dimension and auto-filter range follow the data.
"""
from __future__ import annotations

import os
import re
import threading
import zipfile
import zlib
from datetime import date
from pathlib import Path

from lxml import etree
from openpyxl.formula.translate import Translator
from openpyxl.utils import column_index_from_string

NS_M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
M = "{%s}" % NS_M
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
EPOCH = date(1899, 12, 30)
REF = re.compile(r"^([A-Z]{1,3})(\d+)$")

# Field kinds -------------------------------------------------------------------------------
NUMERIC_KEYS = {"thick", "width", "nos", "net_wt", "dispatched", "avail_rm", "wip", "avail_fg", "scrap",
                "scrap_adjust", "bal_scrap", "ilp_wt"}
ZERO_ON_RECEIPT = {"dispatched", "wip", "avail_fg"}        # untouched coils carry 0 in these columns

_file_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class WorkbookError(Exception):
    pass


def file_lock(path) -> threading.Lock:
    key = str(Path(path).resolve())
    with _locks_guard:
        return _file_locks.setdefault(key, threading.Lock())


def serial(d: date) -> int:
    return (d - EPOCH).days


def split_ref(ref: str) -> tuple[str, int]:
    m = REF.match(ref)
    if not m:
        raise WorkbookError(f"bad cell reference {ref!r}")
    return m.group(1), int(m.group(2))


def _num_text(v) -> str:
    f = float(v)
    return str(int(f)) if f.is_integer() and abs(f) < 1e15 else repr(round(f, 10))


def _is_num(v) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return True
    try:
        float(str(v).strip())
        return str(v).strip() != ""
    except ValueError:
        return False


ROW_RE = re.compile(rb'<row\b[^>]*?(?:/>|>.*?</row>)', re.S)
ROWNUM_RE = re.compile(rb'<row\b[^>]*?\sr="(\d+)"')
HAS_VALUE_RE = re.compile(rb'<v>|<v\s|<is>')
NSDECL_RE = re.compile(rb'\sxmlns(?::[\w.-]+)?="[^"]*"')
ENT = {"&lt;": "<", "&gt;": ">", "&quot;": '"', "&apos;": "'", "&amp;": "&"}


def _unescape(t: str) -> str:
    return re.sub(r"&(lt|gt|quot|apos|amp);", lambda m: ENT[m.group(0)], t)


_MASTER_F_RE = re.compile(rb'<f\b([^>]*)>([^<]+)</f>')
_CELL_R_RE = re.compile(rb'<c\b[^>]*?\sr="([A-Z]+\d+)"')
_SI_RE = re.compile(rb'\ssi="(\d+)"')


def scan_masters(row_list) -> dict[str, tuple[str, str]]:
    """{si: (origin ref, formula text)} of every shared-formula master.

    Only masters carry a ref="…" attribute on <f> (cells use r="…"), so a plain bytes.find walks even 16 000-column
    rows quickly instead of running a regex over every cell."""
    out: dict[str, tuple[str, str]] = {}
    for _, b in row_list:
        if b"shared" not in b:
            continue
        k = b.find(b' ref="')
        while k >= 0:
            fpos = b.rfind(b"<", 0, k)
            if b[fpos:fpos + 3] in (b"<f ", b"<f>"):
                m = _MASTER_F_RE.match(b, fpos)
                if m and b't="shared"' in m.group(1):
                    sm = _SI_RE.search(m.group(1))
                    cpos = b.rfind(b"<c ", 0, fpos)
                    cm = _CELL_R_RE.match(b, cpos) if cpos >= 0 else None
                    if sm and cm:
                        out[sm.group(1).decode()] = (cm.group(1).decode(), _unescape(m.group(2).decode()))
            k = b.find(b' ref="', k + 6)
    return out


class SheetBook:
    """One workbook + one worksheet, editable at row level.

    The worksheet XML is kept as bytes and split into rows; only rows that are read or changed are
    parsed. (Some customer sheets are 36 MB of XML — a full DOM would need >1 GB of memory.)
    """

    def __init__(self, path, sheet_name: str):
        self.path = Path(path)
        if not self.path.exists():
            raise WorkbookError(f"workbook not found: {self.path.name}")
        self.original_bytes = self.path.read_bytes()
        with zipfile.ZipFile(self.path) as z:
            self.infos = z.infolist()
            names = {i.filename for i in self.infos}
            wb = etree.fromstring(z.read("xl/workbook.xml"))
            rels = etree.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            target = None
            for sh in wb.find(M + "sheets"):
                if sh.get("name") == sheet_name or sh.get("name").strip() == sheet_name.strip():
                    rid = sh.get("{%s}id" % NS_R)
                    target = next((r.get("Target") for r in rels if r.get("Id") == rid), None)
            if not target:
                raise WorkbookError(f"sheet {sheet_name!r} not found in {self.path.name}")
            target = target.lstrip("/")
            self.sheet_part = target if target.startswith("xl/") else "xl/" + target
            if self.sheet_part not in names:
                raise WorkbookError(f"sheet part {self.sheet_part} missing in {self.path.name}")
            raw = z.read(self.sheet_part)
            self._sst_bytes = z.read("xl/sharedStrings.xml") if "xl/sharedStrings.xml" in names else None
        self.sheet_name = sheet_name
        m_open = re.search(rb"<worksheet\b[^>]*>", raw)
        self.wrap_open, self.wrap_close = m_open.group(0), b"</worksheet>"
        i = raw.find(b"<sheetData")
        j = raw.find(b">", i) + 1
        if raw[j - 2:j] == b"/>":                       # <sheetData/>
            self.head, body, self.tail = raw[:i] + b"<sheetData>", b"", b"</sheetData>" + raw[j:]
        else:
            k = raw.find(b"</sheetData>", j)
            self.head, body, self.tail = raw[:j], raw[j:k], raw[k:]
        self.row_list: list[list] = []                  # [[row number, row xml bytes], …] in order
        for m in ROW_RE.finditer(body):
            b = m.group(0)
            self.row_list.append([int(ROWNUM_RE.match(b).group(1)), b])
        self._masters: dict[str, tuple[str, str]] | None = None
        self._sst_new: list[str] = []          # strings appended to the shared-strings table on save
        self._sst_refs = 0
        self.has_sst = self._sst_bytes is not None
        self.dirty = False
        self._owner: SheetBook | None = None      # set on a sibling sheet: shared strings + save go through the owner
        self._siblings: list[SheetBook] = []

    def sibling(self, sheet_name: str) -> "SheetBook":
        """Another worksheet of the same workbook file, edited alongside this one.

        Both sheets share one shared-strings table and are written by a single save() of this (owner) book, so
        e.g. the RM sheet and the FG sheet of a customer workbook change together or not at all.
        """
        if self._owner is not None:
            return self._owner.sibling(sheet_name)
        if sheet_name.strip() == self.sheet_name.strip():
            return self
        for s in self._siblings:
            if s.sheet_name.strip() == sheet_name.strip():
                return s
        s = SheetBook(self.path, sheet_name)
        s._owner = self
        s._sst_bytes = None
        self._siblings.append(s)
        return s

    # ------------------------------------------------------------------ xml helpers
    def _parse(self, frag: bytes):
        return etree.fromstring(self.wrap_open + frag + self.wrap_close)[0]

    @staticmethod
    def _ser(el) -> bytes:
        b = etree.tostring(el)
        k = b.find(b">")
        return NSDECL_RE.sub(b"", b[:k]) + b[k:]           # namespaces are declared on <worksheet>

    def _index(self, n: int) -> int | None:
        rl = self.row_list
        lo, hi = 0, len(rl)
        while lo < hi:                                   # rows are kept in ascending order: binary search
            mid = (lo + hi) // 2
            if rl[mid][0] < n:
                lo = mid + 1
            else:
                hi = mid
        if lo < len(rl) and rl[lo][0] == n:
            return lo
        for i, (num, _) in enumerate(rl):                # safety net for an out-of-order file
            if num == n:
                return i
        return None

    def clone(self) -> "SheetBook":
        """An independent copy for editing (no file read): rows, shared strings and zip entries are copied."""
        import copy
        if self._owner is not None or self._siblings or self.dirty or self._sst_new:
            raise WorkbookError("only a clean, stand-alone book can be cloned")
        nb = copy.copy(self)
        nb.row_list = [list(r) for r in self.row_list]
        nb.infos = [copy.copy(i) for i in self.infos]
        if hasattr(self, "_sst"):
            nb._sst = list(self._sst)
            nb._sst_index = dict(self._sst_index)
        nb._masters = None
        nb._sst_new, nb._sst_refs = [], 0
        nb._siblings = []
        nb.saved = False
        return nb

    def after_save(self) -> "SheetBook":
        """Make this saved book match the file it just wrote, so it can be used again without re-reading it."""
        if self._owner is not None or self._siblings:
            raise WorkbookError("only a stand-alone book can be reused after saving")
        self.original_bytes = self.path.read_bytes()
        with zipfile.ZipFile(self.path) as z:
            self.infos = z.infolist()
        self._sst_new, self._sst_refs = [], 0
        self._masters = None
        self.dirty = False
        self.saved = False
        return self

    def row_el(self, n: int):
        i = self._index(n)
        return self._parse(self.row_list[i][1]) if i is not None else None

    # ------------------------------------------------------------------ reading
    def last_data_row(self) -> int:
        for num, b in reversed(self.row_list):
            if HAS_VALUE_RE.search(b):
                return num
        return 0

    def _cell_el(self, col: str, row: int):
        i = self._index(row)
        if i is None:
            return None
        m = re.search(rb'<c\b[^>]*?\sr="' + f"{col}{row}".encode() + rb'"[^>]*?(?:/>|>.*?</c>)', self.row_list[i][1], re.S)
        return self._parse(m.group(0)) if m else None

    def text_at(self, col: str, row: int) -> str | None:
        c = self._cell_el(col, row)
        if c is None:
            return None
        if c.get("t") == "inlineStr":
            return "".join(t.text or "" for t in c.iter(M + "t"))
        v = c.find(M + "v")
        if v is None:
            return None
        if c.get("t") == "s":
            return self._shared_string(int(v.text))
        return v.text

    def _load_sst(self):
        if self._owner is not None:
            self._owner._load_sst()
            return
        if not hasattr(self, "_sst"):
            self._sst = []
            if self._sst_bytes:
                for si in etree.fromstring(self._sst_bytes).findall(M + "si"):
                    self._sst.append("".join(t.text or "" for t in si.iter(M + "t")))
                self._sst_bytes = None
            self._sst_index = {}
            for i, t in enumerate(self._sst):
                self._sst_index.setdefault(t, i)

    def _shared_string(self, idx: int) -> str:
        if self._owner is not None:
            return self._owner._shared_string(idx)
        self._load_sst()
        return self._sst[idx] if idx < len(self._sst) else ""

    def sst_index(self, text: str) -> int:
        """Index of text in the shared-strings table, adding it if new (how Excel itself stores text)."""
        if self._owner is not None:
            return self._owner.sst_index(text)
        self._load_sst()
        self._sst_refs += 1
        i = self._sst_index.get(text)
        if i is None:
            i = len(self._sst)
            self._sst.append(text)
            self._sst_index[text] = i
            self._sst_new.append(text)
        return i

    def find_row(self, col: str, value: str, start: int = 2) -> int | None:
        want = (value or "").strip().upper()
        for num, _ in self.row_list:
            if num >= start and (self.text_at(col, num) or "").strip().upper() == want:
                return num
        return None

    def _master(self, si: str):
        if self._masters is None:
            self._masters = scan_masters(self.row_list)
        return self._masters.get(si)

    def formula_of(self, c) -> str | None:
        """Formula text of a cell ('=…'), resolving shared formulas through their master."""
        if c is None:
            return None
        f = c.find(M + "f")
        if f is None or f.get("t") == "array":
            return None
        if f.text:
            return "=" + f.text
        if f.get("t") == "shared":
            m = self._master(f.get("si"))
            if m:
                return Translator("=" + m[1], origin=m[0]).translate_formula(c.get("r"))
        return None

    # ------------------------------------------------------------------ writing
    def _build_row(self, n: int, style_row, cells: dict[str, dict]):
        """cells: col -> dict(value=…, kind='n'|'s', formula='=…' (already for row n), cached=…)"""
        row = self._parse(b"<row/>")
        row.set("r", str(n))                     # r first, like Excel writes it
        for k, v in (style_row.attrib.items() if style_row is not None else []):
            if k != "r":
                row.set(k, v)
        styles = {}
        for c in (style_row if style_row is not None else []):
            styles[split_ref(c.get("r"))[0]] = c.get("s")
        cols = sorted(set(styles) | set(cells), key=column_index_from_string)
        for col in cols:
            spec = cells.get(col) or {}
            c = etree.SubElement(row, M + "c", r=f"{col}{n}")
            if spec.get("style") is not None:
                c.set("s", str(spec["style"]))
            elif "restore_style" in spec:                  # cell_spec(): put the original style back exactly
                if spec["restore_style"] is None:
                    c.attrib.pop("s", None)
                else:
                    c.set("s", str(spec["restore_style"]))
            elif styles.get(col):
                c.set("s", styles[col])
            formula, value, cached = spec.get("formula"), spec.get("value"), spec.get("cached")
            if formula:
                etree.SubElement(c, M + "f").text = formula[1:] if formula.startswith("=") else formula
                if cached is not None:
                    if _is_num(cached):
                        etree.SubElement(c, M + "v").text = _num_text(cached)
                    else:
                        c.set("t", "str")
                        etree.SubElement(c, M + "v").text = str(cached)
            elif value is None or value == "":
                continue
            elif spec.get("kind") == "n" and _is_num(value):
                etree.SubElement(c, M + "v").text = _num_text(value)
            elif self.has_sst:
                c.set("t", "s")
                etree.SubElement(c, M + "v").text = str(self.sst_index(str(value)))
            else:
                c.set("t", "inlineStr")
                t = etree.SubElement(etree.SubElement(c, M + "is"), M + "t")
                t.text = str(value)
                if t.text != t.text.strip():
                    t.set(XML_SPACE, "preserve")
        return row

    def _put_row(self, n: int, row_el):
        b = self._ser(row_el)
        i = self._index(n)
        if i is not None:
            self.row_list[i][1] = b
            return
        pos = next((k for k, (num, _) in enumerate(self.row_list) if num > n), len(self.row_list))
        self.row_list.insert(pos, [n, b])

    def _template_cells(self, style_row, n: int, values: dict[str, dict]) -> dict[str, dict]:
        """Caller values + the style row's formulas translated to row n (formula columns stay formulas)."""
        out = {}
        for c in (style_row if style_row is not None else []):
            col = split_ref(c.get("r"))[0]
            spec = values.get(col)
            if spec is not None and not spec.get("formula_ok", True):
                continue
            fx = self.formula_of(c)
            if fx:
                out[col] = dict(formula=Translator(fx, origin=c.get("r")).translate_formula(f"{col}{n}"),
                                cached=(spec or {}).get("cached"))
        for col, spec in values.items():
            if col not in out:
                out[col] = spec
        return out

    def append(self, values: dict[str, dict], style_from: int | None = None, plain: bool = False) -> int:
        """Add a row after the last data row, styled like `style_from` (default: the last data row).

        plain=True: the sheet has no data row to copy from yet — only the cells' own `style` keys are used.
        """
        last = self.last_data_row()
        n = last + 1
        # plain: no data row to copy, but a pre-formatted empty row n keeps its own formatting
        style_row = self.row_el(n) if plain else self.row_el(style_from or last)
        self._put_row(n, self._build_row(n, style_row, self._template_cells(style_row, n, values)))
        self._ranges(old_last=last, new_last=n)
        self.dirty = True
        return n

    def update(self, n: int, values: dict[str, dict]) -> None:
        cur = self.row_el(n)
        if cur is None:
            raise WorkbookError(f"row {n} not found")
        self._put_row(n, self._build_row(n, cur, self._template_cells(cur, n, values)))
        self.dirty = True

    def delete(self, n: int) -> None:
        """Remove row n; data rows below it move up one (like Excel's Delete Row)."""
        last = self.last_data_row()
        if self._index(n) is None or n > last:
            raise WorkbookError(f"row {n} not found")
        for k in range(n, last):
            src = self.row_el(k + 1)
            if src is None:                              # gap row — keep the gap
                i = self._index(k)
                if i is not None:
                    self.row_list.pop(i)
                continue
            fx = {c.get("r"): self.formula_of(c) for c in src}
            src.set("r", str(k))
            for c in src:
                col, _ = split_ref(c.get("r"))
                old_ref = c.get("r")
                c.set("r", f"{col}{k}")
                f = c.find(M + "f")
                if f is not None and fx.get(old_ref):
                    for a in ("t", "si", "ref"):
                        f.attrib.pop(a, None)
                    f.text = Translator(fx[old_ref], origin=old_ref).translate_formula(f"{col}{k}")[1:]
            self._put_row(k, src)
        i_last = self._index(last)
        if self._index(last + 1) is None:
            # no formatted empty row directly below: the row was added after the sheet's end, so it goes away
            # completely and the sheet ends where it did before
            self.row_list.pop(i_last)
            shrink = True
        else:                                            # pre-formatted rows follow: keep it as an empty formatted row
            blank = self.row_el(last)
            for c in blank:
                for ch in list(c):
                    c.remove(ch)
                c.attrib.pop("t", None)
            self._put_row(last, blank)
            shrink = False
        self._ranges(old_last=last, new_last=last - 1, deleted=n, shrink=shrink)
        self.dirty = True

    def _ranges(self, old_last: int, new_last: int, deleted: int | None = None, shrink: bool = False):
        def dim(m):
            a, b = m.group(2).decode().split(":")
            col, end = split_ref(b)
            if shrink and end == old_last:              # the dimension tracked the removed row: pull it back
                end = max(new_last, max((num for num, _ in self.row_list), default=1))
            return m.group(1) + f"{a}:{col}{max(end, new_last)}".encode() + b'"'
        self.head = re.sub(rb'(<dimension\s+ref=")([A-Z]+\d+:[A-Z]+\d+)"', dim, self.head, count=1)

        def af(m):
            a, b = m.group(2).decode().split(":")
            col, end = split_ref(b)
            return m.group(1) + (f"{a}:{col}{new_last}" if end == old_last else f"{a}:{b}").encode() + b'"'
        self.tail = re.sub(rb'(<autoFilter\s+ref=")([A-Z]+\d+:[A-Z]+\d+)"', af, self.tail, count=1)

        if deleted:                                       # merged ranges entirely below the deleted row move up
            def mc(m):
                a, b = m.group(2).decode().split(":")
                (ca, ra), (cb, rb_) = split_ref(a), split_ref(b)
                if ra > deleted and rb_ <= old_last:
                    ra, rb_ = ra - 1, rb_ - 1
                return m.group(1) + f"{ca}{ra}:{cb}{rb_}".encode() + b'"'
            self.tail = re.sub(rb'(<mergeCell\s+ref=")([A-Z]+\d+:[A-Z]+\d+)"', mc, self.tail)

    def column_texts(self, col: str, start: int = 2) -> dict[int, str]:
        """{row: text} of one column, read with byte regexes (fast enough for 10k-row sheets)."""
        out = {}
        rx = re.compile(rb'<c\b[^>]*?\sr="' + col.encode() + rb'(\d+)"([^>]*?)(?:/>|>(.*?)</c>)', re.S)
        for num, b in self.row_list:
            if num < start:
                continue
            m = rx.search(b)
            if not m or not m.group(3):
                continue
            attrs, inner = m.group(2), m.group(3)
            if b't="s"' in attrs:
                v = re.search(rb"<v>(\d+)</v>", inner)
                if v:
                    out[num] = self._shared_string(int(v.group(1)))
            elif b't="inlineStr"' in attrs:
                out[num] = _unescape("".join(t.decode() for t in re.findall(rb"<t[^>]*>([^<]*)</t>", inner)))
            else:
                v = re.search(rb"<v>([^<]*)</v>", inner)
                if v:
                    out[num] = _unescape(v.group(1).decode())
        return out

    # ------------------------------------------------------------------ in-place cell edits (work-order plans)
    def rows_where(self, col: str, pred, start: int = 2) -> list[int]:
        """Row numbers whose text in `col` satisfies pred(text)."""
        out = []
        for num, b in self.row_list:
            if num >= start and HAS_VALUE_RE.search(b) and pred((self.text_at(col, num) or "")):
                out.append(num)
        return out

    def cell_value(self, col: str, row: int):
        """(value, formula) of a cell: numbers as float, text as str, formula as '=…' or None."""
        c = self._cell_el(col, row)
        if c is None:
            return None, None
        fx = self.formula_of(c)
        txt = self.text_at(col, row)
        if c.get("t") in ("s", "inlineStr", "str") or txt is None:
            return txt, fx
        try:
            return float(txt), fx
        except ValueError:
            return txt, fx

    def cell_style(self, col: str, row: int) -> str | None:
        c = self._cell_el(col, row)
        return c.get("s") if c is not None else None

    def cell_spec(self, col: str, row: int) -> dict:
        """A set_cells() spec that puts the cell back exactly as it is now (value / formula + cached result)."""
        c = self._cell_el(col, row)
        if c is None:
            return dict(value=None, absent=True)
        st = dict(restore_style=c.get("s"))
        fx = self.formula_of(c)
        val, _ = self.cell_value(col, row)
        if fx:
            return dict(formula=fx, cached=val, **st)
        if val is None or val == "":
            return dict(value=None, **st)
        return dict(value=val, kind="n" if isinstance(val, float) else "s", **st)

    def _unshare(self, si: str, keep_ref: str):
        """Give every dependent of shared formula `si` its own explicit formula (before its master is overwritten)."""
        m = self._master(si)
        if not m:
            return
        origin, text = m
        pat = re.compile(rb'<f\b[^>]*\bsi="' + si.encode() + rb'"[^>]*?(?:/>|>[^<]*</f>)')
        for i, (num, b) in enumerate(self.row_list):
            if not pat.search(b):
                continue
            row = self._parse(b)
            changed = False
            for c in row:
                f = c.find(M + "f")
                if f is None or f.get("si") != si or c.get("r") == keep_ref:
                    continue
                f.text = Translator("=" + text, origin=origin).translate_formula(c.get("r"))[1:]
                for a in ("t", "si", "ref"):
                    f.attrib.pop(a, None)
                changed = True
            if changed:
                self.row_list[i][1] = self._ser(row)
        self._masters = None

    def set_cells(self, n: int, cells: dict[str, dict]) -> None:
        """Change only the given cells of row n; every other cell (formulas, styles) stays untouched.

        spec: dict(value=…, kind='n'|'s')            -> constant (number / shared string), formula removed
              dict(formula='=…', cached=…)           -> explicit formula with a cached result
              dict(cached=…)                         -> keep the cell's formula, refresh its cached result
        """
        row = self.row_el(n)
        if row is None:
            raise WorkbookError(f"row {n} not found")
        for col, spec in cells.items():
            ref = f"{col}{n}"
            c = next((x for x in row if x.get("r") == ref), None)
            if spec.get("absent"):                         # cell_spec() of a cell that did not exist: remove it again
                if c is not None:
                    f0 = c.find(M + "f")
                    if f0 is not None and f0.get("t") == "shared" and f0.get("ref"):
                        self._put_row(n, row)
                        self._unshare(f0.get("si"), ref)
                        row = self.row_el(n)
                        c = next(x for x in row if x.get("r") == ref)
                    row.remove(c)
                continue
            if c is None:
                prev = [x for x in row if column_index_from_string(split_ref(x.get("r"))[0]) < column_index_from_string(col)]
                c = etree.Element(M + "c", r=ref)
                row.insert(len(prev), c)
            f = c.find(M + "f")
            only_cache = "cached" in spec and "value" not in spec and "formula" not in spec
            if only_cache:
                if f is None:
                    continue
                for v in c.findall(M + "v"):
                    c.remove(v)
                c.attrib.pop("t", None)
                cached = spec["cached"]
                if cached is not None:
                    if _is_num(cached):
                        etree.SubElement(c, M + "v").text = _num_text(cached)
                    else:
                        c.set("t", "str")
                        etree.SubElement(c, M + "v").text = str(cached)
                continue
            if f is not None and f.get("t") == "shared" and f.get("ref"):
                self._put_row(n, row)                       # keep edits made so far, then un-share the master
                self._unshare(f.get("si"), ref)
                row = self.row_el(n)
                c = next(x for x in row if x.get("r") == ref)
            for ch in list(c):
                c.remove(ch)
            c.attrib.pop("t", None)
            if spec.get("style") is not None:
                c.set("s", str(spec["style"]))
            elif "restore_style" in spec:                  # cell_spec(): put the original style back exactly
                if spec["restore_style"] is None:
                    c.attrib.pop("s", None)
                else:
                    c.set("s", str(spec["restore_style"]))
            if spec.get("formula"):
                etree.SubElement(c, M + "f").text = spec["formula"].lstrip("=")
                cached = spec.get("cached")
                if cached is not None:
                    etree.SubElement(c, M + "v").text = _num_text(cached) if _is_num(cached) else str(cached)
                    if not _is_num(cached):
                        c.set("t", "str")
                continue
            value = spec.get("value")
            if value is None or value == "":
                continue
            if spec.get("kind") == "n" and _is_num(value):
                etree.SubElement(c, M + "v").text = _num_text(value)
            elif self.has_sst:
                c.set("t", "s")
                etree.SubElement(c, M + "v").text = str(self.sst_index(str(value)))
            else:
                c.set("t", "inlineStr")
                t = etree.SubElement(etree.SubElement(c, M + "is"), M + "t")
                t.text = str(value)
        self._put_row(n, row)
        self.dirty = True

    # ------------------------------------------------------------------ persistence
    def _sheet_bytes(self) -> bytes:
        return self.head + b"".join(b for _, b in self.row_list) + self.tail

    def save(self):
        if self._owner is not None:                      # written by the owner's save()
            return
        parts = {s.sheet_part: s for s in self._siblings if s.dirty}
        if not self.dirty and not parts:
            return
        if self.dirty:
            parts[self.sheet_part] = self
        tmp = self.path.with_name(f".{self.path.name}.tmp")
        with zipfile.ZipFile(self.path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            drop_chain = any(i.filename == "xl/calcChain.xml" for i in self.infos)
            for info in self.infos:
                name = info.filename
                if name == "xl/calcChain.xml":
                    continue                             # cells moved — Excel rebuilds it on open
                data = parts[name]._sheet_bytes() if name in parts else zin.read(name)
                if name == "xl/workbook.xml":
                    data = self._fullcalc(data)
                elif name == "xl/sharedStrings.xml" and (self._sst_new or self._sst_refs):
                    data = self._sst_patch(data)
                elif drop_chain and name == "xl/_rels/workbook.xml.rels":
                    data = re.sub(rb'<Relationship\b[^>]*calcChain\.xml"[^>]*/>', b"", data)
                elif drop_chain and name == "[Content_Types].xml":
                    data = re.sub(rb'<Override\b[^>]*/xl/calcChain\.xml"[^>]*/>', b"", data)
                # very large rewritten sheets (16 000-column customer sheets are ~36 MB of XML) use fast deflate:
                # half the time for ~6 % more bytes; everything else keeps the normal level
                level = 1 if name in parts and len(data) > 4_000_000 else None
                zout.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=level)
        with zipfile.ZipFile(tmp) as z:                  # sanity: the result is a readable workbook
            try:
                names = {i.filename for i in z.infolist()}
                for name in list(parts) + ["xl/workbook.xml", "xl/sharedStrings.xml"]:
                    if name in names:
                        z.read(name)                     # CRC-checked read of every part this save rewrote
            except (zipfile.BadZipFile, zlib.error) as exc:
                raise WorkbookError(f"written workbook failed the zip check: {exc}") from None
        os.replace(tmp, self.path)
        self.saved = True

    def _sst_patch(self, data: bytes) -> bytes:
        from xml.sax.saxutils import escape
        add = b"".join(b'<si><t xml:space="preserve">' + escape(t).encode() + b"</t></si>" for t in self._sst_new)
        k = data.rfind(b"</sst>")
        data = data[:k] + add + data[k:]
        head_end = data.find(b">", data.find(b"<sst")) + 1
        head = data[:head_end]
        head = re.sub(rb'uniqueCount="\d+"', b'uniqueCount="%d"' % len(self._sst), head)
        m = re.search(rb'\scount="(\d+)"', head)
        if m:
            head = head[:m.start(1)] + str(int(m.group(1)) + self._sst_refs).encode() + head[m.end(1):]
        return head + data[head_end:]

    @staticmethod
    def _fullcalc(data: bytes) -> bytes:
        m = re.search(rb"<calcPr\b[^>]*?/?>", data)
        if m:
            tag = m.group(0)
            if b"fullCalcOnLoad" not in tag:
                tag = b'<calcPr fullCalcOnLoad="1"' + tag[len(b"<calcPr"):]
            return data[:m.start()] + tag + data[m.end():]
        return data.replace(b"</workbook>", b'<calcPr fullCalcOnLoad="1"/></workbook>')

    def restore(self):
        """Undo save() — used when the database transaction fails after the file was written."""
        if self._owner is not None:
            return
        if getattr(self, "saved", False):
            tmp = self.path.with_name(f".{self.path.name}.restore")
            tmp.write_bytes(self.original_bytes)
            os.replace(tmp, self.path)
            self.saved = False


# ------------------------------------------------------------------ mapping entry -> cells
def row_cells(tpl: dict, values: dict, derived: dict, coil_no: str, style_kinds: dict[str, str | None]) -> dict[str, dict]:
    """Translate an RM entry into {column letter: cell spec} for the customer's template.

    style_kinds: column -> 't' attribute of the style row's cell (None = number), used to decide
    whether e.g. a numeric-looking challan is stored as number or text, like the existing rows.
    """
    today = date.today()
    rd = values.get("recv_date")
    rd = date.fromisoformat(rd) if isinstance(rd, str) and rd else rd
    cached = dict(today=serial(today), aging=(today - rd).days if rd else None, scrap=derived.get("scrap"),
                  bal_scrap=derived.get("bal_scrap"), avail_rm=derived.get("avail_rm"),
                  theoretical_wt=derived.get("theoretical_wt"))
    out: dict[str, dict] = {}
    for f in tpl["fields"]:
        col, key, role = f["column"], f["key"], f["role"]
        kind_hint = style_kinds.get(col, "missing")
        if role in ("computed", "system"):
            # keep the sheet's own formula; give it a cached result we computed with the same rule
            val = cached.get(key)
            if key == "avail_rm":
                val = derived.get("avail_rm")
            out[col] = dict(cached=val, value=val, kind="n")
            continue
        if role == "lifecycle":
            if key in ZERO_ON_RECEIPT:
                out[col] = dict(value=0, kind="n", cached=0, formula_ok=True)
            else:
                out[col] = dict(value=None, keep_formula=True)
            continue
        # inputs
        if key == "coil_no":
            v = coil_no
        elif key == "recv_date":
            out[col] = dict(value=serial(rd) if rd else None, kind="n", formula_ok=False)
            continue
        else:
            v = values.get(key)
        if v is None or v == "":
            out[col] = dict(value=None, formula_ok=False)
            continue
        numeric_col = kind_hint in (None, "n")
        if key in NUMERIC_KEYS or (numeric_col and key != "coil_no" and _is_num(v) and not str(v).startswith("0")):
            out[col] = dict(value=float(v) if _is_num(v) else v, kind="n" if _is_num(v) else "s", formula_ok=False)
        else:
            out[col] = dict(value=str(v), kind="s", formula_ok=False)
    return out


def style_kinds(book: SheetBook, row_n: int) -> dict[str, str | None]:
    r = book.row_el(row_n)
    out: dict[str, str | None] = {}
    for c in (r if r is not None else []):
        out[split_ref(c.get("r"))[0]] = c.get("t")
    return out
