"""What the assistant knows about invoices, billing details and dispatch — used by the AI brain (tools) and by the built-in
engine (no AI key).

* ``KB`` — how the dispatch side of the app works (billing tables, billing emails, invoice PDFs, pcs matching with the
  leftover, weight tolerance, posting / reversing). ``howto(q)`` picks the sections that answer a question.
* ``invoice_no(q)`` — the invoice number in a question ("invoice 571", "bill no. 573", "NS/JW/26-27/0571").
* ``lookup(no)`` — everything about one invoice number from the real data: billing table rows, billing emails, uploaded
  invoice PDFs (with their item check), app dispatches and FG rows already carrying it, every billed coil / pcs / qty and
  how it matches the pending FG (rule, leftover) — and the link that opens the dispatch form pre-filled.
* ``billing_list()`` / ``register()`` / ``uploads()`` — billing details waiting, the dispatch register, invoice uploads.
* ``answer_*`` — ready-made answers (text + table blocks) for the built-in engine.
"""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import quote

MODE_LABEL = {"exact": "pcs match 1 : 1", "spread": "billed pcs exact + leftover (FG − billed)",
              "partial": "billed pcs exact, rest stays pending at FG weight", "over": "more pcs billed than in FG",
              "weight": "matched by weight (pcs not known)"}
ST_LABEL = {"ready": "ready to dispatch", "partial": "partly matched", "awaiting_fg": "waiting for FG (still in WIP)",
            "unmatched": "no pending FG", "dispatched": "already dispatched", "no_invoice": "no invoice number",
            "unknown_customer": "unknown sheet", "no_fg": "no stock file", "lodha": "Lodha bill (not a dispatch)",
            "found": "billing details found", "not_found": "no billing details found", "error": "unreadable",
            "scrap_only": "scrap only (nothing to take from FG)", "no_customer": "customer not known"}


def _r3(x) -> float:
    try:
        return round(float(x or 0), 3)
    except (TypeError, ValueError):
        return 0.0


def _n(v):
    if v is None:
        return None
    f = float(v)
    return int(f) if f.is_integer() else round(f, 2)


# =========================================================================== knowledge
def _rules() -> dict:
    try:
        from ..rm import dispatch as dsp
        return dsp.tolerance_rules()
    except Exception:  # noqa: BLE001
        return dict(plus_warn=0.4, plus_danger=0.5, minus_warn=0.25, minus_danger=0.3, pcs_spread=0.2)


