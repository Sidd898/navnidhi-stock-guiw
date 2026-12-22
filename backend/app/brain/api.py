"""/api/brain — personal assistant (ask, suggestions, my memory) and /api/admin/brain — AI provider settings."""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from .. import activity
from .. import auth as app_auth
from . import core, keypool, llm, memory, suggest, understand

router = APIRouter(tags=["brain"])


def _user(request: Request) -> dict:
    return app_auth.current_user(request)


@router.post("/api/snapshots/{d}/brain/ask")
def ask(d: str, request: Request, payload: dict = Body(...)):
    from .. import store
    if not store.files_for_date(d):
        raise HTTPException(404, "No data for this date")
    import time as _time
    user = _user(request)
    heard = str(payload.get("q", ""))[:1500]
    t0 = _time.time()
    # what the person meant: names, numbers, grades, coil numbers and office words as speech engines write them
    u = understand.interpret(heard, d)
    q = u["understood"] if u["changed"] else heard
    test = bool(payload.get("test"))
    out = core.handle(q, d, payload.get("context") or {}, user, str(payload.get("page") or "")[:120], test=test)
    out["heard"], out["understood"], out["changes"] = heard, q, u["changes"] if u["changed"] else []
    out["ms"] = int((_time.time() - t0) * 1000)
    intent = out.get("intent") if isinstance(out.get("intent"), dict) else None
    activity.record("assistant", "ask", f"{'Tested' if test else 'Asked'} the assistant: “{q[:160]}”",
                    details=dict(question=q, heard=heard if q != heard else None, voice=bool(payload.get("voice")), test=test,
                                 intent=(intent or {}).get("id"), source=out.get("source"), lang=out.get("lang"), snapshot=d))
    return out


@router.post("/api/snapshots/{d}/brain/understand")
def understand_text(d: str, request: Request, payload: dict = Body(...)):
    """How a sentence is understood before the assistant answers (live preview while someone speaks)."""
    _user(request)
    return understand.interpret(str(payload.get("text", ""))[:1500], d)


@router.get("/api/admin/brain/corrections")
def get_corrections(request: Request):
    app_auth.require(_user(request), "settings.manage")
    return dict(items=understand.corrections())


@router.put("/api/admin/brain/corrections")
def put_corrections(request: Request, payload: dict = Body(...)):
    user = app_auth.require(_user(request), "settings.manage")
    items = understand.save_corrections(payload.get("items") or [])
    activity.record("settings", "voice_corrections", f"Saved {len(items)} voice corrections", details=dict(count=len(items)))
    return dict(items=items)


@router.get("/api/brain/suggestions")
def suggestions(request: Request, d: str | None = None):
    user = _user(request)
    s = llm.load()
    if not s.get("suggestions", True) or memory.prefs(user["id"]).get("suggest") is False:
        return dict(items=[])
    if not llm.load().get("suggestions", True) or memory.prefs(user["id"]).get("suggest") is False:
        return dict(items=[], off=True)
    return dict(items=suggest.for_user(user, d))


@router.get("/api/brain/status")
def status(request: Request):
    _user(request)
    s = llm.load()
    e = llm.effective(s)
    return dict(ai=llm.available(s), provider=s["provider"], provider_label=llm.PROVIDERS[s["provider"]]["label"],
                model=e["model"] if llm.available(s) else None, general=s.get("general", True), learn=s.get("learn", True),
                language=llm.language(s), language_label=llm.LANGUAGES[llm.language(s)])


# ------------------------------------------------------------------ my assistant (every user)
@router.get("/api/brain/me")
def me(request: Request):
    user = _user(request)
    return dict(facts=memory.facts(user["id"], 200), profile=memory.profile(user["id"]), prefs=memory.prefs(user["id"]),
                status=status(request))


@router.put("/api/brain/me/prefs")
def me_prefs(request: Request, payload: dict = Body(...)):
    user = _user(request)
    return memory.set_prefs(user["id"], payload)


@router.post("/api/brain/me/memory")
def me_add(request: Request, payload: dict = Body(...)):
    user = _user(request)
    r = memory.remember(user["id"], str(payload.get("text") or ""), kind=payload.get("kind") or "fact")
    if not r:
        raise HTTPException(422, "Write at least a few words")
    return r


@router.delete("/api/brain/me/memory/{mid}")
def me_forget_one(mid: int, request: Request):
    user = _user(request)
    return dict(deleted=memory.forget(user["id"], mid=mid))


@router.delete("/api/brain/me/memory")
def me_forget_all(request: Request):
    user = _user(request)
    return dict(deleted=memory.forget(user["id"]))


