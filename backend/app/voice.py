"""Voice assistant & sound effects settings (admin-managed, one set for the whole company).

The browser does the listening (Web Speech recognition) and speaking (speech synthesis) — this module owns
*what* is said and *how*: the assistant's name, wake phrases, the AI voice, the greeting texts, and the plain
spoken version of every assistant answer.

Settings live in data/voice_settings.json. Greeting texts are templates with placeholders:
  {name} full name · {first_name} · {username} · {role} · {assistant} assistant name · {greeting} Good morning/…
"""
from __future__ import annotations

import copy
import json
import random
import re
import threading
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from . import activity, auth
from .config import DATA_DIR

SETTINGS_FILE = DATA_DIR / "voice_settings.json"
IST = timezone(timedelta(hours=5, minutes=30))
_lock = threading.Lock()

SOUND_EVENTS = ["login", "logout", "success", "error", "warning", "notify", "send", "answer", "wake", "listen", "done"]
THEMES = ["soft", "crisp", "minimal"]
LANGS = ["en-IN", "en-US", "en-GB", "hi-IN"]

DEFAULTS: dict = dict(
    assistant_name="Navnidhi Assist",
    wake=dict(
        enabled=True,                                  # users may switch on "Hey Navnidhi" listening
        phrases=["Hey Navnidhi", "Hello Navnidhi", "Hi Navnidhi", "Ok Navnidhi"],
        also_accept=["nav nidhi", "navnidi", "nav needy", "now nidhi", "naveen nidhi", "nav nithi"],
        lang="en-IN",
        listen_seconds=8,                               # how long to wait for the question after the reply
        follow_up=True,                                 # after an answer, listen for a follow-up without the wake phrase
        follow_up_seconds=6,
        min_level=25,                                   # voice level (0-100) a question should reach — shown in the test bars
        min_confidence=0,                               # recognition confidence % below which the assistant asks to repeat (0 = off)
    ),
    voice=dict(name="", lang="en-IN", rate=1.0, pitch=1.0, volume=1.0),
    greet=dict(
        on_login=True,
        tone="friendly",                               # friendly · warm · professional · cheerful · formal · custom
        admin="Welcome Admin",
        user="Welcome {name}",
        wake_reply="Hello {first_name}, how can I help you?",
        not_heard="Sorry, I didn't catch that. Say Hey Navnidhi when you need me.",
        speak_answers=True,
    ),
    sounds=dict(enabled=True, volume=0.6, theme="soft", events={e: True for e in SOUND_EVENTS}),
)

# How each tone greets a person on sign-in / answers the wake phrase — the way people greet each other when they meet.
# {first} first name · {name} full name · {day} Good morning/afternoon/evening. Several lines per time of day so it does
# not sound like a recording; one is picked at random each time.
TONES: dict = {
    "friendly": dict(
        label="Friendly", hint="Casual and easy-going, like a colleague",
        morning=["Hi {first}, good morning! How are you doing today?", "Good morning, {first}! Nice to see you.",
                 "Hey {first}, good morning! Ready for the day?"],
        afternoon=["Hi {first}! Hope your day is going well.", "Hey {first}, good afternoon! Nice to see you.",
                   "Good afternoon, {first}! How's it going?"],
        evening=["Hi {first}, good evening! Nice to see you.", "Hey {first}, good evening! How was your day?",
                 "Good evening, {first}! Good to have you back."],
        night=["Hi {first}! Working late tonight?", "Hey {first}, good evening! Still at it?"],
        wake=["Hey {first}, what can I do for you?", "Yes {first}, tell me.", "Hi {first}, how can I help?"],
        title="Hi {first}!"),
    "warm": dict(
        label="Warm", hint="Kind and caring, like family",
        morning=["Good morning, {first}! So nice to see you again.", "Good morning, {first}. I hope you slept well.",
                 "Welcome back, {first}. Wishing you a lovely morning."],
        afternoon=["Good afternoon, {first}! Lovely to see you.", "Hello {first}, I hope your day is going nicely.",
                   "Welcome back, {first}. Hope you had a good lunch."],
        evening=["Good evening, {first}! So nice to see you.", "Hello {first}, I hope you had a good day.",
                 "Welcome back, {first}. Hope your day went well."],
        night=["Good evening, {first}. Thank you for working so late.", "Hello {first}, it's late — don't push yourself too hard."],
        wake=["Hello {first}, I'm here. How can I help?", "Yes {first}, what can I do for you?"],
        title="Welcome back, {first}"),
    "professional": dict(
        label="Professional", hint="Polite and to the point, like a good receptionist",
        morning=["Good morning, {first}. Welcome back.", "Good morning, {first}. Everything is ready for you.",
                 "Good morning, {first}. Nice to see you."],
        afternoon=["Good afternoon, {first}. Welcome back.", "Good afternoon, {first}. Everything is ready for you."],
        evening=["Good evening, {first}. Welcome back.", "Good evening, {first}. Everything is ready for you."],
        night=["Good evening, {first}. Welcome back."],
        wake=["Yes, {first}. How can I help?", "Yes, {first}. What do you need?"],
        title="{day}, {first}"),
    "cheerful": dict(
        label="Cheerful", hint="Bright and full of energy",
        morning=["Good morning, {first}! Great to see you — let's have a great day!", "Hey {first}! Good morning! Lovely to have you here!",
                 "Morning, {first}! Let's make it a good one!"],
        afternoon=["Hey {first}! Good afternoon! Great to see you!", "Hello {first}! Hope you're having a fantastic day!"],
        evening=["Good evening, {first}! Great to see you!", "Hey {first}! Good evening! Lovely to have you back!"],
        night=["Hey {first}! Burning the midnight oil? Great to see you!"],
        wake=["Hi {first}! What can I do for you?", "Yes {first}! I'm all ears!"],
        title="Hello {first}!"),
    "formal": dict(
        label="Formal", hint="Respectful and formal, with the full name",
        morning=["Good morning, {name}. Welcome to Navnidhi Steels.", "Good morning, {name}. Welcome back."],
        afternoon=["Good afternoon, {name}. Welcome to Navnidhi Steels.", "Good afternoon, {name}. Welcome back."],
        evening=["Good evening, {name}. Welcome to Navnidhi Steels.", "Good evening, {name}. Welcome back."],
        night=["Good evening, {name}. Welcome back."],
        wake=["Yes, {name}. How may I assist you?", "Yes, {name}. How may I help you?"],
        title="{day}, {name}"),
}
TONE_IDS = list(TONES) + ["custom"]

