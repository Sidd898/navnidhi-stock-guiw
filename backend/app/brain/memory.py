"""Per-user assistant memory: facts and preferences each person teaches it, their recent conversation, and a profile
learned from what they actually do in the app (activity log). Shared across day sessions (public schema)."""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime

from ..rm import db

_ready = False
MAX_FACTS = 200


def ensure() -> None:
    global _ready
    if _ready:
        return
    with db.conn() as c:
        c.execute("""
        CREATE TABLE IF NOT EXISTS public.assistant_memory (
            id bigserial PRIMARY KEY, user_id int NOT NULL, kind text NOT NULL DEFAULT 'fact', text text NOT NULL,
            source text NOT NULL DEFAULT 'told', uses int NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT now(), last_used timestamptz);
        CREATE INDEX IF NOT EXISTS assistant_memory_user ON public.assistant_memory(user_id);
        CREATE TABLE IF NOT EXISTS public.assistant_turns (
            id bigserial PRIMARY KEY, user_id int NOT NULL, role text NOT NULL, text text NOT NULL, lang text,
            intent text, created_at timestamptz NOT NULL DEFAULT now());
        CREATE INDEX IF NOT EXISTS assistant_turns_user ON public.assistant_turns(user_id, id DESC);
        CREATE TABLE IF NOT EXISTS public.assistant_prefs (user_id int PRIMARY KEY, prefs jsonb NOT NULL DEFAULT '{}'::jsonb,
            updated_at timestamptz NOT NULL DEFAULT now());
        """)
        c.commit()
    _ready = True


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\u0900-\u097F ]", " ", (t or "").lower())).strip()


# ------------------------------------------------------------------ facts
def facts(uid: int, limit: int = 60) -> list[dict]:
    ensure()
    rows = db.all_("SELECT id, kind, text, source, uses, created_at, last_used FROM public.assistant_memory WHERE user_id=%s "
                   "ORDER BY coalesce(last_used, created_at) DESC LIMIT %s", (uid, limit))
    return [dict(r, created_at=r["created_at"].isoformat(), last_used=r["last_used"].isoformat() if r["last_used"] else None)
            for r in rows]


def remember(uid: int, text: str, kind: str = "fact", source: str = "told") -> dict | None:
    ensure()
    text = re.sub(r"\s+", " ", (text or "").strip())[:300]
    if len(text) < 3:
        return None
    n = _norm(text)
    with db.conn() as c:
        for r in c.execute("SELECT id, text FROM public.assistant_memory WHERE user_id=%s", (uid,)).fetchall():
            o = _norm(r["text"])
            if o == n or (len(n) > 12 and (n in o or o in n)):
                c.execute("UPDATE public.assistant_memory SET text=%s, last_used=now(), uses=uses+1 WHERE id=%s",
                          (text if len(text) >= len(r["text"]) else r["text"], r["id"]))
                c.commit()
                return dict(id=r["id"], text=text, updated=True)
        r = c.execute("INSERT INTO public.assistant_memory(user_id, kind, text, source) VALUES (%s,%s,%s,%s) RETURNING id",
                      (uid, kind if kind in ("fact", "pref", "task") else "fact", text, source)).fetchone()
        c.execute("DELETE FROM public.assistant_memory WHERE user_id=%s AND id NOT IN (SELECT id FROM public.assistant_memory "
                  "WHERE user_id=%s ORDER BY coalesce(last_used, created_at) DESC LIMIT %s)", (uid, uid, MAX_FACTS))
        c.commit()
    return dict(id=r["id"], text=text, updated=False)


def forget(uid: int, what: str | None = None, mid: int | None = None) -> int:
    ensure()
    with db.conn() as c:
        if mid:
            n = c.execute("DELETE FROM public.assistant_memory WHERE user_id=%s AND id=%s", (uid, mid)).rowcount
        elif not what or _norm(what) in ("everything", "all", "sab", "sab kuch", "सब", "सगळे", "सर्व"):
            n = c.execute("DELETE FROM public.assistant_memory WHERE user_id=%s", (uid,)).rowcount
        else:
            words = [w for w in _norm(what).split() if len(w) > 2]
            ids = [r["id"] for r in c.execute("SELECT id, text FROM public.assistant_memory WHERE user_id=%s", (uid,)).fetchall()
                   if words and all(w in _norm(r["text"]) for w in words)]
            n = c.execute("DELETE FROM public.assistant_memory WHERE id = ANY(%s)", (ids,)).rowcount if ids else 0
        c.commit()
    return n


