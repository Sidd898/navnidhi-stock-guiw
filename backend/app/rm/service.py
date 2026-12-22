"""RM register service: Excel sync, numbering, validation and atomic writes."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import store
from ..config import CUSTOMERS
from ..utils import is_num, norm, to_num
from . import db
from . import workbook as wbk
from .numbering import (batch_valid, clean_batch, compose, global_series, identity, infer_scheme,
                        suggest_prefix)
from .template import TemplateError, detect, evaluate

log = logging.getLogger("navnidhi.rm")

STATE_COLS = ("net_wt", "avail_rm", "wip", "avail_fg", "dispatched", "scrap")
LEDGER_MAP = dict(net_wt="d_net", avail_rm="d_rm", wip="d_wip", avail_fg="d_fg", dispatched="d_disp", scrap="d_scrap")
BASE_COLS = ("party_name", "challan_no", "mother_coil", "batch_no", "grade", "thick", "width", "length", "finish",
             "edge", "nos", "location", "remarks")
FIELD_TO_COL = dict(party="party_name", challan="challan_no", mother_coil="mother_coil", batch_no="batch_no",
                    grade="grade", thick="thick", width="width", length="length", finish="finish", edge="edge",
                    nos="nos", location="location", remarks="remarks", net_wt="net_wt", recv_date="recv_date",
                    coil_no="coil_no")
EXTRA_KEYS = ("invoice_no", "scrap_invoice_no", "ilp_wt")
UPPER_FIELDS = {"party", "challan", "mother_coil", "batch_no", "grade", "finish", "edge", "location", "coil_no"}
TOL = 0.0005

_sync_lock = threading.Lock()
_sync_states: dict[str, dict] = {}


def _state() -> dict:
    """Sync progress of the active work session."""
    from .. import workspace
    return _sync_states.setdefault(workspace.cache_key(), dict(running=False, last=None, error=None))


# =========================================================================== helpers
def _num(v):
    if isinstance(v, Decimal):
        return float(v)
    return v


def jsonable(row: dict | None) -> dict | None:
    if row is None:
        return None
    out = {}
    for k, v in row.items():
        if isinstance(v, Decimal):
            out[k] = float(v)
        elif isinstance(v, (datetime, date)):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out


def _r3(x) -> float:
    return round(float(x or 0), 3)


def bump_live(c):
    v = int(db.meta_get(c, "live_version", "0")) + 1
    db.meta_set(c, "live_version", str(v))


def live_version() -> int:
    try:
        r = db.one("SELECT value FROM app_meta WHERE key='live_version'")
        return int(r["value"]) if r else 0
    except Exception:  # noqa: BLE001
        return -1


def audit(c, user, action, entity, entity_id, customer=None, before=None, after=None, diff=None, reason=None,
          excel: dict | None = None) -> int:
    """Domain audit row + matching line in the user activity history (same transaction)."""
    from .. import activity
    aid = c.execute("INSERT INTO audit_log(user_id, username, action, entity, entity_id, customer_code, before, after, diff, reason) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                    (user["id"] if user else None, user["username"] if user else "system", action, entity, str(entity_id),
                     customer, Jsonb(jsonable(before)) if before is not None else None,
                     Jsonb(jsonable(after)) if after is not None else None,
                     Jsonb(diff) if diff is not None else None, reason)).fetchone()["id"]
    cat, summary = activity.audit_summary(action, entity, entity_id, customer, jsonable(before), jsonable(after), diff, reason)
    details = activity._audit_details(action, jsonable(before), jsonable(after), diff, reason)
    if excel:
        details["excel"] = excel
        if excel.get("written"):
            verb = {"appended": "added to", "updated": "updated in", "re-added": "re-added to", "deleted": "removed from"}
            summary += f" · {verb.get(excel['action'], excel['action'])} {excel['sheet']} row {excel['row']}"
    activity.record(cat, action, summary, user=user or {"id": None, "username": "system"}, customer=customer,
                    entity=entity, entity_id=entity_id, details=details, c=c, audit_id=aid)
    return aid


# =========================================================================== Excel sync
def latest_snapshot() -> str | None:
    dates = sorted({f["date"] for f in store.list_files() if f["kind"] == "customer"})
    return dates[-1] if dates else None


def sync_status() -> dict:
    out = dict(_state())
    try:
        with db.conn() as c:
            raw = db.meta_get(c, "last_sync")
            out["last"] = json.loads(raw) if raw else None
    except db.DBUnavailable as exc:
        out["error"] = str(exc)
    return out


def sync_in_background(snapshot: str | None = None, actor: dict | None = None):
    def run():
        try:
            sync_snapshot(snapshot, actor)
        except Exception as exc:  # noqa: BLE001
            log.exception("RM sync failed")
            _state()["error"] = f"{exc.__class__.__name__}: {exc}"
        ensure_live_workbooks()                  # live copies follow the newest uploaded workbooks
    from .. import workspace
    workspace.spawn(run, name="rm-sync")


def sync_snapshot(snapshot: str | None = None, actor: dict | None = None) -> dict:
    """Detect templates and load/refresh the RM register from the customer workbooks of a snapshot."""
    snapshot = snapshot or latest_snapshot()
    if not snapshot:
        return dict(skipped="no snapshot")
    with _sync_lock:
        _state().update(running=True, error=None, snapshot=snapshot)
        try:
            files = [f for f in store.files_for_date(snapshot) if f["kind"] == "customer"]
            detections: dict[str, dict] = {}
            for f in files:
                try:
                    detections[f["customer_code"]] = dict(file=f, **detect(store.original_path(f), f["customer_code"]))
                except TemplateError as exc:
                    log.warning("template detection failed for %s: %s", f["filename"], exc)
            shared, maxima = global_series({k: [r["coil_no"] for r in d["rows"]] for k, d in detections.items()})
            stats = {}
            with db.tx() as c:
                reg = {x["code"]: x for x in CUSTOMERS}
                for code, d in detections.items():
                    has_parties = any(fl["key"] == "party" for fl in d["template"]["fields"])
                    name = reg.get(code, {}).get("name", d["file"].get("customer_name") or code)
                    c.execute("INSERT INTO customers(code, name, has_parties) VALUES (%s,%s,%s) ON CONFLICT (code) DO UPDATE "
                              "SET name=excluded.name, has_parties=excluded.has_parties, updated_at=now()",
                              (code, name, has_parties))
                for code, d in detections.items():
                    stats[code] = _sync_customer(c, code, d, snapshot, shared, maxima, actor)
                global_rules = _global_rules(detections)
                db.meta_set(c, "global_rules", json.dumps(global_rules))
                last = dict(snapshot=snapshot, at=datetime.now().isoformat(timespec="seconds"), customers=stats)
                db.meta_set(c, "last_sync", json.dumps(last))
                audit(c, actor, "sync", "snapshot", snapshot, diff=stats)
                bump_live(c)
            _state().update(last=last)
            return last
        finally:
            _state()["running"] = False


def sync_from_live(code: str, actor: dict | None = None, rows: list[dict] | None = None) -> dict | None:
    """After a free edit in the Excel editor: bring the RM register of one customer in line with its live workbook.

    Rows are matched by coil number. Changed quantities get an EXCEL_SYNC ledger movement; descriptive fields
    (grade, size, remarks …) follow too. Templates and entry statuses are left alone; coils typed on new rows are
    added like any coil found in Excel."""
    man = _live_manifest().get(code)
    if not man:
        return None
    path = _live_dir() / code / man["file"]
    with _sync_lock:
        if rows is None:                      # (the editor passes rows already read by the helper process)
            rows = detect(path, code)["rows"]
        with db.tx() as c:
            party_ids = {r["name"]: r["id"] for r in c.execute("SELECT id, name FROM parties WHERE customer_code=%s", (code,)).fetchall()}
            existing = {r["coil_norm"]: r for r in c.execute(
                "SELECT * FROM rm_coils WHERE customer_code=%s AND status<>'reversed' AND NOT legacy_dup", (code,)).fetchall()}
            taken = {r["coil_norm"] for r in c.execute(
                "SELECT coil_norm FROM rm_coils WHERE status<>'reversed' AND NOT legacy_dup").fetchall()}
            desc = ("party_name", "party_id", "challan_no", "mother_coil", "batch_no", "batch_norm", "recv_date", "grade", "thick",
                    "width", "length", "finish", "edge", "nos", "location", "remarks", "scrap_adjust", "bal_scrap")
            seen, n_upd, n_new, changes = set(), 0, 0, []
            ref = f"{man['file']} (edited in app)"
            for r in rows:
                ident = identity(r["coil_no"])
                if ident["coil_norm"] in seen:
                    continue
                seen.add(ident["coil_norm"])
                vals = _row_values(r, ident, party_ids)
                ex = existing.get(ident["coil_norm"])
                if ex:
                    qty = {k: vals[k] for k in STATE_COLS if abs(to_num(ex[k]) - to_num(vals[k])) > TOL}
                    other = {k: vals[k] for k in desc if str(ex.get(k) if ex.get(k) is not None else "") != str(vals[k] if vals[k] is not None else "")
                             and not (isinstance(vals[k], (int, float)) and not isinstance(vals[k], bool) and is_num(ex.get(k))
                                      and abs(round(float(ex[k]), 3) - round(vals[k], 3)) < 1e-9)}   # DB keeps 3 decimals
                    if not qty and not other:
                        col_ = "wb_row" if ex.get("source") == "entry" else "source_row"
                        if ex.get(col_) != r["_row"]:            # rows above were deleted / added
                            c.execute(f"UPDATE rm_coils SET {col_}=%s WHERE id=%s", (r["_row"], ex["id"]))
                        continue
                    n_upd += 1
                    if qty:
                        deltas = {LEDGER_MAP[k]: round(to_num(vals[k]) - to_num(ex[k]), 3) for k in STATE_COLS}
                        c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_net, d_rm, d_wip, d_fg, d_disp, d_scrap, ref, note) "
                                  "VALUES (%s,%s,'EXCEL_SYNC',%s,%s,%s,%s,%s,%s,%s,%s)",
                                  (ex["id"], code, deltas["d_net"], deltas["d_rm"], deltas["d_wip"], deltas["d_fg"], deltas["d_disp"],
                                   deltas["d_scrap"], f"{ref} row {r['_row']}", "Edited in the sheet editor"))
                    sets = dict(qty, **other)
                    if ex.get("source") == "entry":
                        sets["wb_row"] = r["_row"]
                    else:
                        sets["source_row"] = r["_row"]
                    c.execute(f"UPDATE rm_coils SET {', '.join(f'{k}=%s' for k in sets)}, updated_at=now() WHERE id=%s",
                              (*sets.values(), ex["id"]))
                    changes.append(dict(coil=ex["coil_no"], fields=sorted(sets)))
                elif ident["coil_norm"] not in taken:
                    n_new += 1
                    vals["extra"] = dict(vals.get("extra") or {}, typed_in_editor=True)
                    cols = dict(vals, customer_code=code, coil_no=r["coil_no"], coil_norm=ident["coil_norm"],
                                serial_key=ident["serial_key"], prefix=ident["prefix"], seq_num=ident["seq_num"],
                                source="excel", source_file=man["file"], source_row=r["_row"],
                                snapshot_date=existing and next(iter(existing.values()))["snapshot_date"] or None, legacy_dup=False)
                    names = list(cols)
                    new_id = c.execute(f"INSERT INTO rm_coils({', '.join(names)}) VALUES ({', '.join(['%s'] * len(names))}) RETURNING id",
                                       [Jsonb(v) if k == "extra" else v for k, v in cols.items()]).fetchone()["id"]
                    c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_net, d_rm, d_wip, d_fg, d_disp, d_scrap, ref, note) "
                              "VALUES (%s,%s,'OPENING',%s,%s,%s,%s,%s,%s,%s,%s)",
                              (new_id, code, vals["net_wt"], vals["avail_rm"], vals["wip"], vals["avail_fg"], vals["dispatched"],
                               vals["scrap"], f"{ref} row {r['_row']}", "Typed in the sheet editor"))
                    changes.append(dict(coil=r["coil_no"], new=True))
            # coils that are no longer in the sheet: ones only ever typed in the editor go away again; others stay
            # in the register (an admin can reverse them) and are reported
            gone, missing = [], []
            for norm_, ex in existing.items():
                if norm_ in seen:
                    continue
                typed = (ex.get("extra") or {}).get("typed_in_editor")
                moved = c.execute("SELECT count(*) AS n FROM stock_ledger WHERE coil_id=%s AND movement NOT IN ('OPENING','EXCEL_SYNC')",
                                  (ex["id"],)).fetchone()["n"]
                if typed and not moved:
                    c.execute("DELETE FROM stock_ledger WHERE coil_id=%s", (ex["id"],))
                    c.execute("DELETE FROM rm_coils WHERE id=%s", (ex["id"],))
                    gone.append(ex["coil_no"])
                elif ex.get("source") != "entry" or ex.get("wb_row"):
                    missing.append(ex["coil_no"])
            stats = dict(rows=len(rows), updated=n_upd, new=n_new, removed=len(gone), coils=changes[:50],
                         removed_coils=gone[:50], not_in_sheet=missing[:50], not_in_sheet_count=len(missing))
            if n_upd or n_new or gone:
                audit(c, actor, "sheet_sync", "rm_register", code, code, diff=stats)
                bump_live(c)
        return stats


def _global_rules(detections) -> dict:
    tot = conf = 0
    theo = None
    for code, d in detections.items():
        r = d["template"]["rules"]["receipt"]
        tot += r["untouched_rows"]
        conf += r["confirmed"]
        fx = d["template"]["formulas"].get("net_wt")
        if fx and "thick" in fx["expr"] and "width" in fx["expr"]:
            theo = dict(expr=fx["expr"], source=f"{code} RM sheet, column {fx['column']}", excel=fx["excel"])
    return dict(receipt=dict(untouched_rows=tot, confirmed=conf, confidence=round(conf / tot, 3) if tot else None),
                theoretical_weight=theo)


def _template_changed(cur: dict | None, tpl: dict, numbering: dict) -> bool:
    if not cur:
        return True
    strip = lambda fs: [{k: v for k, v in f.items() if k not in ("fill_recent", "fill_all", "options", "stats", "recent", "default", "coil_share")} for f in fs]  # noqa: E731
    return (strip(cur["fields"]) != strip(tpl["fields"])
            or {k: v["expr"] for k, v in cur["formulas"].items()} != {k: v["expr"] for k, v in tpl["formulas"].items()}
            or cur["numbering"].get("scheme", {}).get("prefix") != numbering.get("scheme", {}).get("prefix"))


def _sync_customer(c, code, d, snapshot, shared, maxima, actor) -> dict:
    tpl, rows, f = d["template"], d["rows"], d["file"]
    # ---------- numbering
    scheme = infer_scheme([r["coil_no"] for r in rows], shared, maxima)
    parties = {}
    has_parties = any(fl["key"] == "party" for fl in tpl["fields"])
    if has_parties:
        by_party = defaultdict(list)
        for r in rows:
            if r.get("party"):
                by_party[r["party"].strip().upper()].append(r)
        for pname, prow in by_party.items():
            s = infer_scheme([r["coil_no"] for r in prow], shared, maxima)
            parties[pname] = dict(scheme=s, coils=len(prow), last_recv=max((r["recv_date"] or "") for r in prow) or None,
                                  stock=_r3(sum(to_num(r.get("avail_rm")) + to_num(r.get("wip")) + to_num(r.get("avail_fg")) for r in prow)))
    numbering = dict(scheme=scheme, shared_series=sorted(shared), separate_batch_column=any(fl["key"] == "batch_no" for fl in tpl["fields"]),
                     parties={k: v["scheme"] for k, v in parties.items()} if has_parties else None)
    # ---------- template versioning
    cur = c.execute("SELECT * FROM customer_templates WHERE customer_code=%s AND is_current", (code,)).fetchone()
    tpl_payload = dict(fields=tpl["fields"], formulas=tpl["formulas"], numbering=numbering, rules=tpl["rules"])
    if _template_changed(cur, tpl, numbering):
        ver = (cur["version"] + 1) if cur else 1
        c.execute("UPDATE customer_templates SET is_current=false WHERE customer_code=%s", (code,))
        c.execute("INSERT INTO customer_templates(customer_code, version, source_file, snapshot_date, sheet, header_row, fields, "
                  "formulas, numbering, rules) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                  (code, ver, f["filename"], snapshot, tpl["sheet"], tpl["header_row"], Jsonb(tpl["fields"]),
                   Jsonb(tpl["formulas"]), Jsonb(numbering), Jsonb(tpl["rules"])))
        audit(c, actor, "template_detect", "template", f"{code}#v{ver}", code,
              after=dict(sheet=tpl["sheet"], fields=[x["header"] for x in tpl["fields"]], version=ver))
    else:  # refresh measured stats (options, fill rates) without a new version
        c.execute("UPDATE customer_templates SET fields=%s, formulas=%s, numbering=%s, rules=%s, source_file=%s, "
                  "snapshot_date=%s, detected_at=now() WHERE id=%s",
                  (Jsonb(tpl_payload["fields"]), Jsonb(tpl["formulas"]), Jsonb(numbering), Jsonb(tpl["rules"]),
                   f["filename"], snapshot, cur["id"]))
    # ---------- parties & sequences
    party_ids = {}
    if has_parties:
        for pname, p in parties.items():
            pre = p["scheme"]["prefix"] if p["scheme"] else None
            r = c.execute("INSERT INTO parties(customer_code, name, prefix) VALUES (%s,%s,%s) ON CONFLICT (customer_code, name) "
                          "DO UPDATE SET prefix=COALESCE(parties.prefix, excluded.prefix) RETURNING id, prefix",
                          (code, pname, pre)).fetchone()
            party_ids[pname] = r["id"]
            if p["scheme"]:
                _upsert_seq(c, p["scheme"], code, r["id"])
    elif scheme:
        _upsert_seq(c, scheme, code, None)
    # ---------- rows
    existing = {r["coil_norm"]: r for r in c.execute(
        "SELECT * FROM rm_coils WHERE customer_code=%s AND status<>'reversed' AND NOT legacy_dup", (code,)).fetchall()}
    taken_norm = {r["coil_norm"]: r["customer_code"] for r in c.execute(
        "SELECT coil_norm, customer_code FROM rm_coils WHERE status<>'reversed' AND NOT legacy_dup").fetchall()}
    taken_serial = {r["serial_key"] for r in existing.values() if r["serial_key"]}
    seen_norm, seen_serial = set(), set()
    n_new = n_upd = n_rec = n_same = n_dup = 0
    with c.pipeline():
        for r in rows:
            ident = identity(r["coil_no"])
            vals = _row_values(r, ident, party_ids)
            ex = existing.get(ident["coil_norm"])
            dup_here = ident["coil_norm"] in seen_norm or (ident["serial_key"] and ident["serial_key"] in seen_serial)
            seen_norm.add(ident["coil_norm"])
            if ident["serial_key"]:
                seen_serial.add(ident["serial_key"])
            if ex and not dup_here:
                changed = {k: vals[k] for k in STATE_COLS if abs(to_num(ex[k]) - to_num(vals[k])) > TOL}
                meta_changed = ex["source_row"] != r["_row"] or ex["snapshot_date"] is None or str(ex["snapshot_date"]) != snapshot
                if ex["source"] == "entry" and ex["status"] == "active" and ex.get("wb_file") == f["id"]:
                    n_same += 1            # our own write-back in this very workbook — still an app entry
                    if ex.get("wb_row") != r["_row"]:
                        c.execute("UPDATE rm_coils SET wb_row=%s WHERE id=%s", (r["_row"], ex["id"]))
                elif ex["source"] == "entry" and ex["status"] == "active":
                    n_rec += 1
                    _apply_excel(c, ex, vals, r, f, snapshot, changed, "Reconciled with Excel", status="reconciled")
                    audit(c, actor, "reconcile", "rm_coil", ex["id"], code, diff=dict(file=f["filename"], row=r["_row"]))
                elif changed:
                    n_upd += 1
                    _apply_excel(c, ex, vals, r, f, snapshot, changed, "Excel sync")
                elif meta_changed:
                    n_same += 1
                    c.execute("UPDATE rm_coils SET source_row=%s, snapshot_date=%s, source_file=%s WHERE id=%s",
                              (r["_row"], snapshot, f["filename"], ex["id"]))
                else:
                    n_same += 1
                continue
            legacy = bool(dup_here or (not ex and (ident["coil_norm"] in taken_norm
                                                   or (ident["serial_key"] and ident["serial_key"] in taken_serial))))
            n_dup += legacy
            n_new += 1
            cols = dict(vals, customer_code=code, coil_no=r["coil_no"], coil_norm=ident["coil_norm"],
                        serial_key=ident["serial_key"], prefix=ident["prefix"], seq_num=ident["seq_num"],
                        source="excel", source_file=f["filename"], source_row=r["_row"], snapshot_date=snapshot,
                        legacy_dup=legacy)
            names = list(cols)
            c.execute(f"INSERT INTO rm_coils({', '.join(names)}) VALUES ({', '.join(['%s'] * len(names))})",
                      [Jsonb(v) if k == "extra" else v for k, v in cols.items()])
    # opening movements for every coil that has none yet (single set-based statement)
    c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_net, d_rm, d_wip, d_fg, d_disp, d_scrap, ref, note) "
              "SELECT r.id, r.customer_code, 'OPENING', r.net_wt, r.avail_rm, r.wip, r.avail_fg, r.dispatched, r.scrap, "
              "r.source_file || ' row ' || r.source_row, 'Opening balance from Excel snapshot ' || r.snapshot_date "
              "FROM rm_coils r WHERE r.customer_code=%s AND NOT EXISTS (SELECT 1 FROM stock_ledger l WHERE l.coil_id=r.id)",
              (code,))
    return dict(rows=len(rows), new=n_new, updated=n_upd, reconciled=n_rec, unchanged=n_same, legacy_duplicates=n_dup,
                template_sheet=tpl["sheet"])


def _upsert_seq(c, scheme, code, party_id):
    c.execute("INSERT INTO coil_sequences(prefix, customer_code, party_id, pad, style, last_num) VALUES (%s,%s,%s,%s,%s,%s) "
              "ON CONFLICT (prefix) DO UPDATE SET last_num=GREATEST(coil_sequences.last_num, excluded.last_num), "
              "pad=excluded.pad, style=excluded.style, updated_at=now()",
              (scheme["prefix"], code, party_id, scheme["pad"], scheme["style"], scheme["last_num"]))


def _row_values(r: dict, ident: dict, party_ids: dict) -> dict:
    def numeric(k):
        v = r.get(k)
        return float(v) if is_num(v) and v not in ("",) else None
    extra = {k: r[k] for k in r if (k.startswith("x_") or k in EXTRA_KEYS) and r[k] not in (None, "")}
    for k in ("thick", "width"):
        if r.get(k) and not is_num(r[k]):
            extra[f"{k}_text"] = r[k]
    party = (r.get("party") or "").strip().upper() or None
    batch = r.get("batch_no") or ident["batch"]
    return dict(
        party_name=party, party_id=party_ids.get(party) if party else None,
        challan_no=r.get("challan") or None, mother_coil=r.get("mother_coil") or None,
        batch_no=batch or None, batch_norm=norm(batch) or None, recv_date=r.get("recv_date"),
        grade=r.get("grade") or None, thick=numeric("thick"), width=numeric("width"),
        length=r.get("length") or None, finish=r.get("finish") or None, edge=r.get("edge") or None,
        nos=numeric("nos"), net_wt=to_num(r.get("net_wt")), dispatched=to_num(r.get("dispatched")),
        avail_rm=to_num(r.get("avail_rm")), wip=to_num(r.get("wip")), avail_fg=to_num(r.get("avail_fg")),
        scrap=to_num(r.get("scrap")), scrap_adjust=r.get("scrap_adjust"), bal_scrap=r.get("bal_scrap"),
        location=r.get("location") or None, remarks=r.get("remarks") or None, extra=extra,
    )


def _apply_excel(c, ex, vals, r, f, snapshot, changed, note, status=None):
    deltas = {LEDGER_MAP[k]: round(to_num(vals[k]) - to_num(ex[k]), 3) for k in STATE_COLS}
    if any(abs(v) > TOL for v in deltas.values()):
        c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_net, d_rm, d_wip, d_fg, d_disp, d_scrap, ref, note) "
                  "VALUES (%s,%s,'EXCEL_SYNC',%s,%s,%s,%s,%s,%s,%s,%s)",
                  (ex["id"], ex["customer_code"], deltas["d_net"], deltas["d_rm"], deltas["d_wip"], deltas["d_fg"],
                   deltas["d_disp"], deltas["d_scrap"], f"{f['filename']} row {r['_row']}", note))
    sets = {k: vals[k] for k in STATE_COLS + ("scrap_adjust", "bal_scrap", "remarks")}
    sets.update(source_row=r["_row"], snapshot_date=snapshot, source_file=f["filename"])
    if status:
        sets["status"] = status
    c.execute(f"UPDATE rm_coils SET {', '.join(f'{k}=%s' for k in sets)}, updated_at=now() WHERE id=%s",
              (*sets.values(), ex["id"]))


# =========================================================================== templates & customers
def current_template(c, code: str) -> dict:
    t = c.execute("SELECT * FROM customer_templates WHERE customer_code=%s AND is_current", (code,)).fetchone()
    if not t:
        raise HTTPException(404, f"No RM template detected for customer {code}. Upload its stock workbook first.")
    return t


def _global(c) -> dict:
    raw = db.meta_get(c, "global_rules")
    return json.loads(raw) if raw else {}


def template_view(code: str) -> dict:
    with db.conn() as c:
        t = current_template(c, code)
        cust = c.execute("SELECT * FROM customers WHERE code=%s", (code,)).fetchone()
        versions = c.execute("SELECT version, source_file, snapshot_date, detected_at, is_current FROM customer_templates "
                             "WHERE customer_code=%s ORDER BY version DESC", (code,)).fetchall()
        parties = []
        if cust["has_parties"]:
            parties = c.execute(
                "SELECT p.id, p.name, p.prefix, s.last_num, s.pad, "
                "  (SELECT count(*) FROM rm_coils r WHERE r.party_id=p.id AND r.status<>'reversed') AS coils, "
                "  (SELECT max(recv_date) FROM rm_coils r WHERE r.party_id=p.id AND r.status<>'reversed') AS last_recv, "
                "  (SELECT coalesce(sum(avail_rm+wip+avail_fg),0) FROM rm_coils r WHERE r.party_id=p.id AND r.status<>'reversed') AS stock "
                "FROM parties p LEFT JOIN coil_sequences s ON s.prefix=p.prefix WHERE p.customer_code=%s "
                "ORDER BY last_recv DESC NULLS LAST, p.name", (code,)).fetchall()
        g = _global(c)
        wb = workbook_info(c, code, (t or {}).get("sheet"))
    return dict(customer=jsonable(cust), template=jsonable(t), versions=[jsonable(v) for v in versions],
                parties=[jsonable(p) for p in parties], global_rules=g, workbook=wb)


def workbook_info(c, code: str, sheet: str | None = None) -> dict | None:
    """The customer's live workbook (latest snapshot) and how many app entries are written into it."""
    f = _target_workbook(code)
    if not f:
        return None
    n = c.execute("SELECT count(*) AS n FROM rm_coils WHERE customer_code=%s AND source='entry' AND status='active'",
                  (code,)).fetchone()["n"]
    m = _live_manifest().get(code) or {}
    return _excel_meta(f, sheet or "", None, app_rows=n, modified=m.get("last_write") or m.get("created_at"),
                       live=bool(m), url=f"/api/rm/customers/{code}/workbook")