def kb() -> dict[str, dict]:
    R = _rules()
    return {
        "invoice_upload": dict(
            title="Invoice PDFs → billing details → dispatch (Dispatch → From invoices)",
            keys=r"upload\w*|pdfs?|invoice\s*(pdf|file)s?|from invoices?|progress|\d+ invoices|ten invoices|drive|excel|customer.?wise",
            text=("1. Open **Dispatch → From invoices** and drop up to **10 invoice PDFs** (e.g. from the Drive *Invoice* folder, 15 MB each).\n"
                  "2. The app reads each invoice: number, date, customer, vehicle, items (coils, size, pcs, qty) and total.\n"
                  "3. For each invoice it searches the **billing emails** (mailbox checked first) and the **uploaded billing tables** "
                  "by invoice number, total qty and coils, and checks every invoice item against the billing lines: OK / check pcs-qty / "
                  "not in billing.\n"
                  "4. A progress bar runs 0–100 % with the customer per step (\"NG Found 33 %\" …).\n"
                  "5. Results are grouped customer-wise; **Excel (customer-wise)** downloads a Summary sheet + one sheet per customer.\n"
                  "6. **Prepare dispatch** opens New dispatch pre-filled (invoice no. and date from the PDF). No billing details? "
                  "**Use invoice lines** matches the invoice's own items. Scrap-only invoices have nothing to take from FG. "
                  "Nothing is posted until you confirm.")),
        "pcs_matching": dict(
            title="How billed lines are matched to FG rows (pcs, leftover)",
            keys=r"pcs|pieces?|slits?|leftover|left over|remaining|match\w*|spread|factor|1\s*\+\s*5|11\s*pcs|12\s*pcs|extra pc|balance row|"
                 r"(qty|quantity|weight)\s+(is\s+)?differ\w*|differ\w*\s+from\s+(the\s+)?bill\w*|dispatch qty|adjust\w* (the )?(qty|total)",
            text=(f"Billed lines are matched to pending FG rows **per coil + width, by pieces**:\n"
                  f"- **Pcs match** — billed pcs = FG pcs → each FG row goes whole at its billed (weighed) qty.\n"
                  f"- **Billed pcs + leftover** — fewer pcs billed and FG − billed ≤ **{R['pcs_spread']:.3f} MT** → every billed "
                  f"line goes at **exactly its billed pcs and qty**; the leftover pcs keep the **remaining FG weight (FG − billed)** "
                  f"as their own pending row, so FG balance and scrap stay exact.\n"
                  f"- **Part of the FG** — fewer pcs and a bigger gap → billed pcs at billed qty, the rest stays pending at FG weight per pc.\n"
                  f"- **More pcs billed** than FG → all FG rows go, the billed qty spread over their pcs.\n"
                  f"- pcs unknown → matched by weight.\n"
                  f"Example NG-1328: billed 1 + 5 + 5 = 11 pcs 2.307 MT, FG 6 + 6 = 12 pcs 2.336 MT → lines 0.213 + 1.051 + 1.043 = "
                  f"2.307 exactly; leftover 1 pc = 2.336 − 2.307 = 0.029 MT stays pending. Tick **Dispatch the leftover too** "
                  f"(Billing → FG by coil panel) or **send all?** under the row to put it on the same invoice.")),
        "tolerance": dict(
            title="Weight tolerance (billed vs FG weight) and the scrap flags",
            keys=r"toleran\w*|green|yellow|\bred\b|scrap flag|warning|danger|billed (weight|qty)|weight differ\w*|differ\w*|adjust\w*|rules?|limits?",
            text=(f"FG weights are estimates; the billed weight is the weighed one, so every FG row takes the billed qty. "
                  f"Scrap adjustment = final dispatch qty − FG qty:\n"
                  f"- billed **more**: green up to +{R['plus_warn']:.3f}, yellow up to +{R['plus_danger']:.3f}, red above.\n"
                  f"- billed **less**: green down to −{R['minus_warn']:.3f}, yellow down to −{R['minus_danger']:.3f}, red below.\n"
                  f"**Post dispatch…** opens a confirm prompt (FG · Billing · Final qty editable · Scrap flag). Yellow rows need "
                  f"one tick, red rows a separate tick (the server refuses red without it). Admins change limits under "
                  f"Dispatch → Invoice card → **Rules** (also the pcs-spread limit {R['pcs_spread']:.3f} MT).")),
        "billing_sources": dict(
            title="Where billing details come from",
            keys=r"billing (table|detail|sheet|file)s?|billing details|billing email|billing mail|from email|xlsx|lodha|job work billing",
            text=("- **Billing tables**: upload BILLING DETAILS.xlsx under **Dispatch → Billing tables**; each table (invoice number "
                  "in column A, then COIL / size / pcs / QTY lines) becomes a ready-made dispatch.\n"
                  "- **Billing emails**: mails \"Job Work Billing details for NG / UB …\" carry the table in the body; they are listed "
                  "under **Dispatch → From email**. Mails \"Billing details\" are Lodha stock sales — booked in the Lodha "
                  "workbooks, not in Dispatch.\n"
                  "- **Invoice PDFs**: **Dispatch → From invoices** finds the billing details for each uploaded invoice.\n"
                  "Statuses: Ready (all lines have pending FG) · Partly matched · Waiting for FG (lines still in WIP — enter FG "
                  "first) · No pending FG · Dispatched. Coil formats like NG 1615A, NG 1383 / NG 1385 and lengths \"4 COIL\" are read.")),
        "dispatch_entry": dict(
            title="Making a dispatch entry",
            keys=r"how (do|to|can) .{0,20}(dispatch|invoice|post)|make (a )?dispatch|new dispatch|post\w*|part dispatch|whole row|invoice (no|number)",
            text=("1. **Dispatch → New dispatch**, choose the customer (or load a billing table / email / invoice PDF — rows are ticked for you).\n"
                  "2. Tick the FG rows; lower the qty for a **part dispatch** (the balance stays as its own pending row) or choose "
                  "**whole row** when the FG weight was too high (rest goes to scrap).\n"
                  "3. Check invoice no. (next free number suggested) and dispatch date, add a note (vehicle, LR no.).\n"
                  "4. **Post dispatch…** → check the confirm prompt → **Confirm & post**. The FG sheet gets the dispatch date and "
                  "invoice, RM dispatched / FG and the processing file's DISPATCHED QTY are updated together.\n"
                  "You can also ask me: *prepare dispatch for invoice 571*.")),
        "reverse": dict(
            title="Reversing a dispatch",
            keys=r"reverse|undo|cancel|wrong invoice|mistake",
            text=("Open **Dispatch → Dispatch register**, click the invoice, then **Reverse** and give a reason. It clears the "
                  "dispatch date and invoice from the FG rows, removes balance rows, puts the old FG weights back and restores "
                  "RM and processing rows. Allowed only while the coils are unchanged since that dispatch.")),
    }


