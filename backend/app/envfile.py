"""The project's `.env` file: one place for mailbox settings, the admin account and session options.

Looked up in this order: $NAVNIDHI_ENV_FILE, <project>/.env, <project>/backend/.env.
The file is re-read whenever it changes on disk, so edits apply without a restart.
Real environment variables override values from the file.
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path

from .config import BASE_DIR

PROJECT_DIR = BASE_DIR.parent
_lock = threading.Lock()
_cache: dict = {"path": None, "mtime": None, "values": {}}


def env_path() -> Path:
    if os.environ.get("NAVNIDHI_ENV_FILE"):
        return Path(os.environ["NAVNIDHI_ENV_FILE"])
    for p in (PROJECT_DIR / ".env", BASE_DIR / ".env"):
        if p.exists():
            return p
    return PROJECT_DIR / ".env"


def parse_env(text: str) -> dict[str, str]:
    """Minimal dotenv parser: KEY=VALUE, optional quotes, # comments, `export` prefix, \\n in double quotes."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            continue
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            q, v = v[0], v[1:-1]
            if q == '"':
                v = v.replace("\\n", "\n").replace('\\"', '"')
        else:
            v = re.sub(r"\s+#.*$", "", v).strip()   # inline comment after an unquoted value
        out[k] = v
    return out


def file_values() -> dict[str, str]:
    p = env_path()
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return {}
    with _lock:
        if _cache["path"] != p or _cache["mtime"] != mtime:
            try:
                _cache["values"] = parse_env(p.read_text(encoding="utf-8-sig"))
            except OSError:
                _cache["values"] = {}
            _cache["path"], _cache["mtime"] = p, mtime
        return dict(_cache["values"])


def get(key: str, default: str = "") -> str:
    if os.environ.get(key):
        return os.environ[key]
    v = file_values().get(key)
    return v if v not in (None, "") else default


def _quote(v: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_.,:;@/+\-!$%^&*()=?~\[\]{}|<>]*", v):
        return v
    if "'" not in v and "\n" not in v:
        return f"'{v}'"                                   # single quotes: taken literally
    return '"' + v.replace('"', '\\"').replace("\n", "\\n") + '"'


def update(values: dict[str, str], header: str | None = None) -> Path:
    """Set keys in .env, keeping every other line (and comments) as it is. Missing keys are appended."""
    p = env_path()
    lines = p.read_text(encoding="utf-8-sig").splitlines() if p.exists() else []
    done = set()
    for i, raw in enumerate(lines):
        m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", raw)
        if m and m.group(1) in values and m.group(1) not in done:
            lines[i] = f"{m.group(1)}={_quote(values[m.group(1)])}"
            done.add(m.group(1))
    rest = [k for k in values if k not in done]
    if rest:
        if lines and lines[-1].strip():
            lines.append("")
        if header:
            lines += [f"# {h}" if h else "#" for h in header.splitlines()]
        lines += [f"{k}={_quote(values[k])}" for k in rest]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p