def workbook_file(code: str):
    with _live_lock(code):                       # never hand out a half-written file
        with db.tx() as c:
            lw = live_workbook(c, code)
        if not lw:
            raise HTTPException(404, f"No workbook uploaded for {code}")
        data = lw["path"].read_bytes()
    return lw["file"]["filename"], data


def ensure_live_workbooks() -> dict:
    """Create / refresh the live copy of every customer workbook (startup and after uploads)."""
    out = {}
    for code in [r["code"] for r in db.all_("SELECT code FROM customers WHERE active")]:
        try:
            with _live_lock(code):
                with db.tx() as c:
                    if not c.execute("SELECT 1 FROM customer_templates WHERE customer_code=%s AND is_current",
                                     (code,)).fetchone():
                        continue
                    lw = live_workbook(c, code)
            out[code] = lw["meta"]["path"] if lw else None
        except Exception as exc:  # noqa: BLE001
            log.exception("live workbook for %s failed", code)
            out[code] = f"error: {exc}"
    return out


def customers_overview() -> list[dict]:
    with db.conn() as c:
        rows = c.execute(
            "SELECT cu.code, cu.name, cu.has_parties, t.version, t.sheet, t.source_file, t.snapshot_date, t.numbering, "
            "  (SELECT count(*) FROM jsonb_array_elements(t.fields) f WHERE f->>'role'='input') AS input_fields, "
            "  st.coils, st.open_coils, st.rm, st.wip, st.fg, st.live_entries, st.live_rm, st.last_recv "
            "FROM customers cu JOIN customer_templates t ON t.customer_code=cu.code AND t.is_current "
            "LEFT JOIN LATERAL (SELECT count(*) AS coils, "
            "  count(*) FILTER (WHERE avail_rm+wip+avail_fg > 0.0005) AS open_coils, "
            "  coalesce(sum(avail_rm),0) AS rm, coalesce(sum(wip),0) AS wip, coalesce(sum(avail_fg),0) AS fg, "
            "  count(*) FILTER (WHERE source='entry' AND status='active') AS live_entries, "
            "  coalesce(sum(avail_rm) FILTER (WHERE source='entry' AND status='active'),0) AS live_rm, "
            "  max(recv_date) AS last_recv "
            "  FROM rm_coils r WHERE r.customer_code=cu.code AND r.status<>'reversed') st ON true "
            "WHERE cu.active ORDER BY st.coils DESC NULLS LAST").fetchall()
        out = []
        for r in rows:
            r = jsonable(r)
            sch = (r.pop("numbering") or {}).get("scheme")
            if sch and not r["has_parties"]:
                nxt = next_number(c, r["code"])
                r["next_coil"] = nxt.get("coil_no")
                r["scheme"] = dict(prefix=sch["prefix"], pad=sch["pad"], style=sch["style"], latest=sch["latest_coil"])
            else:
                r["next_coil"], r["scheme"] = None, None
            out.append(r)
        return out


