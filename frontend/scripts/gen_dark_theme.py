#!/usr/bin/env python3
"""Generate src/theme-dark.css — the dark theme.

The app is styled with light Tailwind colour utilities (bg-white, text-slate-900, border-slate-200, bg-emerald-50 …).
Instead of adding `dark:` variants to hundreds of components, this script scans src/ for the colour utilities that are
actually used and writes a dark equivalent for each one, active when <html> has the `dark` class.

  surfaces   bg-white / bg-slate-50…300 / translucent white panels  → deep navy surfaces
  text       text-slate-950…300                                     → light greys (the scale is mirrored)
  lines      border / ring / divide slate-100…300                   → faint light lines
  tints      bg-{emerald,amber,red,sky,brand…}-50…200               → the colour at low opacity
             text-{…}-600…950                                       → the light shade of the colour

Selectors use `:where(.dark)` so they weigh exactly as much as the utility they replace; the file is imported after
Tailwind inside `@layer utilities`, so the dark rule wins over the light one while the user's own hover / focus
utilities still win over the base colour. Re-run after adding new colour classes:  python3 scripts/gen_dark_theme.py
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
OUT = SRC / "theme-dark.css"

TINTS = ["brand", "emerald", "green", "amber", "yellow", "orange", "red", "rose", "pink", "sky", "blue", "cyan", "teal",
         "indigo", "violet", "purple", "fuchsia", "lime"]
GREYS = ["slate", "gray", "zinc", "neutral"]

SURFACE = {"white": "var(--dk-surface)", "50": "var(--dk-sunken)", "100": "var(--dk-raised)", "200": "var(--dk-raised-2)",
           "300": "#334155"}
TEXT = {"black": "#f8fafc", "950": "#f1f5f9", "900": "#e8eef7", "800": "#dbe3ee", "700": "#c6d1df", "600": "#a7b4c6",
        "500": "#8e9bb0", "400": "#6b7a90", "300": "#4d5b70", "200": "#3b4759"}
LINE = {"50": "rgba(148,163,184,.07)", "100": "rgba(148,163,184,.10)", "200": "rgba(148,163,184,.16)",
        "300": "rgba(148,163,184,.24)", "400": "rgba(148,163,184,.34)"}
TINT_BG = {"50": 13, "100": 19, "200": 27}
TINT_LINE = {"100": 24, "200": 30, "300": 38}
TINT_TEXT = {"600": "400", "700": "300", "800": "300", "900": "200", "950": "200"}

# variant prefix → (selector before the class, pseudo after the class)
VARIANTS = {
    "": ("", ""),
    "hover:": ("", ":hover"),
    "focus:": ("", ":focus"),
    "focus-visible:": ("", ":focus-visible"),
    "focus-within:": ("", ":focus-within"),
    "active:": ("", ":active"),
    "odd:": ("", ":nth-child(odd)"),
    "even:": ("", ":nth-child(even)"),
    "group-hover:": (".group:hover ", ""),
    "disabled:": ("", ":disabled"),
    "placeholder:": ("", "::placeholder"),
}

TOKEN = re.compile(r"(?<![\w-])((?:[a-z-]+:)*)(bg|text|border|border-[tblrxy]|ring|divide|placeholder|from|via|to)-"
                   r"(white|black|[a-z]+-\d{2,3})(?:/(\d{1,3}))?(?![\w/-])")


def alpha(color: str, a: int | None) -> str:
    if a is None:
        return color
    return f"color-mix(in srgb, {color} {a}%, transparent)"


def dark_value(prop: str, name: str, a: int | None) -> str | None:
    if name in ("white", "black"):
        fam, shade = name, name
    else:
        fam, shade = name.rsplit("-", 1)
    grey = fam in GREYS or fam in ("white", "black")
    if prop in ("bg", "from", "via", "to"):
        if fam == "white":
            if a is not None and a < 50:          # white glass on dark brand surfaces (sidebar, hero cards): keep
                return None
            return alpha(SURFACE["white"], a)
        if grey and shade in SURFACE:
            return alpha(SURFACE[shade], a)
        if fam in TINTS and shade in TINT_BG:
            pct = TINT_BG[shade] if a is None else round(TINT_BG[shade] * a / 100)
            return f"color-mix(in srgb, var(--color-{fam}-500) {pct}%, transparent)"
        return None
    if prop in ("text", "placeholder"):
        if fam == "white":
            return None
        if fam == "black" or (grey and shade in TEXT):
            return alpha(TEXT[shade if fam != "black" else "black"], a)
        if fam in TINTS and shade in TINT_TEXT:
            return alpha(f"var(--color-{fam}-{TINT_TEXT[shade]})", a)
        return None
    # lines: border / ring / divide
    if fam == "white":
        return None if (a is not None and a < 50) else LINE["200"]
    if grey and shade in LINE:
        return LINE[shade]
    if fam in TINTS and shade in TINT_LINE:
        return f"color-mix(in srgb, var(--color-{fam}-500) {TINT_LINE[shade]}%, transparent)"
    return None


def css_prop(prop: str, value: str) -> str:
    if prop == "bg":
        return f"background-color: {value}"
    if prop in ("text", "placeholder"):
        return f"color: {value}"
    if prop == "ring":
        return f"--tw-ring-color: {value}"
    if prop in ("from", "via", "to"):
        return f"--tw-gradient-{prop}: {value}"
    if prop == "divide":
        return f"border-color: {value}"
    side = {"border": "", "border-t": "-top", "border-b": "-bottom", "border-l": "-left", "border-r": "-right",
            "border-x": "-inline", "border-y": "-block"}[prop]
    return f"border{side}-color: {value}"


def esc(cls: str) -> str:
    return re.sub(r"([:/.\[\]#%(),!])", r"\\\1", cls)


def main() -> None:
    used: set[tuple[str, str, str, int | None]] = set()
    for f in list(SRC.rglob("*.jsx")) + list(SRC.rglob("*.js")):
        for m in TOKEN.finditer(f.read_text(encoding="utf-8")):
            variants, prop, name, a = m.group(1), m.group(2), m.group(3), m.group(4)
            if variants not in VARIANTS:
                continue
            used.add((variants, prop, name, int(a) if a else None))
    rules = []
    for variants, prop, name, a in sorted(used, key=lambda t: (list(VARIANTS).index(t[0]), t[1], t[2], t[3] or 0)):
        v = dark_value(prop, name, a)
        if v is None:
            continue
        cls = f"{variants}{prop}-{name}" + (f"/{a}" if a is not None else "")
        pre, post = VARIANTS[variants]
        if prop == "divide":
            sel = f":where(.dark) {pre}.{esc(cls)}{post} > :not(:last-child)"
        elif prop == "placeholder" or variants == "placeholder:":
            sel = f":where(.dark) .{esc(cls)}::placeholder"
        else:
            sel = f":where(.dark) {pre}.{esc(cls)}{post}"
        rules.append(f"  {sel} {{ {css_prop(prop if variants != 'placeholder:' else 'placeholder', v)}; }}")
    OUT.write_text("/* GENERATED by scripts/gen_dark_theme.py — do not edit by hand; re-run the script instead. */\n"
                   "@layer utilities {\n" + "\n".join(rules) + "\n}\n", encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: {len(rules)} dark rules from {len(used)} colour utilities")


if __name__ == "__main__":
    main()
