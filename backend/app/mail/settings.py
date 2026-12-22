"""Mailbox settings, read from the project's `.env` file.

The file is looked up in this order: $NAVNIDHI_ENV_FILE, <project>/.env, <project>/backend/.env.
It is re-read whenever it changes on disk, so editing .env does not need a server restart.
Process environment variables (e.g. set in a Windows shortcut) override values in the file.
"""
from __future__ import annotations

import os
import re

from ..envfile import PROJECT_DIR, env_path, file_values as _file_values, parse_env  # noqa: F401

KEYS = [
    "MAIL_ADDRESS", "MAIL_USER", "MAIL_PASSWORD", "MAIL_FROM_NAME",
    "MAIL_IMAP_HOST", "MAIL_IMAP_PORT", "MAIL_IMAP_SECURITY",
    "MAIL_SMTP_HOST", "MAIL_SMTP_PORT", "MAIL_SMTP_SECURITY",
    "MAIL_FOLDERS", "MAIL_SENT_FOLDER", "MAIL_SYNC_DAYS", "MAIL_SYNC_LIMIT", "MAIL_SYNC_MINUTES",
    "MAIL_CUSTOMER_DOMAINS", "MAIL_CUSTOMER_ADDRESSES", "MAIL_CUSTOMER_KEYWORDS", "MAIL_SIGNATURE",
]


def _int(v, default):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return default


def _security(v, default):
    v = (v or "").strip().lower()
    return v if v in ("ssl", "starttls", "none") else default


def _mapping(spec: str) -> dict[str, str]:
    """'NG:ngindia.com,ng-group.in; UB:ubstainless.com' -> {'ngindia.com': 'NG', ...} (keys lower-cased)."""
    out: dict[str, str] = {}
    for chunk in re.split(r"[;\n]", spec or ""):
        if ":" not in chunk:
            continue
        code, vals = chunk.split(":", 1)
        code = code.strip().upper()
        for v in re.split(r"[,|\s]+", vals):
            v = v.strip().lower().lstrip("@")
            if v and code:
                out[v] = code
    return out


def _keywords(spec: str) -> dict[str, list[str]]:
    """'NG:NGI,NG INDUSTRIES; UB:UB STAINLESS' -> {'NG': ['NGI', 'NG INDUSTRIES'], ...}"""
    out: dict[str, list[str]] = {}
    for chunk in re.split(r"[;\n]", spec or ""):
        if ":" not in chunk:
            continue
        code, vals = chunk.split(":", 1)
        words = [w.strip() for w in re.split(r"[,|]", vals) if w.strip()]
        if code.strip() and words:
            out.setdefault(code.strip().upper(), []).extend(words)
    return out


def load() -> dict:
    from . import prefs
    _prefs = prefs.load()
    vals = _file_values()
    for k in KEYS:
        if os.environ.get(k):
            vals[k] = os.environ[k]
    address = (vals.get("MAIL_ADDRESS") or vals.get("MAIL_USER") or "").strip()
    user = (vals.get("MAIL_USER") or address).strip()
    imap_sec = _security(vals.get("MAIL_IMAP_SECURITY"), "ssl")
    smtp_sec = _security(vals.get("MAIL_SMTP_SECURITY"), "ssl")
    cfg = dict(
        address=address,
        user=user,
        password=vals.get("MAIL_PASSWORD") or "",
        from_name=(vals.get("MAIL_FROM_NAME") or "").strip(),
        imap_host=(vals.get("MAIL_IMAP_HOST") or "").strip(),
        imap_port=_int(vals.get("MAIL_IMAP_PORT"), 993 if imap_sec == "ssl" else 143),
        imap_security=imap_sec,
        smtp_host=(vals.get("MAIL_SMTP_HOST") or "").strip(),
        smtp_port=_int(vals.get("MAIL_SMTP_PORT"), {"ssl": 465, "starttls": 587}.get(smtp_sec, 25)),
        smtp_security=smtp_sec,
        folders=[f.strip() for f in (vals.get("MAIL_FOLDERS") or "INBOX").split(",") if f.strip()] or ["INBOX"],
        sent_folder=(vals.get("MAIL_SENT_FOLDER") or "").strip(),
        sync_days=_prefs["sync_days"],
        sync_limit=_prefs["sync_limit"],
        sync_minutes=_prefs["sync_minutes"],
        sync_spam_trash=_prefs["sync_spam_trash"],
        customer_domains=_mapping(vals.get("MAIL_CUSTOMER_DOMAINS") or ""),
        customer_addresses=_mapping(vals.get("MAIL_CUSTOMER_ADDRESSES") or ""),
        customer_keywords=_keywords(vals.get("MAIL_CUSTOMER_KEYWORDS") or ""),
        signature=(vals.get("MAIL_SIGNATURE") or "").replace("\\n", "\n"),
    )
    missing = [k for k, v in (("MAIL_ADDRESS", address), ("MAIL_PASSWORD", cfg["password"]),
                               ("MAIL_IMAP_HOST", cfg["imap_host"]), ("MAIL_SMTP_HOST", cfg["smtp_host"])) if not v]
    cfg["missing"] = missing
    cfg["configured"] = not missing
    cfg["env_file"] = str(env_path())
    cfg["env_exists"] = env_path().exists()
    return cfg