PLACEHOLDERS = [
    ("name", "Full name — e.g. Ravi Patil"),
    ("first_name", "First name — Ravi"),
    ("username", "Sign-in name — ravi"),
    ("role", "admin / user"),
    ("assistant", "Assistant name"),
    ("greeting", "Good morning / afternoon / evening"),
]


# --------------------------------------------------------------------------- storage
def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _merge(out[k], v)
        elif k in out:
            out[k] = v
    return out


def load() -> dict:
    with _lock:
        try:
            saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8")) if SETTINGS_FILE.exists() else {}
        except (OSError, ValueError):
            saved = {}
    g = saved.get("greet") if isinstance(saved.get("greet"), dict) else None
    if g is not None and "tone" not in g:
        # saved before tones existed: an admin who had typed their own greeting keeps it (Custom), others get Friendly
        own = any(g.get(k) not in (None, DEFAULTS["greet"][k]) for k in ("admin", "user", "wake_reply"))
        g["tone"] = "custom" if own else "friendly"
    return _merge(DEFAULTS, saved)


def _clean_list(v, limit=12, size=40) -> list[str]:
    seen, out = set(), []
    for x in v if isinstance(v, list) else []:
        s = " ".join(str(x).split())[:size]
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out[:limit]


def _num(v, lo, hi, default):
    try:
        return round(min(hi, max(lo, float(v))), 2)
    except (TypeError, ValueError):
        return default


