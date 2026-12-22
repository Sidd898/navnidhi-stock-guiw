"""A small Excel formula evaluator for the in-app sheet editor.

After a cell is edited, the formulas of that row (Aging = TODAY()-date, Balance = Net-Disp-RM-WIP-FG …) are
re-evaluated so the cached results stored in the workbook — which the dashboards read — stay correct.
Excel still recalculates everything when the file is opened (the workbook is flagged fullCalcOnLoad).

Supported: numbers, strings, TRUE/FALSE, cell refs (A1, $A$1), ranges (A1:B9), + - * / ^ & % and comparisons,
SUM MIN MAX AVERAGE COUNT COUNTA ROUND ROUNDUP ROUNDDOWN INT ABS IF IFERROR AND OR NOT TODAY DATE YEAR MONTH DAY
LEN TRIM UPPER LOWER CONCATENATE CONCAT VALUE ISBLANK ISNUMBER SUMPRODUCT N. Anything else (other sheets,
other functions) raises Unsupported and the cell keeps its previous cached value.
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta

from openpyxl.utils import column_index_from_string, get_column_letter

EPOCH = date(1899, 12, 30)


class Unsupported(Exception):
    pass


class XLError(Exception):
    def __init__(self, code="#VALUE!"):
        super().__init__(code)
        self.code = code


TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<str>"(?:[^"]|"")*")
  | (?P<range>\$?[A-Z]{1,3}\$?\d+:\$?[A-Z]{1,3}\$?\d+)
  | (?P<ref>\$?[A-Z]{1,3}\$?\d+(?![\w(]))
  | (?P<num>\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)
  | (?P<bool>TRUE|FALSE)(?![\w(])
  | (?P<func>[A-Z][A-Z0-9.]*)\s*\(
  | (?P<op><>|<=|>=|[-+*/^&=<>%(),:;])
  | (?P<sheet>'[^']*'!|[A-Za-z_][\w.]*!)
""", re.X)


def tokenize(text: str) -> list[tuple[str, str]]:
    out, i = [], 0
    while i < len(text):
        m = TOKEN.match(text, i)
        if not m:
            raise Unsupported(f"cannot read formula near {text[i:i + 10]!r}")
        kind = m.lastgroup
        if kind == "sheet":
            raise Unsupported("references to other sheets")
        if kind != "ws":
            out.append((kind, m.group(kind)))
        i = m.end()
    return out


def _cell_rc(ref: str) -> tuple[int, int]:
    m = re.match(r"\$?([A-Z]{1,3})\$?(\d+)$", ref)
    return int(m.group(2)), column_index_from_string(m.group(1))


class Parser:
    """Recursive descent parser producing a small AST of tuples."""

    def __init__(self, tokens):
        self.t, self.i = tokens, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self, val=None):
        tok = self.peek()
        if val is not None and tok[1] != val:
            raise Unsupported(f"expected {val!r}")
        self.i += 1
        return tok

    def parse(self):
        node = self.compare()
        if self.i != len(self.t):
            raise Unsupported("unexpected text at the end of the formula")
        return node

    def compare(self):
        node = self.concat()
        while self.peek()[1] in ("=", "<>", "<", ">", "<=", ">="):
            op = self.take()[1]
            node = ("bin", op, node, self.concat())
        return node

    def concat(self):
        node = self.additive()
        while self.peek()[1] == "&":
            self.take()
            node = ("bin", "&", node, self.additive())
        return node

    def additive(self):
        node = self.term()
        while self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            node = ("bin", op, node, self.term())
        return node

    def term(self):
        node = self.power()
        while self.peek()[1] in ("*", "/"):
            op = self.take()[1]
            node = ("bin", op, node, self.power())
        return node

    def power(self):
        node = self.unary()
        while self.peek()[1] == "^":
            self.take()
            node = ("bin", "^", node, self.unary())
        return node

    def unary(self):
        if self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            node = self.unary()
            return ("neg", node) if op == "-" else node
        node = self.primary()
        while self.peek()[1] == "%":
            self.take()
            node = ("bin", "/", node, ("num", 100.0))
        return node

    def primary(self):
        kind, val = self.take()
        if kind == "num":
            return ("num", float(val))
        if kind == "str":
            return ("str", val[1:-1].replace('""', '"'))
        if kind == "bool":
            return ("bool", val == "TRUE")
        if kind == "ref":
            return ("ref", val.replace("$", ""))
        if kind == "range":
            a, b = val.replace("$", "").split(":")
            return ("range", a, b)
        if kind == "func":
            args = []
            if self.peek()[1] != ")":
                while True:
                    args.append(self.compare())
                    if self.peek()[1] in (",", ";"):
                        self.take()
                        continue
                    break
            self.take(")")
            return ("func", val.upper(), args)
        if val == "(":
            node = self.compare()
            self.take(")")
            return node
        raise Unsupported(f"unexpected {val!r}")