@router.delete("/api/brain/me/history")
def me_clear_history(request: Request):
    user = _user(request)
    memory.clear_turns(user["id"])
    return dict(ok=True)


# ------------------------------------------------------------------ admin: AI provider
@router.get("/api/admin/brain")
def admin_get(request: Request):
    app_auth.require(_user(request), "settings.manage")
    return dict(settings=llm.public(), providers=llm.PROVIDERS, pool=keypool.public())


@router.put("/api/admin/brain")
def admin_put(request: Request, payload: dict = Body(...)):
    user = app_auth.require(_user(request), "settings.manage")
    try:
        llm.save(payload.get("settings") or {})
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e)) from None
    s = llm.load()
    activity.record("settings", "ai_brain", f"Updated the AI brain settings (provider {llm.PROVIDERS[s['provider']]['label']}"
                    f"{', model ' + llm.effective(s)['model'] if s['provider'] != 'none' else ''})", user=user)
    return dict(settings=llm.public(), providers=llm.PROVIDERS, pool=keypool.public())


def _trial(payload: dict) -> dict:
    cur = llm.load()
    trial = dict(cur)
    got = payload.get("settings") or {}
    for k in ("provider", "model", "base_url", "temperature"):
        if k in got:
            trial[k] = got[k]
    if trial.get("provider") not in llm.PROVIDERS:
        raise HTTPException(422, "Unknown provider")
    trial["_no_rotate"] = True
    if got.get("api_key"):
        trial["api_key"], trial["key_id"] = str(got["api_key"]).strip(), None
    else:                                    # the saved key of this provider (or the one asked for)
        x = keypool.get(str(got.get("key_id"))) if got.get("key_id") else keypool.choose(trial["provider"])
        if x and (got.get("key_id") or x["provider"] == trial["provider"]):
            trial.update(provider=x["provider"], api_key=x["key"], key_id=x["id"])
            if x["provider"] != (got.get("provider") or cur["provider"]) or not trial.get("model"):
                trial["model"] = x.get("model") or ""
    return trial


def _save_check(kid: str | None, r: dict):
    """Keep what a test / check found with the key, so the admin page shows it after a save or refresh."""
    if not kid:
        return
    import time as _t
    from datetime import datetime, timezone
    fields = dict(checked_at=datetime.now(timezone.utc).isoformat(), credits=r.get("credits"),
                  last_error="" if r.get("ok") else str(r.get("error") or "")[:200])
    if r.get("models_detail"):
        fields["models_detail"] = r["models_detail"][:200]
        fields["recommended"] = llm.recommend((keypool.get(kid) or {}).get("provider", ""), [m["id"] for m in r["models_detail"]])[0]
    if r.get("limits"):
        now = _t.time()
        fields["limits"] = [dict(x, reset_s=keypool._secs(x.get("reset")), at=now) for x in r["limits"]]
        fields["limits_at"] = fields["checked_at"]
    keypool.update(kid, **fields)


@router.post("/api/admin/brain/test")
async def admin_test(request: Request, payload: dict = Body(default={})):
    app_auth.require(_user(request), "settings.manage")
    trial = _trial(payload)
    if trial["provider"] == "none":
        raise HTTPException(422, "Choose a provider first")
    try:
        r = await run_in_threadpool(llm.test, trial)
        r["key_id"] = trial.get("key_id")
        _save_check(trial.get("key_id"), r)
        return r
    except llm.LLMError as e:
        detail, cred = [], None
        try:
            detail = await run_in_threadpool(llm.list_models_detail, trial)
        except llm.LLMError:
            pass
        try:
            cred = await run_in_threadpool(llm.credits, trial)
        except Exception:  # noqa: BLE001
            pass
        r = dict(ok=False, error=str(e), models=[m["id"] for m in detail][:200], models_detail=detail[:200],
                 limits=llm.limits_from_headers(e.headers, trial["provider"]), credits=cred,
                 free=llm.PROVIDERS[trial["provider"]].get("free"), usage=llm.usage_today(trial["provider"]), key_id=trial.get("key_id"))
        _save_check(trial.get("key_id"), r)
        return r