# =========================================================================== numbering
def _scheme_for(c, code: str, party: str | None, tpl=None) -> tuple[dict | None, dict | None]:
    """(scheme, party_row) for a customer / Market party."""
    tpl = tpl or current_template(c, code)
    numbering = tpl["numbering"]
    if numbering.get("parties") is not None:
        if not party:
            return None, None
        prow = c.execute("SELECT * FROM parties WHERE customer_code=%s AND name=%s", (code, party.strip().upper())).fetchone()
        sch = (numbering["parties"] or {}).get(party.strip().upper())
        if prow and prow["prefix"] and not sch:
            seq = c.execute("SELECT * FROM coil_sequences WHERE prefix=%s", (prow["prefix"],)).fetchone()
            if seq:
                sch = dict(prefix=seq["prefix"], pad=seq["pad"], style=seq["style"], batch_share=0.8,
                           uses_sub_letters=False, last_num=seq["last_num"], latest_coil=None, examples=[])
        return sch, prow
    return numbering.get("scheme"), None


def _taken_prefixes(c) -> set[str]:
    return {r["prefix"] for r in c.execute("SELECT prefix FROM coil_sequences UNION SELECT DISTINCT prefix FROM rm_coils "
                                           "WHERE prefix IS NOT NULL").fetchall()}


