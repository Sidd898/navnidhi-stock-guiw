"""AI brain providers.

Admin picks the provider in Admin → AI brain — or pastes *any* API key and the service is detected from the key
(Groq, Gemini, OpenAI, OpenRouter, Cerebras, Mistral, DeepSeek, xAI, Together, NVIDIA, Hugging Face, Fireworks,
Anthropic …). Almost all of them speak the OpenAI chat format, so one code path serves them; Gemini and local Ollama
have their own. Keys can also come from .env (GEMINI_API_KEY / OPENAI_API_KEY / GROQ_API_KEY … / OLLAMA_URL).
With provider "none" — or when the provider fails — the built-in rule engine answers on its own.
Plain urllib: no extra packages to install on the office PC.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date

from ..config import DATA_DIR
from . import keypool

FILE = DATA_DIR / "ai_settings.json"
USAGE_FILE = DATA_DIR / "ai_usage.json"
_lock = threading.Lock()

# kind: gemini | openai (OpenAI-compatible chat API) | ollama
# prefix: key prefixes used to recognise a pasted key · credits: how to read the balance (if the service offers it)
PROVIDERS = {
    "none": dict(label="Built-in only (no AI key)", kind="none", models=[], card=True),
    "gemini": dict(label="Google Gemini", kind="gemini", card=True, prefix=["AIza"], key_env="GEMINI_API_KEY",
                   models=["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash"],
                   help="Free key: aistudio.google.com → Get API key",
                   free="Free tier available — limits per model are shown in Google AI Studio → Usage."),
    "openai": dict(label="OpenAI (ChatGPT API)", kind="openai", card=True, base="https://api.openai.com/v1",
                   prefix=["sk-proj-", "sk-svcacct-", "sk-admin-"], key_env="OPENAI_API_KEY",
                   models=["gpt-5-mini", "gpt-5-nano", "gpt-4o-mini"], help="platform.openai.com → API keys (pay per use)",
                   credits_note="OpenAI does not report the balance through the API — see platform.openai.com/usage."),
    "groq": dict(label="Groq", kind="openai", card=True, badge="Free", base="https://api.groq.com/openai/v1", prefix=["gsk_"],
                 key_env="GROQ_API_KEY", models=["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
                 rotate=["openai/gpt-oss-120b", "openai/gpt-oss-20b"],      # tested: both always read the data first
                 help="Free key, no card: console.groq.com → API Keys",
                 free="Free Developer plan: about 30 requests/minute and 1,000 requests/day per model (≈8,000 tokens/minute). Very fast.",
                 credits_note="Groq’s free plan has no credit balance — only the rate limits (shown here)."),
    "openrouter": dict(label="OpenRouter", kind="openai", badge="Many free models", base="https://openrouter.ai/api/v1",
                       prefix=["sk-or-"], key_env="OPENROUTER_API_KEY", models=["openai/gpt-oss-120b:free"],
                       help="openrouter.ai → Keys. Models ending in “:free” cost nothing.", credits="openrouter"),
    "cerebras": dict(label="Cerebras", kind="openai", base="https://api.cerebras.ai/v1", prefix=["csk-"],
                     key_env="CEREBRAS_API_KEY", models=["gpt-oss-120b", "qwen-3-32b"], rotate=["gpt-oss-120b"], help="cloud.cerebras.ai → API keys (free tier)"),
    "mistral": dict(label="Mistral AI", kind="openai", base="https://api.mistral.ai/v1", key_env="MISTRAL_API_KEY",
                    models=["mistral-small-latest", "mistral-medium-latest"], help="console.mistral.ai → API keys (free experiment plan)"),
    "deepseek": dict(label="DeepSeek", kind="openai", base="https://api.deepseek.com/v1", key_env="DEEPSEEK_API_KEY",
                     models=["deepseek-chat"], help="platform.deepseek.com → API keys (pay per use, very cheap)", credits="deepseek"),
    "xai": dict(label="xAI Grok", kind="openai", base="https://api.x.ai/v1", prefix=["xai-"], key_env="XAI_API_KEY",
                models=["grok-4-fast"], help="console.x.ai → API keys"),
    "together": dict(label="Together AI", kind="openai", base="https://api.together.xyz/v1", prefix=["tgp_"],
                     key_env="TOGETHER_API_KEY", models=["openai/gpt-oss-120b"], help="api.together.ai → API keys"),
    "nvidia": dict(label="NVIDIA NIM", kind="openai", base="https://integrate.api.nvidia.com/v1", prefix=["nvapi-"],
                   key_env="NVIDIA_API_KEY", models=["openai/gpt-oss-120b"], help="build.nvidia.com → Get API key (free credits)"),
    "huggingface": dict(label="Hugging Face", kind="openai", base="https://router.huggingface.co/v1", prefix=["hf_"],
                        key_env="HF_TOKEN", models=["openai/gpt-oss-120b"], help="huggingface.co → Settings → Access tokens"),
    "fireworks": dict(label="Fireworks AI", kind="openai", base="https://api.fireworks.ai/inference/v1", prefix=["fw_"],
                      key_env="FIREWORKS_API_KEY", models=["accounts/fireworks/models/gpt-oss-120b"], help="fireworks.ai → API keys"),
    "anthropic": dict(label="Anthropic Claude", kind="openai", base="https://api.anthropic.com/v1", prefix=["sk-ant-"],
                      key_env="ANTHROPIC_API_KEY", models=["claude-haiku-4-5"], help="console.anthropic.com → API keys",
                      headers={"anthropic-version": "2023-06-01"}, key_header="x-api-key", json_mode=False),
    "ollama": dict(label="Local AI on this PC (Ollama)", kind="ollama", card=True, models=["qwen3:8b", "llama3.1:8b", "gemma3:4b"],
                   help="Install from ollama.com, then run: ollama pull qwen3:8b"),
    "custom": dict(label="Other (OpenAI-compatible server)", kind="openai", models=[],
                   help="Any server that speaks the OpenAI chat API (LM Studio, vLLM, a company gateway …). Fill in its address."),
}
# keys without a clear prefix ("sk-…", 32 letters …): try these services in this order
_PROBE = ["openai", "deepseek", "mistral", "together", "openrouter", "groq", "cerebras", "xai"]

DEFAULTS = dict(
    provider="none",
    model="",
    api_key="",                 # (old single-key field — migrated into keys{})
    keys={},                    # provider → API key; stored on this server only, never sent back to the browser in full
    base_url="",                # OpenAI-compatible server or Ollama address (blank = the service's default)
    temperature=0.3,
    timeout=40,
    general=False,              # retired: the assistant answers ONLY Navnidhi work (see brain/scope.py) — always False
    learn=True,                 # remember things about each user
    suggestions=True,           # proactive task suggestions
    share_figures=True,         # send the relevant stock figures with the question so answers can use them
    custom_prompt="",           # admin's extra instructions, added to the master prompt
    language="en",              # the ONE language the assistant answers in (en / hi / mr) — set by the admin only
    operations=dict(rm_entry=True, fg_entry=True, dispatch=True, reverse=True, statement=True, navigate=True,
                    users=True, end_day=True),
)


LANGUAGES = {"en": "English", "hi": "Hindi", "mr": "Marathi"}


def language(s: dict | None = None) -> str:
    """The reply language the admin chose (English unless the admin set Hindi or Marathi)."""
    v = (s or load()).get("language")
    return v if v in LANGUAGES else "en"


class LLMError(Exception):
    def __init__(self, msg: str, status: int | None = None, headers: dict | None = None):
        super().__init__(msg)
        self.status = status
        self.headers = headers or {}


# ------------------------------------------------------------------ settings
def load() -> dict:
    s = deepcopy(DEFAULTS)
    try:
        if FILE.exists():
            got = json.loads(FILE.read_text(encoding="utf-8"))
            for k, v in got.items():
                if k == "operations" and isinstance(v, dict):
                    s["operations"].update({kk: bool(vv) for kk, vv in v.items() if kk in s["operations"]})
                elif k in s:
                    s[k] = v
    except (OSError, json.JSONDecodeError):
        pass
    if s["provider"] not in PROVIDERS:
        s["provider"] = "none"
    if not FILE.exists() and s["provider"] == "none" and _env_key("gemini"):
        # Fresh server (no saved settings yet): GEMINI_API_KEY env (e.g. from .env or host settings) turns Gemini on
        # with its tested defaults. Once an admin saves settings, those saved settings take over from then on.
        s.update(provider="gemini", model="gemini-3.5-flash-lite", timeout=90)
    old = dict(s.get("keys") or {})
    if s.get("api_key") and s["provider"] not in old:
        old[s["provider"]] = s["api_key"]
    if not keypool._read().get("migrated"):
        keypool.migrate(old)              # keys saved by older versions → the key list (ai_keys.json)
    s["keys"] = {}
    s["api_key"] = ""                     # keys come from the key list; an api_key here = a one-off trial key
    s["general"] = False                  # outside questions are never answered (an old saved "true" is ignored)
    return s


def _env_key(provider: str) -> str:
    env = PROVIDERS.get(provider, {}).get("key_env")
    v = (os.environ.get(env) or _dotenv().get(env, "")) if env else ""
    return (v.split() or [""])[0]            # ignore a note left after the key on the same line


def _dotenv() -> dict:
    try:
        from ..envfile import file_values
        return file_values()
    except Exception:  # noqa: BLE001
        return {}


def effective(s: dict | None = None, skip=()) -> dict:
    """The provider, key, model and address that answer next.
    Keys come from the key list (first ready key of the chosen provider; when all of them rest, the first ready key of
    any other service with its own model). A trial key in s['api_key'] is used as it is."""
    s = s or load()
    p = s["provider"] if s.get("provider") in PROVIDERS else "none"
    info = PROVIDERS[p]
    key, kid, others = s.get("api_key") or "", s.get("key_id"), s.get("_others", 0)
    model, base = s.get("model") or "", s.get("base_url") or ""
    orig = s.get("_orig") or dict(provider=p, model=model, base_url=base)
    if not key and info["kind"] not in ("none", "ollama"):
        s = {k2: v for k2, v in s.items() if k2 not in ("_resting_left", "_resting_daily")}
        x = keypool.choose(p, skip)
        if x:
            kid, key = x["id"], x["key"]
            if x["provider"] != p and x["provider"] in PROVIDERS:
                p, info = x["provider"], PROVIDERS[x["provider"]]
                model, base = x.get("model") or x.get("recommended") or "", x.get("base_url") or ""
            else:
                model, base = model or x.get("model") or "", base or x.get("base_url") or ""
            others = keypool.others_ready(kid, p)
            if x.get("_resting_left") is not None:
                s = dict(s, _resting_left=x["_resting_left"], _resting_daily=x.get("_daily"))
        else:
            key = _env_key(p)
    if info["kind"] == "ollama":
        base = base or _dotenv().get("OLLAMA_URL") or "http://localhost:11434"
    else:
        base = base or info.get("base", "")
    model = model or (info.get("models") or [""])[0]
    return dict(s, provider=p, kind=info["kind"], api_key=key, key_id=kid, base_url=base.rstrip("/"), model=model,
                _others=others, _orig=orig)


def public(s: dict | None = None) -> dict:
    """Settings for the admin page — the key is masked."""
    s = s or load()
    e = effective(s)
    k = e["api_key"]
    pool = keypool.entries()
    rec, why = recommend(e["provider"], [m["id"] for x in pool if x["provider"] == e["provider"] for m in x.get("models_detail") or []])
    return dict({k2: v for k2, v in s.items() if k2 != "keys"}, api_key="", keys_saved=sorted({x["provider"] for x in pool}),
                has_key=bool(k), key_hint=mask(k), key_from_env=bool(k and not e.get("key_id")), key_id=e.get("key_id"),
                provider_effective=e["provider"], switched=e["provider"] != s["provider"],
                model_effective=e["model"], base_url_effective=e["base_url"], recommended=rec, recommended_why=why,
                keys_count=len(pool))


def mask(k: str) -> str:
    return (k[:4] + "…" + k[-4:]) if len(k or "") > 10 else ("set" if k else "")


def save(new: dict) -> dict:
    cur = load()
    for k in ("provider", "model", "base_url", "temperature", "timeout", "learn", "suggestions", "share_figures",
              "custom_prompt", "language"):
        if k in new:
            cur[k] = new[k]
    if cur["provider"] not in PROVIDERS:
        raise ValueError("Unknown provider")
    if new.get("api_key"):                     # a new key for this provider → first in the key list
        keypool.add(str(new["api_key"]).strip(), cur["provider"], model=str(new.get("model") or ""),
                    base_url=str(new.get("base_url") or "") if cur["provider"] == "custom" else "", first=True,
                    models_detail=new.get("models_detail") or None, recommended=str(new.get("recommended") or ""))
    if new.get("clear_key"):
        if new.get("key_id"):
            keypool.remove(str(new["key_id"]))
        else:
            keypool.remove_provider_first(cur["provider"])
    cur["keys"] = {}
    cur["api_key"] = ""
    if isinstance(new.get("operations"), dict):
        cur["operations"].update({k: bool(v) for k, v in new["operations"].items() if k in cur["operations"]})
    cur["temperature"] = max(0.0, min(1.2, float(cur.get("temperature") or 0.3)))
    cur["timeout"] = int(max(10, min(120, int(cur.get("timeout") or 40))))
    cur["model"] = str(cur.get("model") or "").strip()[:120]
    cur["base_url"] = str(cur.get("base_url") or "").strip()[:200]
    cur["custom_prompt"] = str(cur.get("custom_prompt") or "").strip()[:4000]
    cur["language"] = cur.get("language") if cur.get("language") in LANGUAGES else "en"
    cur["general"] = False
    with _lock:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(FILE)
    return cur


def available(s: dict | None = None) -> bool:
    e = effective(s)
    if e["kind"] == "none":
        return False
    if e["kind"] == "ollama":
        return True
    if e["provider"] == "custom":
        return bool(e["base_url"])
    return bool(e["api_key"])


# ------------------------------------------------------------------ HTTP
def _http(url: str, body: dict | None, headers: dict, timeout: int, method: str | None = None, *, with_headers=False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method or ("POST" if data else "GET"),
                                 headers={"Content-Type": "application/json", "User-Agent": "NavnidhiAssist/1.0", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 — admin-configured endpoint
            out = json.loads(r.read().decode("utf-8") or "{}")
            return (out, {k.lower(): v for k, v in r.headers.items()}) if with_headers else out
    except urllib.error.HTTPError as e:
        hdrs = {k.lower(): v for k, v in (e.headers or {}).items()}
        raw = ""
        try:
            raw = e.read().decode("utf-8")
            detail = json.loads(raw)
            err = detail.get("error") if isinstance(detail, dict) else None
            msg = err.get("message") if isinstance(err, dict) else (err or detail.get("message") or detail.get("detail"))
        except Exception:  # noqa: BLE001
            msg = raw[:200] or None
        if e.code == 429:
            wait = hdrs.get("retry-after") or hdrs.get("x-ratelimit-reset-requests") or hdrs.get("x-ratelimit-reset-tokens")
            msg = f"Rate limit reached{f' — try again in {_fmt_reset(wait)}' if wait else ''}. {msg or ''}".strip()
        elif e.code in (401, 403):
            msg = f"The API key was refused ({msg or e.reason})"
        raise LLMError(f"{e.code}: {msg or e.reason}", e.code, hdrs) from None
    except urllib.error.URLError as e:
        raise LLMError(f"Cannot reach the AI service ({e.reason})") from None
    except TimeoutError:
        raise LLMError("The AI service took too long to answer") from None


def _url(base: str, path: str) -> str:
    base = base.rstrip("/")
    return base + path if re.search(r"/v\d+[a-z]*$|/inference$|/openai$", base) else base + "/v1" + path


def _auth(e: dict) -> dict:
    info = PROVIDERS.get(e["provider"], {})
    h = dict(info.get("headers") or {})
    if e["api_key"]:
        if info.get("key_header"):
            h[info["key_header"]] = e["api_key"]
        h["Authorization"] = f"Bearer {e['api_key']}"
    return h


# ------------------------------------------------------------------ usage (requests / tokens this app used today)
_usage_lock = threading.Lock()


def _record_usage(e: dict, tokens: int):
    day = date.today().isoformat()
    key = f"{e['provider']}|{e['model']}"
    with _usage_lock:
        try:
            u = json.loads(USAGE_FILE.read_text(encoding="utf-8")) if USAGE_FILE.exists() else {}
        except (OSError, json.JSONDecodeError):
            u = {}
        d = u.setdefault(day, {}).setdefault(key, {"requests": 0, "tokens": 0})
        d["requests"] += 1
        d["tokens"] += int(tokens or 0)
        for old in sorted(u)[:-14]:
            u.pop(old, None)
        try:
            USAGE_FILE.write_text(json.dumps(u), encoding="utf-8")
        except OSError:
            pass


def usage_today(provider: str | None = None) -> dict:
    try:
        u = json.loads(USAGE_FILE.read_text(encoding="utf-8")) if USAGE_FILE.exists() else {}
    except (OSError, json.JSONDecodeError):
        u = {}
    today = u.get(date.today().isoformat(), {})
    rows = [dict(provider=k.split("|", 1)[0], model=k.split("|", 1)[1], **v) for k, v in today.items()
            if not provider or k.startswith(provider + "|")]
    return dict(requests=sum(r["requests"] for r in rows), tokens=sum(r["tokens"] for r in rows), models=rows)


# ------------------------------------------------------------------ chat
_last_headers: dict = {}      # rate-limit headers of the latest answer, per provider
_busy: dict = {}              # (provider, model) → time its rate limit frees up
_busy_lock = threading.Lock()
MAX_WAIT = 25                 # seconds we wait for a free plan's per-minute limit before giving up


def _models_to_try(e: dict) -> list[str]:
    """The chosen model first, then the provider's other models when it limits each model separately (Groq, Cerebras):
    one model at its per-minute limit then simply hands over to the next one on the same key."""
    rot = PROVIDERS.get(e["provider"], {}).get("rotate") or []
    # only models tested to use the tools reliably (a model that answers from memory would invent figures)
    return [e["model"]] + [m for m in rot if m != e["model"]]


def _rotating(e: dict, send):
    """send(model) → result. Rate-limited (429 / 503) models are parked until their limit frees up and the next one
    is tried; if every model is parked, wait for the first to free up when that is ≤ MAX_WAIT seconds."""
    p = e.get("key_id") or e["provider"]          # limits belong to a key (and per model on Groq / Cerebras)
    models = _models_to_try(e)
    last = None
    deadline = time.time() + MAX_WAIT
    for _ in range(4):
        now = time.time()
        with _busy_lock:
            ready = [m for m in models if _busy.get((p, m), 0) <= now]
            if not ready:
                soon = min(models, key=lambda m: _busy.get((p, m), 0))
                wait = _busy.get((p, soon), 0) - now
        if not ready:
            if e.get("_others"):                      # another key is ready — hand over instead of waiting
                raise last or LLMError(f"429: Rate limit reached — try again in {int(wait) + 1} s", 429, {"retry-after": str(int(wait) + 1)})
            if now + wait > deadline:
                raise last or LLMError(f"Rate limit reached — try again in {int(wait) + 1} s", 429)
            time.sleep(wait + 0.3)
            ready = [soon]
        for m in ready:
            try:
                return send(m)
            except ToolsUnsupported:
                raise
            except LLMError as err:
                gone = m != e["model"] and (err.status == 404 or (err.status == 400 and re.search(
                    r"model.{0,40}(not found|decommission|does not exist|not available)", str(err), re.I)))
                if err.status in (429, 503) or gone:
                    w = 3600 if gone else _retry_seconds(err)
                    with _busy_lock:
                        _busy[(p, m)] = time.time() + min(w if w is not None else 20, 3600)
                    print(f"[ai] {p}/{m} {'unavailable' if gone else 'at its limit'} for {w if w is not None else '?'} s — trying the next model",
                          flush=True)
                    last = err
                    continue
                raise
    raise last or LLMError("The AI service is busy")


def friendly(err: Exception, provider: str = "") -> str:
    """Short, plain reason for an AI failure (shown in the answer and the admin page)."""
    st = getattr(err, "status", None)
    label = PROVIDERS.get(provider or load().get("provider"), {}).get("label", "the AI service")
    if st == 429 or re.search(r"rate limit|quota|too many", str(err), re.I):
        w = _retry_seconds(err) if isinstance(err, LLMError) else None
        if re.search(r"per day|\(TPD\)|\(RPD\)|daily", str(err), re.I) or (w or 0) > 300:
            return f"the free daily limit of {label} is used up" + (f" (resets in about {round(w / 3600, 1)} h)" if w and w > 300 else "")
        return f"{label} free limit reached for this minute — ask again in {int(w) + 1} s" if w else f"{label} free limit reached — ask again shortly"
    if st in (401, 403):
        return f"{label} refused the API key — check it in Admin → AI brain"
    if st == 503:
        return f"{label} is busy right now — ask again shortly"
    if st is None and re.search(r"timed? ?out|connect|resolve|network|unreachable", str(err), re.I):
        return f"{label} could not be reached (internet?)"
    return str(err).split("\n")[0][:140]


def _after(e: dict, h: dict | None, tokens: int, model: str):
    """Every answer: count today's use and save the limits the service reported for this key."""
    if h is not None:
        _last_headers[e["provider"]] = h
    _record_usage(dict(e, model=model), tokens)
    keypool.note(e.get("key_id"), e["provider"], h, tokens, model)