def touch(ids: list[int]) -> None:
    if ids:
        with db.conn() as c:
            c.execute("UPDATE public.assistant_memory SET uses=uses+1, last_used=now() WHERE id = ANY(%s)", (ids,))
            c.commit()


# ------------------------------------------------------------------ conversation
def add_turn(uid: int, role: str, text: str, lang: str | None = None, intent: str | None = None) -> None:
    ensure()
    with db.conn() as c:
        c.execute("INSERT INTO public.assistant_turns(user_id, role, text, lang, intent) VALUES (%s,%s,%s,%s,%s)",
                  (uid, role, (text or "")[:4000], lang, intent))
        c.execute("DELETE FROM public.assistant_turns WHERE user_id=%s AND id < coalesce((SELECT id FROM public.assistant_turns "
                  "WHERE user_id=%s ORDER BY id DESC OFFSET 400 LIMIT 1), 0)", (uid, uid))
        c.commit()


def recent_turns(uid: int, limit: int = 12, minutes: int = 240) -> list[dict]:
    ensure()
    rows = db.all_("SELECT role, text, created_at FROM public.assistant_turns WHERE user_id=%s AND created_at > now() - "
                   "make_interval(mins => %s) ORDER BY id DESC LIMIT %s", (uid, minutes, limit))
    return [dict(role=r["role"], content=r["text"]) for r in reversed(rows)]


def clear_turns(uid: int) -> None:
    ensure()
    with db.conn() as c:
        c.execute("DELETE FROM public.assistant_turns WHERE user_id=%s", (uid,))
        c.commit()


# ------------------------------------------------------------------ preferences
def prefs(uid: int) -> dict:
    ensure()
    r = db.one("SELECT prefs FROM public.assistant_prefs WHERE user_id=%s", (uid,))
    return dict(r["prefs"]) if r else {}


def set_prefs(uid: int, patch: dict) -> dict:
    ensure()
    cur = prefs(uid)
    cur.update({k: v for k, v in (patch or {}).items() if k in ("learn", "suggest", "name_call")})
    from psycopg.types.json import Jsonb
    with db.conn() as c:
        c.execute("INSERT INTO public.assistant_prefs(user_id, prefs) VALUES (%s,%s) ON CONFLICT (user_id) DO UPDATE SET "
                  "prefs=EXCLUDED.prefs, updated_at=now()", (uid, Jsonb(cur)))
        c.commit()
    return cur


# ------------------------------------------------------------------ learned profile (from the activity log)
_CAT = {"rm": "RM entry", "fg": "FG entry", "dispatch": "Dispatch", "processing": "Processing entry", "statement": "Statements",
        "workbook": "Workbook downloads", "sheets": "Excel editing", "assistant": "Asking the assistant", "mail": "E-mail",
        "upload": "File uploads", "files": "File uploads", "session": "Day sessions", "admin": "Admin work",
        "settings": "Settings", "sheets_edit": "Excel editing"}
_SKIP_CATS = ("access", "presence", "view", "system", "assistant")


def profile(uid: int, days: int = 30) -> dict:
    try:
        rows = db.all_("SELECT category, action, customer_code, at FROM public.activity_log WHERE user_id=%s AND "
                       "at > now() - make_interval(days => %s) AND category <> ALL(%s) ORDER BY id DESC LIMIT 3000",
                       (uid, days, list(_SKIP_CATS)))
    except Exception:  # noqa: BLE001
        rows = []
    cats = Counter(_CAT.get(r["category"], r["category"]) for r in rows)
    custs = Counter(r["customer_code"] for r in rows if r["customer_code"])
    hours = Counter(r["at"].astimezone().hour for r in rows)
    now_h = datetime.now().hour
    at_this_hour = Counter(_CAT.get(r["category"], r["category"]) for r in rows if abs(r["at"].astimezone().hour - now_h) <= 1)
    return dict(actions=len(rows), top_work=[k for k, _ in cats.most_common(5)], top_customers=[k for k, _ in custs.most_common(5)],
                busy_hours=[h for h, _ in hours.most_common(3)], usual_now=[k for k, _ in at_this_hour.most_common(2)])


def profile_text(uid: int) -> str:
    p = profile(uid)
    if not p["actions"]:
        return "No activity history yet."
    bits = [f"{p['actions']} actions in the last 30 days"]
    if p["top_work"]:
        bits.append("mostly does: " + ", ".join(p["top_work"]))
    if p["top_customers"]:
        bits.append("works most with customers: " + ", ".join(p["top_customers"]))
    if p["usual_now"]:
        bits.append("around this time usually does: " + ", ".join(p["usual_now"]))
    return "; ".join(bits)