def next_number(c, code: str, party: str | None = None, batch: str | None = None, sub: str | None = None,
                new_prefix: str | None = None, lock: bool = False) -> dict:
    tpl = current_template(c, code)
    scheme, prow = _scheme_for(c, code, party, tpl)
    numbering = tpl["numbering"]
    out = dict(customer=code, party=party.strip().upper() if party else None)
    if numbering.get("parties") is not None and not party:
        return dict(out, need_party=True, message="Select the J/W customer to get its coil series.")
    if not scheme:
        taken = _taken_prefixes(c)
        if not new_prefix:
            return dict(out, need_prefix=True, suggested_prefix=suggest_prefix(party or code, taken),
                        message=f"{party or code} has no Navnidhi coil series yet — assign a prefix.")
        pre = new_prefix.strip().upper()
        if not re.fullmatch(r"[A-Z]{1,8}", pre):
            return dict(out, need_prefix=True, error="Prefix must be 1–8 letters", suggested_prefix=suggest_prefix(party or code, taken))
        if pre in taken:
            return dict(out, need_prefix=True, error=f"Prefix {pre} is already used by another series",
                        suggested_prefix=suggest_prefix(party or code, taken))
        scheme = dict(prefix=pre, pad=2, style="lead", batch_share=1.0, uses_sub_letters=False, last_num=0,
                      latest_coil=None, examples=[], new=True)
    q = "SELECT * FROM coil_sequences WHERE prefix=%s" + (" FOR UPDATE" if lock else "")
    seq = c.execute(q, (scheme["prefix"],)).fetchone()
    db_max = c.execute("SELECT max(seq_num) AS m FROM rm_coils WHERE prefix=%s AND status<>'reversed'",
                       (scheme["prefix"],)).fetchone()["m"] or 0
    last = max(seq["last_num"] if seq else 0, db_max, scheme.get("last_num") or 0)
    num = last + 1
    if sub:
        num = last          # continue the latest lot with a sub-coil letter (M-074-B)
    append_batch = (not numbering.get("separate_batch_column")) and (scheme.get("batch_share") or 0) >= 0.5
    coil = compose(scheme["prefix"], num, scheme["pad"], scheme["style"], batch if append_batch else None,
                   sub.upper() if sub else None)
    last_row = c.execute("SELECT coil_no, recv_date FROM rm_coils WHERE prefix=%s AND seq_num=%s AND status<>'reversed' "
                         "ORDER BY id DESC LIMIT 1", (scheme["prefix"], last)).fetchone()
    return dict(out, coil_no=coil, prefix=scheme["prefix"], num=num, pad=scheme["pad"], style=scheme["style"],
                append_batch=append_batch, batch_share=scheme.get("batch_share"),
                uses_sub_letters=scheme.get("uses_sub_letters", False), new_series=bool(scheme.get("new")),
                last=dict(num=last, coil=last_row["coil_no"] if last_row else scheme.get("latest_coil"),
                          date=last_row["recv_date"].isoformat() if last_row and last_row["recv_date"] else None),
                examples=scheme.get("examples", []),
                basis=f"Next in the {scheme['prefix']} series after {last_row['coil_no'] if last_row else (scheme.get('latest_coil') or 'start')}"
                      + ((" · mill batch appended (customer practice)" if batch else
                         f" · {round((scheme.get('batch_share') or 0) * 100)}% of coils carry the mill batch — enter it to append")
                        if append_batch else ""))


# =========================================================================== validation
def _clean(payload: dict) -> dict:
    v = {}
    for k, x in (payload.get("values") or {}).items():
        if isinstance(x, str):
            x = re.sub(r"\s+", " ", x.strip())
            if k in UPPER_FIELDS or k.startswith("x_"):
                x = x.upper()
        v[k] = x
    return v


def validate(c, payload: dict, exclude_id: int | None = None) -> dict:
    code = (payload.get("customer") or "").strip().upper()
    errors: dict[str, str] = {}
    warnings: list[dict] = []
    if not code:
        return dict(ok=False, errors={"customer": "Select a customer"}, warnings=[], derived={}, coil=None, summary=None)
    tpl = current_template(c, code)
    g = _global(c)
    fields = {f["key"]: f for f in tpl["fields"]}
    inputs = [f for f in tpl["fields"] if f["role"] == "input"]
    v = _clean(payload)

    def warn(field, msg, code_, ack=False):
        warnings.append(dict(field=field, message=msg, code=code_, ack=ack))

    # ---------- generic required / type checks driven by the template
    for f in inputs:
        k = f["key"]
        if k in ("coil_no",):
            continue
        val = v.get(k)
        empty = val in (None, "")
        if f["required"] and empty and k != "nos":
            errors[k] = f"{f['header']} is required for {code} (filled in {f['fill_recent'] * 100:.0f}% of recent rows)"
            continue
        if empty:
            continue
        if f["kind"] == "number" and not is_num(val):
            errors[k] = f"{f['header']} must be a number"
    # ---------- date
    rd = None
    if v.get("recv_date"):
        try:
            rd = date.fromisoformat(str(v["recv_date"])[:10])
        except ValueError:
            errors["recv_date"] = "Invalid date"
    if rd:
        today = date.today()
        if rd > today:
            errors["recv_date"] = "Receipt date cannot be in the future"
        elif (today - rd).days > 45:
            warn("recv_date", f"Receipt date is {(today - rd).days} days old — back-dated entry", "old_date", ack=True)
    # ---------- party (Market)
    party = v.get("party") or None
    prow = None
    if tpl["numbering"].get("parties") is not None:
        if party:
            prow = c.execute("SELECT * FROM parties WHERE customer_code=%s AND name=%s", (code, party)).fetchone()
            if not prow:
                warn("party", f"New J/W customer '{party}' will be created", "new_party", ack=True)
    # ---------- numeric sanity against the customer's own history
    def num(k):
        return float(v[k]) if is_num(v.get(k)) else None
    thick, width, w = num("thick"), num("width"), num("net_wt")
    for k, val, hard in (("thick", thick, 50), ("width", width, 3000)):
        if val is None or k in errors or k not in fields:
            continue
        if val <= 0 or val > hard:
            errors[k] = f"{fields[k]['header']} must be between 0 and {hard} mm"
            continue
        st = fields[k].get("stats")
        if st and not (st["min"] <= val <= st["max"]):
            warn(k, f"{val:g} mm is outside {code}'s received range {st['min']:g}–{st['max']:g} mm", f"{k}_range")
    if "net_wt" not in errors:
        if w is None:
            errors["net_wt"] = "Net weight is required"
        elif w <= 0:
            errors["net_wt"] = "Net weight must be greater than 0"
        elif round(w, 3) != w:
            errors["net_wt"] = "Use at most 3 decimals (MT)"
        else:
            st = fields["net_wt"].get("stats")
            if st and w > st["max"] * 1.5:
                warn("net_wt", f"{w:.3f} MT is far above {code}'s largest coil ({st['max']:.3f} MT) — check the unit (MT, not kg)",
                     "weight_high", ack=True)
            elif st and not (st["p01"] <= w <= st["p99"]):
                warn("net_wt", f"{w:.3f} MT is unusual for {code} (typical {st['p01']:.3f}–{st['p99']:.3f} MT)", "weight_unusual")
    length = (v.get("length") or "").upper() if isinstance(v.get("length"), str) else v.get("length")
    if length not in (None, "") and str(length).upper() != "COIL" and not is_num(length):
        errors["length"] = "Length must be COIL or a sheet length in mm"
    nos = num("nos")
    if "nos" in fields and v.get("nos") not in (None, "") and (nos is None or nos <= 0):
        errors["nos"] = "Quantity must be a positive number"
    # ---------- option fields: new values are allowed but flagged
    for k in ("grade", "finish", "edge", "location"):
        f = fields.get(k)
        val = v.get(k)
        if f and val and f.get("options") and val not in {o["value"] for o in f["options"]}:
            warn(k, f"'{val}' has not been used for {code} before", f"new_{k}")
    # ---------- challan format consistency
    ch = fields.get("challan")
    if ch and v.get("challan") and ch.get("shape"):
        shape = re.sub(r"\d", "9", re.sub(r"[A-Za-z]", "A", v["challan"]))
        if shape != ch["shape"] and len(ch.get("recent", [])) >= 3:
            warn("challan", f"Challan format differs from recent {code} challans (e.g. {ch['recent'][0]})", "challan_shape")
    # ---------- batch / coil number
    batch = clean_batch(v.get("batch_no"))
    if batch and not batch_valid(batch):
        errors["batch_no"] = "Batch no.: letters, digits and - / ( ) . only (max 48)"
    mode = payload.get("coil_mode", "auto")
    coil = None
    nx = None
    if mode == "auto":
        nx = next_number(c, code, party, batch, v.get("sub_letter") or None, payload.get("new_prefix"))
        if nx.get("need_party"):
            errors.setdefault("party", "Select the J/W customer")
        elif nx.get("need_prefix"):
            errors["new_prefix"] = nx.get("error") or f"Assign a coil prefix for {party} (suggested {nx['suggested_prefix']})"
        else:
            coil = nx["coil_no"]
    else:
        coil = re.sub(r"\s+", " ", (v.get("coil_no") or "").strip().upper())
        if not coil:
            errors["coil_no"] = "Enter the coil number"
        elif len(coil) > 64 or not re.fullmatch(r"[A-Z0-9][A-Z0-9 ./()\-]*", coil):
            errors["coil_no"] = "Coil no.: letters, digits and - / ( ) . only (max 64)"
            coil = None
    ident = identity(coil) if coil else None
    if ident:
        if not ident["serial_key"]:
            warn("coil_no", "Coil number has no Navnidhi PREFIX-NUMBER serial", "no_serial", ack=True)
        scheme, _ = _scheme_for(c, code, party, tpl)
        if mode != "auto" and scheme and ident["prefix"] and ident["prefix"] != scheme["prefix"]:
            warn("coil_no", f"{code}{' / ' + party if party else ''} coils use the {scheme['prefix']}- series", "prefix_mismatch", ack=True)
        dup = c.execute("SELECT id, customer_code, coil_no, recv_date, source FROM rm_coils WHERE status<>'reversed' AND NOT legacy_dup "
                        "AND (coil_norm=%s OR (customer_code=%s AND serial_key=%s)) AND id IS DISTINCT FROM %s LIMIT 1",
                        (ident["coil_norm"], code, ident["serial_key"], exclude_id)).fetchone()
        if dup:
            errors["coil_no"] = (f"{dup['coil_no']} already exists ({dup['customer_code']}, received "
                                 f"{dup['recv_date']:%d.%m.%Y})" if dup["recv_date"] else f"{dup['coil_no']} already exists")
        if mode != "auto" and scheme and ident["prefix"] == scheme["prefix"]:
            nxt = next_number(c, code, party)
            if nxt.get("num") and ident["seq_num"] and ident["seq_num"] > nxt["num"]:
                warn("coil_no", f"Skips the series: next expected {scheme['prefix']}-{str(nxt['num']).zfill(scheme['pad'])}", "seq_gap", ack=True)
    bnorm = norm(batch or (ident or {}).get("batch") or "")
    if len(bnorm) >= 6:
        same = c.execute("SELECT coil_no, customer_code, recv_date FROM rm_coils WHERE batch_norm=%s AND status<>'reversed' "
                         "AND id IS DISTINCT FROM %s ORDER BY recv_date DESC NULLS LAST LIMIT 1", (bnorm, exclude_id)).fetchone()
        if same:
            warn("batch_no", f"Mill batch already received as {same['coil_no']} ({same['customer_code']}"
                             f"{', ' + format(same['recv_date'], '%d.%m.%Y') if same['recv_date'] else ''}) — possible double entry",
                 "batch_dup", ack=True)
    # ---------- theoretical weight (formula found in the workbooks) for sheet entries
    theo = None
    tw = g.get("theoretical_weight")
    if tw and thick and width and is_num(length) and nos:
        theo = round(evaluate(tw["expr"], dict(thick=thick, width=width, length=float(length), nos=nos)), 3)
        if w and theo and abs(w - theo) / theo > 0.10:
            warn("net_wt", f"Theoretical weight is {theo:.3f} MT ({tw['source']} formula) — entered {w:.3f} MT", "theo_diff")
    # ---------- derived values from the customer's own formulas
    derived = _derive(tpl, g, w or 0.0, rd)
    derived["theoretical_wt"] = theo
    summary = _summary(c, code, prow, w or 0.0, exclude_id) if not errors or w else None
    acks = set(payload.get("ack") or [])
    pending_ack = [x["code"] for x in warnings if x["ack"] and x["code"] not in acks]
    return dict(ok=not errors, errors=errors, warnings=warnings, pending_ack=pending_ack, derived=derived,
                coil=dict(coil_no=coil, **{k: ident[k] for k in ("serial_key", "prefix", "seq_num", "batch")}) if ident else None,
                next=nx, summary=summary, values=v, batch=batch)


