"""Thin IMAP / SMTP wrappers (standard library only)."""
from __future__ import annotations

import imaplib
import re
import smtplib
import socket
import ssl
from contextlib import contextmanager

TIMEOUT = 30


class MailError(RuntimeError):
    pass


def _ctx():
    return ssl.create_default_context()


def _friendly(exc: Exception, what: str, host: str, port: int) -> str:
    msg = str(exc).strip() or exc.__class__.__name__
    if isinstance(exc, bytes):
        msg = exc.decode(errors="replace")
    low = msg.lower()
    if isinstance(exc, (socket.gaierror,)):
        return f"{what}: cannot find the server '{host}' — check the host name and your internet connection."
    if isinstance(exc, (ConnectionRefusedError, TimeoutError, socket.timeout)):
        return f"{what}: no answer from {host}:{port} — check the port and security setting (ssl / starttls)."
    if isinstance(exc, ssl.SSLError):
        return f"{what}: secure connection to {host}:{port} failed ({msg}) — check the security setting for this port."
    if "authenticat" in low or "login" in low or "credentials" in low or "password" in low or "535" in low:
        return (f"{what}: the server rejected the user name / password. Gmail and Google Workspace need an App Password "
                f"(not your normal password) and IMAP must be enabled. Server said: {msg}")
    return f"{what}: {msg}"


@contextmanager
def imap(cfg: dict):
    host, port, sec = cfg["imap_host"], cfg["imap_port"], cfg["imap_security"]
    conn = None
    try:
        if sec == "ssl":
            conn = imaplib.IMAP4_SSL(host, port, ssl_context=_ctx(), timeout=TIMEOUT)
        else:
            conn = imaplib.IMAP4(host, port, timeout=TIMEOUT)
            if sec == "starttls":
                conn.starttls(ssl_context=_ctx())
        conn.login(cfg["user"], cfg["password"])
    except Exception as exc:  # noqa: BLE001
        if conn is not None:
            try:
                conn.shutdown()
            except Exception:  # noqa: BLE001
                pass
        raise MailError(_friendly(exc, "IMAP", host, port)) from exc
    try:
        yield conn
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass


@contextmanager
def smtp(cfg: dict):
    host, port, sec = cfg["smtp_host"], cfg["smtp_port"], cfg["smtp_security"]
    conn = None
    try:
        if sec == "ssl":
            conn = smtplib.SMTP_SSL(host, port, context=_ctx(), timeout=TIMEOUT)
            conn.ehlo()                     # without EHLO has_extn('auth') is always False and login was skipped
        else:
            conn = smtplib.SMTP(host, port, timeout=TIMEOUT)
            conn.ehlo()
            if sec == "starttls":
                conn.starttls(context=_ctx())
                conn.ehlo()
        if cfg["user"] and cfg["password"] and conn.has_extn("auth"):
            conn.login(cfg["user"], cfg["password"])
    except Exception as exc:  # noqa: BLE001
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        raise MailError(_friendly(exc, "SMTP", host, port)) from exc
    try:
        yield conn
    finally:
        try:
            conn.quit()
        except Exception:  # noqa: BLE001
            pass


def q(folder: str) -> str:
    """Quote a mailbox name for IMAP commands."""
    return '"' + folder.replace("\\", "\\\\").replace('"', '\\"') + '"'


def select(conn, folder: str, readonly=True) -> tuple[int, int]:
    """Select a folder; returns (message count, UIDVALIDITY)."""
    typ, data = conn.select(q(folder), readonly=readonly)
    if typ != "OK":
        raise MailError(f"Folder '{folder}' not found on the mail server ({(data or [b''])[0]!r}). "
                        f"Check MAIL_FOLDERS / MAIL_SENT_FOLDER in .env.")
    count = int((data or [b"0"])[0] or 0)
    uv = conn.untagged_responses.get("UIDVALIDITY") or [b"0"]
    try:
        uidvalidity = int(uv[-1])
    except (TypeError, ValueError):
        uidvalidity = 0
    return count, uidvalidity


def list_folders(conn) -> list[dict]:
    typ, data = conn.list()
    out = []
    for raw in data or []:
        if not raw:
            continue
        line = raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)
        m = re.match(r'\((?P<flags>[^)]*)\)\s+(?P<delim>"[^"]*"|NIL)\s+(?P<name>.+)$', line)
        if not m:
            continue
        name = m.group("name").strip()
        if name.startswith('"') and name.endswith('"'):
            name = name[1:-1].replace('\\"', '"')
        flags = m.group("flags")
        if "\\Noselect" in flags:
            continue
        out.append({"name": name, "flags": flags.split()})
    return out