@router.post("/api/admin/brain/detect")
async def admin_detect(request: Request, payload: dict = Body(default={})):
    """Paste any API key → which service it is, its models, rate limits and credit."""
    app_auth.require(_user(request), "settings.manage")
    key = str(payload.get("api_key") or "").strip()
    base = str(payload.get("base_url") or "").strip()
    if not key and not base:
        raise HTTPException(422, "Paste an API key first")
    try:
        found = await run_in_threadpool(llm.detect, key, base)
    except llm.LLMError as e:
        return dict(ok=False, error=str(e))
    trial = dict(llm.load(), provider=found["provider"], api_key=key, base_url=base if found["provider"] == "custom" else "",
                 model=found["model"], _no_rotate=True)
    found["credits"] = await run_in_threadpool(llm.credits, trial)
    found["usage"] = llm.usage_today(found["provider"])
    # one tiny request shows the live rate limits (most services send them only with an answer)
    found["limits"], found["limit_error"] = [], None
    if payload.get("probe_limits", True):
        try:
            await run_in_threadpool(lambda: llm.chat("Reply with OK.", [dict(role="user", content="ping")], s=trial, max_tokens=5))
            found["limits"] = llm.limits_from_headers(llm._last_headers.get(found["provider"], {}), found["provider"])
        except llm.LLMError as e:
            found["limits"] = llm.limits_from_headers(e.headers, found["provider"])
            found["limit_error"] = str(e)
    return found


