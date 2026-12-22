"""Admin mail settings (Gmail-style "Settings → See all settings").

Stored in the project's `.env` as MAIL_* lines next to the mailbox connection, so a reinstall keeps them and
they can still be edited with Notepad. Every value is validated here — the API and the UI use the same table.
"""
from __future__ import annotations

from fastapi import HTTPException

from .. import envfile

ROLE_CHOICES = ("everyone", "admin", "off")       # who may use an action

# key: (env name, default, kind, choices / limits, label)
SPEC: dict[str, tuple] = {
    # --- inbox & sync
    "sync_minutes": ("MAIL_SYNC_MINUTES", 5, "int", (0, 1, 2, 5, 10, 15, 30, 60), "Check for new mail every (minutes, 0 = manual)"),
    "sync_days": ("MAIL_SYNC_DAYS", 90, "int", (7, 3650), "First download: emails from the last N days"),
    "sync_limit": ("MAIL_SYNC_LIMIT", 1000, "int", (50, 20000), "First download: at most N emails per folder"),
    "sync_spam_trash": ("MAIL_SYNC_SPAM_TRASH", True, "bool", None, "Also download Spam and Trash"),
    # --- display
    "page_size": ("MAIL_PAGE_SIZE", 50, "int", (10, 15, 20, 25, 50, 100), "Maximum emails shown per page"),
    "conversation_view": ("MAIL_CONVERSATION_VIEW", True, "bool", None, "Conversation view (group replies)"),
    "show_snippets": ("MAIL_SHOW_SNIPPETS", True, "bool", None, "Show a preview line of each email"),
    "density": ("MAIL_DENSITY", "comfortable", "choice", ("comfortable", "compact"), "List density"),
    "reading_pane": ("MAIL_READING_PANE", "right", "choice", ("right", "none"), "Reading pane"),
    "mark_read": ("MAIL_MARK_READ", "immediately", "choice", ("immediately", "after_3s", "manual"), "Mark as read"),
    "external_images": ("MAIL_EXTERNAL_IMAGES", "ask", "choice", ("always", "ask"), "Pictures from outside the email"),
    "keyboard_shortcuts": ("MAIL_KEYBOARD_SHORTCUTS", True, "bool", None, "Keyboard shortcuts"),
    # --- actions
    "delete_action": ("MAIL_DELETE_ACTION", "trash", "choice", ("trash", "forever"), "Delete button"),
    "confirm_delete": ("MAIL_CONFIRM_DELETE", True, "bool", None, "Ask before deleting"),
    "auto_advance": ("MAIL_AUTO_ADVANCE", "next", "choice", ("next", "previous", "list"), "After archiving / deleting, show"),
    "undo_send_seconds": ("MAIL_UNDO_SEND", 5, "int", (0, 5, 10, 20, 30), "Undo send period (seconds)"),
    "default_reply": ("MAIL_DEFAULT_REPLY", "reply", "choice", ("reply", "reply_all"), "Default reply behaviour"),
    "send_and_archive": ("MAIL_SEND_ARCHIVE", False, "bool", None, "Show 'Send & archive' in replies"),
    "max_attachment_mb": ("MAIL_MAX_ATTACHMENT_MB", 20, "int", (1, 25), "Largest attachment you can send (MB)"),
    "from_name": ("MAIL_FROM_NAME", "", "text", 120, "Sender name"),
    "signature": ("MAIL_SIGNATURE", "", "text", 2000, "Signature"),
    # --- who may do what
    "access": ("MAIL_ACCESS", "admin", "choice", ("admin", "everyone"), "Who can open Email"),
    "allow_compose": ("MAIL_ALLOW_COMPOSE", "everyone", "role", ROLE_CHOICES, "Compose new emails"),
    "allow_reply": ("MAIL_ALLOW_REPLY", "everyone", "role", ROLE_CHOICES, "Reply / reply all"),
    "allow_forward": ("MAIL_ALLOW_FORWARD", "everyone", "role", ROLE_CHOICES, "Forward"),
    "allow_archive": ("MAIL_ALLOW_ARCHIVE", "everyone", "role", ROLE_CHOICES, "Archive / move to Inbox"),
    "allow_delete": ("MAIL_ALLOW_DELETE", "admin", "role", ROLE_CHOICES, "Delete / Spam"),
    "allow_delete_forever": ("MAIL_ALLOW_DELETE_FOREVER", "admin", "role", ROLE_CHOICES, "Delete forever / empty Trash"),
    "allow_label": ("MAIL_ALLOW_LABEL", "everyone", "role", ROLE_CHOICES, "Labels, star, read / unread"),
    "allow_download": ("MAIL_ALLOW_DOWNLOAD", "everyone", "role", ROLE_CHOICES, "Download attachments"),
    # --- brain
    "auto_sort": ("MAIL_AUTO_SORT", True, "bool", None, "Sort new emails by customer and type"),
    "extract_data": ("MAIL_EXTRACT_DATA", True, "bool", None, "Pull out data (work orders, invoices, vehicles, coils, amounts)"),
    "ai_summary": ("MAIL_AI_SUMMARY", True, "bool", None, "Use the AI brain for summaries and questions about emails"),
    "smart_labels": ("MAIL_SMART_LABELS", True, "bool", None, "Show smart folders (Work orders, Billing, Dispatch, Stock)"),
}
GROUPS = [
    ("sync", "Inbox & sync", ["sync_minutes", "sync_days", "sync_limit", "sync_spam_trash"]),
    ("display", "Display", ["page_size", "conversation_view", "show_snippets", "density", "reading_pane", "mark_read",
                            "external_images", "keyboard_shortcuts"]),
    ("actions", "Delete, archive & send", ["delete_action", "confirm_delete", "auto_advance", "undo_send_seconds",
                                            "default_reply", "send_and_archive", "max_attachment_mb"]),
    ("compose", "Name & signature", ["from_name", "signature"]),
    ("access", "Who can do what", ["access", "allow_compose", "allow_reply", "allow_forward", "allow_archive",
                                   "allow_delete", "allow_delete_forever", "allow_label", "allow_download"]),
    ("brain", "Brain (smart sorting)", ["auto_sort", "extract_data", "ai_summary", "smart_labels"]),
]
ACTIONS = {"compose": "allow_compose", "reply": "allow_reply", "forward": "allow_forward", "archive": "allow_archive",
           "delete": "allow_delete", "delete_forever": "allow_delete_forever", "label": "allow_label", "download": "allow_download"}