def _derive(tpl, g, w, rd) -> dict:
    fx = tpl["formulas"]
    base = dict(net_wt=w, dispatched=0.0, wip=0.0, avail_fg=0.0, scrap_adjust=0.0, ilp_wt=0.0)
    base["avail_rm"] = w                                  # receipt rule measured from the sheets
    base["scrap"] = round(evaluate(fx["scrap"]["expr"], base), 3) if "scrap" in fx else round(w - w, 3)
    out = dict(avail_rm=_r3(base["avail_rm"]), dispatched=0.0, wip=0.0, avail_fg=0.0, scrap=_r3(base["scrap"]),
               aging=(date.today() - rd).days if rd else None,
               receipt_rule=dict(rule=tpl["rules"]["receipt"]["rule"], customer=tpl["rules"]["receipt"],
                                 all_files=g.get("receipt")),
               formulas=[])
    if "bal_scrap" in fx:
        base["bal_scrap"] = evaluate(fx["bal_scrap"]["expr"], base)
        out["bal_scrap"] = _r3(base["bal_scrap"])
    for k in ("scrap", "bal_scrap", "aging"):
        if k in fx:
            out["formulas"].append(dict(key=k, header=fx[k]["header"], column=fx[k]["column"], display=fx[k]["display"],
                                        excel=fx[k]["excel"], rows=fx[k]["rows"]))
    out["identity"] = tpl["rules"]["identity"]
    return out


def _summary(c, code, prow, w, exclude_id) -> dict:
    s = c.execute("SELECT count(*) FILTER (WHERE avail_rm+wip+avail_fg > 0.0005) AS open_coils, "
                  "coalesce(sum(avail_rm),0) AS rm, coalesce(sum(wip),0) AS wip, coalesce(sum(avail_fg),0) AS fg, "
                  "coalesce(sum(CASE WHEN id=%s THEN net_wt ELSE 0 END),0) AS self_net "
                  "FROM rm_coils WHERE customer_code=%s AND status<>'reversed'", (exclude_id, code)).fetchone()
    rm_before = float(s["rm"]) - float(s["self_net"])
    out = dict(customer=code, rm_before=_r3(rm_before + (float(s["self_net"]) if exclude_id else 0)), rm_after=_r3(rm_before + w),
               stock_before=_r3(float(s["rm"]) + float(s["wip"]) + float(s["fg"])),
               stock_after=_r3(rm_before + w + float(s["wip"]) + float(s["fg"])),
               open_coils_before=s["open_coils"], open_coils_after=s["open_coils"] + (0 if exclude_id else 1),
               movement="ADJUST" if exclude_id else "RECEIPT")
    if prow:
        p = c.execute("SELECT coalesce(sum(avail_rm),0) AS rm FROM rm_coils WHERE party_id=%s AND status<>'reversed' "
                      "AND id IS DISTINCT FROM %s", (prow["id"], exclude_id)).fetchone()
        out["party"] = dict(name=prow["name"], rm_before=_r3(p["rm"]), rm_after=_r3(float(p["rm"]) + w))
    return out


# =========================================================================== create / update / reverse
def _detail_row(c, cid: int) -> dict:
    r = c.execute("SELECT r.*, cu.name AS customer_name, u1.username AS created_by_name, u2.username AS updated_by_name, "
                  "u3.username AS reversed_by_name FROM rm_coils r JOIN customers cu ON cu.code=r.customer_code "
                  "LEFT JOIN users u1 ON u1.id=r.created_by LEFT JOIN users u2 ON u2.id=r.updated_by "
                  "LEFT JOIN users u3 ON u3.id=r.reversed_by WHERE r.id=%s", (cid,)).fetchone()
    if not r:
        raise HTTPException(404, "RM entry not found")
    return r


# =========================================================================== Excel write-back
def _target_workbook(code: str) -> dict | None:
    """The customer's workbook in the latest snapshot — new entries are appended to its RM sheet."""
    snap = latest_snapshot()
    for f in (store.files_for_date(snap) if snap else []):
        if f["kind"] == "customer" and f["customer_code"] == code:
            return f
    return None


def _excel_meta(f: dict, sheet: str, row: int | None, **kw) -> dict:
    code = f.get("customer_code")
    return dict(file_id=f["id"], filename=f["filename"], sheet=(sheet or "").strip(), row=row,
                path=f"rm_workbooks/{code}/{f['filename']}",
                download=f"/api/rm/customers/{code}/workbook", **kw)


def _live_dir():
    from .. import workspace
    return workspace.data_dir() / "rm_workbooks"


def _live_manifest() -> dict:
    p = _live_dir() / "manifest.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_live_manifest(m: dict):
    d = _live_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / ".manifest.json.tmp"
    tmp.write_text(json.dumps(m, indent=2, default=str), encoding="utf-8")
    os.replace(tmp, d / "manifest.json")
    # Live workbooks (and any Excel-editor write-backs) live on local disk: schedule a debounced copy to Postgres.
    try:
        from .. import persist, workspace
        sess = workspace.current()
        if sess:
            persist.schedule_sync(sess["id"], delay=6.0)
    except Exception:  # noqa: BLE001
        pass


def _live_lock(code: str) -> threading.Lock:
    return wbk.file_lock(_live_dir() / code)


def _db_values(r: dict) -> dict:
    """RM register row -> template field values (inverse of create)."""
    extra = dict(r.get("extra") or {})
    extra.pop("sub_letter", None)
    num = lambda x: float(x) if x is not None else None  # noqa: E731
    return dict(extra, recv_date=r["recv_date"].isoformat() if r.get("recv_date") else None, challan=r.get("challan_no"),
                mother_coil=r.get("mother_coil"), grade=r.get("grade"), thick=num(r.get("thick")), width=num(r.get("width")),
                length=r.get("length"), finish=r.get("finish"), edge=r.get("edge"), nos=num(r.get("nos")),
                net_wt=num(r.get("net_wt")), location=r.get("location"), remarks=r.get("remarks"),
                party=r.get("party_name"), batch_no=r.get("batch_no"))


def _db_derived(r: dict) -> dict:
    return dict(avail_rm=float(r["avail_rm"]), scrap=float(r["scrap"]),
                bal_scrap=float(r["bal_scrap"]) if r.get("bal_scrap") is not None else None)


def live_workbook(c, code: str, tpl: dict | None = None, skip_ids=()) -> dict | None:
    """The customer's live workbook: backend/data/rm_workbooks/<CODE>/<original file name>.

    It is an exact copy of the latest uploaded workbook plus every RM entry saved in the app. When a newer
    workbook is uploaded the copy is re-created from it and the app entries not yet in it are re-applied.
    Caller must hold ``_live_lock(code)``.
    """
    f = _target_workbook(code)
    if not f:
        return None
    folder = _live_dir() / code
    path = folder / f["filename"]
    man = _live_manifest()
    m = man.get(code)
    if m and m.get("source_id") == f["id"] and path.exists():
        return dict(file=f, path=path, meta=m)
    # (re)create from the uploaded workbook
    tpl = tpl or current_template(c, code)
    folder.mkdir(parents=True, exist_ok=True)
    if m and m.get("file") and (folder / m["file"]).exists() and m["file"] != f["filename"]:
        arch = folder / "previous"
        arch.mkdir(exist_ok=True)
        os.replace(folder / m["file"], arch / f"{datetime.now():%Y%m%d-%H%M%S} {m['file']}")
    tmp = folder / f".{f['filename']}.seed"
    shutil.copyfile(store.original_path(f), tmp)
    rows = c.execute("SELECT * FROM rm_coils WHERE customer_code=%s AND source='entry' AND status='active' "
                     "ORDER BY id", (code,)).fetchall()
    rows = [r for r in rows if r["id"] not in skip_ids]
    reapplied = 0
    from . import processing as proc
    plans = proc.has_posted_plans(c, code)
    if rows or plans:
        book = wbk.SheetBook(tmp, tpl["sheet"])
        col = _coil_col(tpl)
        start = int(tpl.get("header_row") or 1) + 1
        for r in rows:
            n = book.find_row(col, r["coil_no"], start=start)
            if not n:
                n = book.append(wbk.row_cells(tpl, _db_values(r), _db_derived(r), r["coil_no"],
                                              wbk.style_kinds(book, book.last_data_row())))
                reapplied += 1
            c.execute("UPDATE rm_coils SET wb_file=%s, wb_row=%s WHERE id=%s", (f["id"], n, r["id"]))
        if plans:                       # posted work orders the new workbook does not carry yet
            reapplied += proc.reapply_rm_plans(c, code, tpl, book, f)
        book.save()
    os.replace(tmp, path)
    m = dict(customer=code, file=f["filename"], path=str(path.relative_to(_live_dir().parent.parent)),
             source_id=f["id"], source_file=f["filename"], snapshot=f["date"],
             created_at=datetime.now().isoformat(timespec="seconds"), reapplied=reapplied,
             last_write=None, writes=0)
    man[code] = m
    _save_live_manifest(man)
    log.info("live workbook for %s created from %s (%d app entries re-applied)", code, f["filename"], reapplied)
    return dict(file=f, path=path, meta=m)


