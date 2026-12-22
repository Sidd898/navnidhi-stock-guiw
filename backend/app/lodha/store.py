"""Uploaded Lodha workbooks: the original file plus its parsed rows (gzip JSON), listed in index.json.

A *dataset* for a stock date is, for each of the four kinds, the newest file dated on or before that date —
so uploading only today's LODHA STOCK file still shows yesterday's LLP / PVT / processing files next to it
(marked with their own date).
"""
from __future__ import annotations

import gzip
import json
import secrets
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path

from ..config import DATA_DIR
from . import parser

ROOT = DATA_DIR / "lodha"
FILES = ROOT / "files"
PARSED = ROOT / "parsed"
INDEX = ROOT / "index.json"
_lock = threading.RLock()


def _load_index() -> dict:
    try:
        return json.loads(INDEX.read_text())
    except (FileNotFoundError, ValueError):
        return {"files": []}


def _save_index(d: dict) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = INDEX.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1))
    tmp.replace(INDEX)


def files() -> list[dict]:
    with _lock:
        out = _load_index()["files"]
    for f in out:
        f["has_original"] = (FILES / f"{f['id']}.xlsx").exists()
    return sorted(out, key=lambda f: (f["date"], f["uploaded_at"]), reverse=True)


def dates() -> list[str]:
    return sorted({f["date"] for f in files()}, reverse=True)


def dataset_files(d: str | None = None) -> list[dict]:
    """The newest file of each kind dated on or before d (d=None → newest overall)."""
    pick: dict[str, dict] = {}
    for f in sorted(files(), key=lambda f: (f["date"], f["uploaded_at"])):
        if d is None or f["date"] <= d:
            pick[f["kind"]] = f
    return [pick[k] for k in parser.KINDS if k in pick]


def load_parsed(fid: str) -> dict:
    with gzip.open(PARSED / f"{fid}.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)


def original(fid: str) -> Path | None:
    p = FILES / f"{fid}.xlsx"
    return p if p.exists() else None


def add(src: Path, name: str, user: dict | None, override_date: str | None = None, keep_original: bool = True) -> dict:
    """Parse and store one workbook. Replaces an earlier upload of the same kind for the same date."""
    res = parser.parse(src, name)
    d = override_date or res.get("file_date") or res.get("stock_date")
    if not d:
        raise parser.LodhaParseError("Could not tell the stock date — put it in the file name (dd.mm.yyyy)")
    fid = secrets.token_hex(6)
    meta = dict(
        id=fid, kind=res["kind"], kind_label=parser.KINDS[res["kind"]], name=name, date=d,
        size=src.stat().st_size, uploaded_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        by=(user or {}).get("username", ""), by_name=(user or {}).get("full_name", ""),
        rows=dict(rm=len(res.get("rm", [])), fg=len(res.get("fg", [])), processing=len(res.get("rows", []))),
        sheets=res.get("sheets", []), stock_date=res.get("stock_date"),
    )
    with _lock:
        PARSED.mkdir(parents=True, exist_ok=True)
        FILES.mkdir(parents=True, exist_ok=True)
        with gzip.open(PARSED / f"{fid}.json.gz", "wt", encoding="utf-8", compresslevel=6) as fh:
            json.dump(res, fh, separators=(",", ":"))
        if keep_original:
            shutil.copyfile(src, FILES / f"{fid}.xlsx")
        idx = _load_index()
        replaced = [f for f in idx["files"] if f["kind"] == meta["kind"] and f["date"] == d]
        idx["files"] = [f for f in idx["files"] if f not in replaced] + [meta]
        _save_index(idx)
        for f in replaced:
            _remove_files(f["id"])
    meta["replaced"] = [f["name"] for f in replaced]
    return meta


def _remove_files(fid: str) -> None:
    for p in (FILES / f"{fid}.xlsx", PARSED / f"{fid}.json.gz"):
        try:
            p.unlink()
        except FileNotFoundError:
            pass


def delete(fid: str) -> dict | None:
    with _lock:
        idx = _load_index()
        hit = next((f for f in idx["files"] if f["id"] == fid), None)
        if not hit:
            return None
        idx["files"] = [f for f in idx["files"] if f["id"] != fid]
        _save_index(idx)
        _remove_files(fid)
    return hit


def signature(d: str | None) -> tuple:
    return tuple(f["id"] for f in dataset_files(d))