def howto(q: str, n: int = 2) -> list[dict]:
    low = (q or "").lower()
    weight = dict(reverse=3, invoice_upload=2, pcs_matching=2, tolerance=2, billing_sources=1, dispatch_entry=1)
    scored = []
    for k, s in kb().items():
        hits = len(re.findall(s["keys"], low))
        if hits:
            scored.append((hits * weight.get(k, 1), k, s))
    scored.sort(key=lambda x: -x[0])
    top = scored[0][0] if scored else 0
    return [dict(id=k, title=s["title"], text=s["text"]) for sc, k, s in scored[:n] if sc >= 0.6 * top]


def kb_brief() -> str:
    """Short version for the AI master prompt."""
    R = _rules()
    return (f"DISPATCH, BILLING DETAILS & INVOICES — billing details come from billing tables (Dispatch → Billing tables, "
            f"BILLING DETAILS.xlsx), job-work billing emails (Dispatch → From email; 'Billing details' mails are Lodha sales, not "
            f"dispatches) and uploaded invoice PDFs (Dispatch → From invoices: up to 10 PDFs, progress bar per customer, item check, "
            f"customer-wise Excel, Prepare dispatch / Use invoice lines). Matching is per coil + width by PIECES: billed lines always "
            f"go at exactly their billed pcs and qty; when fewer pcs are billed than FG and FG − billed ≤ {R['pcs_spread']:.3f} MT the "
            f"leftover pcs keep the remaining FG weight (FG − billed) as their own pending row (the user may tick 'dispatch the "
            f"leftover too'); with a bigger gap the leftover stays at FG weight per pc. Every FG row takes the billed weight; scrap "
            f"adjustment = final − FG, flagged green/yellow/red (+{R['plus_warn']:.3f}/+{R['plus_danger']:.3f}, "
            f"−{R['minus_warn']:.3f}/−{R['minus_danger']:.3f} MT); yellow and red need ticks in the confirm prompt. Nothing is "
            f"posted until the person confirms. Use invoice_lookup for any question about an invoice number (billing lines, coils, "
            f"pcs, qty, match, status), billing_list for billing details waiting, dispatch_register for posted dispatches, "
            f"invoice_uploads for uploaded PDFs, dispatch_help for how the dispatch side works, prepare_dispatch to open the "
            f"pre-filled dispatch form — when the person wants a dispatch for a named invoice number use prepare_dispatch, not "
            f"start_operation. Report coils, pcs and qty exactly as the tools give them.")


# =========================================================================== invoice numbers in questions
_INV_FULL = re.compile(r"\b[A-Z]{1,3}\s*/\s*[A-Z]{1,4}\s*/\s*(\d{2})\s*-\s*(\d{2})\s*/\s*0*(\d{1,5})\b", re.I)
_INV_WORD = re.compile(r"\b(?:invoice|inv|bill|billing|challan)s?\s*(?:no\.?|number|num|#)?\s*(?:of|for|is|:|-)?\s*0*(\d{1,5})\b", re.I)
_INV_AFTER = re.compile(r"\b0*(\d{2,5})\s*(?:no\.?\s*)?(?:invoice|inv|bill)\b", re.I)


def invoice_no(q: str) -> tuple[int | None, str | None]:
    t = q or ""
    m = _INV_FULL.search(t)
    if m:
        return int(m.group(3)), f"{m.group(1)}-{m.group(2)}"
    m = _INV_WORD.search(t) or _INV_AFTER.search(t)
    if m:
        return int(m.group(1)), None
    return None, None


