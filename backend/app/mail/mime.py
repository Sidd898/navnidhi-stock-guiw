"""Turn raw RFC 822 bytes into plain dicts (headers, text / html body, attachment parts)."""
from __future__ import annotations

import html as htmlmod
import re
from email import policy
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from datetime import datetime, timezone

MAX_TEXT = 300_000
MAX_HTML = 600_000


def _hdr(msg, name) -> str:
    v = msg.get(name)
    if v is None:
        return ""
    try:
        return str(v)
    except Exception:  # noqa: BLE001 - malformed encoded words
        try:
            return str(make_header(decode_header(msg.get_all(name, [""])[0])))
        except Exception:  # noqa: BLE001
            return ""


def _clean_id(v: str) -> str | None:
    v = (v or "").strip()
    m = re.search(r"<[^<>\s]+>", v)
    return m.group(0) if m else (v.split()[0] if v else None)


def _addrs(msg, name) -> list[dict]:
    vals = msg.get_all(name, []) or []
    out = []
    try:
        pairs = getaddresses([str(v) for v in vals])
    except Exception:  # noqa: BLE001
        pairs = []
    for n, a in pairs:
        if a and "@" in a:
            out.append({"name": n.strip() or None, "addr": a.strip().lower()})
    return out


def _text_of(part) -> str:
    try:
        return part.get_content()
    except Exception:  # noqa: BLE001 - unknown charset / broken transfer encoding
        raw = part.get_payload(decode=True) or b""
        for cs in (part.get_content_charset(), "utf-8", "cp1252", "latin-1"):
            if not cs:
                continue
            try:
                return raw.decode(cs, errors="replace")
            except LookupError:
                continue
        return raw.decode("latin-1", errors="replace")


def html_to_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style|head)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>|</li>", "\n", h)
    h = re.sub(r"(?s)<[^>]+>", " ", h)
    h = htmlmod.unescape(h)
    h = re.sub(r"[ \t\xa0]+", " ", h)
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", h).strip()


def sanitize_html(h: str) -> str:
    """Remove active content. The UI also renders mail inside a sandboxed iframe without scripts."""
    h = re.sub(r"(?is)<(script|iframe|object|embed|form)[^>]*>.*?</\1\s*>", "", h)
    h = re.sub(r"(?is)<(script|iframe|object|embed|meta|link|base)[^>]*>", "", h)
    h = re.sub(r"(?i)\son[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", h)
    h = re.sub(r"(?i)(href|src)\s*=\s*([\"'])\s*javascript:[^\"']*\2", r"\1=\2#\2", h)
    return h


def iter_attachments(msg: EmailMessage):
    """Yield (part_no, part) for every attachment-like leaf part, in a stable order."""
    n = 0
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        disp = (part.get_content_disposition() or "").lower()
        fname = part.get_filename()
        if ctype == "message/rfc822":
            fname = fname or "forwarded-message.eml"
        if disp == "attachment" or fname or (disp == "inline" and not ctype.startswith("text/")):
            yield n, part
            n += 1


def parse(raw: bytes) -> dict:
    msg: EmailMessage = BytesParser(policy=policy.default).parsebytes(raw)
    text = html = None
    try:
        b = msg.get_body(preferencelist=("plain",))
        if b is not None and (b.get_content_disposition() or "") != "attachment":
            text = _text_of(b)
    except Exception:  # noqa: BLE001
        pass
    try:
        b = msg.get_body(preferencelist=("html",))
        if b is not None and (b.get_content_disposition() or "") != "attachment":
            html = sanitize_html(_text_of(b))
    except Exception:  # noqa: BLE001
        pass
    if not text and html:
        text = html_to_text(html)
    if not text and not html and not msg.is_multipart():
        text = _text_of(msg)
    atts = []
    body_ids = set()
    for no, part in iter_attachments(msg):
        payload = part.get_payload(decode=True) or b""
        if part.get_content_type() == "message/rfc822" and not payload:
            try:
                payload = part.get_payload(0).as_bytes()
            except Exception:  # noqa: BLE001
                payload = b""
        cid = (part.get("Content-ID") or "").strip().strip("<>") or None
        fname = part.get_filename() or (f"image-{no + 1}.{part.get_content_subtype()}" if part.get_content_maintype() == "image"
                                        else f"attachment-{no + 1}")
        inline = bool(cid and html and f"cid:{cid}" in html)
        atts.append(dict(part_no=no, filename=fname, content_type=part.get_content_type(), size=len(payload),
                         content_id=cid, inline=inline, content=payload))
        body_ids.add(cid)
    frm = parseaddr(_hdr(msg, "From"))
    date = None
    try:
        date = parsedate_to_datetime(_hdr(msg, "Date"))
        if date and date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        date = None
    refs = " ".join(re.findall(r"<[^<>\s]+>", _hdr(msg, "References")))
    text = (text or "").replace("\r\n", "\n")
    snippet = re.sub(r"\s+", " ", "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(">")))[:220].strip()
    return dict(
        message_id=_clean_id(_hdr(msg, "Message-ID")),
        in_reply_to=_clean_id(_hdr(msg, "In-Reply-To")),
        refs=refs or None,
        subject=re.sub(r"\s+", " ", _hdr(msg, "Subject")).strip(),
        from_name=frm[0].strip() or None,
        from_addr=(frm[1] or "").strip().lower() or None,
        to_addrs=_addrs(msg, "To"),
        cc_addrs=_addrs(msg, "Cc"),
        reply_to=(parseaddr(_hdr(msg, "Reply-To"))[1] or None),
        sent_at=date,
        body_text=text[:MAX_TEXT],
        body_html=(html or None) and html[:MAX_HTML],
        snippet=snippet,
        attachments=atts,
    )


def attachment_bytes(raw: bytes, part_no: int) -> tuple[bytes, str, str] | None:
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    for no, part in iter_attachments(msg):
        if no == part_no:
            payload = part.get_payload(decode=True) or b""
            if part.get_content_type() == "message/rfc822" and not payload:
                payload = part.get_payload(0).as_bytes()
            return payload, part.get_filename() or f"attachment-{no + 1}", part.get_content_type()
    return None


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
