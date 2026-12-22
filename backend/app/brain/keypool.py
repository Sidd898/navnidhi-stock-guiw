"""Up to 10 AI API keys used one after another.

* The first usable key (in the admin's order) answers. Keys of the provider chosen on the AI brain page come first;
  keys of other services take over only when every key of that service is resting.
* A key whose limit is used up "rests" until its limit refills (the service says when) and then joins in again by itself.
  Per-minute limits rest silently for a few seconds; a used-up DAILY limit is announced to the admins.
* A key is deleted only when the service refuses it (wrong / revoked key) or its paid credit is gone.
* The latest limits (requests / tokens left, reset time), credit, models and today's use are saved per key, so the admin
  page shows them after a save or a refresh.
* Admins are told in the app (live toast + AI brain page) and by email when a key is close to its daily limit, was
  switched, rests, is back, or was removed.

Stored in backend/data/ai_keys.json (server only — the keys are never sent back to the browser in full).
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import date, datetime, timezone

from ..config import DATA_DIR

FILE = DATA_DIR / "ai_keys.json"
MAX_KEYS = 10
WARN_AT = 0.10            # warn when ≤ 10 % of a daily limit / credit is left
_lock = threading.RLock()
_mem: dict | None = None


def _now() -> float:
    return time.time()


def _iso(t: float | None = None) -> str:
    return datetime.fromtimestamp(t or _now(), timezone.utc).isoformat()


def mask(k: str) -> str:
    return (k[:4] + "…" + k[-4:]) if len(k or "") > 10 else ("set" if k else "")


# ------------------------------------------------------------------ storage
def _blank() -> dict:
    return dict(keys=[], alerts=dict(email=True, to=""), events=[], migrated=False)


def _read() -> dict:
    global _mem
    if _mem is not None:
        return _mem
    d = _blank()
    try:
        if FILE.exists():
            got = json.loads(FILE.read_text(encoding="utf-8"))
            if isinstance(got, dict):
                d.update({k: v for k, v in got.items() if k in d})
    except (OSError, json.JSONDecodeError):
        pass
    d["keys"] = [k for k in d["keys"] if isinstance(k, dict) and k.get("key")][:MAX_KEYS]
    _mem = d
    return d


def _write(d: dict):
    global _mem
    _mem = d
    try:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(FILE)
    except OSError:
        pass


def exists() -> bool:
    return FILE.exists() or bool(_read()["keys"])


def migrate(old_keys: dict):
    """One time: keys saved per provider by older versions become the first pool entries."""
    with _lock:
        d = _read()
        if d.get("migrated"):
            return
        for p, k in (old_keys or {}).items():
            if k and not any(x["key"] == k for x in d["keys"]) and len(d["keys"]) < MAX_KEYS:
                d["keys"].append(_entry(k, p))
        d["migrated"] = True
        _write(d)


def _entry(key: str, provider: str, model: str = "", base_url: str = "", label: str = "") -> dict:
    return dict(id=uuid.uuid4().hex[:10], key=key.strip(), provider=provider, model=model or "", base_url=base_url or "",
                label=label or "", added=_iso(), state="ready", rest_until=0, reason="", daily=False,
                limits=[], limits_at=None, credits=None, models_detail=[], recommended="", checked_at=None,
                last_used=None, last_error="", used=dict(day="", requests=0, tokens=0), warned="")


# ------------------------------------------------------------------ list / add / remove / order
def entries() -> list[dict]:
    with _lock:
        return [dict(x) for x in _read()["keys"]]


def get(kid: str) -> dict | None:
    return next((dict(x) for x in _read()["keys"] if x["id"] == kid), None)


def status_of(x: dict, now: float | None = None) -> str:
    now = now or _now()
    if x.get("rest_until", 0) > now:
        return "resting"
    return "ready"


def usable(now: float | None = None, skip=()) -> list[dict]:
    now = now or _now()
    return [dict(x) for x in _read()["keys"] if x["id"] not in skip and status_of(x, now) == "ready"]


def choose(provider: str, skip=()) -> dict | None:
    """The key that answers next: first ready key of the chosen provider, else the first ready key of any service."""
    _wake_up()
    ok = usable(skip=skip)
    same = [x for x in ok if x["provider"] == provider]
    if same or ok:
        return (same or ok)[0]
    resting = [dict(x) for x in _read()["keys"] if x["id"] not in skip]
    if not resting:
        return None
    x = min(resting, key=lambda k: (k.get("rest_until", 0), k["provider"] != provider))
    x["_resting_left"] = max(0.0, x.get("rest_until", 0) - _now())
    x["_daily"] = bool(x.get("daily"))
    return x                         # every key rests: the one that is back first


def others_ready(kid: str | None, provider: str) -> int:
    return len([x for x in usable(skip={kid} if kid else ()) if x["provider"]])


def add(key: str, provider: str, *, model: str = "", base_url: str = "", label: str = "", models_detail=None,
        recommended: str = "", first: bool = False) -> dict:
    key = (key or "").strip()
    if not key:
        raise ValueError("Paste an API key first")
    with _lock:
        d = _read()
        old = next((x for x in d["keys"] if x["key"] == key), None)
        if old:
            old.update(provider=provider, model=model or old.get("model", ""), base_url=base_url or old.get("base_url", ""),
                       rest_until=0, state="ready", reason="", last_error="")
            if models_detail:
                old.update(models_detail=models_detail[:200], recommended=recommended or old.get("recommended", ""))
            if first:
                d["keys"].remove(old)
                d["keys"].insert(0, old)
            _write(d)
            return dict(old)
        if len(d["keys"]) >= MAX_KEYS:
            raise ValueError(f"You already have {MAX_KEYS} keys — remove one first")
        e = _entry(key, provider, model, base_url, label)
        if models_detail:
            e.update(models_detail=models_detail[:200], recommended=recommended)
        d["keys"].insert(0, e) if first else d["keys"].append(e)
        _write(d)
        return dict(e)


def remove(kid: str) -> dict | None:
    with _lock:
        d = _read()
        x = next((k for k in d["keys"] if k["id"] == kid), None)
        if x:
            d["keys"].remove(x)
            _write(d)
        return x


def remove_provider_first(provider: str) -> dict | None:
    x = next((k for k in _read()["keys"] if k["provider"] == provider), None)
    return remove(x["id"]) if x else None


def reorder(ids: list[str]):
    with _lock:
        d = _read()
        pos = {k: i for i, k in enumerate(ids)}
        d["keys"].sort(key=lambda x: pos.get(x["id"], 999))
        _write(d)


def update(kid: str, **fields):
    with _lock:
        d = _read()
        for x in d["keys"]:
            if x["id"] == kid:
                x.update(fields)
                _write(d)
                return dict(x)
    return None


def set_alerts(email: bool | None = None, to: str | None = None) -> dict:
    with _lock:
        d = _read()
        if email is not None:
            d["alerts"]["email"] = bool(email)
        if to is not None:
            addrs = [a.strip() for a in re.split(r"[,;\s]+", str(to)) if a.strip()]
            bad = [a for a in addrs if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", a)]
            if bad:
                raise ValueError(f"Not an email address: {bad[0]}")
            d["alerts"]["to"] = ", ".join(addrs[:10])
        _write(d)
        return dict(d["alerts"])


def alerts() -> dict:
    return dict(_read()["alerts"])


def events(limit: int = 20) -> list[dict]:
    return list(reversed(_read()["events"][-limit:]))


# ------------------------------------------------------------------ names & limits
def name(x: dict) -> str:
    from .llm import PROVIDERS
    label = PROVIDERS.get(x.get("provider"), {}).get("label", x.get("provider") or "AI")
    return f"{x.get('label') or label} key {mask(x.get('key', ''))}"


def _secs(v) -> float | None:
    """'2m59.5s' · '1h2m' · '7.66s' · '120' · '450ms' → seconds."""
    if v is None or v == "":
        return None
    s = str(v).strip()
    if re.fullmatch(r"[\d.]+", s):
        return float(s)
    tot, hit = 0.0, False
    for num, unit in re.findall(r"([\d.]+)\s*(ms|h|m|s)", s):
        hit = True
        tot += float(num) * {"ms": 0.001, "h": 3600, "m": 60, "s": 1}[unit]
    return tot if hit else None


def _human(sec: float | None) -> str:
    if not sec or sec <= 0:
        return "a moment"
    if sec < 90:
        return f"{int(sec) + 1} s"
    if sec < 5400:
        return f"{round(sec / 60)} min"
    return f"{round(sec / 3600, 1)} h"


def _local(t: float) -> str:
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(t, ZoneInfo("Asia/Kolkata")).strftime("%I:%M %p").lstrip("0")
    except Exception:  # noqa: BLE001
        return datetime.fromtimestamp(t).strftime("%H:%M")


def note(kid: str | None, provider: str, headers: dict | None, tokens: int = 0, model: str = ""):
    """After every answer: save the limits the service reported, count today's use, warn / rest when nearly used up."""
    if not kid:
        return
    from .llm import limits_from_headers
    rows = limits_from_headers(headers or {}, provider) if headers else []
    today = date.today().isoformat()
    warn = rest_for = None
    with _lock:
        d = _read()
        x = next((k for k in d["keys"] if k["id"] == kid), None)
        if not x:
            return
        u = x.get("used") or {}
        if u.get("day") != today:
            u = dict(day=today, requests=0, tokens=0)
        u["requests"] += 1
        u["tokens"] += int(tokens or 0)
        x.update(used=u, last_used=_iso(), last_error="", last_model=model or x.get("last_model", ""))
        if x.get("state") == "resting" and x.get("rest_until", 0) <= _now():
            x.update(state="ready", reason="")
        if rows:
            stamp = _now()
            for r in rows:
                r["reset_s"] = _secs(r.get("reset"))
                r["at"] = stamp
            x.update(limits=rows, limits_at=_iso(stamp))
            for r in rows:
                if "day" not in r["label"] and "credit" not in r["label"].lower():
                    continue
                try:
                    lim, rem = float(r["limit"]), float(r["remaining"])
                except (TypeError, ValueError, KeyError):
                    continue
                if lim <= 0:
                    continue
                if rem <= 0:
                    rest_for = r.get("reset_s") or 3600
                elif rem / lim <= WARN_AT and x.get("warned") != f"{today}|{r['label']}":
                    x["warned"] = f"{today}|{r['label']}"
                    warn = (r, rem, lim)
        _write(d)
        xx = dict(x)
    if warn:
        r, rem, lim = warn
        nxt = next((k for k in usable(skip={kid})), None)
        notify("warning", f"{name(xx)} is almost used up",
               f"Only {int(rem):,} of {int(lim):,} {r['label'].lower()} are left"
               + (f" (refills in {_human(r['reset_s'])})" if r.get("reset_s") else "") + ". "
               + (f"When it runs out the assistant switches to {name(nxt)} automatically." if nxt else
                  "There is no other key to switch to — add another key on the AI brain page."), key=xx, event="low")
    if rest_for:
        rest(kid, rest_for, "the daily limit is used up", daily=True)