# =========================================================================== data
def _groups(prop: dict) -> list[dict]:
    out = []
    for g in prop.get("groups") or []:
        lo = g.get("leftover")
        out.append(dict(coils=" / ".join(g.get("coils") or []), width=g.get("width"), rule=MODE_LABEL.get(g.get("mode"), g.get("mode")),
                        mode=g.get("mode"), billed_pcs=_n(g.get("billed_nos")), billed_qty=_r3(g.get("billed_qty")),
                        fg_pcs=_n(g.get("fg_nos")), fg_qty=_r3(g.get("fg_qty")) if g.get("fg_qty") is not None else None,
                        leftover_pcs=_n(lo["nos"]) if lo else None, leftover_qty=_r3(lo["qty"]) if lo else None,
                        notes=" · ".join(g.get("notes") or [])))
    return out


def _lines(blk: dict) -> list[dict]:
    from ..rm import billing as bill
    out = []
    for ln in blk.get("lines") or []:
        if ln.get("qty") is None:
            continue
        size = " × ".join(str(x) for x in (ln.get("thick"), ln.get("width"), ln.get("length")) if x not in (None, ""))
        out.append(dict(coil=ln.get("coil") or ("SCRAP" if ln.get("scrap") else "—"), size=size, pcs=_n(bill._line_nos(ln)),
                        qty=_r3(ln["qty"]), scrap=bool(ln.get("scrap"))))
    return out


def _fg_lines(prop: dict) -> list[dict]:
    return [dict(row=x["row"], coil=x["coil"], size=f"{x.get('width')} × {x.get('length') or 'COIL'}", fg_pcs=_n(x.get("fg_nos")),
                 fg_qty=_r3(x.get("fg_qty")), pcs=_n(x.get("nos")), qty=_r3(x["qty"]), how="whole row" if x["mode"] == "full" else "part",
                 balance=_r3(x["bal_qty"]) if x.get("bal_qty") is not None else None, scrap_adj=_r3(x.get("adjust")))
            for x in prop.get("lines") or []]