def search_uids(conn, *criteria: str) -> list[int]:
    typ, data = conn.uid("SEARCH", None, *criteria)
    if typ != "OK":
        return []
    return [int(x) for x in (data[0] or b"").split()]


_META = re.compile(rb"UID (\d+)|FLAGS \(([^)]*)\)|RFC822\.SIZE (\d+)")


def fetch(conn, uids: list[int], items: str) -> list[dict]:
    """UID FETCH; returns [{uid, flags, size, raw}] (raw = the literal, if any)."""
    if not uids:
        return []
    typ, data = conn.uid("FETCH", ",".join(str(u) for u in uids), items)
    if typ != "OK":
        raise MailError(f"IMAP fetch failed: {data!r}")
    out: list[dict] = []
    i = 0
    while i < len(data):
        item = data[i]
        meta, raw = (item[0], item[1]) if isinstance(item, tuple) else (item, None)
        if isinstance(item, tuple) and i + 1 < len(data) and isinstance(data[i + 1], bytes):
            meta = meta + b" " + data[i + 1]     # some servers send FLAGS after the literal
            i += 1
        i += 1
        if not isinstance(meta, bytes):
            continue
        rec: dict = {"uid": None, "flags": None, "size": None, "raw": raw, "meta": meta}
        for m in _META.finditer(meta):
            if m.group(1):
                rec["uid"] = int(m.group(1))
            elif m.group(2) is not None:
                rec["flags"] = m.group(2).decode(errors="replace").split()
            elif m.group(3):
                rec["size"] = int(m.group(3))
        if rec["uid"] is not None:
            out.append(rec)
    return out


# ------------------------------------------------------------------ Gmail-style operations
def capabilities(conn) -> set[str]:
    try:
        return {str(c).upper() for c in conn.capabilities}
    except Exception:  # noqa: BLE001
        return set()


def is_gmail(conn) -> bool:
    return "X-GM-EXT-1" in capabilities(conn)


ROLE_FLAGS = {"\\ALL": "all", "\\ARCHIVE": "archive", "\\TRASH": "trash", "\\JUNK": "spam", "\\SENT": "sent",
              "\\DRAFTS": "drafts", "\\FLAGGED": "starred", "\\IMPORTANT": "important"}
ROLE_NAMES = {"trash": ("trash", "deleted items", "deleted messages", "inbox.trash", "bin"),
              "spam": ("spam", "junk", "junk e-mail", "junk email", "inbox.spam", "inbox.junk"),
              "sent": ("sent", "sent items", "sent mail", "sent messages", "inbox.sent"),
              "drafts": ("drafts", "inbox.drafts"),
              "archive": ("archive", "archives", "inbox.archive")}


def folder_roles(conn, folders: list[dict] | None = None) -> dict[str, str]:
    """{role: folder name} using SPECIAL-USE flags, falling back to the usual names."""
    out: dict[str, str] = {"inbox": "INBOX"}
    folders = folders if folders is not None else list_folders(conn)
    for f in folders:
        for fl in f["flags"]:
            r = ROLE_FLAGS.get(fl.upper())
            if r and r not in out:
                out[r] = f["name"]
    low = {f["name"].lower(): f["name"] for f in folders}
    for role, names in ROLE_NAMES.items():
        if role not in out:
            for n in names:
                if n in low:
                    out[role] = low[n]
                    break
    return out


def _uidset(uids) -> str:
    return ",".join(str(u) for u in sorted(set(int(u) for u in uids)))


def _expand(spec: str) -> list[int]:
    out = []
    for part in spec.split(","):
        if ":" in part:
            a, b = part.split(":")
            a, b = int(a), int(b)
            out += list(range(min(a, b), max(a, b) + 1))
        elif part.strip():
            out.append(int(part))
    return out


def _copyuid(conn, data) -> tuple[int | None, dict[int, int]]:
    """(destination UIDVALIDITY, old UID -> new UID) from a COPYUID response code (UIDPLUS), if the server sent one."""
    texts = []
    for v in conn.untagged_responses.pop("COPYUID", []) or []:
        texts.append(v.decode(errors="replace") if isinstance(v, bytes) else str(v))
    for d in data or []:
        s = d.decode(errors="replace") if isinstance(d, bytes) else str(d or "")
        m = re.search(r"\[COPYUID ([^\]]+)\]", s)
        if m:
            texts.append(m.group(1))
    for t in texts:
        parts = t.split()
        if len(parts) >= 3:
            try:
                src, dst = _expand(parts[1]), _expand(parts[2])
                if len(src) == len(dst):
                    return int(parts[0]), dict(zip(src, dst))
            except ValueError:
                continue
    return None, {}