def _touch_live(code: str, action: str, row: int | None):
    man = _live_manifest()
    if code in man:
        man[code].update(last_write=datetime.now().isoformat(timespec="seconds"), last_action=f"{action} row {row}",
                         writes=int(man[code].get("writes") or 0) + 1)
        _save_live_manifest(man)


class _WriteBack:
    """Workbook edits made inside a DB transaction: saved as the last step, restored if the commit fails."""

    def __init__(self):
        self.books, self.locks, self.touch = [], [], []

    def open(self, c, code: str, tpl: dict, skip_ids=()) -> tuple[dict, wbk.SheetBook] | tuple[None, None]:
        lock = _live_lock(code)
        if lock not in self.locks:
            lock.acquire()
            self.locks.append(lock)
        c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("wb:" + code,))
        lw = live_workbook(c, code, tpl, skip_ids=skip_ids)
        if not lw:
            return None, None
        book = wbk.SheetBook(lw["path"], tpl["sheet"])
        self.books.append(book)
        return lw, book

    def save(self):
        for b in self.books:
            b.save()
        for code, action, row in self.touch:
            _touch_live(code, action, row)

    def rollback(self):
        for b in self.books:
            try:
                b.restore()
            except Exception:  # noqa: BLE001
                log.exception("could not restore %s", b.path)

    def release(self):
        while self.locks:
            self.locks.pop().release()


def _entry_values(v: dict, row: dict) -> dict:
    return dict(v, batch_no=row.get("batch_no"), party=row.get("party_name"), length=row.get("length"),
                recv_date=row["recv_date"].isoformat() if hasattr(row.get("recv_date"), "isoformat") else row.get("recv_date"))


def _coil_col(tpl: dict) -> str:
    return next(f["column"] for f in tpl["fields"] if f["key"] == "coil_no")


def _locate(book: wbk.SheetBook, tpl: dict, coil_no: str, hint: int | None) -> int | None:
    col = _coil_col(tpl)
    if hint and (book.text_at(col, hint) or "").strip().upper() == coil_no.strip().upper():
        return hint
    return book.find_row(col, coil_no, start=int(tpl.get("header_row") or 1) + 1)


def _wb_append(c, wb: _WriteBack, code: str, tpl: dict, row: dict, values: dict, derived: dict) -> dict:
    try:
        lw, book = wb.open(c, code, tpl, skip_ids={row["id"]})
        if not book:
            return dict(written=False, reason="No workbook uploaded for this customer")
        f = lw["file"]
        last = book.last_data_row()
        n = book.append(wbk.row_cells(tpl, _entry_values(values, row), derived, row["coil_no"], wbk.style_kinds(book, last)))
    except wbk.WorkbookError as exc:
        raise HTTPException(500, f"Entry not saved — could not write to the {code} workbook: {exc}") from exc
    c.execute("UPDATE rm_coils SET wb_file=%s, wb_row=%s WHERE id=%s", (f["id"], n, row["id"]))
    wb.touch.append((code, "added", n))
    return dict(written=True, action="appended", **_excel_meta(f, tpl["sheet"], n))


def _wb_book_for(c, wb: _WriteBack, cur: dict):
    tpl = current_template(c, cur["customer_code"])
    try:
        lw, book = wb.open(c, cur["customer_code"], tpl)
    except wbk.WorkbookError as exc:
        raise HTTPException(500, f"Could not open the {cur['customer_code']} workbook: {exc}") from exc
    return (lw["file"] if lw else None), tpl, book


def _wb_update(c, wb: _WriteBack, cur: dict, new_row: dict, values: dict, derived: dict) -> dict | None:
    f, tpl, book = _wb_book_for(c, wb, cur)
    if not book:
        return None
    n = _locate(book, tpl, cur["coil_no"], cur.get("wb_row"))
    cells = wbk.row_cells(tpl, _entry_values(values, new_row), derived, new_row["coil_no"],
                          wbk.style_kinds(book, n or book.last_data_row()))
    if n:
        book.update(n, cells)
        action = "updated"
    else:                                   # row was removed by hand — put it back
        n = book.append(cells)
        action = "re-added"
    c.execute("UPDATE rm_coils SET wb_file=%s, wb_row=%s WHERE id=%s", (f["id"], n, cur["id"]))
    wb.touch.append((cur["customer_code"], action, n))
    return dict(written=True, action=action, **_excel_meta(f, tpl["sheet"], n))


def _wb_delete(c, wb: _WriteBack, cur: dict) -> dict | None:
    f, tpl, book = _wb_book_for(c, wb, cur)
    if not book:
        return None
    n = _locate(book, tpl, cur["coil_no"], cur.get("wb_row"))
    if n:
        book.delete(n)
        c.execute("UPDATE rm_coils SET wb_row=wb_row-1 WHERE wb_file=%s AND wb_row>%s", (f["id"], n))
        wb.touch.append((cur["customer_code"], "deleted", n))
    c.execute("UPDATE rm_coils SET wb_row=NULL WHERE id=%s", (cur["id"],))
    return dict(written=bool(n), action="deleted" if n else "not found", **_excel_meta(f, tpl["sheet"], n))


def create(payload: dict, user: dict, idem_key: str | None) -> dict:
    wb = _WriteBack()
    try:
        return _create(payload, user, idem_key, wb)
    except BaseException:
        wb.rollback()
        raise
    finally:
        wb.release()


def _create(payload: dict, user: dict, idem_key: str | None, wb: _WriteBack) -> dict:
    try:
        with db.tx() as c:
            if idem_key:
                hit = c.execute("SELECT coil_id FROM idempotency WHERE key=%s", (idem_key,)).fetchone()
                if hit:
                    return dict(entry=jsonable(_detail_row(c, hit["coil_id"])), replay=True)
            code = (payload.get("customer") or "").strip().upper()
            tpl = current_template(c, code)
            v0 = _clean(payload)
            # lock the series row so concurrent entries can never get the same number
            scheme, _ = _scheme_for(c, code, v0.get("party"), tpl)
            if scheme:
                c.execute("SELECT 1 FROM coil_sequences WHERE prefix=%s FOR UPDATE", (scheme["prefix"],))
            res = validate(c, payload)
            if res["errors"]:
                raise HTTPException(422, dict(message="Fix the highlighted fields", errors=res["errors"]))
            if res["pending_ack"]:
                raise HTTPException(409, dict(message="Review and confirm the warnings", warnings=res["warnings"],
                                              pending_ack=res["pending_ack"]))
            v = res["values"]
            ident = identity(res["coil"]["coil_no"])
            party = v.get("party") or None
            party_id = None
            if tpl["numbering"].get("parties") is not None and party:
                pr = c.execute("SELECT * FROM parties WHERE customer_code=%s AND name=%s", (code, party)).fetchone()
                if not pr:
                    pr = c.execute("INSERT INTO parties(customer_code, name, prefix) VALUES (%s,%s,%s) RETURNING *",
                                   (code, party, (payload.get("new_prefix") or "").upper() or ident["prefix"])).fetchone()
                    audit(c, user, "party_create", "party", pr["id"], code, after=dict(name=party, prefix=pr["prefix"]))
                elif not pr["prefix"] and ident["prefix"]:
                    c.execute("UPDATE parties SET prefix=%s WHERE id=%s", (ident["prefix"], pr["id"]))
                party_id = pr["id"]
            if ident["prefix"] and ident["seq_num"] is not None:
                nx = res.get("next") or {}
                c.execute("INSERT INTO coil_sequences(prefix, customer_code, party_id, pad, style, last_num) VALUES (%s,%s,%s,%s,%s,%s) "
                          "ON CONFLICT (prefix) DO UPDATE SET last_num=GREATEST(coil_sequences.last_num, excluded.last_num), updated_at=now()",
                          (ident["prefix"], code, party_id, nx.get("pad", 2), nx.get("style", "lead"), ident["seq_num"]))
            d = res["derived"]
            extra = {k: v[k] for k in v if k.startswith("x_") and v[k] not in (None, "")}
            if v.get("sub_letter"):
                extra["sub_letter"] = v["sub_letter"]
            batch = res["batch"] or ident["batch"]
            cols = dict(
                customer_code=code, party_id=party_id, party_name=party, coil_no=ident_display(res["coil"]["coil_no"]),
                coil_norm=ident["coil_norm"], serial_key=ident["serial_key"], prefix=ident["prefix"], seq_num=ident["seq_num"],
                batch_no=batch or None, batch_norm=norm(batch) or None, mother_coil=v.get("mother_coil") or None,
                challan_no=v.get("challan") or None, recv_date=v["recv_date"], grade=v.get("grade") or None,
                thick=_f(v.get("thick")), width=_f(v.get("width")), length=str(v.get("length") or "").upper() or None,
                finish=v.get("finish") or None, edge=v.get("edge") or None, nos=_f(v.get("nos")),
                net_wt=float(v["net_wt"]), dispatched=0, avail_rm=d["avail_rm"], wip=0, avail_fg=0, scrap=d["scrap"],
                scrap_adjust=None, bal_scrap=d.get("bal_scrap"), location=v.get("location") or None,
                remarks=v.get("remarks") or None, extra=Jsonb(extra), source="entry", status="active",
                created_by=user["id"], updated_by=user["id"])
            row = c.execute(f"INSERT INTO rm_coils({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING *",
                            list(cols.values())).fetchone()
            c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_net, d_rm, d_scrap, ref, note, created_by) "
                      "VALUES (%s,%s,'RECEIPT',%s,%s,%s,%s,%s,%s)",
                      (row["id"], code, row["net_wt"], row["avail_rm"], row["scrap"], row["challan_no"],
                       "RM inward entry", user["id"]))
            excel = _wb_append(c, wb, code, tpl, row, v, d)
            audit(c, user, "create", "rm_coil", row["id"], code, after=row, excel=excel,
                  reason=f"acknowledged: {', '.join(payload.get('ack') or [])}" if payload.get("ack") else None)
            if idem_key:
                c.execute("INSERT INTO idempotency(key, coil_id) VALUES (%s,%s)", (idem_key, row["id"]))
            bump_live(c)
            out = dict(entry=jsonable(_detail_row(c, row["id"])), warnings=res["warnings"], summary=res["summary"], excel=excel)
            wb.save()                      # last step inside the transaction; restored if the commit fails
            return out
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(409, dict(message="This coil number was just taken — the next number has been refreshed",
                                      errors={"coil_no": "Coil number already exists"})) from exc