def validate(p: dict) -> dict:
    s = _merge(DEFAULTS, p or {})
    errs = []
    s["assistant_name"] = " ".join(str(s["assistant_name"]).split())[:40] or DEFAULTS["assistant_name"]
    w = s["wake"]
    w["enabled"] = bool(w["enabled"])
    w["phrases"] = _clean_list(w["phrases"])
    if not w["phrases"]:
        errs.append("Add at least one wake phrase (e.g. Hey Navnidhi)")
    for ph in w["phrases"]:
        if len(ph.split()) < 2:
            errs.append(f"Wake phrase '{ph}' needs two words, e.g. 'Hey {ph}' — one word triggers too easily")
    w["also_accept"] = _clean_list(w["also_accept"], limit=20)
    w["lang"] = w["lang"] if w["lang"] in LANGS else "en-IN"
    w["listen_seconds"] = int(_num(w["listen_seconds"], 4, 20, 8))
    w["follow_up"] = bool(w["follow_up"])
    w["follow_up_seconds"] = int(_num(w["follow_up_seconds"], 3, 15, 6))
    w["min_level"] = int(_num(w.get("min_level"), 0, 90, 25))
    w["min_confidence"] = int(_num(w.get("min_confidence"), 0, 95, 0))
    v = s["voice"]
    v["name"] = str(v["name"] or "")[:120]
    v["lang"] = v["lang"] if v["lang"] in LANGS else "en-IN"
    v["rate"] = _num(v["rate"], 0.5, 1.8, 1.0)
    v["pitch"] = _num(v["pitch"], 0.5, 1.8, 1.0)
    v["volume"] = _num(v["volume"], 0.1, 1.0, 1.0)
    g = s["greet"]
    g["tone"] = g.get("tone") if g.get("tone") in TONE_IDS else "friendly"
    for k in ("admin", "user", "wake_reply", "not_heard"):
        g[k] = " ".join(str(g[k] or "").split())[:200]
        bad = sorted(set(re.findall(r"\{(\w+)\}", g[k])) - {p for p, _ in PLACEHOLDERS})
        if bad:
            errs.append(f"Unknown placeholder {{{bad[0]}}} — use " + ", ".join(f"{{{p}}}" for p, _ in PLACEHOLDERS))
    if not g["wake_reply"]:
        errs.append("The wake reply cannot be empty")
    g["on_login"] = bool(g["on_login"])
    g["speak_answers"] = bool(g["speak_answers"])
    so = s["sounds"]
    so["enabled"] = bool(so["enabled"])
    so["volume"] = _num(so["volume"], 0.0, 1.0, 0.6)
    so["theme"] = so["theme"] if so["theme"] in THEMES else "soft"
    so["events"] = {e: bool((so.get("events") or {}).get(e, True)) for e in SOUND_EVENTS}
    if errs:
        raise ValueError(errs[0])
    return s


def save(s: dict) -> dict:
    clean = validate(s)
    with _lock:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(SETTINGS_FILE)
    return clean


# --------------------------------------------------------------------------- texts
def day_greeting(now: datetime | None = None) -> str:
    h = (now or datetime.now(IST)).hour
    return "Good morning" if h < 12 else "Good afternoon" if h < 17 else "Good evening"


def day_part(now: datetime | None = None) -> str:
    h = (now or datetime.now(IST)).hour
    return "night" if h >= 22 or h < 4 else "morning" if h < 12 else "afternoon" if h < 17 else "evening"


def _person(user: dict | None) -> tuple[str, str]:
    u = user or {}
    full = " ".join(str(u.get("full_name") or u.get("username") or "").split())
    if full.lower() == (u.get("username") or "").lower() and full.islower():
        full = full.title()                    # "admin" → "Admin", "ravi" → "Ravi"
    return full, (full.split(" ")[0] if full else "")


def tone_line(tone: str, kind: str, user: dict | None, now: datetime | None = None, pick=None) -> str:
    """A natural greeting in the admin's tone. kind: 'login' | 'wake' | 'title' (the short line shown on the splash)."""
    t = TONES.get(tone) or TONES["friendly"]
    full, first = _person(user)
    if kind == "title":
        opts = [t["title"]]
    elif kind == "wake":
        opts = t["wake"]
    else:
        opts = t[day_part(now)]
    line = (pick or random.choice)(opts)
    out = line.replace("{first}", first or "there").replace("{name}", full or "there").replace("{day}", day_greeting(now))
    return re.sub(r"\s+([,.!?])", r"\1", " ".join(out.split())).strip(" ,")


def render(template: str, user: dict | None, s: dict) -> str:
    u = user or {}
    full = (u.get("full_name") or u.get("username") or "").strip()
    vals = dict(name=full, first_name=full.split(" ")[0] if full else "", username=u.get("username") or "",
                role=u.get("role") or "", assistant=s["assistant_name"], greeting=day_greeting())
    out = re.sub(r"\{(\w+)\}", lambda m: vals.get(m.group(1), m.group(0)), template or "")
    return re.sub(r"\s+([,.!?])", r"\1", " ".join(out.split())).strip(" ,")


def texts_for(user: dict | None, s: dict, pick=None) -> dict:
    g = s["greet"]
    tone = g.get("tone") or "friendly"
    if tone == "custom":
        login = render(g["admin"] if (user or {}).get("role") == "admin" else g["user"], user, s)
        wake = render(g["wake_reply"], user, s)
        title = render("{greeting}, {first_name}", user, s)
    else:
        login = tone_line(tone, "login", user, pick=pick)
        wake = tone_line(tone, "wake", user, pick=pick)
        title = tone_line(tone, "title", user, pick=pick)
    return dict(login=login if g["on_login"] else "", login_title=title, tone=tone,
                wake_reply=wake, not_heard=render(g["not_heard"], user, s))