def move(conn, uids, dest: str) -> tuple[int | None, dict[int, int]]:
    """Move messages of the selected (read-write) folder to `dest`. Returns (dest UIDVALIDITY, old -> new UIDs) when known."""
    if not uids:
        return None, {}
    conn.untagged_responses.pop("COPYUID", None)
    caps = capabilities(conn)
    if "MOVE" in caps:
        typ, data = conn.uid("MOVE", _uidset(uids), q(dest))
        if typ != "OK":
            raise MailError(f"Could not move the email(s) to {dest}: {data!r}")
        return _copyuid(conn, data)
    typ, data = conn.uid("COPY", _uidset(uids), q(dest))
    if typ != "OK":
        raise MailError(f"Could not copy the email(s) to {dest}: {data!r}")
    mapping = _copyuid(conn, data)
    delete_forever(conn, uids)
    return mapping


def delete_forever(conn, uids):
    if not uids:
        return
    typ, data = conn.uid("STORE", _uidset(uids), "+FLAGS.SILENT", r"(\Deleted)")
    if typ != "OK":
        raise MailError(f"Could not delete the email(s): {data!r}")
    if "UIDPLUS" in capabilities(conn):
        conn.uid("EXPUNGE", _uidset(uids))
    else:
        conn.expunge()


def ensure_folder(conn, name: str):
    typ, _ = conn.create(q(name))   # "already exists" is fine
    return typ == "OK"


def utf7_encode(s: str) -> str:
    """Modified UTF-7 (RFC 3501 mailbox / Gmail label names)."""
    import base64
    out, buf = [], []

    def flush():
        if buf:
            b = base64.b64encode("".join(buf).encode("utf-16-be")).decode().rstrip("=").replace("/", ",")
            out.append(f"&{b}-")
            buf.clear()
    for ch in s:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf.append(ch)
    flush()
    return "".join(out)


def utf7_decode(s: str) -> str:
    import base64

    def dec(m):
        b = m.group(1)
        if not b:
            return "&"
        b = b.replace(",", "/")
        return base64.b64decode(b + "=" * (-len(b) % 4)).decode("utf-16-be")
    return re.sub(r"&([A-Za-z0-9+,]*)-", dec, s)


def _label_atom(label: str) -> str:
    if label.startswith("\\"):
        return label
    return '"' + utf7_encode(label).replace("\\", "\\\\").replace('"', '\\"') + '"'


def gm_labels(conn, uids, labels: list[str], add: bool):
    if not uids or not labels:
        return
    typ, data = conn.uid("STORE", _uidset(uids), "+X-GM-LABELS" if add else "-X-GM-LABELS",
                         "(" + " ".join(_label_atom(l) for l in labels) + ")")
    if typ != "OK":
        raise MailError(f"Could not change Gmail labels: {data!r}")


def parse_gm_labels(meta: bytes) -> list[str] | None:
    """X-GM-LABELS ("\\\\Inbox" "\\\\Important" Work "My label") -> ['\\Inbox', '\\Important', 'Work', 'My label']"""
    i = meta.find(b"X-GM-LABELS (")
    if i < 0:
        return None
    s = meta[i + len(b"X-GM-LABELS ("):].decode("utf-8", errors="replace")
    out, cur, quoted, esc, j = [], [], False, False, 0
    while j < len(s):
        ch = s[j]
        if quoted:
            if esc:
                cur.append(ch)
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                quoted = False
                out.append("".join(cur))
                cur = []
            else:
                cur.append(ch)
        elif ch == '"':
            quoted = True
        elif ch == ")":
            if cur:
                out.append("".join(cur))
            break
        elif ch == " ":
            if cur:
                out.append("".join(cur))
                cur = []
        else:
            cur.append(ch)
        j += 1
    return [utf7_decode(x) for x in out if x]


_GM = re.compile(rb"X-GM-MSGID (\d+)|X-GM-THRID (\d+)")


def gm_meta(meta: bytes) -> dict:
    out = {}
    for m in _GM.finditer(meta or b""):
        if m.group(1):
            out["msgid"] = m.group(1).decode()
        elif m.group(2):
            out["thrid"] = m.group(2).decode()
    lab = parse_gm_labels(meta or b"")
    if lab is not None:
        out["labels"] = lab
    return out