def ident_display(coil: str) -> str:
    return coil.strip().upper()


def _f(x):
    return float(x) if is_num(x) and x != "" else None


EDITABLE = ("recv_date", "party", "challan", "mother_coil", "batch_no", "grade", "thick", "width", "length", "finish",
            "edge", "nos", "net_wt", "location", "remarks")


def update(cid: int, payload: dict, user: dict) -> dict:
    wb = _WriteBack()
    try:
        return _update(cid, payload, user, wb)
    except BaseException:
        wb.rollback()
        raise
    finally:
        wb.release()


def _update(cid: int, payload: dict, user: dict, wb: _WriteBack) -> dict:
    reason = (payload.get("reason") or "").strip()
    if len(reason) < 4:
        raise HTTPException(422, dict(message="Give a reason for the change", errors={"reason": "Reason is required"}))
    with db.tx() as c:
        cur = c.execute("SELECT * FROM rm_coils WHERE id=%s FOR UPDATE", (cid,)).fetchone()
        if not cur:
            raise HTTPException(404, "RM entry not found")
        if cur["source"] != "entry":
            raise HTTPException(400, "This coil comes from the Excel workbook — correct it in the sheet and re-upload")
        if cur["status"] != "active":
            raise HTTPException(400, f"Entry is {cur['status']} and can no longer be edited")
        if int(payload.get("version") or 0) != cur["version"]:
            raise HTTPException(409, dict(message="Someone else changed this entry — reload to see the latest version"))
        # merge: existing values + changes
        base = dict(recv_date=cur["recv_date"].isoformat() if cur["recv_date"] else None, party=cur["party_name"],
                    challan=cur["challan_no"], mother_coil=cur["mother_coil"], batch_no=cur["batch_no"], grade=cur["grade"],
                    thick=_num(cur["thick"]), width=_num(cur["width"]), length=cur["length"], finish=cur["finish"],
                    edge=cur["edge"], nos=_num(cur["nos"]), net_wt=_num(cur["net_wt"]), location=cur["location"],
                    remarks=cur["remarks"])
        base.update({k: x for k, x in (cur["extra"] or {}).items() if k.startswith("x_")})
        changes = {k: x for k, x in (payload.get("values") or {}).items() if k in EDITABLE or k.startswith("x_")}
        merged = dict(base, **changes)
        new_coil = (payload.get("coil_no") or cur["coil_no"]).strip().upper()
        res = validate(c, dict(customer=cur["customer_code"], values=dict(merged, coil_no=new_coil), coil_mode="manual",
                               ack=payload.get("ack")), exclude_id=cid)
        # batch is part of the coil number; re-entering the same batch is not a duplicate of itself
        if res["errors"]:
            raise HTTPException(422, dict(message="Fix the highlighted fields", errors=res["errors"]))
        if res["pending_ack"]:
            raise HTTPException(409, dict(message="Review and confirm the warnings", warnings=res["warnings"],
                                          pending_ack=res["pending_ack"]))
        v = res["values"]
        ident = identity(new_coil)
        upd = dict(recv_date=v.get("recv_date"), party_name=v.get("party") or None, challan_no=v.get("challan") or None,
                   mother_coil=v.get("mother_coil") or None, batch_no=res["batch"] or ident["batch"] or None,
                   grade=v.get("grade") or None, thick=_f(v.get("thick")), width=_f(v.get("width")),
                   length=str(v.get("length") or "").upper() or None, finish=v.get("finish") or None,
                   edge=v.get("edge") or None, nos=_f(v.get("nos")), net_wt=float(v["net_wt"]),
                   location=v.get("location") or None, remarks=v.get("remarks") or None,
                   coil_no=new_coil, coil_norm=ident["coil_norm"], serial_key=ident["serial_key"], prefix=ident["prefix"],
                   seq_num=ident["seq_num"])
        upd["batch_norm"] = norm(upd["batch_no"]) or None
        d = res["derived"]
        upd.update(avail_rm=d["avail_rm"], scrap=d["scrap"], bal_scrap=d.get("bal_scrap"))
        diff = {}
        for k, x in upd.items():
            old = cur[k]
            o = _num(old.isoformat() if isinstance(old, date) else old)
            if (o or None) != (x or None) and not (is_num(o) and is_num(x) and abs(float(o) - float(x)) < 1e-9):
                diff[k] = dict(old=o, new=x)
        if not diff:
            raise HTTPException(400, "No changes to save")
        d_net = round(float(upd["net_wt"]) - float(cur["net_wt"]), 3)
        if abs(d_net) > TOL:
            c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_net, d_rm, ref, note, created_by) "
                      "VALUES (%s,%s,'ADJUST',%s,%s,%s,%s,%s)",
                      (cid, cur["customer_code"], d_net, round(float(upd["avail_rm"]) - float(cur["avail_rm"]), 3),
                       f"v{cur['version'] + 1}", reason, user["id"]))
        if ident["prefix"] and ident["seq_num"] is not None:
            c.execute("UPDATE coil_sequences SET last_num=GREATEST(last_num, %s) WHERE prefix=%s", (ident["seq_num"], ident["prefix"]))
        sets = ", ".join(f"{k}=%s" for k in upd)
        row = c.execute(f"UPDATE rm_coils SET {sets}, version=version+1, updated_by=%s, updated_at=now() WHERE id=%s RETURNING *",
                        (*upd.values(), user["id"], cid)).fetchone()
        excel = _wb_update(c, wb, cur, row, v, d)
        audit(c, user, "update", "rm_coil", cid, cur["customer_code"], before=cur, after=row, diff=diff, reason=reason,
              excel=excel)
        bump_live(c)
        out = dict(entry=jsonable(_detail_row(c, cid)), diff=diff, excel=excel)
        wb.save()
        return out


def reverse(cid: int, reason: str, user: dict) -> dict:
    wb = _WriteBack()
    try:
        return _reverse(cid, reason, user, wb)
    except BaseException:
        wb.rollback()
        raise
    finally:
        wb.release()


def _reverse(cid: int, reason: str, user: dict, wb: _WriteBack) -> dict:
    reason = (reason or "").strip()
    if len(reason) < 4:
        raise HTTPException(422, dict(message="A reason is required to reverse an entry", errors={"reason": "Reason is required"}))
    with db.tx() as c:
        cur = c.execute("SELECT * FROM rm_coils WHERE id=%s FOR UPDATE", (cid,)).fetchone()
        if not cur:
            raise HTTPException(404, "RM entry not found")
        if cur["source"] != "entry":
            raise HTTPException(400, "Excel-ledger coils cannot be reversed here — correct the workbook and re-upload")
        if cur["status"] != "active":
            raise HTTPException(400, f"Entry is already {cur['status']}")
        if float(cur["wip"]) > TOL or float(cur["avail_fg"]) > TOL or float(cur["dispatched"]) > TOL:
            raise HTTPException(400, "Coil has moved beyond RM (WIP / FG / dispatch) and cannot be reversed")
        c.execute("INSERT INTO stock_ledger(coil_id, customer_code, movement, d_net, d_rm, d_wip, d_fg, d_disp, d_scrap, ref, note, created_by) "
                  "VALUES (%s,%s,'REVERSAL',%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                  (cid, cur["customer_code"], -cur["net_wt"], -cur["avail_rm"], -cur["wip"], -cur["avail_fg"],
                   -cur["dispatched"], -cur["scrap"], f"v{cur['version'] + 1}", reason, user["id"]))
        row = c.execute("UPDATE rm_coils SET status='reversed', reversed_by=%s, reversed_at=now(), reversal_reason=%s, "
                        "version=version+1, updated_by=%s, updated_at=now() WHERE id=%s RETURNING *",
                        (user["id"], reason, user["id"], cid)).fetchone()
        if cur["prefix"] and cur["seq_num"] is not None:
            # keep the series gap-free (as in the Excel ledgers) when the latest number is reversed
            c.execute("UPDATE coil_sequences s SET last_num=GREATEST(0, (SELECT coalesce(max(seq_num),0) FROM rm_coils "
                      "WHERE prefix=s.prefix AND status<>'reversed')), updated_at=now() WHERE prefix=%s AND last_num=%s",
                      (cur["prefix"], cur["seq_num"]))
        excel = _wb_delete(c, wb, cur)
        audit(c, user, "reverse", "rm_coil", cid, cur["customer_code"], before=cur, after=row, reason=reason, excel=excel)
        bump_live(c)
        out = dict(entry=jsonable(_detail_row(c, cid)), excel=excel)
        wb.save()
        return out


# =========================================================================== reads
SORTS = {"recv_date": "r.recv_date", "coil_no": "r.coil_no", "net_wt": "r.net_wt", "avail_rm": "r.avail_rm",
         "customer": "r.customer_code", "created_at": "r.created_at", "grade": "r.grade", "thick": "r.thick"}