def public(cfg: dict | None = None) -> dict:
    """Settings safe to show in the UI (never the password)."""
    cfg = cfg or load()
    return {k: v for k, v in cfg.items() if k != "password"} | {"password_set": bool(cfg.get("password"))}


# ------------------------------------------------------------------ connect from the app (admin)
PROVIDERS = {
    "gmail": dict(label="Gmail / Google Workspace", imap="imap.gmail.com", smtp="smtp.gmail.com", sent=""),
    "zoho": dict(label="Zoho Mail (India)", imap="imap.zoho.in", smtp="smtp.zoho.in", sent="Sent"),
    "hostinger": dict(label="Hostinger", imap="imap.hostinger.com", smtp="smtp.hostinger.com", sent="INBOX.Sent"),
    "godaddy": dict(label="GoDaddy", imap="imap.secureserver.net", smtp="smtpout.secureserver.net", sent="Sent Items"),
}


def guess_provider(address: str) -> str:
    dom = (address or "").rsplit("@", 1)[-1].lower()
    if dom in ("gmail.com", "googlemail.com"):
        return "gmail"
    if dom.startswith("zoho"):
        return "zoho"
    return "gmail"


def candidate(address: str, password: str, provider: str | None = None, imap_host: str = "", smtp_host: str = "") -> dict:
    """Settings built from the connect form (not saved yet) — used to test before writing .env."""
    address = (address or "").strip()
    pw = (password or "").strip()
    prov = PROVIDERS.get(provider or guess_provider(address)) or PROVIDERS["gmail"]
    if (provider or guess_provider(address)) == "gmail":
        pw = pw.replace(" ", "")                     # Google shows app passwords as 'abcd efgh ijkl mnop'
    cfg = load()
    cfg.update(address=address, user=address, password=pw,
               imap_host=(imap_host or prov["imap"]).strip(), imap_port=993, imap_security="ssl",
               smtp_host=(smtp_host or prov["smtp"]).strip(), smtp_port=465, smtp_security="ssl",
               sent_folder=prov["sent"])
    cfg["missing"] = [k for k, v in (("MAIL_ADDRESS", address), ("MAIL_PASSWORD", pw)) if not v]
    cfg["configured"] = not cfg["missing"]
    return cfg


def save(cfg: dict) -> None:
    from .. import envfile
    envfile.update({
        "MAIL_ADDRESS": cfg["address"], "MAIL_USER": "", "MAIL_PASSWORD": cfg["password"],
        "MAIL_IMAP_HOST": cfg["imap_host"], "MAIL_IMAP_PORT": str(cfg["imap_port"]), "MAIL_IMAP_SECURITY": cfg["imap_security"],
        "MAIL_SMTP_HOST": cfg["smtp_host"], "MAIL_SMTP_PORT": str(cfg["smtp_port"]), "MAIL_SMTP_SECURITY": cfg["smtp_security"],
        "MAIL_SENT_FOLDER": cfg["sent_folder"],
    }, header="Mailbox (set from the app: Email -> Connect mailbox)")


def forget_password() -> None:
    from .. import envfile
    envfile.update({"MAIL_PASSWORD": ""})