def rest(kid: str, seconds: float, reason: str, *, daily: bool):
    """Park a key until its limit refills. Daily limits are announced; per-minute limits rest silently."""
    seconds = max(5.0, min(float(seconds or 60), 36 * 3600))
    with _lock:
        d = _read()
        x = next((k for k in d["keys"] if k["id"] == kid), None)
        if not x:
            return
        already = x.get("rest_until", 0) > _now() and x.get("daily")
        x.update(state="resting", rest_until=_now() + seconds, reason=reason, daily=daily)
        _write(d)
        xx = dict(x)
    if daily and not already:
        nxt = next((k for k in usable(skip={kid})), None)
        back = _local(xx["rest_until"])
        if nxt:
            notify("switch", f"Switched to {name(nxt)}",
                   f"{name(xx)}: {reason}. It rests until about {back} (in {_human(seconds)}) and is then used again automatically.",
                   key=xx, event="switch")
        else:
            notify("error", "All AI keys are used up",
                   f"{name(xx)}: {reason}. The built-in engine answers until about {back} (in {_human(seconds)}). "
                   "Add another key on the AI brain page to keep the AI answering.", key=xx, event="all_used")


def drop(kid: str, reason: str):
    """Remove a key for good (refused by the service, or its paid credit is gone)."""
    x = remove(kid)
    if not x:
        return
    nxt = next((k for k in usable()), None)
    notify("removed", f"Removed {name(x)}",
           f"{reason}. " + (f"The assistant now uses {name(nxt)}." if nxt else
                            ("The other keys are resting — the built-in engine answers until one is back." if _read()["keys"] else
                             "No other key is left — the built-in engine answers until you add one.")),
           key=x, event="removed")