def lookup(no: int, customer: str | None = None, fy: str | None = None) -> dict:
    from ..rm import dispatch as dsp
    from ..rm import invoices as invm
    from ..mail import bill_actions as ba
    cust = (customer or "").upper() or None
    out = dict(invoice=no, fy=fy, tables=[], emails=[], uploads=[], dispatches=[], fg_rows=[], errors=[])
    # billing tables
    try:
        ov = dsp.billing_overview(cust)
        for b in ov["blocks"]:
            if b.get("invoice") == no and (not fy or b.get("fy") == fy):
                v = dsp.billing_block(b["id"])
                p = v["proposal"]
                out["tables"].append(dict(id=b["id"], customer=b["customer"], sheet=b["sheet"], row=b["row"], status=b["status"],
                                          status_text=ST_LABEL.get(b["status"], b["status"]), billed_qty=_r3(b["qty"]),
                                          challans=b.get("challans") or [], lines=_lines(v["block"]), groups=_groups(p),
                                          fg_lines=_fg_lines(p), final_qty=_r3(p.get("final_qty")),
                                          leftover=p.get("leftover"), scrap_qty=_r3(p.get("scrap_qty")),
                                          unmatched=[dict(coil=u.get("coil"), width=u.get("width"), qty=_r3(u.get("qty")),
                                                          in_wip=bool(u.get("in_wip"))) for u in p.get("unmatched") or []],
                                          file=(ov.get("file") or {}).get("name")))
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"billing tables: {e}")
    # billing emails
    try:
        for m in ba._rows(400):
            f, n = ba._invoice(m)
            if n != no or (fy and f and f != fy):
                continue
            try:
                v = ba.view(m["id"])
            except Exception:  # noqa: BLE001
                continue
            if v.get("kind") == "lodha":
                out["emails"].append(dict(id=m["id"], subject=m["subject"], kind="lodha", status_text=ST_LABEL["lodha"],
                                          billed_qty=_r3(v["block"]["qty"])))
                continue
            if cust and v.get("customer") != cust:
                continue
            p = v["proposal"]
            out["emails"].append(dict(id=m["id"], subject=m["subject"], kind="jobwork", customer=v.get("customer"), status=v["status"],
                                      status_text=ST_LABEL.get(v["status"], v["status"]), sent=str(m["sent_at"])[:16],
                                      vehicle=(v.get("header") or {}).get("vehicle"), billed_qty=_r3(v["block"]["qty"]),
                                      lines=_lines(v["block"]), groups=_groups(p), fg_lines=_fg_lines(p),
                                      final_qty=_r3(p.get("final_qty")), leftover=p.get("leftover"), scrap_qty=_r3(p.get("scrap_qty")),
                                      dispatch=v.get("dispatch")))
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"billing emails: {e}")
    # uploaded invoice PDFs
    try:
        for b in invm.batches(30):
            bb = invm.get(b["id"])
            for x in bb["invoices"]:
                if x.get("invoice_no") != no or (fy and x.get("fy") and x["fy"] != fy) or (cust and x.get("customer") and x["customer"] != cust):
                    continue
                res = x.get("result") or {}
                src = res.get("source") or {}
                chk = src.get("check") or []
                out["uploads"].append(dict(batch=b["id"], idx=x["idx"], file=x["file"], invoice_text=x.get("invoice_text"),
                                           customer=x.get("customer"), customer_name=x.get("customer_name"), date=x.get("date"),
                                           vehicle=x.get("vehicle"), total_qty=x.get("total_qty"), scrap_only=x.get("scrap_only"),
                                           status=res.get("status") or "not searched",
                                           status_text=ST_LABEL.get(res.get("status"), "not searched yet"),
                                           found_in=src.get("label"), source=src.get("id"),
                                           items=[dict(sr=i["sr"], coils=", ".join(i["coils"]) or ("scrap" if i.get("scrap") else "—"),
                                                       pcs=_n(i.get("pcs")), qty=_r3(i.get("qty"))) for i in x.get("items") or []],
                                           check_ok=sum(1 for c in chk if c["state"] == "ok"), check_total=len(chk),
                                           check_bad=[dict(coils=", ".join(c.get("coils") or []), state=c["state"], inv_pcs=c.get("inv_pcs"),
                                                           bill_pcs=c.get("bill_pcs"), inv_qty=c.get("inv_qty"), bill_qty=c.get("bill_qty"))
                                                      for c in chk if c["state"] != "ok"]))
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"invoice uploads: {e}")
    # dispatches in the app + FG rows already carrying the number
    try:
        for r in dsp.list_dispatches(q=str(no), customer=cust)["rows"]:
            if r["invoice_no"] == no and (not fy or r["fy"] == fy):
                out["dispatches"].append(dict(id=r["id"], invoice_text=r["invoice_text"], customer=r["customer_code"],
                                              date=r["dispatch_date"], status=r["status"], qty=_r3((r.get("totals") or {}).get("qty")),
                                              rows=(r.get("totals") or {}).get("rows"), coils=r.get("coils")))
        from .. import db
        with db.tx() as c:
            idx = dsp.invoice_index(c)
        for (f, n), rows in idx.items():
            if n == no and (not fy or f == fy):
                for x in rows:
                    if not cust or x["customer"] == cust:
                        out["fg_rows"].append(dict(customer=x["customer"], row=x["row"], coil=x["coil"], qty=_r3(x["qty"]),
                                                   date=str(x["date"])[:10] if x["date"] else None, invoice=x["text"]))
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"dispatch register: {e}")
    out["prepare"] = prepare_route(out)
    out["found"] = bool(out["tables"] or out["emails"] or out["uploads"] or out["dispatches"] or out["fg_rows"])
    return out


def prepare_route(info: dict) -> dict | None:
    """Where 'prepare dispatch for invoice N' should go — the most direct source first."""
    posted = [d for d in info["dispatches"] if d["status"] == "posted"]
    if posted:
        return dict(to=f"/dispatch?tab=register&invoice={posted[0]['id']}", label=f"Open dispatch {posted[0]['invoice_text']}",
                    kind="dispatched")
    for u in info["uploads"]:
        if u["status"] == "found" and not u.get("scrap_only"):
            return dict(to=f"/dispatch?inv={quote(u['batch'])}:{u['idx']}", label=f"Prepare dispatch from invoice PDF {u['invoice_text']}",
                        kind="invoice_pdf")
    for t in info["tables"]:
        if t["status"] in ("ready", "partial"):
            return dict(to=f"/dispatch?billing={quote(t['id'], safe='')}", label=f"Prepare dispatch from billing table {t['id']}",
                        kind="billing_table")
    for e in info["emails"]:
        if e.get("kind") == "jobwork" and e["status"] not in ("dispatched",):
            return dict(to=f"/dispatch?mail_bill={e['id']}", label="Prepare dispatch from the billing email", kind="billing_email")
    for u in info["uploads"]:
        if u["status"] == "not_found" and u.get("customer"):
            return dict(to=f"/dispatch?inv={quote(u['batch'])}:{u['idx']}:invoice",
                        label=f"Prepare dispatch from the invoice lines of {u['invoice_text']}", kind="invoice_lines")
    return None