# NB: no bare "billing" — Groq's ordinary per-minute limit message ends with "Upgrade … at console.groq.com/settings/billing",
# and that must only rest the key for a few seconds, never delete it.
_CREDIT_GONE = re.compile(r"insufficient_quota|insufficient[ _](balance|credits?|funds)|exceeded your current quota|"
                          r"credit balance is too low|out of credits|no credits|payment required|billing (hard )?limit", re.I)
_RATE = re.compile(r"rate limit|too many requests|tokens per minute|requests per minute|\((TPM|RPM|TPD|RPD)\)", re.I)
_DAILY = re.compile(r"per day|\(TPD\)|\(RPD\)|daily|tokens per day|requests per day|RPD|TPD", re.I)


def _key_trouble(err: LLMError, e: dict) -> bool:
    """A key-specific failure → rest or remove the key and return True (the next key answers)."""
    kid, txt = e.get("key_id"), str(err)
    label = PROVIDERS.get(e["provider"], {}).get("label", "The AI service")
    if not kid:
        return False
    if err.status in (401, 403):
        keypool.drop(kid, f"{label} refused the key ({txt.split(':', 1)[-1].strip()[:90]})")
        return True
    # Never drop a key on HTTP 429: Gemini's 1-minute free limits also say "exceeded your current quota" and link to
    # ".../docs/rate-limits" (hyphen, so _RATE misses it). Those belong to the 429 rest branch below, not paid credit.
    if err.status == 402 or (err.status != 429 and _CREDIT_GONE.search(txt) and not (_RATE.search(txt) and "quota" not in txt.lower())):
        keypool.drop(kid, f"its paid credit at {label} is used up")
        return True
    if (err.status in (429, 503) and "broken tool call" not in txt) or re.search(r"rate limit|too many requests", txt, re.I):
        w = _retry_seconds(err)
        daily = bool(_DAILY.search(txt)) or (w or 0) > 300
        if not daily and not e.get("_others"):
            return False                         # only key, short limit: the normal "ask again in N s" message
        keypool.rest(kid, w or (3600 if daily else 20), "the daily limit is used up" if daily else "per-minute limit reached",
                     daily=daily)
        return True
    keypool.failed(kid, txt)
    return False