def _clear_busy(kid: str):
    """Forget the per-model 'at its limit' marks of a key (it rested long enough, or the admin asked to try again)."""
    try:
        from . import llm
        with llm._busy_lock:
            for k in [k for k in llm._busy if k[0] == kid]:
                llm._busy.pop(k, None)
    except Exception:  # noqa: BLE001
        pass


def failed(kid: str | None, err: str):
    if kid:
        update(kid, last_error=str(err)[:200])


def _wake_up():
    """Keys whose rest is over join in again (announced once for daily rests)."""
    now = _now()
    back = []
    with _lock:
        d = _read()
        for x in d["keys"]:
            if x.get("state") == "resting" and x.get("rest_until", 0) <= now:
                x.update(state="ready", reason="")
                if x.get("daily"):
                    back.append(dict(x))
                x["daily"] = False
        if back:
            _write(d)
    for x in back:
        _clear_busy(x["id"])
        notify("info", f"{name(x)} is back", "Its limit has refilled — it is used again.", key=x, event="back", email=False)


# ------------------------------------------------------------------ notifications (in-app + email)
_mailed: dict = {}


def notify(level: str, title: str, text: str, *, key: dict | None = None, event: str = "", email: bool = True):
    ev = dict(at=_iso(), level=level, title=title, text=text, key=mask((key or {}).get("key", "")), event=event)
    with _lock:
        d = _read()
        d["events"] = (d.get("events") or [])[-49:] + [ev]
        _write(d)
    print(f"[ai-keys] {title} — {text}", flush=True)
    try:
        from .. import activity
        activity.record("ai_keys", level, f"{title} — {text}"[:500], user={"id": None, "username": "system"},
                        details=dict(level=level, title=title, text=text, event=event, key=ev["key"]))
    except Exception:  # noqa: BLE001
        pass
    if email and alerts().get("email", True):
        sig = (event, ev["key"], date.today().isoformat())
        if _mailed.get(sig):
            return
        _mailed[sig] = True
        threading.Thread(target=_mail, args=(title, text), daemon=True).start()