def _num(v):
    if v is None or v == "":
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip())
    except ValueError:
        raise XLError("#VALUE!") from None


def _text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    return str(v)


def _flat(vals):
    for v in vals:
        if isinstance(v, list):
            yield from _flat(v)
        else:
            yield v


def _round(x, n, mode):
    f = 10 ** int(n)
    if mode == "up":
        return math.copysign(math.ceil(abs(x) * f - 1e-9) / f, x)
    if mode == "down":
        return math.copysign(math.floor(abs(x) * f + 1e-9) / f, x)
    return math.copysign(math.floor(abs(x) * f + 0.5 + 1e-9) / f, x)


def _date(serial) -> date:
    return EPOCH + timedelta(days=int(_num(serial)))


class Evaluator:
    """get(ref) -> the cell's current value (float / str / bool / None)."""

    def __init__(self, get, today: date | None = None, max_range: int = 20000):
        self.get, self.today, self.max_range = get, today or date.today(), max_range

    def eval_formula(self, formula: str):
        text = formula[1:] if formula.startswith("=") else formula
        ast = Parser(tokenize(text)).parse()
        try:
            v = self.ev(ast)
        except XLError as e:
            return e.code
        except ZeroDivisionError:
            return "#DIV/0!"
        if isinstance(v, list):
            v = next(iter(_flat(v)), None)
        return v

    def _range(self, a, b):
        r1, c1 = _cell_rc(a)
        r2, c2 = _cell_rc(b)
        r1, r2 = sorted((r1, r2))
        c1, c2 = sorted((c1, c2))
        if (r2 - r1 + 1) * (c2 - c1 + 1) > self.max_range:
            raise Unsupported("range too large")
        return [[self.get(f"{get_column_letter(c)}{r}") for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]

    def ev(self, n):  # noqa: C901
        k = n[0]
        if k in ("num", "str", "bool"):
            return n[1]
        if k == "ref":
            v = self.get(n[1])
            if isinstance(v, str) and v.startswith("#"):
                raise XLError(v)
            return v
        if k == "range":
            return self._range(n[1], n[2])
        if k == "neg":
            return -_num(self.ev(n[1]))
        if k == "bin":
            op, a, b = n[1], self.ev(n[2]), self.ev(n[3])
            if op == "&":
                return _text(a) + _text(b)
            if op in ("=", "<>", "<", ">", "<=", ">="):
                if isinstance(a, str) or isinstance(b, str):
                    a, b = _text(a).upper(), _text(b).upper()
                else:
                    a, b = _num(a), _num(b)
                return {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
            x, y = _num(a), _num(b)
            if op == "+":
                return x + y
            if op == "-":
                return x - y
            if op == "*":
                return x * y
            if op == "/":
                if y == 0:
                    raise XLError("#DIV/0!")
                return x / y
            if op == "^":
                return x ** y
        if k == "func":
            return self.call(n[1], n[2])
        raise Unsupported(str(k))

    def call(self, name, args):  # noqa: C901
        if name == "IF":
            cond = self.ev(args[0])
            if _num(cond) if not isinstance(cond, str) else cond != "":
                return self.ev(args[1]) if len(args) > 1 else True
            return self.ev(args[2]) if len(args) > 2 else False
        if name == "IFERROR":
            try:
                v = self.ev(args[0])
                if isinstance(v, str) and v.startswith("#"):
                    raise XLError(v)
                return v
            except (XLError, ZeroDivisionError):
                return self.ev(args[1])
        vals = [self.ev(a) for a in args]
        flat = list(_flat(vals))
        nums = [float(v) for v in flat if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if name == "SUM":
            return sum(nums)
        if name == "SUMPRODUCT":
            arrs = [list(_flat(v)) if isinstance(v, list) else [v] for v in vals]
            return sum(math.prod(_num(x) for x in col) for col in zip(*arrs))
        if name == "MIN":
            return min(nums) if nums else 0.0
        if name == "MAX":
            return max(nums) if nums else 0.0
        if name == "AVERAGE":
            if not nums:
                raise XLError("#DIV/0!")
            return sum(nums) / len(nums)
        if name == "COUNT":
            return float(len(nums))
        if name == "COUNTA":
            return float(sum(1 for v in flat if v not in (None, "")))
        if name in ("ROUND", "ROUNDUP", "ROUNDDOWN"):
            mode = {"ROUND": "half", "ROUNDUP": "up", "ROUNDDOWN": "down"}[name]
            return _round(_num(vals[0]), _num(vals[1]) if len(vals) > 1 else 0, mode)
        if name == "INT":
            return float(math.floor(_num(vals[0])))
        if name == "ABS":
            return abs(_num(vals[0]))
        if name == "N":
            v = vals[0]
            return _num(v) if isinstance(v, (int, float, bool)) else 0.0
        if name == "AND":
            return all(_num(v) for v in flat)
        if name == "OR":
            return any(_num(v) for v in flat)
        if name == "NOT":
            return not _num(vals[0])
        if name == "TODAY":
            return float((self.today - EPOCH).days)
        if name == "DATE":
            y, m, d = (int(_num(v)) for v in vals[:3])
            y += (m - 1) // 12
            m = (m - 1) % 12 + 1
            return float((date(y, m, 1) + timedelta(days=d - 1) - EPOCH).days)
        if name == "YEAR":
            return float(_date(vals[0]).year)
        if name == "MONTH":
            return float(_date(vals[0]).month)
        if name == "DAY":
            return float(_date(vals[0]).day)
        if name == "LEN":
            return float(len(_text(vals[0])))
        if name == "TRIM":
            return " ".join(_text(vals[0]).split())
        if name == "UPPER":
            return _text(vals[0]).upper()
        if name == "LOWER":
            return _text(vals[0]).lower()
        if name in ("CONCATENATE", "CONCAT"):
            return "".join(_text(v) for v in flat)
        if name == "VALUE":
            return _num(vals[0])
        if name == "ISBLANK":
            return vals[0] in (None, "")
        if name == "ISNUMBER":
            return isinstance(vals[0], (int, float)) and not isinstance(vals[0], bool)
        raise Unsupported(f"function {name}")


def references(formula: str) -> set[str]:
    """Cells a formula reads (ranges expanded when small)."""
    out = set()
    try:
        toks = tokenize(formula.lstrip("="))
    except Unsupported:
        return out
    for kind, val in toks:
        if kind == "ref":
            out.add(val.replace("$", ""))
        elif kind == "range":
            a, b = val.replace("$", "").split(":")
            (r1, c1), (r2, c2) = _cell_rc(a), _cell_rc(b)
            if (abs(r2 - r1) + 1) * (abs(c2 - c1) + 1) <= 400:
                for r in range(min(r1, r2), max(r1, r2) + 1):
                    for c in range(min(c1, c2), max(c1, c2) + 1):
                        out.add(f"{get_column_letter(c)}{r}")
    return out