def _with_keys(s: dict | None, fn):
    """Run fn(effective settings); when a key is refused / out of credit / at its limit, the next key takes over."""
    s = s or load()
    e = effective(s)
    if not e.get("key_id") or s.get("_no_rotate"):
        return fn(e)
    orig = dict(s, **(e.get("_orig") or {}), api_key="", key_id=None)
    tried, last = set(), None
    for _ in range(keypool.MAX_KEYS + 1):
        left = e.get("_resting_left")
        if left is not None:                     # every key rests
            if left <= MAX_WAIT and not e.get("_resting_daily"):
                time.sleep(left + 0.3)
            else:
                secs = int(left) + 1
                raise LLMError(f"429: Rate limit reached — every API key is used up ({'daily limit' if e.get('_resting_daily') else 'busy'}). "
                               f"Please try again in {secs}s", 429, {"retry-after": str(secs)})
            e = dict(e, _resting_left=None)
        try:
            return fn(e)
        except ToolsUnsupported:
            raise
        except LLMError as err:
            if not _key_trouble(err, e):
                raise
            tried.add(e["key_id"])
            last = err
            e = effective(orig, skip=tried)
            if not available(e) or (e.get("key_id") in tried):
                break
            if not e.get("key_id"):              # no key left in the list — a key from .env, if any
                return fn(e)
            print(f"[ai] switched to {keypool.name(keypool.get(e['key_id']) or {})}", flush=True)
    raise last or LLMError("No AI provider configured")