_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"]


def speech_text(answer: str | None, limit: int = 320) -> str:
    """Plain spoken version of an assistant answer: no markdown, units and dates read naturally, short."""
    t = str(answer or "")
    t = re.sub(r"```.*?(```|$)", " ", t, flags=re.S)                   # code is for the screen, not for reading out
    t = "\n".join(ln for ln in t.splitlines() if not re.match(r"\s*\|", ln))   # markdown tables too
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)                       # [label](link)
    t = re.sub(r"(?<=[A-Za-z0-9])_(?=[A-Za-z0-9])", " ", t)            # COIL_NAME_MISMATCH → COIL NAME MISMATCH
    t = re.sub(r"[*_`#>]+", "", t)
    t = re.sub(r"\be\.g\.\s*", "for example ", t, flags=re.I)
    t = re.sub(r"\bi\.e\.\s*", "that is ", t, flags=re.I)

    def _date(m):
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        return f"{d} {_MONTHS[mo - 1]} {y}" if 1 <= mo <= 12 else m.group(0)
    t = re.sub(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", _date, t)
    t = re.sub(r"(\d)\s*MT\b", r"\1 metric tons", t)
    t = re.sub(r"\bMT\b", "metric tons", t)
    t = re.sub(r"(\d)\s*%", r"\1 percent", t)
    t = re.sub(r"(\d)\s*[–-]\s*(\d)", r"\1 to \2", t)                     # 0–30 days → 0 to 30 days
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)                       # bullet marks
    t = re.sub(r"\n+", ". ", t.strip())
    t = re.sub(r"([.:!?])\s*\.\s", r"\1 ", t)
    t = t.replace("≈", "about ").replace("≥", "at least ").replace("≤", "at most ")
    t = t.replace("·", ",").replace("—", ", ").replace("–", ", ").replace("→", " to ")
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > limit:                                                    # whole sentences only
        parts, out = re.split(r"(?<=[.!?])\s+", t), ""
        for p in parts:
            if len(out) + len(p) > limit and out:
                break
            out = f"{out} {p}".strip()
        t = out if out else t[:limit].rsplit(" ", 1)[0] + "…"
    return t


# --------------------------------------------------------------------------- API
router = APIRouter(tags=["voice"])


@router.get("/api/voice/settings")
def get_settings(request: Request):
    """Settings + the texts for the signed-in person (every role — the voice works for everyone)."""
    s = load()
    user = auth.current_user(request)
    from .brain import llm                       # the admin's assistant language (AI brain page) — the voice follows it
    return dict(settings=s, texts=texts_for(user, s), events=SOUND_EVENTS, themes=THEMES, langs=LANGS, ai_lang=llm.language(),
                placeholders=[dict(key=k, hint=h) for k, h in PLACEHOLDERS],
                tones=[dict(id=k, label=v["label"], hint=v["hint"]) for k, v in TONES.items()] +
                      [dict(id="custom", label="Custom", hint="Your own words below")])


@router.put("/api/admin/voice")
def put_settings(request: Request, payload: dict = Body(...)):
    try:
        s = save(payload.get("settings", payload))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    activity.record("admin", "voice_settings", f"Updated voice & sound settings · assistant '{s['assistant_name']}', "
                    f"wake {', '.join(s['wake']['phrases'][:3])}", details=dict(settings=s))
    return dict(settings=s, texts=texts_for(auth.current_user(request), s))


@router.post("/api/admin/voice/preview")
def preview(request: Request, payload: dict = Body(...)):
    """Render unsaved greeting texts — for the admin (who is testing) and a sample user."""
    try:
        s = validate(payload.get("settings", payload))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    me = auth.current_user(request)
    sample = dict(username="ravi", full_name=payload.get("sample_name") or "Ravi Patil", role="user")
    first = lambda o: o[0]          # the preview shows the first line; the app varies it each time
    tone = s["greet"]["tone"]
    part = day_part()
    samples = []
    if tone != "custom":
        for line in TONES[tone][part]:
            samples.append(tone_line(tone, "login", sample, pick=lambda o, l=line: l))
    return dict(admin=texts_for(me if (me or {}).get("role") == "admin" else dict(me or {}, role="admin"), s, pick=first),
                user=texts_for(sample, s, pick=first), samples=samples, day_part=part)


@router.post("/api/admin/voice/reset")
def reset(request: Request):
    s = save(DEFAULTS)
    activity.record("admin", "voice_reset", "Reset voice & sound settings to defaults")
    return dict(settings=s, texts=texts_for(auth.current_user(request), s))