ACTION_TEXT = {"compose": "compose emails", "reply": "reply", "forward": "forward emails", "archive": "archive emails",
               "delete": "delete emails", "delete_forever": "delete emails forever", "label": "change labels",
               "download": "download attachments"}


def _parse(key: str, raw):
    env, default, kind, lim, _ = SPEC[key]
    if raw is None or raw == "":
        return default
    if kind == "bool":
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in ("1", "true", "yes", "on", "y")
    if kind == "int":
        try:
            v = int(str(raw).strip())
        except ValueError:
            return default
        if len(lim) == 2:                                   # a range
            return max(lim[0], min(lim[1], v))
        return v if v in lim else min(lim, key=lambda c: abs(c - v))   # a fixed list: nearest allowed value
    if kind in ("choice", "role"):
        v = str(raw).strip().lower()
        return v if v in lim else default
    s = str(raw).replace("\\n", "\n")
    return s[:lim]


def load() -> dict:
    vals = envfile.file_values()
    out = {}
    for k, (env, *_rest) in SPEC.items():
        out[k] = _parse(k, envfile.get(env) or vals.get(env) or None)
    return out


def schema() -> dict:
    """Description of every setting for the settings screen."""
    items = {}
    for k, (env, default, kind, lim, label) in SPEC.items():
        items[k] = {"key": k, "env": env, "default": default, "kind": kind, "label": label,
                    "choices": list(lim) if kind in ("choice", "role") or (kind == "int" and len(lim) > 2) else None,
                    "min": lim[0] if kind == "int" and len(lim) == 2 else None,
                    "max": lim[1] if kind == "int" and len(lim) == 2 else None,
                    "max_length": lim if kind == "text" else None}
    return {"items": items, "groups": [{"id": g, "label": l, "keys": ks} for g, l, ks in GROUPS]}


def save(changes: dict) -> dict:
    unknown = [k for k in changes if k not in SPEC]
    if unknown:
        raise HTTPException(422, f"Unknown mail setting(s): {', '.join(unknown)}")
    cur = load()
    out, diff = {}, {}
    for k, v in changes.items():
        nv = _parse(k, v)
        kind = SPEC[k][2]
        if kind in ("choice", "role") and str(v).strip().lower() not in SPEC[k][3]:
            raise HTTPException(422, f"{SPEC[k][4]}: choose one of {', '.join(map(str, SPEC[k][3]))}")
        if nv != cur.get(k):
            diff[k] = {"from": cur.get(k), "to": nv}
        out[SPEC[k][0]] = ("true" if nv else "false") if kind == "bool" else str(nv)
    if out:
        envfile.update(out, header="Mail settings (set from the app: Email -> Settings)")
    return {"prefs": load(), "changed": diff}


# ------------------------------------------------------------------ permissions
def can(user: dict | None, action: str, p: dict | None = None) -> bool:
    if not user:
        return False
    p = p or load()
    if user.get("role") != "admin" and p["access"] != "everyone":
        return False
    rule = p.get(ACTIONS.get(action, ""), "everyone")
    if rule == "off":
        return False
    if rule == "admin":
        return user.get("role") == "admin"
    return True


def require(user: dict | None, action: str, p: dict | None = None):
    if not can(user, action, p):
        p = p or load()
        rule = p.get(ACTIONS.get(action, ""), "")
        why = "it is switched off in Email settings" if rule == "off" else "only an admin can do this"
        raise HTTPException(403, f"You can't {ACTION_TEXT.get(action, action)} here — {why}.")


def rights(user: dict | None, p: dict | None = None) -> dict:
    p = p or load()
    from ..auth import can as perm
    return {a: can(user, a, p) for a in ACTIONS} | {"settings": bool(user) and user.get("role") == "admin",
                                                     "processing": bool(user) and perm(user, "rm.create")}