def chat(system: str, messages: list[dict], *, json_mode: bool = False, s: dict | None = None,
         max_tokens: int = 1800) -> str:
    """messages: [{role: 'user'|'assistant', content}] → reply text."""
    return _with_keys(s, lambda e: _chat_once(system, messages, json_mode, e, max_tokens))


def _chat_once(system: str, messages: list[dict], json_mode: bool, s: dict, max_tokens: int) -> str:
    e = effective(s)
    k = e["kind"]
    if not available(e):
        raise LLMError("No AI provider configured")
    t = e["timeout"]
    if k == "gemini":
        body = dict(
            systemInstruction=dict(parts=[dict(text=system)]),
            contents=[dict(role="model" if m["role"] == "assistant" else "user", parts=[dict(text=m["content"])])
                      for m in messages],
            generationConfig=dict(temperature=e["temperature"], maxOutputTokens=max_tokens,
                                  **({"responseMimeType": "application/json"} if json_mode else {})))
        r, h = _http(f"https://generativelanguage.googleapis.com/v1beta/models/{e['model']}:generateContent", body,
                     {"x-goog-api-key": e["api_key"]}, t, with_headers=True)
        _after(e, h, (r.get("usageMetadata") or {}).get("totalTokenCount", 0), e["model"])
        try:
            parts = r["candidates"][0]["content"].get("parts") or []
            return "".join(x.get("text", "") for x in parts if not x.get("thought"))
        except (KeyError, IndexError):
            fb = (r.get("promptFeedback") or {}).get("blockReason")
            raise LLMError(f"Empty answer from Gemini{f' ({fb})' if fb else ''}") from None
    if k == "openai":
        msgs = [dict(role="system", content=system)] + [dict(role=m["role"], content=m["content"]) for m in messages]
        body = dict(model=e["model"], messages=msgs, temperature=e["temperature"], max_tokens=max_tokens)
        if json_mode and PROVIDERS[e["provider"]].get("json_mode", True):
            body["response_format"] = {"type": "json_object"}
        url = _url(e["base_url"], "/chat/completions")

        def send(model):
            b = dict(body, model=model)
            for _ in range(4):                           # drop options a model does not accept, then retry
                try:
                    return (*_http(url, b, _auth(e), t, with_headers=True), model)
                except LLMError as err:
                    m = str(err).lower()
                    if err.status != 400:
                        raise
                    if "temperature" in m and "temperature" in b:
                        b.pop("temperature")
                    elif "max_tokens" in m and "max_tokens" in b:
                        b["max_completion_tokens"] = b.pop("max_tokens")
                    elif ("response_format" in m or "json" in m) and "response_format" in b:
                        b.pop("response_format")
                    else:
                        raise
            raise LLMError("The AI service did not accept the request")
        r, h, used = _rotating(e, send)
        _after(e, h, (r.get("usage") or {}).get("total_tokens", 0), used)
        msg = (r.get("choices") or [{}])[0].get("message") or {}
        txt = msg.get("content") or ""
        return re.sub(r"<think>.*?</think>", "", txt, flags=re.S).strip()
    if k == "ollama":
        msgs = [dict(role="system", content=system)] + [dict(role=m["role"], content=m["content"]) for m in messages]
        body = dict(model=e["model"], messages=msgs, stream=False, options=dict(temperature=e["temperature"]),
                    **({"format": "json"} if json_mode else {}))
        r = _http(e["base_url"] + "/api/chat", body, {}, max(t, 90))
        _record_usage(e, (r.get("prompt_eval_count") or 0) + (r.get("eval_count") or 0))
        txt = (r.get("message") or {}).get("content") or ""
        return re.sub(r"<think>.*?</think>", "", txt, flags=re.S).strip()
    raise LLMError("Unknown provider")