def billing_list(customer: str | None = None, status: str = "open") -> list[dict]:
    """Billing tables + job-work billing emails; status open (not dispatched) / dispatched / all."""
    from ..rm import dispatch as dsp
    from ..mail import bill_actions as ba
    cust = (customer or "").upper() or None
    rows = []
    try:
        for b in dsp.billing_overview(cust)["blocks"]:
            st = b["status"]
            if status == "open" and st not in ("ready", "partial", "awaiting_fg", "unmatched"):
                continue
            if status == "dispatched" and st != "dispatched":
                continue
            rows.append(dict(source="billing table", ref=b["id"], invoice=b.get("invoice"), customer=b.get("customer"),
                             qty=_r3(b["qty"]), lines=b["lines"], status=ST_LABEL.get(st, st), coils=", ".join(b.get("coils") or [])[:80]))
    except Exception:  # noqa: BLE001
        pass
    try:
        q = ba.queue(days=120, show="all")
        inv_of = {m["id"]: ba._invoice(m)[1] for m in ba._rows(120)}
        for it in q["items"]:
            if status == "open" and it["group"] != "open":
                continue
            if status == "dispatched" and it["status"] != "dispatched":
                continue
            if cust and it.get("customer") != cust:
                continue
            rows.append(dict(source="billing email", ref=f"mail:{it['message_id']}", invoice=inv_of.get(it["message_id"]), customer=it.get("customer"),
                             qty=_r3(it["qty"]), lines=it["lines"], status=ST_LABEL.get(it["status"], it["status"]),
                             coils=", ".join(it.get("coils") or [])[:80], subject=(it.get("subject") or "")[:70]))
    except Exception:  # noqa: BLE001
        pass
    return rows


def register(customer: str | None = None, search: str | None = None, status: str | None = None,
             date_from: str | None = None, date_to: str | None = None) -> dict:
    from ..rm import dispatch as dsp
    r = dsp.list_dispatches(q=search or None, customer=(customer or None), status=status if status in ("posted", "reversed") else None)
    rows = []
    for x in r["rows"]:
        d = str(x["dispatch_date"] or "")[:10]
        if date_from and d and d < date_from:
            continue
        if date_to and d and d > date_to:
            continue
        rows.append(dict(id=x["id"], invoice=x["invoice_text"], date=d, customer=x["customer_code"], coils=(x.get("coils") or "")[:90],
                         rows=(x.get("totals") or {}).get("rows"), qty=_r3((x.get("totals") or {}).get("qty")), status=x["status"],
                         source="billing email" if x.get("mail_id") else ("billing" if x["source"] == "billing" else "manual"),
                         by=x.get("created_by_name")))
    return dict(rows=rows, kpis=r["kpis"])


def uploads(limit: int = 5) -> list[dict]:
    from ..rm import invoices as invm
    out = []
    for b in invm.batches(limit):
        bb = invm.get(b["id"])
        for x in bb["invoices"]:
            res = x.get("result") or {}
            out.append(dict(batch=b["id"], uploaded=b["created_at"][:16].replace("T", " "), invoice=x.get("invoice_text") or x["file"],
                            customer=x.get("customer_label"), qty=x.get("total_qty"),
                            status=ST_LABEL.get(res.get("status"), "not searched yet" if x["status"] != "error" else "unreadable"),
                            found_in=(res.get("source") or {}).get("label")))
    return out


# =========================================================================== answers for the built-in engine
def _tbl(title, cols, rows, total=None):
    from . import agent
    return agent._table(title, [dict(key=k, label=lb, **({"align": "right"} if a else {}), **({"format": f} if f else {}))
                                for k, lb, a, f in cols], rows, total)