@router.get("/api/snapshots/{d}/admin/brain/prompt")
def admin_prompt(d: str, request: Request):
    """The master prompt the AI receives (for the admin page) — as it looks for the signed-in admin right now."""
    user = app_auth.require(_user(request), "settings.manage")
    from . import agent
    s = llm.load()
    text = agent.master_prompt(user, d, "/assistant/brain", s)
    tools = [t["function"]["name"] for t in agent.tools_for(user, s)]
    return dict(prompt=text, tools=tools, chars=len(text), approx_tokens=len(text) // 4)


@router.get("/api/admin/brain/usage")
def admin_usage(request: Request):
    app_auth.require(_user(request), "settings.manage")
    return llm.usage_today()


# ------------------------------------------------------------------ admin: API keys (up to 10, used one after another)
def _admin(request: Request) -> dict:
    return app_auth.require(_user(request), "settings.manage")


@router.get("/api/admin/brain/keys")
def keys_list(request: Request):
    _admin(request)
    return dict(pool=keypool.public(), settings=llm.public())


@router.post("/api/admin/brain/keys")
async def keys_add(request: Request, payload: dict = Body(...)):
    """Add a key: recognise the service, read its models and live limits, keep everything with the key."""
    user = _admin(request)
    key = str(payload.get("api_key") or "").strip()
    base = str(payload.get("base_url") or "").strip()
    if not key:
        raise HTTPException(422, "Paste an API key first")
    if len(keypool.entries()) >= keypool.MAX_KEYS and not any(x["key"] == key for x in keypool.entries()):
        raise HTTPException(422, f"You already have {keypool.MAX_KEYS} keys — remove one first")
    try:
        found = await run_in_threadpool(llm.detect, key, base)
    except llm.LLMError as e:
        raise HTTPException(422, str(e)) from None
    model = str(payload.get("model") or "") or found.get("recommended") or found["model"]
    try:
        x = keypool.add(key, found["provider"], model=model, base_url=base if found["provider"] == "custom" else "",
                        label=str(payload.get("label") or "")[:40], models_detail=found.get("models_detail"),
                        recommended=found.get("recommended") or "", first=bool(payload.get("first")))
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    trial = dict(llm.load(), provider=found["provider"], api_key=key, key_id=x["id"], model=model, _no_rotate=True,
                 base_url=base if found["provider"] == "custom" else "")
    r = dict(ok=True, models_detail=found.get("models_detail"), credits=await run_in_threadpool(llm.credits, trial))
    try:                                          # one tiny request: the service sends its live limits with the answer
        await run_in_threadpool(lambda: llm.chat("Reply with OK.", [dict(role="user", content="ping")], s=trial, max_tokens=5))
        r["limits"] = llm.limits_from_headers(llm._last_headers.get(found["provider"], {}), found["provider"])
    except llm.LLMError as e:
        r["limits"], r["ok"], r["error"] = llm.limits_from_headers(e.headers, found["provider"]), False, str(e)
    _save_check(x["id"], r)
    cur = llm.load()
    if payload.get("use") or cur["provider"] == "none":
        llm.save(dict(provider=found["provider"], model=model, base_url=base if found["provider"] == "custom" else ""))
    activity.record("settings", "ai_key_added", f"Added an AI key ({found['label']} {keypool.mask(key)})", user=user)
    return dict(added=x["id"], label=found["label"], pool=keypool.public(), settings=llm.public(), limit_error=r.get("error"))


@router.delete("/api/admin/brain/keys/{kid}")
def keys_remove(kid: str, request: Request):
    user = _admin(request)
    x = keypool.remove(kid)
    if not x:
        raise HTTPException(404, "Key not found")
    activity.record("settings", "ai_key_removed", f"Removed an AI key ({keypool.name(x)})", user=user)
    return dict(pool=keypool.public(), settings=llm.public())


@router.put("/api/admin/brain/keys/order")
def keys_order(request: Request, payload: dict = Body(...)):
    _admin(request)
    keypool.reorder([str(i) for i in payload.get("ids") or []])
    return dict(pool=keypool.public(), settings=llm.public())


@router.put("/api/admin/brain/keys/{kid}")
def keys_edit(kid: str, request: Request, payload: dict = Body(...)):
    _admin(request)
    fields = {}
    if "model" in payload:
        fields["model"] = str(payload.get("model") or "")[:120]
    if "label" in payload:
        fields["label"] = str(payload.get("label") or "")[:40]
    if payload.get("wake"):
        fields.update(rest_until=0, state="ready", reason="", daily=False)
        keypool._clear_busy(kid)
    if not keypool.update(kid, **fields):
        raise HTTPException(404, "Key not found")
    return dict(pool=keypool.public(), settings=llm.public())


@router.post("/api/admin/brain/keys/{kid}/check")
async def keys_check(kid: str, request: Request):
    """Read the key's live limits, credit and models again (one tiny request)."""
    _admin(request)
    x = keypool.get(kid)
    if not x:
        raise HTTPException(404, "Key not found")
    trial = dict(llm.load(), provider=x["provider"], api_key=x["key"], key_id=kid, model=x.get("model") or "",
                 base_url=x.get("base_url") or "", _no_rotate=True)
    r = dict(ok=True)
    try:
        r["models_detail"] = await run_in_threadpool(llm.list_models_detail, trial)
    except llm.LLMError as e:
        r["models_error"] = str(e)
    r["credits"] = await run_in_threadpool(llm.credits, trial)
    try:
        await run_in_threadpool(lambda: llm.chat("Reply with OK.", [dict(role="user", content="ping")], s=trial, max_tokens=5))
        r["limits"] = llm.limits_from_headers(llm._last_headers.get(x["provider"], {}), x["provider"])
    except llm.LLMError as e:
        r.update(ok=False, error=llm.friendly(e, x["provider"]), limits=llm.limits_from_headers(e.headers, x["provider"]))
        if e.status in (429,):
            w = llm._retry_seconds(e)
            daily = bool(llm._DAILY.search(str(e))) or (w or 0) > 300
            keypool.rest(kid, w or 60, "the daily limit is used up" if daily else "per-minute limit reached", daily=daily)
    _save_check(kid, r)
    return dict(ok=r["ok"], error=r.get("error"), pool=keypool.public(), settings=llm.public())


@router.post("/api/admin/brain/models")
async def models_for_key(request: Request, payload: dict = Body(default={})):
    """Models a key can use + the recommended one. A typed key is read live; otherwise the saved key's list is used."""
    _admin(request)
    provider = str(payload.get("provider") or "")
    if provider not in llm.PROVIDERS or provider == "none":
        raise HTTPException(422, "Choose a provider first")
    key = str(payload.get("api_key") or "").strip()
    base = str(payload.get("base_url") or "").strip()
    saved = None if key else next((x for x in keypool.entries() if x["provider"] == provider), None)
    if saved and saved.get("models_detail") and not payload.get("refresh"):
        detail = saved["models_detail"]
    else:
        trial = dict(llm.load(), provider=provider, api_key=key or (saved or {}).get("key", ""), _no_rotate=True,
                     key_id=None, base_url=base or (saved or {}).get("base_url", ""))
        if not trial["api_key"] and llm.PROVIDERS[provider]["kind"] not in ("ollama",) and provider != "custom":
            trial["api_key"] = llm._env_key(provider)
        if not trial["api_key"] and llm.PROVIDERS[provider]["kind"] != "ollama" and provider != "custom":
            return dict(ok=False, models=[], models_detail=[], error="Enter the API key first")
        try:
            detail = await run_in_threadpool(llm.list_models_detail, trial)
        except llm.LLMError as e:
            return dict(ok=False, models=[], models_detail=[], error=llm.friendly(e, provider))
        if saved:
            keypool.update(saved["id"], models_detail=detail[:200])
    ids = [m["id"] for m in detail]
    rec, why = llm.recommend(provider, ids)
    return dict(ok=True, models=ids[:200], models_detail=detail[:200], recommended=rec, recommended_why=why,
                from_saved=bool(saved and not key))


@router.put("/api/admin/brain/alerts")
def alerts_put(request: Request, payload: dict = Body(...)):
    _admin(request)
    try:
        keypool.set_alerts(payload.get("email"), payload.get("to"))
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    return dict(pool=keypool.public())


@router.post("/api/admin/brain/alerts/test")
async def alerts_test(request: Request):
    _admin(request)
    return await run_in_threadpool(keypool.test_mail)