class ToolsUnsupported(LLMError):
    pass


def _compat_endpoint(e: dict) -> tuple[str, dict]:
    """OpenAI-format chat endpoint for every service (Gemini and Ollama have one too)."""
    if e["kind"] == "gemini":
        return ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                {"Authorization": f"Bearer {e['api_key']}"})
    if e["kind"] == "ollama":
        return e["base_url"] + "/v1/chat/completions", {}
    return _url(e["base_url"], "/chat/completions"), _auth(e)


_REASONING = re.compile(r"gpt-oss|gpt-5|^o\d|/o\d", re.I)


def _retry_seconds(err: LLMError) -> float | None:
    h = err.headers or {}
    v = h.get("retry-after") or h.get("x-ratelimit-reset-tokens") or h.get("x-ratelimit-reset-requests")
    if v:
        return keypool._secs(v)
    m = re.search(r"(?:try again in|retry after|retry in)\s*((?:[\d.]+\s*(?:ms|h|m|s)\s*)+)", str(err), re.I)
    return keypool._secs(m.group(1)) if m else None


def chat_tools(system: str, messages: list[dict], tools: list[dict], *, s: dict | None = None, max_tokens: int = 1600,
               tool_choice: str = "auto") -> dict:
    """One step of a tool-using conversation (OpenAI format).
    messages: OpenAI-style (user / assistant with tool_calls / tool). Returns {content, tool_calls[{id,name,args}], raw}."""
    return _with_keys(s, lambda e: _chat_tools_once(system, messages, tools, e, max_tokens, tool_choice))