def list_entries(f: dict) -> dict:
    where, params = ["true"], []
    if f.get("customer"):
        where.append("r.customer_code = %s")
        params.append(f["customer"].upper())
    if f.get("party"):
        where.append("r.party_name = %s")
        params.append(f["party"].upper())
    if f.get("q"):
        q = norm(f["q"])
        ident = identity(f["q"])
        where.append("(r.coil_norm LIKE %s OR r.batch_norm LIKE %s OR upper(coalesce(r.challan_no,'')) LIKE %s"
                     + (" OR r.serial_key = %s" if ident["serial_key"] else "") + ")")
        params += [f"%{q}%", f"%{q}%", f"%{f['q'].upper()}%"] + ([ident["serial_key"]] if ident["serial_key"] else [])
    if f.get("batch"):
        where.append("r.batch_norm LIKE %s")
        params.append(f"%{norm(f['batch'])}%")
    if f.get("grade"):
        where.append("r.grade = ANY(%s)")
        params.append([g.strip().upper() for g in f["grade"].split(",") if g.strip()])
    if f.get("date_from"):
        where.append("r.recv_date >= %s")
        params.append(f["date_from"])
    if f.get("date_to"):
        where.append("r.recv_date <= %s")
        params.append(f["date_to"])
    if f.get("min_avail") not in (None, ""):
        where.append("r.avail_rm >= %s")
        params.append(float(f["min_avail"]))
    if f.get("max_avail") not in (None, ""):
        where.append("r.avail_rm <= %s")
        params.append(float(f["max_avail"]))
    if f.get("source"):
        where.append("r.source = %s")
        params.append(f["source"])
    st = f.get("status") or "current"
    if st == "current":
        where.append("r.status <> 'reversed'")
    elif st != "all":
        where.append("r.status = %s")
        params.append(st)
    stock = f.get("stock")
    if stock == "rm":
        where.append("r.avail_rm > 0.0005")
    elif stock == "open":
        where.append("r.avail_rm + r.wip + r.avail_fg > 0.0005")
    elif stock == "closed":
        where.append("r.avail_rm + r.wip + r.avail_fg <= 0.0005")
    elif stock == "wip":
        where.append("r.wip > 0.0005")
    elif stock == "fg":
        where.append("r.avail_fg > 0.0005")
    w = " AND ".join(where)
    sort = SORTS.get(f.get("sort") or "recv_date", "r.recv_date")
    direction = "ASC" if f.get("dir") == "asc" else "DESC"
    size = max(10, min(int(f.get("size") or 50), 500))
    page = max(1, int(f.get("page") or 1))
    with db.conn() as c:
        tot = c.execute(f"SELECT count(*) AS n, coalesce(sum(net_wt),0) AS net, coalesce(sum(avail_rm),0) AS rm, "
                        f"coalesce(sum(wip),0) AS wip, coalesce(sum(avail_fg),0) AS fg, coalesce(sum(dispatched),0) AS disp, "
                        f"coalesce(sum(scrap),0) AS scrap, count(*) FILTER (WHERE source='entry' AND status='active') AS live "
                        f"FROM rm_coils r WHERE {w}", params).fetchone()
        rows = c.execute(f"SELECT r.id, r.customer_code, r.party_name, r.coil_no, r.batch_no, r.challan_no, r.recv_date, r.grade, "
                         f"r.thick, r.width, r.length, r.finish, r.nos, r.net_wt, r.dispatched, r.avail_rm, r.wip, r.avail_fg, "
                         f"r.scrap, r.location, r.source, r.status, r.version, r.legacy_dup, r.created_at, r.source_row, "
                         f"u.username AS created_by_name FROM rm_coils r LEFT JOIN users u ON u.id=r.created_by "
                         f"WHERE {w} ORDER BY {sort} {direction} NULLS LAST, r.id DESC LIMIT %s OFFSET %s",
                         params + [size, (page - 1) * size]).fetchall()
        grades = c.execute(f"SELECT r.grade AS value, count(*) AS n FROM rm_coils r WHERE {w} AND r.grade IS NOT NULL "
                           f"GROUP BY r.grade ORDER BY n DESC LIMIT 30", params).fetchall()
    today = date.today()
    out = []
    for r in rows:
        r = jsonable(r)
        r["age"] = (today - date.fromisoformat(r["recv_date"])).days if r["recv_date"] else None
        out.append(r)
    return dict(rows=out, page=page, size=size, total=tot["n"],
                totals={k: _r3(tot[k]) for k in ("net", "rm", "wip", "fg", "disp", "scrap")} | dict(live=tot["live"]),
                facets=dict(grades=[jsonable(g) for g in grades]))


def detail(cid: int) -> dict:
    with db.conn() as c:
        r = _detail_row(c, cid)
        ledger = c.execute("SELECT l.*, u.username FROM stock_ledger l LEFT JOIN users u ON u.id=l.created_by "
                           "WHERE coil_id=%s ORDER BY l.id", (cid,)).fetchall()
        aud = c.execute("SELECT id, at, username, action, diff, reason FROM audit_log WHERE entity='rm_coil' AND entity_id=%s "
                        "ORDER BY id", (str(cid),)).fetchall()
        tpl = c.execute("SELECT fields FROM customer_templates WHERE customer_code=%s AND is_current", (r["customer_code"],)).fetchone()
        tpl_sheet = c.execute("SELECT sheet FROM customer_templates WHERE customer_code=%s AND is_current", (r["customer_code"],)).fetchone()
    bal = defaultdict(float)
    for l in ledger:
        for k, col in LEDGER_MAP.items():
            bal[k] += float(l[col])
    eff = {k: 0.0 if r["status"] == "reversed" else float(r[k]) for k in LEDGER_MAP}   # reversed rows carry no stock
    check = {k: dict(ledger=_r3(bal[k]), register=_r3(eff[k]), ok=abs(bal[k] - eff[k]) < 0.001) for k in LEDGER_MAP}
    excel = None
    if r.get("wb_file") and r["source"] == "entry":
        wf = store.get(r["wb_file"])
        if wf:
            excel = _excel_meta(wf, (tpl_sheet or {}).get("sheet") or "", r.get("wb_row") if r["status"] == "active" else None)
    return dict(entry=jsonable(r), excel=excel, ledger=[jsonable(x) for x in ledger], audit=[jsonable(x) for x in aud],
                balance_check=check, fields=tpl["fields"] if tpl else [],
                can=dict(edit=r["source"] == "entry" and r["status"] == "active",
                         reverse=r["source"] == "entry" and r["status"] == "active"))


def autocomplete(q: str, customer: str | None = None, limit: int = 10) -> list[dict]:
    qn = norm(q)
    if len(qn) < 2:
        return []
    ident = identity(q)
    params = [ident["serial_key"] or "", f"{qn}%", f"%{qn}%", f"%{qn}%"]
    cust = ""
    if customer:
        cust = " AND r.customer_code=%s"
        params.append(customer.upper())
    rows = db.all_(
        "SELECT r.id, r.customer_code, r.party_name, r.coil_no, r.batch_no, r.recv_date, r.grade, r.thick, r.width, r.net_wt, "
        "r.avail_rm, r.wip, r.avail_fg, r.status, r.source, "
        " CASE WHEN r.serial_key=%s THEN 0 WHEN r.coil_norm LIKE %s THEN 1 ELSE 2 END AS rank "
        "FROM rm_coils r WHERE (r.coil_norm LIKE %s OR r.batch_norm LIKE %s)" + cust +
        " ORDER BY rank, r.recv_date DESC NULLS LAST LIMIT %s", params + [limit])
    return [jsonable(r) for r in rows]


def suggest(customer: str, field: str, q: str = "", limit: int = 12) -> list[dict]:
    col = FIELD_TO_COL.get(field)
    if not col or col in ("net_wt", "recv_date", "coil_no"):
        return []
    rows = db.all_(f"SELECT {col} AS value, count(*) AS n, max(recv_date) AS last FROM rm_coils WHERE customer_code=%s "
                   f"AND {col} IS NOT NULL AND upper({col}::text) LIKE %s AND status<>'reversed' GROUP BY {col} "
                   f"ORDER BY max(recv_date) DESC NULLS LAST, n DESC LIMIT %s",
                   (customer.upper(), f"%{(q or '').upper()}%", limit))
    return [jsonable(r) for r in rows]


def recent_entries(limit: int = 8, customer: str | None = None) -> list[dict]:
    rows = db.all_("SELECT r.id, r.customer_code, r.party_name, r.coil_no, r.net_wt, r.grade, r.thick, r.width, r.recv_date, "
                   "r.status, r.created_at, u.username FROM rm_coils r LEFT JOIN users u ON u.id=r.created_by "
                   "WHERE r.source='entry'" + (" AND r.customer_code=%s" if customer else "") +
                   " ORDER BY r.id DESC LIMIT %s", ((customer.upper(), limit) if customer else (limit,)))
    return [jsonable(r) for r in rows]


def audit_feed(limit: int = 100, entity: str | None = None) -> list[dict]:
    rows = db.all_("SELECT id, at, username, action, entity, entity_id, customer_code, diff, reason FROM audit_log "
                   + ("WHERE entity=%s " if entity else "") + "ORDER BY id DESC LIMIT %s",
                   ((entity, limit) if entity else (limit,)))
    return [jsonable(r) for r in rows]


def last_entry_defaults(customer: str, party: str | None = None) -> dict | None:
    """Header values of the last entry for 'repeat last' / Save & next."""
    r = db.one("SELECT recv_date, challan_no, grade, thick, width, length, finish, edge, nos, location, party_name "
               "FROM rm_coils WHERE customer_code=%s" + (" AND party_name=%s" if party else "") +
               " AND status<>'reversed' ORDER BY (source='entry') DESC, id DESC LIMIT 1",
               (customer.upper(), party.upper()) if party else (customer.upper(),))
    return jsonable(r)


# =========================================================================== live overlay for the dashboard engine
def live_overlay() -> dict[str, list[dict]]:
    """Active in-app entries not yet present in an Excel snapshot, shaped like parser RM records.

    Extra keys: '_plans' -> work-order effects (register values of planned Excel coils, new processing lines).
    """
    rows = db.all_("SELECT * FROM rm_coils WHERE source='entry' AND status='active' ORDER BY id")
    out: dict = defaultdict(list)
    try:
        from . import processing as proc
        out["_plans"] = proc.overlay()
    except Exception:  # noqa: BLE001
        log.exception("work-order overlay failed")
    try:
        from . import fg as fgm
        out["_fg"] = fgm.overlay()
    except Exception:  # noqa: BLE001
        log.exception("FG / dispatch overlay failed")
    for r in rows:
        out[r["customer_code"]].append(dict(
            row=None, coil=r["coil_no"], mother=r["mother_coil"] or "", sub=(r["party_name"] or "").upper(),
            recv_date=r["recv_date"].isoformat() if r["recv_date"] else None, challan=r["challan_no"] or "",
            grade=r["grade"] or "", thick=f"{float(r['thick']):g}" if r["thick"] is not None else "",
            width=f"{float(r['width']):g}" if r["width"] is not None else "", length=r["length"] or "",
            net=float(r["net_wt"]), disp=float(r["dispatched"]), rm=float(r["avail_rm"]), wip=float(r["wip"]),
            fg=float(r["avail_fg"]), scrap=float(r["scrap"]), remarks=r["remarks"] or "", point=r["location"] or "",
            live=True, entry_id=r["id"]))
    return out
