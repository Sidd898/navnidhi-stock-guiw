"""Navnidhi Stock Management – FastAPI backend.

All parsing, matching, KPI and validation logic lives here; the React UI only renders results.
"""
from __future__ import annotations

import re
from datetime import date

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import activity, auth, presence, auth_api, customers as customer_registry, engine, store, workspace
from .config import COMPANY, CUSTOMERS, FRONTEND_DIST, UNIT
from .filename import detect
from .parsers import ParseError, parse_customer, parse_processing
from .report import build_report
from . import assistant
from . import session_api, sheets_api, statement_api, coilnames_api, voice
from . import market as market_mod
from .analysis import customer_analysis
from . import search as coil_search
from .rm import api as rm_api, db as rm_db, service as rm_service
from .rm import processing as rm_processing, processing_api
from .rm import fg_api
from .mail import api as mail_api, service as mail_service

app = FastAPI(title=f"{COMPANY} Stock Management API", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
# compress JSON (sheet rows / filters / dashboards are 5–10x smaller) — fast level, small bodies untouched
app.add_middleware(GZipMiddleware, minimum_size=1400, compresslevel=5)

app.include_router(rm_api.router)
app.include_router(processing_api.router)
app.include_router(fg_api.fg_router)
app.include_router(fg_api.disp_router)
app.include_router(fg_api.inv_router)
app.include_router(activity.router)
app.include_router(presence.router)
app.include_router(mail_api.router)
app.include_router(auth_api.router)
app.include_router(session_api.router)
app.include_router(sheets_api.router)
from .brain import api as brain_api  # noqa: E402
app.include_router(brain_api.router)
app.include_router(coilnames_api.router)
app.include_router(voice.router)
app.include_router(statement_api.router)
from .lodha import api as lodha_api  # noqa: E402
app.include_router(lodha_api.router)
app.middleware("http")(activity.middleware)
app.middleware("http")(auth.middleware)        # outermost: every /api request is signed in before anything else runs

MAX_SIZE = 60 * 1024 * 1024


@app.on_event("startup")
def _rm_startup():
    """Shared set-up; every work session brings its own RM register up to date the first time it is used."""
    if rm_db.available():
        customer_registry.refresh()         # admin-managed customer list → config.CUSTOMERS
        st = auth.sync_env_admin(force=True)
        if st["status"] != "ok":
            import logging
            logging.getLogger("navnidhi.auth").warning("admin account: %s", st.get("message"))
        try:
            workspace.migrate_legacy()      # data from before work sessions → a session of the admin
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger("navnidhi.session").exception("moving existing data into a work session failed")
        workspace.spawn(workspace.purge_old, name="session-purge")
        presence.prune()
    mail_service.start_auto_sync()
    from . import offload
    offload.warm_up()                       # helper process for heavy workbook re-reads (keeps the editor smooth)


@app.on_event("shutdown")
def _offload_shutdown():
    from . import offload
    offload.shutdown()


@workspace.on_first_use
def _session_boot():
    """After a server start: the session's RM register follows its latest snapshot, live workbooks exist."""
    if not rm_db.available():
        return
    st = rm_service.sync_status().get("last") or {}
    if rm_service.latest_snapshot() and st.get("snapshot") != rm_service.latest_snapshot():
        rm_service.sync_snapshot()
    rm_service.ensure_live_workbooks()
    workspace.spawn(store.upgrade_parsed, name="parsed-upgrade")   # older parsed files gain new fields (FG process …) in the background
    rm_processing.ensure_proc_live()


@app.get("/api/health")
def health():
    return {"status": "ok", "company": COMPANY, "unit": UNIT}


@app.get("/api/config")
def config():
    return {"company": COMPANY, "unit": UNIT, "customers": [{"code": c["code"], "name": c["name"]} for c in CUSTOMERS],
            "rules": [dict(code=k, severity=v[0], title=v[1]) for k, v in engine.RULES.items()]}


@app.post("/api/detect")
async def detect_names(names: list[str]):
    """Preview detection for a list of file names (no upload)."""
    return [dict(filename=n, **detect(n)) for n in names]


@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...), override_date: str | None = Form(None)):
    results = []
    for uf in files:
        res = dict(filename=uf.filename, ok=False)
        try:
            if not uf.filename.lower().endswith((".xlsx", ".xlsm")):
                raise ParseError("Only .xlsx / .xlsm files are supported.")
            content = await uf.read()
            if len(content) > MAX_SIZE:
                raise ParseError("File larger than 60 MB.")
            meta = detect(uf.filename)
            if override_date:
                date.fromisoformat(override_date)
                meta["date"] = override_date
                meta["errors"] = [e for e in meta["errors"] if "date" not in e.lower()]
            if meta["errors"]:
                raise ParseError(" ".join(meta["errors"]))
            parsed = parse_processing(content) if meta["kind"] == "processing" else parse_customer(content)
            info = {k: meta[k] for k in ("kind", "customer_code", "customer_name", "date")}
            rec, replaced = store.save(uf.filename, content, info, parsed)
            res.update(ok=True, file=rec, replaced=replaced["filename"] if replaced else None,
                       warnings=parsed.get("warnings", []))
        except ParseError as exc:
            res["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001
            res["error"] = f"Unexpected error while reading file: {exc}"
        results.append(res)
        if res["ok"]:
            fr = res["file"]
            who = fr.get("customer_name") or fr.get("customer_code") or "Processing file"
            activity.record("files", "upload",
                            f"Uploaded {uf.filename} · {who} · snapshot {fr.get('date')}"
                            + (f" (replaced {res['replaced']})" if res.get("replaced") else ""),
                            customer=fr.get("customer_code"), entity="file", entity_id=fr.get("id"),
                            details=dict(filename=uf.filename, kind=fr.get("kind"), date=fr.get("date"),
                                         replaced=res.get("replaced"), warnings=len(res.get("warnings") or [])))
        else:
            activity.record("files", "upload_failed", f"Upload rejected: {uf.filename} — {res.get('error')}",
                            entity="file", details=dict(filename=uf.filename, error=res.get("error")), status=422)
    if any(r["ok"] and r["file"]["kind"] == "customer" for r in results) and rm_db.available():
        rm_service.sync_in_background()          # refresh templates + RM register from the new workbooks
    if any(r["ok"] and r["file"]["kind"] == "processing" for r in results) and rm_db.available():
        workspace.spawn(rm_processing.ensure_proc_live, name="proc-live")   # live processing copy
    return {"results": results, "snapshots": engine.list_snapshots()}


@app.get("/api/files")
def files():
    return store.list_files()


@app.delete("/api/files/{fid}")
def delete_file(fid: str):
    f = store.get(fid)
    if not store.delete(fid):
        raise HTTPException(404, "File not found")
    activity.record("files", "delete", f"Deleted uploaded file {f['filename']} (snapshot {f.get('date')})",
                    customer=f.get("customer_code"), entity="file", entity_id=fid)
    if f.get("kind") == "customer" and rm_db.available():
        workspace.spawn(rm_service.ensure_live_workbooks, name="rm-live")   # live copy follows latest file
    if f.get("kind") == "processing" and rm_db.available():
        workspace.spawn(rm_processing.ensure_proc_live, name="proc-live")
    return {"deleted": fid, "snapshots": engine.list_snapshots()}


@app.get("/api/files/{fid}/download")
def download_file(fid: str):
    f = store.get(fid)
    if not f:
        raise HTTPException(404, "File not found")
    activity.record("files", "download", f"Downloaded uploaded file {f['filename']}", customer=f.get("customer_code"),
                    entity="file", entity_id=fid)
    return FileResponse(store.original_path(f), filename=f["filename"])


@app.get("/api/snapshots")
def snapshots():
    return engine.list_snapshots()


def _snap(d: str) -> dict:
    try:
        return engine.get_snapshot(d)
    except KeyError:
        raise HTTPException(404, f"No files uploaded for {d}") from None


@app.get("/api/snapshots/{d}/summary")
def summary(d: str):
    s = _snap(d)
    return {k: s[k] for k in ("date", "generated_at", "has_processing", "files", "totals", "health", "customers",
                              "dispatch_trend", "missing_customers")} | {
        "processing": {k: v for k, v in (s["processing"] or {}).items() if k not in ("wip_list", "recent")} or None,
        "top_issues": s["issues"][:8]}


@app.get("/api/snapshots/{d}/customers/{code}")
def customer(d: str, code: str):
    s = _snap(d)
    c = next((x for x in s["customers"] if x["code"] == code), None)
    if not c:
        raise HTTPException(404, f"Customer {code} not in snapshot {d}")
    return {"date": d, "customer": c, "detail": s["details"][code],
            "issues": [i for i in s["issues"] if i["customer"] == code]}


@app.get("/api/snapshots/{d}/issues")
def issues(d: str, severity: str | None = None, customer: str | None = None, code: str | None = None):
    s = _snap(d)
    out = s["issues"]
    if severity:
        out = [i for i in out if i["severity"] == severity]
    if customer:
        out = [i for i in out if i["customer"] == customer]
    if code:
        out = [i for i in out if i["code"] == code]
    return {"date": d, "issues": out, "rules": s["rules"], "health": s["health"]}


@app.get("/api/snapshots/{d}/processing")
def processing(d: str):
    s = _snap(d)
    if not s["processing"]:
        raise HTTPException(404, "No processing file for this date")
    return s["processing"]


@app.get("/api/snapshots/{d}/coils/search")
def coils_search(d: str, q: str = "", limit: int = 20, customer: str | None = None, status: str | None = None):
    return coil_search.search(_snap(d), q, limit=max(1, min(limit, 500)), customer=customer, status=status)


@app.get("/api/snapshots/{d}/coil")
def coil_view(d: str, key: str):
    out = coil_search.coil_detail(_snap(d), key)
    if not out:
        raise HTTPException(404, "Coil not found in this snapshot")
    return out


@app.get("/api/snapshots/{d}/market")
def market(d: str):
    m = market_mod.build_market(_snap(d))
    if not m:
        raise HTTPException(404, "No Navnidhi Market job-work file in this snapshot")
    return market_mod.public_market(m)


@app.get("/api/snapshots/{d}/market/party")
def market_party(d: str, name: str):
    out = market_mod.party_detail(_snap(d), name)
    if not out:
        raise HTTPException(404, f"Party '{name}' not found in the market ledger")
    return out



@app.get("/api/snapshots/{d}/customers/{code}/analysis")
def customer_analysis_ep(d: str, code: str):
    s = _snap(d)
    cache = s.setdefault("_analysis", {})
    if code not in cache:
        out = customer_analysis(s, code)
        if not out:
            raise HTTPException(404, f"Customer {code} not in snapshot {d}")
        cache[code] = out
    return cache[code]

# ---------------------------------------------------------------- Navnidhi Assist
@app.post("/api/snapshots/{d}/assistant/ask")
def assistant_ask(d: str, payload: dict = Body(...)):
    _snap(d)
    q = str(payload.get("q", ""))[:500]
    ans = assistant.ask(q, d, payload.get("context") or {})
    if isinstance(ans, dict):
        ans["speech"] = voice.speech_text(ans.get("answer"))         # what the voice assistant says aloud
    activity.record("assistant", "ask", f"Asked Navnidhi Assist: “{q[:160]}”",
                    details=dict(question=q, intent=(ans or {}).get("intent") if isinstance(ans, dict) else None,
                                 snapshot=d))
    return ans


@app.get("/api/snapshots/{d}/assistant/suggest")
def assistant_suggest(d: str, q: str = ""):
    _snap(d)
    return assistant.suggest(q[:200], d)


@app.get("/api/assistant/export/dispatch")
def assistant_export_dispatch(customer: str = "", party: str = "", start: str = "", end: str = "", label: str = ""):
    from urllib.parse import quote

    from fastapi.responses import Response

    from . import statement
    snaps = engine.list_snapshots()
    if not snaps or not start or not end:
        raise HTTPException(404, "Nothing to export")
    rows, per = assistant.dispatch_rows(snaps[0]["date"], customer or None, party or None, start, end)
    who = party.title() if party else next((c["name"] for c in CUSTOMERS if c["code"] == customer), "All customers")
    cols = [("date", "Date", "date"), ("customer", "Customer", "text"), ("coil", "Coil no.", "text"), ("qty", "Qty (MT)", "mt"), ("invoice", "Invoice", "text")]
    data = statement.table_excel("Dispatch details", f"{who} · {per}", cols, sorted(rows, key=lambda r: (r["date"], r["coil"])),
                                 dict(customer="TOTAL", coil=f"{len(rows)} piece(s)", qty=round(sum(r["qty"] for r in rows), 3)))
    name = re.sub(r'[\\/:*?"<>|]+', " ", f"{who} dispatch {start} to {end}") + ".xlsx"
    activity.record("statement", "assistant_export", f"Downloaded Excel dispatch list for {who} ({per}) · from the AI assistant",
                    customer=customer or None, entity="statement", entity_id=name)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"})


@app.get("/api/assistant/prompts")
def assistant_prompts():
    out = []
    for it in assistant.load_intents():
        if it.get("enabled", True) and it["action"] not in ("greeting",):
            ex = next((e for e in it["examples"] if "{" not in e), None)
            if ex:
                out.append(dict(intent=it["name"], text=ex))
    return out


@app.get("/api/admin/intents")
def admin_intents():
    return dict(intents=assistant.load_intents(), actions=assistant.action_catalog(), stats=assistant.stats(),
                threshold=assistant.THRESHOLD)


@app.post("/api/admin/intents")
def admin_create_intent(payload: dict = Body(...)):
    try:
        clean = assistant.validate_intent(payload)
        taken = {x["id"] for x in assistant.load_intents()}
        base, n = clean["id"], 2
        while clean["id"] in taken:          # never overwrite an existing intent on create
            clean["id"] = f"{base}_{n}"
            n += 1
        return assistant.upsert_intent(clean)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.put("/api/admin/intents/{iid}")
def admin_update_intent(iid: str, payload: dict = Body(...)):
    try:
        return assistant.upsert_intent(payload, original_id=iid)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.delete("/api/admin/intents/{iid}")
def admin_delete_intent(iid: str):
    if not assistant.delete_intent(iid):
        raise HTTPException(404, "Intent not found")
    return {"deleted": iid}


@app.post("/api/admin/intents/reset")
def admin_reset_intents():
    return dict(intents=assistant.reset_intents())


@app.post("/api/admin/intents/test")
def admin_test_intent(payload: dict = Body(...)):
    d = payload.get("date")
    _snap(d)
    return assistant.explain(str(payload.get("q", ""))[:500], d, payload.get("context") or {})


@app.delete("/api/admin/assistant/log")
def admin_clear_log():
    assistant.clear_log()
    return {"cleared": True}


@app.get("/api/snapshots/{d}/report.xlsx")
def report(d: str):
    s = _snap(d)
    data = build_report(s)
    activity.record("files", "report", f"Downloaded reconciliation report for snapshot {d}")
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="Navnidhi_Reconciliation_{d}.xlsx"'})


# ---------------------------------------------------------------- SPA hosting (production build)
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        target = FRONTEND_DIST / path
        if path and target.is_file():
            return FileResponse(target)
        return FileResponse(FRONTEND_DIST / "index.html")