def _chat_tools_once(system: str, messages: list[dict], tools: list[dict], s: dict, max_tokens: int, tool_choice: str) -> dict:
    e = effective(s)
    if not available(e):
        raise LLMError("No AI provider configured")
    url, headers = _compat_endpoint(e)
    body = dict(model=e["model"], messages=[dict(role="system", content=system)] + messages, temperature=e["temperature"],
                max_tokens=max_tokens)
    if tools:
        body["tools"] = tools
        body["tool_choice"] = tool_choice
    if _REASONING.search(e["model"] or ""):
        body["reasoning_effort"] = "low"          # faster, and far fewer tokens on free plans
    t = max(e["timeout"], 90 if e["kind"] == "ollama" else 30)

    def send(model):
        b = dict(body, model=model)
        if not _REASONING.search(model or ""):
            b.pop("reasoning_effort", None)
        elif "reasoning_effort" not in b:
            b["reasoning_effort"] = "low"
        bad_call = 0
        for _ in range(6):                        # drop options this model does not accept, then retry
            try:
                return (*_http(url, b, headers, t, with_headers=True), model)
            except LLMError as err:
                m = str(err).lower()
                if err.status not in (400, 422):
                    raise
                if re.search(r"tool choice is none|model called a tool|not in request\.tools", m):
                    # the model called a tool it was not given (with no tools, or one of gpt-oss's own built-in
                    # tools such as browser / python): ask once more, then the next model takes over
                    bad_call += 1
                    if bad_call < 2:
                        continue
                    raise LLMError("The AI called a tool it does not have", 503) from None
                if re.search(r"tool_use_failed|failed to call a function|failed_generation", m):
                    bad_call += 1                 # the model wrote a broken tool call: try again, then the next model
                    if bad_call < 2:
                        continue
                    raise LLMError("The AI wrote a broken tool call", 503) from None
                if "reasoning" in m and "reasoning_effort" in b:
                    b.pop("reasoning_effort")
                elif "temperature" in m and "temperature" in b:
                    b.pop("temperature")
                elif "max_tokens" in m and "max_tokens" in b:
                    b["max_completion_tokens"] = b.pop("max_tokens")
                elif "tool_choice" in m and "tool_choice" in b:
                    b.pop("tool_choice")
                elif tools and re.search(r"tool|function", m) and not re.search(r"tool_use_failed|failed to call", m):
                    raise ToolsUnsupported(str(err), err.status, err.headers) from None
                else:
                    raise
        raise LLMError("The AI service did not accept the request")
    r, h, used = _rotating(e, send)
    _after(e, h, (r.get("usage") or {}).get("total_tokens", 0), used)
    ch = (r.get("choices") or [{}])[0]
    msg = ch.get("message") or {}
    calls = []
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}") if isinstance(fn.get("arguments"), str) else (fn.get("arguments") or {})
        except json.JSONDecodeError:
            args = {}
        calls.append(dict(id=tc.get("id") or f"call_{len(calls)}", name=fn.get("name"), args=args if isinstance(args, dict) else {}))
    raw = dict(role="assistant", content=msg.get("content") or "")
    if msg.get("tool_calls"):
        raw["tool_calls"] = msg["tool_calls"]     # sent back unchanged (Gemini keeps its thought signature in here)
    txt = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
    return dict(content=txt, tool_calls=calls, raw=raw, finish=ch.get("finish_reason"), model=used)


