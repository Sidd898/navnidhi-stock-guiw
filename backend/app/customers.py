"""Customer registry, managed by the admin and stored in PostgreSQL.

`config.CUSTOMERS` started as the built-in list. On start the built-in customers are written to the
`customers` table once (`in_registry`), and from then on the table is the source of truth:
the admin can add, edit, delete and restore customers in the app.

Every module reads `config.CUSTOMERS` at call time, so `refresh()` rewrites that list *in place* and
clears the caches that depend on it — file-name detection, the processing-file matcher, the
snapshot engine, the assistant and the mail classifier all follow immediately.
"""
from __future__ import annotations

import logging
import re
import threading

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from . import config
from .rm import db

log = logging.getLogger("navnidhi.customers")
_DEFAULTS = [dict(c) for c in config.CUSTOMERS]          # the built-in list, kept for seeding
_lock = threading.Lock()
CODE_RX = re.compile(r"[A-Z0-9][A-Z0-9 &._-]{0,29}")


def _entry(r: dict) -> dict:
    e = dict(code=r["code"], name=r["name"], aliases=list(r["aliases"] or []), proc_names=list(r["proc_names"] or []))
    if r["catch_all"]:
        e["catch_all"] = True
    return e


def _seed(c) -> None:
    rows = {r["code"]: r for r in c.execute("SELECT * FROM customers").fetchall()}
    for i, d in enumerate(_DEFAULTS):
        r = rows.get(d["code"])
        if r is not None and r["in_registry"]:
            continue                                     # already managed in the app (possibly deleted)
        if r is None:
            c.execute("INSERT INTO customers(code, name, aliases, proc_names, catch_all, sort_order, in_registry) "
                      "VALUES (%s,%s,%s,%s,%s,%s,true)",
                      (d["code"], d["name"], d.get("aliases", []), d.get("proc_names", []), bool(d.get("catch_all")), i * 10))
        else:
            c.execute("UPDATE customers SET name=%s, aliases=%s, proc_names=%s, catch_all=%s, sort_order=%s, in_registry=true, "
                      "updated_at=now() WHERE code=%s",
                      (d["name"], d.get("aliases", []), d.get("proc_names", []), bool(d.get("catch_all")), i * 10, d["code"]))


def _clear_caches() -> None:
    try:
        from . import engine
        engine._cache.clear()
    except Exception:  # noqa: BLE001
        pass
    try:
        from .mail import classify
        classify._base_aliases.cache_clear()
    except Exception:  # noqa: BLE001
        pass


def refresh() -> list[dict]:
    """Load the registry from the database into config.CUSTOMERS (in place). Falls back to the built-in list."""
    with _lock:
        try:
            with db.tx() as c:
                _seed(c)
                rows = c.execute("SELECT * FROM customers WHERE in_registry AND deleted_at IS NULL AND active "
                                 "ORDER BY catch_all DESC, sort_order, code").fetchall()
        except db.DBUnavailable:
            log.warning("database unavailable — using the built-in customer list")
            return config.CUSTOMERS
        config.CUSTOMERS[:] = [_entry(r) for r in rows]
        _clear_caches()
        return config.CUSTOMERS


# ------------------------------------------------------------------ admin API helpers
def _names(v) -> list[str]:
    if isinstance(v, str):
        v = re.split(r"[,\n;]", v)
    out = []
    for x in v or []:
        x = re.sub(r"\s+", " ", str(x)).strip().upper()
        if x and x not in out:
            out.append(x[:40])
    return out[:12]


def _usage(c, code: str) -> dict:
    q = lambda sql: c.execute(sql, (code,)).fetchone()["n"]  # noqa: E731
    from . import store
    return dict(files=sum(1 for f in store.list_files() if f.get("customer_code") == code),
                rm_coils=q("SELECT count(*) AS n FROM rm_coils WHERE customer_code=%s"),
                work_orders=q("SELECT count(*) AS n FROM work_orders WHERE customer_code=%s"))


def _public(r: dict, usage: dict | None = None) -> dict:
    return dict(code=r["code"], name=r["name"], aliases=list(r["aliases"] or []), proc_names=list(r["proc_names"] or []),
                catch_all=r["catch_all"], deleted=r["deleted_at"] is not None,
                deleted_at=r["deleted_at"].isoformat() if r["deleted_at"] else None,
                updated_at=r["updated_at"].isoformat() if r.get("updated_at") else None, usage=usage)


def list_all() -> dict:
    with db.conn() as c:
        rows = c.execute("SELECT * FROM customers WHERE in_registry ORDER BY deleted_at IS NOT NULL, catch_all DESC, "
                         "sort_order, code").fetchall()
        try:
            out = [_public(r, _usage(c, r["code"])) for r in rows]
        except Exception:  # noqa: BLE001 — usage is informative only
            c.rollback()
            out = [_public(r) for r in rows]
    return dict(customers=[x for x in out if not x["deleted"]], deleted=[x for x in out if x["deleted"]])


def _check_unique_names(c, code: str, names: list[str]) -> None:
    for r in c.execute("SELECT code, aliases, proc_names FROM customers WHERE in_registry AND deleted_at IS NULL AND code<>%s",
                       (code,)).fetchall():
        clash = set(names) & ({r["code"]} | set(r["aliases"] or []) | set(r["proc_names"] or []))
        if clash:
            raise HTTPException(409, f"“{sorted(clash)[0]}” is already used by customer {r['code']}")