def mail_status() -> dict:
    try:
        from ..mail import settings as ms
        cfg = ms.load()
        to = alerts().get("to") or cfg.get("address") or ""
        return dict(configured=bool(cfg.get("configured")), to=to, own=cfg.get("address") or "")
    except Exception as e:  # noqa: BLE001
        return dict(configured=False, to="", own="", error=str(e))


def _mail(title: str, text: str) -> bool:
    try:
        from email.message import EmailMessage
        from email.utils import formataddr, formatdate

        from ..mail import client
        from ..mail import settings as ms
        cfg = ms.load()
        if not cfg.get("configured"):
            return False
        to = [a.strip() for a in re.split(r"[,;\s]+", alerts().get("to") or cfg.get("address") or "") if a.strip()]
        if not to:
            return False
        msg = EmailMessage()
        msg["From"] = formataddr((cfg.get("from_name") or "Navnidhi", cfg["address"]))
        msg["To"] = ", ".join(to)
        msg["Subject"] = f"Navnidhi AI: {title}"
        msg["Date"] = formatdate(localtime=True)
        msg["X-Mailer"] = "Navnidhi Stock Management"
        msg.set_content(f"{title}\n\n{text}\n\nSee Administration → AI brain → API keys.\n\n— Navnidhi Assist (automatic message)")
        with client.smtp(cfg) as s:
            s.send_message(msg, from_addr=cfg["address"], to_addrs=to)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[ai-keys] alert email not sent: {e}", flush=True)
        return False


def test_mail() -> dict:
    st = mail_status()
    if not st["configured"]:
        return dict(ok=False, error="Email is not set up — fill in the email settings in the .env file first.")
    ok = _mail("Test alert", "This is how Navnidhi tells you when an AI key is nearly used up, switched or removed.")
    return dict(ok=ok, to=st["to"], error="" if ok else "Could not send — see the server window for the reason.")


# ------------------------------------------------------------------ for the admin page
def public() -> dict:
    from .llm import PROVIDERS, usage_today  # noqa: F401
    _wake_up()
    now = _now()
    today = date.today().isoformat()
    out = []
    for i, x in enumerate(_read()["keys"]):
        st = status_of(x, now)
        lim = []
        for r in x.get("limits") or []:
            r = dict(r)
            if r.get("reset_s") and r.get("at"):            # count the reset down from when it was read
                left = r["reset_s"] - (now - r["at"])
                r["reset"] = "now (refilled)" if left <= 0 else _human(left)
                r["refilled"] = left <= 0
            lim.append(r)
        u = x.get("used") or {}
        out.append(dict(
            id=x["id"], hint=mask(x["key"]), provider=x["provider"], label=x.get("label") or "",
            provider_label=PROVIDERS.get(x["provider"], {}).get("label", x["provider"]), model=x.get("model") or "",
            recommended=x.get("recommended") or "", models=[m["id"] for m in x.get("models_detail") or []][:200],
            models_detail=(x.get("models_detail") or [])[:200], base_url=x.get("base_url") or "", status=st,
            rest_until=_iso(x["rest_until"]) if st == "resting" else None, rest_left=_human(x["rest_until"] - now) if st == "resting" else "",
            reason=x.get("reason") or "", daily=bool(x.get("daily")), limits=lim, limits_at=x.get("limits_at"),
            credits=x.get("credits"), checked_at=x.get("checked_at"), last_used=x.get("last_used"),
            last_error=x.get("last_error") or "", last_model=x.get("last_model") or "", added=x.get("added"),
            used=u if u.get("day") == today else dict(day=today, requests=0, tokens=0), order=i))
    return dict(keys=out, max=MAX_KEYS, alerts=alerts(), mail=mail_status(), events=events())