def chat_json(system: str, messages: list[dict], s: dict | None = None) -> dict:
    txt = chat(system, messages, json_mode=True, s=s)
    return parse_json(txt)


def parse_json(txt: str) -> dict:
    txt = (txt or "").strip()
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt)
    try:
        v = json.loads(txt)
        return v if isinstance(v, dict) else {"answer": str(v)}
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", txt, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    raise LLMError("The AI answer was not valid JSON")


# ------------------------------------------------------------------ models
_NOT_CHAT = re.compile(r"embed|whisper|tts|dall|image|audio|moderation|realtime|transcri|guard|safeguard|orpheus|playai|"
                       r"rerank|vision-only|speech|ocr|search-preview|computer-use|sora|clip", re.I)


def list_models_detail(s: dict | None = None) -> list[dict]:
    """[{id, context, free}] — chat models this key can use."""
    e = effective(s)
    k = e["kind"]
    if k == "gemini":
        r = _http("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", None, {"x-goog-api-key": e["api_key"]}, 20)
        out = [dict(id=m["name"].split("/", 1)[-1], context=m.get("inputTokenLimit"), free=None) for m in r.get("models", [])
               if "generateContent" in (m.get("supportedGenerationMethods") or []) and not _NOT_CHAT.search(m["name"])]
        return sorted(out, key=lambda x: x["id"], reverse=True)
    if k == "openai":
        r = _http(_url(e["base_url"], "/models"), None, _auth(e), 20)
        data = r.get("data") if isinstance(r, dict) else r
        out = []
        for m in data or []:
            mid = m.get("id") if isinstance(m, dict) else None
            if not mid or _NOT_CHAT.search(mid) or m.get("active") is False:
                continue
            pr = m.get("pricing") or {}
            free = (str(pr.get("prompt")) in ("0", "0.0") and str(pr.get("completion")) in ("0", "0.0")) if pr else (True if mid.endswith(":free") else None)
            out.append(dict(id=mid, context=m.get("context_window") or m.get("context_length") or m.get("max_context_length"), free=free))
        return sorted(out, key=lambda x: (x["free"] is not True, x["id"]))
    if k == "ollama":
        r = _http(e["base_url"] + "/api/tags", None, {}, 10)
        return [dict(id=m["name"], context=None, free=True) for m in r.get("models", [])]
    return []


def list_models(s: dict | None = None) -> list[str]:
    return [m["id"] for m in list_models_detail(s)]


_PREFER = re.compile(r"gpt-oss-120b|qwen3\.8|gemini-3\.8-flash|gpt-5-mini|deepseek-chat|mistral-small|grok-4-fast|claude-haiku|"
                     r"llama-3\.3-70b|qwen3|gemini.*flash|gpt-4o-mini|llama", re.I)


_WHY = {
    "openai/gpt-oss-120b": "the strongest free model on Groq — reads the stock data reliably through tools and writes good Hindi and Marathi",
    "openai/gpt-oss-20b": "fast and light; a good backup when the 120b model is at its limit",
    "gemini-3.8-flash": "Google’s current fast model — free tier, very good Hindi and Marathi",
    "gemini-3.5-flash-lite": "the cheapest Gemini — fine for simple questions",
    "gpt-5-mini": "good quality at a low price; reliable with tools",
    "gpt-5-nano": "the cheapest OpenAI model",
    "openai/gpt-oss-120b:free": "a strong model that costs nothing on OpenRouter",
    "gpt-oss-120b": "the strongest open model on this service, reliable with tools",
    "deepseek-chat": "very cheap and good with tools",
    "mistral-small-latest": "fast and included in Mistral’s free plan",
    "grok-4-fast": "xAI’s fast model, good with tools",
    "claude-haiku-4-5": "Anthropic’s fast, low-cost model",
}


def recommend(provider: str, models: list[str]) -> tuple[str, str]:
    """(best model for this app among the key's models, a short reason)."""
    m = pick_model(provider, models) if (models or PROVIDERS.get(provider, {}).get("models")) else ""
    if not m:
        return "", ""
    why = _WHY.get(m) or ("chosen from the models this key can use: good with tools and Indian languages" if models else
                          "the usual default for this service")
    return m, why


def pick_model(provider: str, models: list[str]) -> str:
    for m in PROVIDERS.get(provider, {}).get("models") or []:
        if m in models:
            return m
    for m in models:
        if _PREFER.search(m) and ":free" in m:
            return m
    for m in models:
        if _PREFER.search(m):
            return m
    return models[0] if models else (PROVIDERS.get(provider, {}).get("models") or [""])[0]


# ------------------------------------------------------------------ limits & credits
def _fmt_reset(v: str) -> str:
    return v if re.search(r"[a-z]", v or "") else (f"{v} s" if v else "")


# what the plain x-ratelimit-*-requests / -tokens headers mean for each service
_PER = {"groq": {"requests": "day", "tokens": "minute"}}