def _audit(c, actor: dict, action: str, code: str, **kw):
    c.execute("INSERT INTO public.audit_log(user_id, username, action, entity, entity_id, customer_code, before, after, reason) "
              "VALUES (%s,%s,%s,'customer',%s,%s,%s,%s,%s)",
              (actor["id"], actor["username"], action, code, code, Jsonb(kw["before"]) if kw.get("before") else None,
               Jsonb(kw["after"]) if kw.get("after") else None, kw.get("reason")))


def create(actor: dict, data: dict) -> dict:
    code = re.sub(r"\s+", " ", str(data.get("code") or "")).strip().upper()
    if not CODE_RX.fullmatch(code):
        raise HTTPException(422, "Code: up to 30 characters — capital letters, digits, spaces, '&', '.', '_' or '-'")
    name = re.sub(r"\s+", " ", str(data.get("name") or "")).strip()[:80] or code
    aliases = _names(data.get("aliases")) or [code]
    if code not in aliases:
        aliases.insert(0, code)
    proc = _names(data.get("proc_names")) or [code]
    with db.tx() as c:
        r = c.execute("SELECT * FROM customers WHERE code=%s FOR UPDATE", (code,)).fetchone()
        if r is not None and r["in_registry"] and r["deleted_at"] is None:
            raise HTTPException(409, f"Customer {code} already exists")
        if r is not None and r["deleted_at"] is not None:
            raise HTTPException(409, f"Customer {code} was deleted earlier — restore it from the Deleted list instead")
        _check_unique_names(c, code, set(aliases) | set(proc))
        order = c.execute("SELECT coalesce(max(sort_order), 0) + 10 AS n FROM customers").fetchone()["n"]
        if r is None:
            c.execute("INSERT INTO customers(code, name, aliases, proc_names, sort_order, in_registry) VALUES (%s,%s,%s,%s,%s,true)",
                      (code, name, aliases, proc, order))
        else:   # the code already appeared in an uploaded file before it was registered
            c.execute("UPDATE customers SET name=%s, aliases=%s, proc_names=%s, sort_order=%s, in_registry=true, active=true, "
                      "updated_at=now() WHERE code=%s", (name, aliases, proc, order, code))
        _audit(c, actor, "customer_create", code, after=dict(name=name, aliases=aliases, proc_names=proc))
    refresh()
    return get(code)


def get(code: str) -> dict:
    r = db.one("SELECT * FROM customers WHERE code=%s AND in_registry", (code,))
    if not r:
        raise HTTPException(404, "Customer not found")
    return _public(r)


def update(actor: dict, code: str, data: dict) -> dict:
    with db.tx() as c:
        r = c.execute("SELECT * FROM customers WHERE code=%s AND in_registry FOR UPDATE", (code,)).fetchone()
        if not r or r["deleted_at"]:
            raise HTTPException(404, "Customer not found")
        changes = {}
        if "name" in data:
            name = re.sub(r"\s+", " ", str(data["name"] or "")).strip()[:80]
            if not name:
                raise HTTPException(422, "Name is required")
            changes["name"] = name
        if "aliases" in data:
            a = _names(data["aliases"])
            if code not in a:
                a.insert(0, code)
            changes["aliases"] = a
        if "proc_names" in data:
            changes["proc_names"] = _names(data["proc_names"]) if not r["catch_all"] else []
        if not changes:
            return _public(r)
        _check_unique_names(c, code, set(changes.get("aliases", [])) | set(changes.get("proc_names", [])))
        before = {k: (list(r[k]) if isinstance(r[k], list) else r[k]) for k in changes}
        sets = ", ".join(f"{k}=%s" for k in changes)
        c.execute(f"UPDATE customers SET {sets}, updated_at=now() WHERE code=%s", (*changes.values(), code))
        _audit(c, actor, "customer_update", code, before=before, after=changes)
    refresh()
    return get(code)


def delete(actor: dict, code: str, reason: str = "") -> dict:
    with db.tx() as c:
        r = c.execute("SELECT * FROM customers WHERE code=%s AND in_registry FOR UPDATE", (code,)).fetchone()
        if not r or r["deleted_at"]:
            raise HTTPException(404, "Customer not found")
        if r["catch_all"]:
            raise HTTPException(400, f"{code} collects every processing row that matches no other customer and cannot be deleted")
        c.execute("UPDATE customers SET deleted_at=now(), updated_at=now() WHERE code=%s", (code,))
        _audit(c, actor, "customer_delete", code, before=dict(name=r["name"]), reason=(reason or "")[:300] or None)
    refresh()
    return dict(ok=True, code=code)


def restore(actor: dict, code: str) -> dict:
    with db.tx() as c:
        r = c.execute("SELECT * FROM customers WHERE code=%s AND in_registry FOR UPDATE", (code,)).fetchone()
        if not r or not r["deleted_at"]:
            raise HTTPException(404, "No deleted customer with that code")
        _check_unique_names(c, code, {code} | set(r["aliases"] or []) | set(r["proc_names"] or []))
        c.execute("UPDATE customers SET deleted_at=NULL, active=true, updated_at=now() WHERE code=%s", (code,))
        _audit(c, actor, "customer_restore", code)
    refresh()
    return get(code)