def answer_lookup(no: int, fy: str | None = None, customer: str | None = None) -> dict:
    info = lookup(no, customer, fy)
    blocks, text = [], []
    if not info["found"]:
        return dict(text=f"I couldn't find invoice **{no}** in the billing tables, billing emails, uploaded invoice PDFs or the "
                         f"dispatch register. Upload the invoice PDF under **Dispatch → From invoices** and I'll find its billing details.",
                    blocks=[], info=info, suggestions=["billing details waiting", "how do I upload invoices"])
    text.append(f"**Invoice {no}**")
    posted = [d for d in info["dispatches"] if d["status"] == "posted"]
    if posted:
        text.append(f"- **Dispatched** on {posted[0]['date']} as {posted[0]['invoice_text']}.")
    elif info["fg_rows"]:
        text.append("- **Dispatched** (the invoice is already written in the FG sheet).")
    elif all(u.get("scrap_only") for u in info["uploads"]) and info["uploads"] and not (info["tables"] or info["emails"]):
        text.append("- Scrap-only invoice — **nothing to dispatch from FG**.")
    else:
        text.append("- **Not dispatched yet.**")
    for d in info["dispatches"]:
        text.append(f"- Dispatch {d['invoice_text']} ({d['customer']}) on {d['date']}: **{d['status']}**, {d['rows']} FG row(s), {d['qty']:.3f} MT.")
    if info["fg_rows"] and not info["dispatches"]:
        q = _r3(sum(x["qty"] for x in info["fg_rows"]))
        text.append(f"- Already written in the FG sheet: {len(info['fg_rows'])} row(s), {q:.3f} MT ({', '.join(sorted({x['customer'] for x in info['fg_rows']}))}).")
    for u in info["uploads"]:
        chk = f" · {u['check_ok']}/{u['check_total']} items match" if u["check_total"] else ""
        text.append(f"- Invoice PDF *{u['file']}*: {u['customer_name'] or u['customer']}, {(u['total_qty'] or 0):.3f} MT — "
                    f"{u['status_text']}{(' in ' + u['found_in']) if u['found_in'] else ''}{chk}"
                    f"{' · scrap only' if u.get('scrap_only') else ''}.")
        for c in u["check_bad"][:5]:
            text.append(f"  - {c['coils'] or '—'}: {c['state']} (invoice {c['inv_pcs']} pcs {c['inv_qty']} · billing {c['bill_pcs']} pcs {c['bill_qty']})")
    srcs = [("billing table " + t["id"], t) for t in info["tables"]] + \
           [("billing email", e) for e in info["emails"] if e.get("kind") == "jobwork"]
    for e in info["emails"]:
        if e.get("kind") == "lodha":
            text.append(f"- Billing email “{e['subject'][:60]}” is a Lodha stock sale ({e['billed_qty']:.3f} MT) — booked in the Lodha workbooks.")
    for name, s in srcs[:2]:
        lo = s.get("leftover") or {}
        text.append(f"- {name[0].upper() + name[1:]} ({s.get('customer')}): {s['billed_qty']:.3f} MT billed, {len(s['lines'])} line(s) — "
                    f"**{s['status_text']}**. Proposed dispatch {s['final_qty']:.3f} MT"
                    + (f"; leftover {lo['nos']:g} pc(s) / {lo['qty']:.3f} MT stays pending" if lo.get("groups") else "")
                    + (f"; scrap billed {s['scrap_qty']:.3f}" if s.get("scrap_qty") else "") + ".")
        for g in s.get("groups") or []:
            if g.get("leftover_pcs"):
                text.append(f"  - {g['coils']} {g['width']}: billed {g['billed_pcs']} pcs {g['billed_qty']:.3f}, FG {g['fg_pcs']} pcs "
                            f"{g['fg_qty']:.3f} → leftover **{g['leftover_pcs']} pc(s) {g['leftover_qty']:.3f} MT** stays pending.")
        for u in s.get("unmatched") or []:
            text.append(f"  - {u['coil']} {u['width'] or ''} ({u['qty']:.3f}) has no pending FG{' — still in WIP' if u['in_wip'] else ''}.")
        blocks.append(_tbl(f"Invoice {no} · {name} · billed lines",
                           [("coil", "Coil", 0, None), ("size", "Size", 0, None), ("pcs", "Pcs", 1, None), ("qty", "Qty", 1, "mt")],
                           s["lines"], dict(qty=s["billed_qty"])))
        if s.get("groups"):
            blocks.append(_tbl(f"Invoice {no} · billed vs FG by coil",
                               [("coils", "Coil", 0, None), ("width", "Width", 0, None), ("rule", "Rule", 0, None),
                                ("billed_pcs", "Billed pcs", 1, None), ("billed_qty", "Billed", 1, "mt"), ("fg_pcs", "FG pcs", 1, None),
                                ("fg_qty", "FG", 1, "mt"), ("leftover_pcs", "Leftover pcs", 1, None), ("leftover_qty", "Leftover", 1, "mt")],
                               s["groups"]))
    for u in info["uploads"][:1]:
        if u["items"] and not srcs:
            blocks.append(_tbl(f"Invoice {u['invoice_text']} · items", [("sr", "Item", 0, None), ("coils", "Coils", 0, None),
                                                                     ("pcs", "Pcs", 1, None), ("qty", "Qty", 1, "mt")], u["items"]))
    sugg = []
    if info["prepare"]:
        text.append(f"\nSay **prepare dispatch for invoice {no}** to open the dispatch form pre-filled.")
        sugg.append(f"prepare dispatch for invoice {no}")
        blocks.append(dict(type="choices", items=[dict(label=info["prepare"]["label"], query=f"prepare dispatch for invoice {no}")]))
    return dict(text="\n".join(text), blocks=blocks, info=info, suggestions=sugg + ["billing details waiting"])