def limits_from_headers(h: dict, provider: str = "") -> list[dict]:
    """Rate-limit headers (OpenAI / Groq / Cerebras / Anthropic style) → readable rows."""
    rows = {}
    for k, v in (h or {}).items():
        m = re.match(r"(?:x-)?(?:anthropic-)?ratelimit-(limit|remaining|reset)-(requests|tokens|input-tokens|output-tokens)(?:-(day|minute|hour))?$", k)
        if not m:
            m2 = re.match(r"(?:x-)?(?:anthropic-)?ratelimit-(requests|tokens|input-tokens|output-tokens)-(limit|remaining|reset)$", k)
            if not m2:
                continue
            kind, what, per = m2.group(2), m2.group(1), None
        else:
            kind, what, per = m.group(1), m.group(2), m.group(3)
        per = per or _PER.get(provider, {}).get(what) or ("minute" if provider else None)
        r = rows.setdefault((what, per), dict(what=what.replace("-", " "), per=per))
        r[kind] = v
    out = []
    for (what, per), r in rows.items():
        if "limit" not in r and "remaining" not in r:
            continue
        unit = {"day": "per day", "minute": "per minute", "hour": "per hour"}.get(per or "", "")
        out.append(dict(label=f"{r['what'].capitalize()}{' ' + unit if unit else ''}", limit=r.get("limit"), remaining=r.get("remaining"),
                        reset=_fmt_reset(r.get("reset", ""))))
    return sorted(out, key=lambda x: (not x["label"].startswith("Requests"), x["label"]))


def credits(s: dict | None = None) -> dict:
    """Balance / credit for services that report it: {available, text, items[{label, value}]}."""
    e = effective(s)
    info = PROVIDERS.get(e["provider"], {})
    how = info.get("credits")
    try:
        if how == "openrouter":
            d = _http("https://openrouter.ai/api/v1/key", None, _auth(e), 15).get("data") or {}
            items = [dict(label="Plan", value="Free tier" if d.get("is_free_tier") else "Paid (credits added)")]
            if d.get("limit") is not None:
                items.append(dict(label="Credit limit", value=f"${d['limit']:.2f}"))
            if d.get("limit_remaining") is not None:
                items.append(dict(label="Credit left", value=f"${d['limit_remaining']:.2f}"))
            items.append(dict(label="Used so far", value=f"${float(d.get('usage') or 0):.4f}"))
            if d.get("is_free_tier"):
                items.append(dict(label="Free models", value="about 50 requests/day (1,000/day after buying $10 of credit)"))
            return dict(available=True, text="", items=items)
        if how == "deepseek":
            d = _http("https://api.deepseek.com/user/balance", None, _auth(e), 15)
            items = [dict(label=f"Balance ({b.get('currency')})", value=str(b.get("total_balance"))) for b in d.get("balance_infos") or []]
            return dict(available=True, text="" if d.get("is_available") else "Balance is not enough for API calls", items=items)
    except LLMError as err:
        return dict(available=False, text=f"Could not read the balance: {err}", items=[])
    note = info.get("credits_note") or ("Runs on your own computer — no limits or credits." if e["kind"] == "ollama"
                                        else "This service does not report the balance through its API — check its website.")
    return dict(available=False, text=note, items=[])


# ------------------------------------------------------------------ detect the service from a pasted key
def _guess(key: str) -> list[str]:
    key = key.strip()
    hits = [p for p, i in PROVIDERS.items() for pre in (i.get("prefix") or []) if key.startswith(pre)]
    hits.sort(key=lambda p: -max(len(x) for x in PROVIDERS[p]["prefix"] if key.startswith(x)))
    if hits:
        return hits[:1]
    if re.fullmatch(r"[A-Za-z0-9]{32}", key):
        return ["mistral", "together", "deepseek"]
    if key.startswith("sk-"):
        return ["openai", "deepseek", "together", "openrouter"]
    return _PROBE


def detect(key: str, base_url: str = "") -> dict:
    """Which service does this key belong to? Tries the likely ones and returns the first that accepts it."""
    key = (key or "").strip()
    if not key and not base_url:
        raise LLMError("Paste an API key first")
    if base_url:
        cands = ["custom"]
    else:
        cands = _guess(key)

    def probe(p):
        s = dict(load(), provider=p, api_key=key, base_url=base_url if p == "custom" else "", model="")
        try:
            return p, list_models_detail(s), None
        except LLMError as err:
            return p, None, err

    first_err = None
    with ThreadPoolExecutor(max_workers=min(6, len(cands))) as ex:
        results = list(ex.map(probe, cands))
    for p, models, err in results:                       # keep the preference order
        if models is not None:
            ids = [m["id"] for m in models]
            info = PROVIDERS[p]
            return dict(ok=True, provider=p, label=info["label"], help=info.get("help"), free=info.get("free"),
                        badge=info.get("badge"), models=ids[:200], models_detail=models[:200], model=pick_model(p, ids),
                        recommended=recommend(p, ids)[0], recommended_why=recommend(p, ids)[1],
                        key_hint=mask(key), recognised_by="key format" if len(cands) == 1 else "trying the key")
        first_err = first_err or err
    raise LLMError(f"No service accepted this key ({first_err})" if first_err else "Unknown key")


# ------------------------------------------------------------------ test
def test(s: dict | None = None) -> dict:
    t0 = time.time()
    e = effective(s)
    detail, merr = [], None
    try:
        detail = list_models_detail(e)
    except LLMError as err:
        merr = str(err)
    reply = chat("You are a friendly assistant for a steel service centre. Answer in one short line.",
                 [dict(role="user", content="Say hello in English, Hindi and Marathi.")], s=e, max_tokens=200)
    ms = int((time.time() - t0) * 1000)
    info = PROVIDERS.get(e["provider"], {})
    return dict(ok=True, reply=reply.strip(), ms=ms, model=e["model"], models=[m["id"] for m in detail][:200],
                models_detail=detail[:200], models_error=merr, limits=limits_from_headers(_last_headers.get(e["provider"], {}), e["provider"]),
                credits=credits(e), free=info.get("free"), usage=usage_today(e["provider"]))