def answer_billing(customer: str | None = None, status: str = "open") -> dict:
    rows = billing_list(customer, status)
    if not rows:
        return dict(text="No billing details " + ("waiting for dispatch" if status == "open" else "found") + (f" for {customer}" if customer else "") + ".",
                    blocks=[], suggestions=["dispatch register"])
    q = _r3(sum(r["qty"] for r in rows))
    cnt: dict[str, int] = {}
    for r in rows:
        cnt[r["status"]] = cnt.get(r["status"], 0) + 1
    text = (f"**{len(rows)}** billing detail(s) {'waiting for dispatch' if status == 'open' else ''}{(' for ' + customer) if customer else ''}: "
            f"{q:.3f} MT billed — " + ", ".join(f"{v} {k}" for k, v in cnt.items()) + ".")
    blk = _tbl("Billing details" + (" waiting" if status == "open" else ""),
               [("source", "Source", 0, None), ("invoice", "Invoice", 0, None), ("customer", "Customer", 0, None), ("coils", "Coils", 0, None),
                ("lines", "Lines", 1, None), ("qty", "Billed", 1, "mt"), ("status", "Status", 0, None)], rows, dict(qty=q))
    return dict(text=text, blocks=[blk], suggestions=["how are pcs matched", "dispatch register"])


def answer_register(customer: str | None = None, search: str | None = None, date_from: str | None = None, date_to: str | None = None) -> dict:
    r = register(customer, search, None, date_from, date_to)
    rows = r["rows"]
    if not rows:
        return dict(text="No dispatches posted in the app yet" + (f" for {customer}" if customer else "") + ".", blocks=[],
                    suggestions=["billing details waiting"])
    posted = [x for x in rows if x["status"] == "posted"]
    q = _r3(sum(x["qty"] for x in posted))
    text = f"**{len(posted)}** dispatch(es) posted{(' for ' + customer) if customer else ''}, {q:.3f} MT" + \
           (f"; {len(rows) - len(posted)} reversed" if len(rows) > len(posted) else "") + "."
    blk = _tbl("Dispatch register", [("invoice", "Invoice", 0, None), ("date", "Date", 0, "date"), ("customer", "Customer", 0, None),
                                     ("coils", "Coils", 0, None), ("rows", "Rows", 1, None), ("qty", "Qty", 1, "mt"),
                                     ("status", "Status", 0, None), ("source", "Source", 0, None)], rows, dict(qty=q))
    return dict(text=text, blocks=[blk], suggestions=["billing details waiting"])


def answer_howto(q: str) -> dict | None:
    secs = howto(q)
    if not secs:
        return None
    return dict(text="\n\n".join(f"**{s['title']}**\n{s['text']}" for s in secs), blocks=[],
                suggestions=["billing details waiting", "how is the leftover pc calculated", "how do I upload invoices"])


def today() -> str:
    return date.today().isoformat()
