import clsx from 'clsx'
import {
  CheckCheck, CheckCircle2, Download, Eye, FileSpreadsheet, FileText, Hourglass, Loader2, PackageCheck, ReceiptText, RotateCcw, Search, Send,
  Mail, Trash2, Truck, UploadCloud, X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { LedgerTable, Notes, ReverseModal, Stat, StockChange, fmtDT, inputSm, n3 } from '../components/prod'
import { Modal } from '../components/rm/fields'
import { useToast } from '../components/Toast'
import { Badge, Button, Card, EmptyState, KpiCard, PageHeader, Segmented, Spinner, Tabs } from '../components/ui'
import { dmy, mt } from '../lib/format'
import { dispatchApi, invoiceApi } from '../lib/fg'
import { todayIso } from '../lib/rm'
import { authUrl } from '../lib/session'
import { mailApi } from '../lib/mail'
import { useAuth } from '../lib/auth'
import { ConfirmDispatch, ScrapChip, TOL_DEFAULT, ToleranceRulesModal, lineState } from '../components/DispatchTolerance'
import BillQueue from '../components/mail/BillDispatch'
import ConfirmRemove from '../components/ConfirmRemove'
import InvoiceDesk, { CheckTable } from '../components/InvoiceDesk'

const BSTATUS = {
  ready: { label: 'Ready to dispatch', tone: 'ok' },
  partial: { label: 'Partly matched', tone: 'warning' },
  awaiting_fg: { label: 'Waiting for FG', tone: 'info' },
  unmatched: { label: 'No pending FG', tone: 'neutral' },
  dispatched: { label: 'Done', tone: 'closed' },
  no_invoice: { label: 'No invoice no.', tone: 'neutral' },
  unknown_customer: { label: 'Unknown sheet', tone: 'neutral' },
}
const emptyDraft = () => ({ customer: '', invoice_no: '', dispatch_date: todayIso(), note: '', sel: {}, billing: null, invoice_suggested: false, leftover: {} })
/** A proposed dispatch line → the form's selection entry (keeps the billed spread: mode, balance weight, billed qty / pcs). */
const selOf = (l) => ({ qty: l.qty, nos: l.nos, mode: l.mode || (l.partial ? 'part' : 'full'), bal_qty: l.bal_qty ?? null,
  bal0: l.bal_qty ?? null, billing: { rows: l.billing_rows, qty: l.billed_qty, nos: l.billed_nos } })
const GMODE = {
  exact: { label: 'Pcs match', tone: 'ok' },
  spread: { label: 'Billed pcs + leftover', tone: 'info' },
  partial: { label: 'Part of the FG', tone: 'warning' },
  over: { label: 'More pcs billed', tone: 'warning' },
  weight: { label: 'By weight', tone: 'neutral' },
}
const fmtN = (v) => (v == null ? '—' : Number.isInteger(Number(v)) ? String(Number(v)) : Number(v).toFixed(2))
const norm = (s) => String(s || '').toUpperCase().replace(/[\s\-/]/g, '')

// ---------------------------------------------------------------------------- new dispatch
function BillingBanner({ b, onClear }) {
  const p = b.proposal
  if (b.block.mail_id) return <MailBillBanner b={b} onClear={onClear} />
  if (b.invoice_doc?.source === 'invoice') return null
  return (
    <div className="rounded-xl border border-brand-200 bg-brand-50/40 p-3.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-start gap-2.5">
          <div className="rounded-lg bg-white p-1.5 text-brand-600 ring-1 ring-brand-100"><ReceiptText size={16} /></div>
          <div>
            <div className="text-[13.5px] font-semibold text-slate-900">Billing table · invoice {b.block.invoice} · {b.block.sheet} sheet row {b.block.row}</div>
            <div className="text-[12px] text-slate-600">
              {b.block.lines.length} billed line(s) · {n3(b.block.qty)} MT billed{b.block.unit === 'kg' ? ' (table in kg)' : ''}
              {b.block.challans?.length > 0 && <> · challan {b.block.challans.join(', ')}{b.block.challan_date ? ` (${dmy(b.block.challan_date)})` : ''}</>}
            </div>
          </div>
        </div>
        <button onClick={onClear} className="rounded-md p-1 text-slate-400 hover:bg-white hover:text-slate-600" title="Detach billing table"><X size={15} /></button>
      </div>
      <div className="mt-2.5 grid gap-2 text-[12px] sm:grid-cols-3">
        <div className="rounded-lg bg-white px-3 py-1.5 ring-1 ring-slate-200"><span className="text-slate-500">Matched FG rows</span> <b className="tabular float-right">{p.lines.length} · {n3(p.matched_fg)}</b></div>
        <div className="rounded-lg bg-white px-3 py-1.5 ring-1 ring-slate-200"><span className="text-slate-500">Billed for these rows</span> <b className="tabular float-right">{n3(p.billed_matched)}</b></div>
        <div className="rounded-lg bg-white px-3 py-1.5 ring-1 ring-slate-200"><span className="text-slate-500">Scrap billed</span> <b className="tabular float-right">{n3(p.scrap_qty)}</b></div>
      </div>
      {p.unmatched.length > 0 && (
        <div className="mt-2.5">
          <Notes tone="warn" items={[`${p.unmatched.length} billed line(s) have no pending FG row: ` + p.unmatched.slice(0, 6).map((u) => `${u.coil || '—'} ${u.width || ''}${u.length && u.length !== 'COIL' ? ` × ${u.length}` : ''} (${n3(u.qty)})${u.in_wip ? ' — still in WIP, enter FG first' : ''}`).join(' · ') + (p.unmatched.length > 6 ? ' …' : '')]} />
        </div>
      )}
      {p.scrap.length > 0 && <p className="mt-2 text-[11.5px] text-slate-500">Scrap lines are billed separately and do not touch the FG sheet.</p>}
    </div>
  )
}

/** The dispatch was filled from a billing email (Dispatch → From email / the email's "Make dispatch entry"). */
function MailBillBanner({ b, onClear }) {
  const p = b.proposal
  const h = b.header || {}
  const wip = p.unmatched.filter((u) => u.in_wip)
  const lost = p.unmatched.filter((u) => !u.in_wip)
  const sz = (u) => `${u.coil || '—'} ${u.width || ''}${u.length && u.length !== 'COIL' ? ` × ${u.length}` : ''} (${n3(u.qty)})`
  return (
    <div className="rounded-xl border border-brand-200 bg-brand-50/40 p-3.5" data-testid="mail-bill-banner">
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 flex-1 items-start gap-2.5">
          <div className="rounded-lg bg-white p-1.5 text-brand-600 ring-1 ring-brand-100"><Mail size={16} /></div>
          <div>
            <div className="text-[13.5px] font-semibold text-slate-900">From billing email · {b.mail.subject}</div>
            <div className="text-[12px] text-slate-600">
              {b.block.lines.length} billed line(s) · {n3(b.block.qty)} MT billed · received {fmtDT(b.mail.sent_at)}
              {h.vehicle && <> · vehicle <b className="font-mono">{h.vehicle}</b></>}
              {h.payment_terms && <> · terms {h.payment_terms}</>}
              {b.block.challans?.length > 0 && <> · challan {b.block.challans.slice(0, 4).join(', ')}{b.block.challans.length > 4 ? ' …' : ''}</>}
            </div>
            {h.charges?.length > 0 && <div className="mt-0.5 text-[11.5px] text-slate-500">{h.charges.map((c) => `${c.label} ${c.text}`).join(' · ')}</div>}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <Link to={`/mail?box=all&m=${b.mail.id}`} className="rounded-md px-2 py-1 text-[12px] font-medium text-brand-700 hover:bg-white">Open email</Link>
          <button onClick={onClear} className="rounded-md p-1 text-slate-400 hover:bg-white hover:text-slate-600" title="Detach the billing email"><X size={15} /></button>
        </div>
      </div>
      <div className="mt-2.5 grid gap-2 text-[12px] sm:grid-cols-3">
        <div className="rounded-lg bg-white px-3 py-1.5 ring-1 ring-slate-200"><span className="text-slate-500">Matched FG rows</span> <b className="tabular float-right">{p.lines.length} · {n3(p.matched_fg)}</b></div>
        <div className="rounded-lg bg-white px-3 py-1.5 ring-1 ring-slate-200"><span className="text-slate-500">Billed for these rows</span> <b className="tabular float-right">{n3(p.billed_matched)}</b></div>
        <div className="rounded-lg bg-white px-3 py-1.5 ring-1 ring-slate-200"><span className="text-slate-500">Lines not matched</span> <b className="tabular float-right">{p.unmatched.length}</b></div>
      </div>
      <div className="mt-2.5 space-y-1.5">
        <Notes tone="info" items={['Pre-filled from the email — check the ticked FG rows, the invoice number and the date, then post. Nothing is posted until you press Post dispatch.']} />
        {wip.length > 0 && <Notes tone="warn" items={[`${wip.length} billed line(s) are still in WIP — enter their FG first (FG Entry), then open this email again: ` + wip.slice(0, 6).map(sz).join(' · ') + (wip.length > 6 ? ' …' : '')]} />}
        {lost.length > 0 && <Notes tone="warn" items={[`${lost.length} billed line(s) have no pending FG row and are not in WIP: ` + lost.slice(0, 6).map(sz).join(' · ') + (lost.length > 6 ? ' …' : '')]} />}
        {b.no_qty?.length > 0 && <Notes tone="warn" items={[`${b.no_qty.length} line(s) in the email have no weight (QTY): ` + b.no_qty.slice(0, 4).map((u) => `${u.coil} ${u.width || ''}${u.length && u.length !== 'COIL' ? ` × ${u.length}` : ''}`).join(' · ')]} />}
      </div>
    </div>
  )
}

/** The invoice PDF this dispatch was prepared from (Dispatch → From invoices). */
function InvoiceDocBanner({ b, onClear }) {
  const d = b.invoice_doc
  const [open, setOpen] = useState(false)
  const chk = d.check || []
  const bad = chk.filter((x) => x.state !== 'ok').length
  return (
    <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-3.5" data-testid="inv-doc-banner">
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 flex-1 items-start gap-2.5">
          <div className="rounded-lg bg-white p-1.5 text-indigo-600 ring-1 ring-indigo-100"><FileText size={16} /></div>
          <div className="min-w-0">
            <div className="text-[13.5px] font-semibold text-slate-900">Invoice PDF · {d.invoice_text}{d.date ? ` · ${dmy(d.date)}` : ''}</div>
            <div className="text-[12px] text-slate-600">
              {d.customer_name} · {n3(d.total_qty)} MT on the invoice · {d.items.length} item(s){d.vehicle ? <> · vehicle <b className="font-mono">{d.vehicle}</b></> : null}
              {' · '}{d.source === 'invoice' ? 'no billing details found — matched from the invoice items' : d.source.startsWith('mail:') ? 'billing details from the email' : 'billing details from the billing table'}
            </div>
            {chk.length > 0 && <div className={clsx('mt-0.5 text-[11.5px]', bad ? 'text-amber-800' : 'text-emerald-700')}>{bad ? `${bad} of ${chk.length} invoice item(s) differ from the billing details — check them` : `All ${chk.length} invoice items match the billing details`}</div>}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {chk.length > 0 && <button onClick={() => setOpen((o) => !o)} className="rounded-md px-2 py-1 text-[12px] font-medium text-indigo-700 hover:bg-white">{open ? 'Hide check' : 'Item check'}</button>}
          <a href={authUrl(invoiceApi.pdfUrl(d.batch, d.idx))} target="_blank" rel="noreferrer" className="rounded-md px-2 py-1 text-[12px] font-medium text-indigo-700 hover:bg-white">Open PDF</a>
          <button onClick={onClear} className="rounded-md p-1 text-slate-400 hover:bg-white hover:text-slate-600" title="Detach the invoice"><X size={15} /></button>
        </div>
      </div>
      {open && <div className="mt-2.5"><CheckTable check={chk} /></div>}
      {d.source === 'invoice' && b.proposal.unmatched.length > 0 && (
        <div className="mt-2.5"><Notes tone="warn" items={[`${b.proposal.unmatched.length} invoice item(s) have no pending FG row: ` + b.proposal.unmatched.slice(0, 6).map((u) => `${u.coil || '—'} ${u.width || ''} (${n3(u.qty)})${u.in_wip ? ' — still in WIP' : ''}`).join(' · ')]} /></div>
      )}
    </div>
  )
}

/** Billed lines per coil + width and how they were spread over the FG rows; the leftover pcs can be added per group. */
function GroupsPanel({ b, draft, setDraft }) {
  const groups = b.proposal.groups || []
  const [open, setOpen] = useState(() => groups.some((g) => g.mode !== 'exact'))
  if (!groups.length) return null
  const odd = groups.filter((g) => g.mode !== 'exact').length
  const apply = (g, on) => setDraft((d) => {
    const sel = { ...d.sel }
    ;(on ? g.alloc_all : g.alloc).forEach((l) => { sel[l.row] = selOf(l) })
    return { ...d, sel, leftover: { ...d.leftover, [g.id]: on } }
  })
  const lo = b.proposal.leftover
  const allOn = groups.filter((g) => g.leftover).every((g) => draft.leftover?.[g.id])
  return (
    <Card data-testid="groups-panel">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
        <button onClick={() => setOpen((o) => !o)} className="flex items-center gap-2 text-left">
          <span className="text-[13px] font-semibold text-slate-900">Billing → FG by coil</span>
          <span className="text-[12px] text-slate-500">{groups.length} group(s){odd ? ` · ${odd} not 1 : 1` : ' · every pc matches'}{lo?.groups ? ` · ${fmtN(lo.nos)} pc(s) / ${n3(lo.qty)} MT left over` : ''}</span>
          <span className="text-[11.5px] font-medium text-brand-700">{open ? 'hide' : 'show'}</span>
        </button>
        {lo?.groups > 1 && (
          <Button size="sm" variant="secondary" data-testid="leftover-all" onClick={() => groups.filter((g) => g.leftover).forEach((g) => apply(g, !allOn))}>
            {allOn ? 'Keep all leftovers pending' : `Dispatch all leftovers (+${n3(lo.qty)})`}
          </Button>
        )}
      </div>
      {open && (
        <div className="divide-y divide-slate-100 border-t border-slate-100">
          {groups.map((g) => {
            const m = GMODE[g.mode] || GMODE.weight
            const on = !!draft.leftover?.[g.id]
            return (
              <div key={g.id} className="px-4 py-2.5" data-testid="bill-group" data-mode={g.mode}>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12.5px]">
                  <span className="font-mono font-semibold text-slate-900">{g.coils.join(' / ') || '—'}</span>
                  <span className="text-slate-500">{g.width}</span>
                  <Badge tone={m.tone}>{m.label}</Badge>
                  <span className="tabular text-slate-600">billed {fmtN(g.billed_nos)} pcs · {n3(g.billed_qty)}</span>
                  {g.fg_nos != null && <span className="tabular text-slate-600">FG {fmtN(g.fg_nos)} pcs · {n3(g.fg_qty)}</span>}
                  {g.mode === 'spread' && g.leftover && (
                    <span className="tabular rounded bg-sky-50 px-1.5 py-0.5 text-[11.5px] font-medium text-sky-800" data-testid="group-factor">
                      {g.left_rule === 'billed_pc' ? `leftover at billed ${g.left_per_pc?.toFixed(4)} MT / pc` : `leftover = FG ${n3(g.fg_qty)} − billed ${n3(g.billed_qty)} = ${n3(g.leftover.qty)}`}
                    </span>
                  )}
                  {g.leftover && (
                    <label className="ml-auto flex cursor-pointer items-center gap-1.5 text-[12px] text-slate-700" data-testid="leftover-toggle">
                      <input type="checkbox" checked={on} onChange={(e) => apply(g, e.target.checked)} className="h-4 w-4 accent-brand-600" />
                      Dispatch the leftover {fmtN(g.leftover.nos)} pc(s) too <b className="tabular">+{n3(g.leftover.qty)}</b>
                    </label>
                  )}
                </div>
                {g.lines?.length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1.5 text-[11.5px]">
                    {g.lines.map((l) => (
                      <span key={l.r} className="tabular rounded-md bg-slate-50 px-1.5 py-0.5 text-slate-600 ring-1 ring-slate-200">
                        {l.length || 'COIL'} · {fmtN(l.nos)} pcs · billed {n3(l.billed_qty)}{Math.abs((l.qty || 0) - (l.billed_qty || 0)) > 0.0005 ? ` → ${n3(l.qty)}` : ''}
                        {l.rows?.length > 0 && <span className="text-slate-400"> · row {l.rows.map(([rn, p]) => `${rn}${p != null ? ` (${fmtN(p)})` : ''}`).join(', ')}</span>}
                      </span>
                    ))}
                    {g.leftover && <span className={clsx('tabular rounded-md px-1.5 py-0.5 ring-1', on ? 'bg-brand-50 text-brand-800 ring-brand-200' : 'bg-amber-50 text-amber-800 ring-amber-200')} data-testid="leftover-line">leftover · {fmtN(g.leftover.nos)} pc(s) · {n3(g.leftover.qty)} · {on ? 'goes on this invoice' : 'stays pending'}</span>}
                  </div>
                )}
                {g.notes?.length > 0 && <div className="mt-1 text-[11.5px] text-slate-500">{g.notes.join(' · ')}</div>}
              </div>
            )
          })}
        </div>
      )}
    </Card>
  )
}

function NewDispatch({ customers, draft, setDraft, onPosted }) {
  const toast = useToast()
  const [pend, setPend] = useState(null)
  const [q, setQ] = useState('')
  const [pv, setPv] = useState(null)
  const [checking, setChecking] = useState(false)
  const [posting, setPosting] = useState(false)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [rulesOpen, setRulesOpen] = useState(false)
  const [rulesOverride, setRulesOverride] = useState(null)
  const auth = useAuth()
  const abort = useRef(null)
  const cust = draft.customer
  const R = rulesOverride || pend?.tolerance || TOL_DEFAULT

  useEffect(() => {
    if (!cust) { setPend(null); return }
    setPend(null)
    dispatchApi.pending(cust).then((r) => {
      setPend(r)
      setDraft((d) => (d.customer === cust && !d.invoice_no ? { ...d, invoice_no: String(r.next_invoice) } : d))
    }).catch((e) => setPend({ error: e.message, rows: [] }))
  }, [cust, setDraft])

  const selRows = Object.keys(draft.sel).map(Number)
  const payload = useMemo(() => ({
    customer: cust, invoice_no: draft.invoice_no, dispatch_date: draft.dispatch_date, note: draft.note,
    lines: selRows.map((row) => {
      const s = draft.sel[row]
      const mode = s.mode || 'part'
      return { row, qty: s.qty, nos: s.nos, mode, bal_qty: mode === 'part' && s.bal_qty != null ? s.bal_qty : null, billing: s.billing }
    }),
    billing: draft.billing ? {
      id: draft.billing.block.id, invoice: draft.billing.block.invoice, sheet: draft.billing.block.sheet, qty: draft.billing.proposal.billed_matched,
      ...(draft.billing.block.mail_id ? { mail_id: draft.billing.block.mail_id, subject: draft.billing.mail?.subject, vehicle: draft.billing.header?.vehicle || null, billed_total: draft.billing.block.qty } : {}),
      ...(draft.billing.invoice_doc ? { invoice_pdf: { batch: draft.billing.invoice_doc.batch, idx: draft.billing.invoice_doc.idx, file: draft.billing.invoice_doc.file, invoice: draft.billing.invoice_doc.invoice_text, qty: draft.billing.invoice_doc.total_qty, source: draft.billing.invoice_doc.source } } : {}),
    } : null,
  }), [cust, draft]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!cust || !selRows.length) { setPv(null); return undefined }
    const t = setTimeout(() => {
      abort.current?.abort()
      const ac = new AbortController()
      abort.current = ac
      setChecking(true)
      dispatchApi.preview(payload, ac.signal).then((r) => setPv(r))
        .catch((e) => { if (e.name !== 'AbortError') setPv({ ok: false, errors: [e.message] }) })
        .finally(() => setChecking(false))
    }, 350)
    return () => clearTimeout(t)
  }, [payload]) // eslint-disable-line react-hooks/exhaustive-deps

  const rows = useMemo(() => {
    const k = norm(q)
    const all = pend?.rows || []
    return all.filter((r) => draft.sel[r.row] || !k || norm(r.coil).includes(k) || norm(r.width).includes(k))
      .sort((a, b) => (draft.billing ? (draft.sel[b.row] ? 1 : 0) - (draft.sel[a.row] ? 1 : 0) : 0))   // billing rows on top
  }, [pend, q, draft.sel, draft.billing])
  const toggle = (r) => setDraft((d) => {
    const sel = { ...d.sel }
    if (sel[r.row]) delete sel[r.row]
    else sel[r.row] = { qty: r.qty, nos: r.nos, mode: 'part' }
    return { ...d, sel }
  })
  const setSel = (row, patch) => setDraft((d) => ({ ...d, sel: { ...d.sel, [row]: { ...d.sel[row], ...patch } } }))
  const selectCoil = (coil) => setDraft((d) => {
    const sel = { ...d.sel }
    ;(pend?.rows || []).filter((r) => r.coil === coil).forEach((r) => { if (!sel[r.row]) sel[r.row] = { qty: r.qty, nos: r.nos, mode: 'part' } })
    return { ...d, sel }
  })

  const post = async (confirmDanger = false) => {
    setPosting(true)
    try {
      const r = await dispatchApi.post({ ...payload, confirm_danger: !!confirmDanger })
      const bal = r.excel.fg.balance_rows.length
      toast.success(`Invoice ${r.dispatch.invoice_text} dispatched`, `${r.totals.rows} FG row(s) · ${n3(r.totals.qty)} MT · ${r.excel.rm.rows.length} RM row(s) updated${bal ? ` · ${bal} balance row(s) added` : ''}`)
      setConfirmOpen(false)
      setDraft(emptyDraft())
      onPosted?.(r)
    } catch (e) {
      toast.error('Dispatch not saved', e.errors?.[0] || e.message)
    } finally { setPosting(false) }
  }

  const errs = pv?.errors || []
  const warns = pv?.warnings || []
  const totalSel = selRows.reduce((s, r) => s + Number(draft.sel[r].qty || 0), 0)
  return (
    <div className="space-y-4">
      <ConfirmDispatch open={confirmOpen} onClose={() => setConfirmOpen(false)} pend={pend} draft={draft} setSel={setSel} pv={pv}
        checking={checking} posting={posting} onPost={post} R={R} />
      <ToleranceRulesModal open={rulesOpen} onClose={() => setRulesOpen(false)} onSaved={(t) => setRulesOverride(t)} />
      <Card className="p-4">
        <div className="flex flex-wrap items-center gap-3">
          <span className="text-[12px] font-semibold tracking-wide text-slate-500 uppercase">Customer</span>
          <div className="flex flex-wrap gap-1.5">
            {customers.map((c) => (
              <button key={c.code} onClick={() => setDraft({ ...emptyDraft(), customer: c.code })}
                className={clsx('rounded-lg px-3 py-1.5 text-[12.5px] font-medium ring-1 transition', cust === c.code ? 'bg-brand-600 text-white ring-brand-600' : 'bg-white text-slate-600 ring-slate-200 hover:ring-brand-300')}>
                {c.code}
              </button>
            ))}
          </div>
        </div>
      </Card>
      {draft.billing?.invoice_doc && <InvoiceDocBanner b={draft.billing} onClear={() => setDraft((d) => ({ ...d, billing: null, leftover: {} }))} />}
      {draft.billing && <BillingBanner b={draft.billing} onClear={() => setDraft((d) => ({ ...d, billing: null, leftover: {} }))} />}
      {draft.billing && cust && <GroupsPanel key={draft.billing.block.id} b={draft.billing} draft={draft} setDraft={setDraft} />}
      {!cust ? (
        <Card><EmptyState icon={Truck} title="Choose a customer" message="Pick the customer, tick the FG rows on the invoice — or open the Billing tables tab and load an invoice straight from BILLING DETAILS." /></Card>
      ) : !pend ? <Card><Spinner /></Card> : pend.error ? <Notes items={[pend.error]} tone="error" /> : (
        <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
              <div>
                <div className="text-[13.5px] font-semibold text-slate-900">Pending FG · {pend.sheet}</div>
                <div className="text-[12px] text-slate-500">{pend.rows.length} rows · {pend.coils} coils · {n3(pend.total)} MT waiting for dispatch</div>
              </div>
              <div className="relative w-full max-w-xs">
                <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter coil or width…"
                  className="h-9 w-full rounded-lg border border-slate-200 pr-3 pl-9 text-sm outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10" />
              </div>
            </div>
            {pend.rows.length === 0 ? <EmptyState icon={CheckCircle2} title="No pending FG" message={`Every FG row in ${pend.sheet} already carries an invoice.`} /> : (
              <div className="max-h-[62vh] overflow-auto">
                <table className="w-full text-[12.5px]">
                  <thead className="sticky top-0 z-10 border-b border-slate-100 bg-slate-50 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
                    <tr>
                      <th className="w-8 px-3 py-2" /><th className="px-2 py-2 text-left">Row</th><th className="px-2 py-2 text-left">Coil</th><th className="px-2 py-2 text-left">Size</th>
                      <th className="px-2 py-2 text-right">Nos</th><th className="px-2 py-2 text-right">FG QTY</th><th className="px-2 py-2 text-left">Processed</th>
                      <th className="px-2 py-2 text-right">Dispatch QTY</th><th className="px-2 py-2 text-right">Nos</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {rows.map((r) => {
                      const s = draft.sel[r.row]
                      const ls = s ? lineState(r.qty, s.qty, s.mode, R, s.bal_qty) : null
                      const part = ls?.kind === 'part'
                      const pb = ls?.kind === 'partbal'
                      const billedQ = s?.billing?.qty
                      return (
                        <tr key={r.row} className={clsx('transition', s ? 'bg-brand-50/50' : 'hover:bg-slate-50/70')}>
                          <td className="px-3 py-1.5"><input type="checkbox" checked={!!s} onChange={() => toggle(r)} className="h-4 w-4 accent-brand-600" /></td>
                          <td className="px-2 py-1.5 font-mono text-[11.5px] text-slate-400">{r.row}</td>
                          <td className="px-2 py-1.5">
                            <button onClick={() => selectCoil(r.coil)} title="Select every pending row of this coil" className="font-mono text-[12px] font-medium text-slate-800 hover:text-brand-700 hover:underline">{r.coil}</button>
                            {r.fg_batch && <span className="ml-1.5 text-[10.5px] text-emerald-700">app FG #{r.fg_batch}</span>}
                          </td>
                          <td className="px-2 py-1.5 whitespace-nowrap">{r.width} × {r.length || 'COIL'}</td>
                          <td className="tabular px-2 py-1.5 text-right text-slate-600">{r.nos ?? '—'}</td>
                          <td className="tabular px-2 py-1.5 text-right font-semibold">{n3(r.qty)}</td>
                          <td className="px-2 py-1.5 whitespace-nowrap text-slate-500">{dmy(r.process_date)}<span className={clsx('ml-1 text-[11px]', r.days > 30 ? 'text-amber-700' : 'text-slate-400')}>{r.days != null ? `${r.days}d` : ''}</span></td>
                          <td className="px-2 py-1.5 text-right">
                            {s && <input value={s.qty} inputMode="decimal" data-testid="disp-qty" onChange={(e) => setSel(r.row, { qty: e.target.value })} className={clsx(inputSm, 'w-20 text-right font-semibold', part && 'border-sky-300 bg-sky-50', ls.level === 'warn' && 'border-amber-300 bg-amber-50', ls.level === 'danger' && 'border-red-300 bg-red-50')} />}
                            {s && (ls.kind === 'plus' || ls.kind === 'minus' || (pb && ls.diff !== 0)) && <div className="mt-0.5"><ScrapChip diff={ls.diff} level={ls.level} /></div>}
                            {s && pb && (
                              <button onClick={() => setSel(r.row, { mode: 'full', qty: (Number(s.qty || 0) + Number(s.bal_qty)).toFixed(3), nos: r.nos, bal_qty: null })} data-testid="partbal-all"
                                title="Dispatch the whole FG row — the leftover pieces go on this invoice with their remaining weight" className="mt-0.5 block w-full text-right text-[10.5px] text-sky-800 hover:underline">
                                {r.nos != null && s.nos ? `${fmtN(Number(r.nos) - Number(s.nos))} pc(s)` : 'balance'} {n3(s.bal_qty)} stays pending · send all?
                              </button>
                            )}
                            {s && (part || ls.kind === 'minus') && (
                              <button onClick={() => setSel(r.row, { mode: part ? 'full' : 'part' })} data-testid="mode-toggle" className="mt-0.5 block w-full text-right text-[10.5px] text-slate-500 hover:text-brand-700 hover:underline"
                                title={part ? 'The whole row goes at this weight — the FG weight was too high, the rest goes back to scrap' : 'Only this much goes — the balance stays as its own pending row'}>
                                {part ? `${(r.qty - Number(s.qty)).toFixed(3)} stays pending · whole row?` : 'part dispatch instead?'}
                              </button>
                            )}
                            {s && billedQ != null && Math.abs(billedQ - Number(s.qty || 0)) > 0.0005 && (
                              <button onClick={() => setSel(r.row, s.bal0 != null ? { qty: String(billedQ), mode: 'part', bal_qty: s.bal0, nos: s.billing.nos ?? s.nos } : { qty: String(billedQ), mode: billedQ < r.qty ? 'full' : s.mode })} className="mt-0.5 block w-full text-right text-[10.5px] text-brand-700 hover:underline">use billed {n3(billedQ)}</button>
                            )}
                            {s && !pb && billedQ != null && Math.abs(billedQ - Number(s.qty || 0)) <= 0.0005 && Math.abs(r.qty - Number(s.qty || 0)) > 0.0005 && (
                              <div className="mt-0.5 text-right text-[10.5px] text-slate-400">billed · FG {n3(r.qty)}</div>
                            )}
                          </td>
                          <td className="px-2 py-1.5 text-right">
                            {s && <input value={s.nos ?? ''} inputMode="decimal" onChange={(e) => setSel(r.row, { nos: e.target.value })} className={clsx(inputSm, 'w-14 text-right')} />}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card className="space-y-3 p-4 xl:sticky xl:top-4">
            <div className="flex items-center gap-2">
              <div className="rounded-lg bg-brand-50 p-1.5 text-brand-600"><FileText size={16} /></div>
              <div className="text-[14px] font-semibold text-slate-900">Invoice</div>
              {pend.last_invoice && <span className="ml-auto text-[11.5px] text-slate-500">last {cust}: {pend.last_invoice}</span>}
              {auth?.can?.('settings.manage') && <button onClick={() => setRulesOpen(true)} data-testid="rules-open" className={clsx('rounded-md px-1.5 py-0.5 text-[11px] font-medium text-brand-700 hover:bg-brand-50', !pend.last_invoice && 'ml-auto')} title="Weight tolerance rules">Rules</button>}
            </div>
            <div className="grid grid-cols-2 gap-2">
              <label className="text-[12px] text-slate-600">Invoice no.
                <input value={draft.invoice_no} inputMode="numeric" data-testid="disp-invoice" onChange={(e) => setDraft((d) => ({ ...d, invoice_no: e.target.value.replace(/\D/g, ''), invoice_suggested: false }))}
                  className="mt-0.5 h-9 w-full rounded-lg border border-slate-200 px-3 text-[14px] font-semibold outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10" />
              </label>
              <label className="text-[12px] text-slate-600">Dispatch date
                <input type="date" data-testid="disp-date" value={draft.dispatch_date} max={todayIso()} onChange={(e) => setDraft((d) => ({ ...d, dispatch_date: e.target.value }))}
                  className="mt-0.5 h-9 w-full rounded-lg border border-slate-200 px-2 text-[13px] outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10" />
              </label>
            </div>
            <div className="rounded-lg bg-slate-50 px-3 py-2 text-[12px] text-slate-600">
              Written to the FG sheet as <span className="font-mono font-semibold text-slate-900">{pv?.invoice_text || (draft.invoice_no ? pend.sample_invoice.replace(/\d+$/, draft.invoice_no) : '—')}</span>
              {' '}· date as {pend.date_kind === 'n' ? 'a real date' : 'dd.mm.yyyy text'} · next free no. {pend.next_invoice}
            </div>
            {draft.invoice_suggested && <div className="rounded-lg bg-amber-50 px-3 py-1.5 text-[11.5px] text-amber-800 ring-1 ring-amber-200" data-testid="disp-inv-suggested">The billing email has no invoice number — {draft.invoice_no} is the next free number. Change it to the number on the invoice.</div>}
            <input value={draft.note} data-testid="disp-note" onChange={(e) => setDraft((d) => ({ ...d, note: e.target.value }))} placeholder="Note (optional — vehicle, LR no.…)"
              className="h-9 w-full rounded-lg border border-slate-200 px-3 text-[13px] outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10" />
            <div className="grid grid-cols-3 gap-2">
              <Stat label="FG rows" value={selRows.length} />
              <Stat label="Quantity" value={n3(totalSel)} sub={pv?.totals?.excess > 0.0005 ? `FG ${n3(pv.totals.fg)} + scrap ${n3(pv.totals.excess)}` : undefined} />
              <Stat label="Part rows" value={pv?.totals?.partial ?? 0} />
            </div>
            {checking && <div className="flex items-center gap-2 text-[12px] text-slate-500"><Loader2 size={13} className="animate-spin" /> Checking…</div>}
            {!selRows.length && <Notes tone="info" items={['Tick the FG rows that go on this invoice. Lower the quantity for a part dispatch — the balance stays as its own pending row. A quantity above the FG row is allowed: the extra comes out of the coil\'s scrap (warning from 0.500 MT on coils under 10 MT; coils of 10 MT and more may carry up to 1.000 MT).']} />}
            <Notes items={errs} tone="error" />
            <Notes items={warns} tone="warn" />
            <Notes items={pv?.info} tone="info" />
            {pv?.coils?.length > 0 && (
              <div className="space-y-2">
                {pv.coils.map((k) => (
                  <div key={k.coil_id}>
                    <div className="mb-1 flex items-center gap-2 text-[12px]"><span className="font-mono font-semibold text-slate-800">{k.coil_no}</span>{k.closes && <Badge tone="closed">coil closes</Badge>}{k.excess > 0.0005 && <Badge tone={k.excess_rule?.level === 'block' ? 'mismatch' : k.excess_rule?.level === 'warn' ? 'warning' : 'neutral'}>+{n3(k.excess)} from scrap</Badge>}<span className="tabular ml-auto text-slate-500">{n3(k.qty)} MT</span></div>
                    <StockChange before={k.before} after={k.after} fields={['avail_fg', 'dispatched', 'scrap']} />
                  </div>
                ))}
              </div>
            )}
            {(pv?.totals?.adjusted > 0) && (
              <div className={clsx('rounded-lg px-3 py-2 text-[12px] ring-1', pv.totals.danger ? 'bg-red-50 text-red-800 ring-red-200' : pv.totals.warn ? 'bg-amber-50 text-amber-800 ring-amber-200' : 'bg-emerald-50 text-emerald-800 ring-emerald-200')} data-testid="tol-summary">
                {pv.totals.adjusted} row(s) take the billed weight · scrap {pv.totals.adjust > 0 ? '+' : '−'}{Math.abs(pv.totals.adjust).toFixed(3)} MT
                {pv.totals.danger ? ` · ${pv.totals.danger} red` : ''}{pv.totals.warn ? ` · ${pv.totals.warn} yellow` : ''}
              </div>
            )}
            <Notes items={pv?.danger} tone="error" />
            <div className="flex items-center justify-end gap-3 border-t border-slate-100 pt-3">
              <Button onClick={() => setConfirmOpen(true)} disabled={!pv?.ok || checking || posting} data-testid="post-open">
                {posting ? <Loader2 size={15} className="animate-spin" /> : <Send size={15} />} {posting ? 'Posting…' : 'Post dispatch…'}
              </Button>
            </div>
          </Card>
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------- billing tables
const OPEN_ST = ['ready', 'partial', 'awaiting_fg']
const stRank = (s) => (OPEN_ST.includes(s) ? 0 : s === 'dispatched' ? 2 : 1)
const DONE_HOW = {
  invoice: 'Invoice number found in the FG sheet',
  posted: 'Dispatch posted in the app',
  coils: 'All billed coils already dispatched in the FG sheet',
}
const size = (r) => [r.thick, r.width, r.length].filter((v) => v != null && v !== '').join(' × ')

/** A billing table that is already invoiced: its billed lines next to the FG entries that carry the dispatch. */
function BillEntries({ b, onClose, openDispatch }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => { dispatchApi.block(b.id).then(setD).catch((e) => setErr(e.message)) }, [b.id])
  const done = d?.done
  const lines = d?.block?.lines || []
  const rows = done?.rows || []
  const billed = d?.block?.qty ?? b.qty
  const fgq = rows.reduce((a, r) => a + (r.qty || 0), 0)
  const diff = rows.length ? fgq - billed : null
  const did = done?.dispatch_id || b.dispatch_id
  return (
    <Modal open onClose={onClose} width="max-w-4xl" icon={CheckCheck}
      title={`Done · ${b.invoice ? `invoice ${b.invoice}` : 'no invoice no. in the table'} · ${b.customer || b.sheet}`}
      subtitle={`${b.sheet} · row ${b.row} — ${DONE_HOW[done?.how || b.done_how] || 'Already dispatched'}${(done?.invoices || b.done_invoices || []).length ? ` · ${(done?.invoices || b.done_invoices).join(', ')}` : ''}`}
      footer={<>
        <div className="flex-1 text-[12px] text-slate-500">This table is still in the billing details file, but nothing is left to dispatch.</div>
        {did && <Button size="sm" variant="secondary" onClick={() => { onClose(); openDispatch(did) }}><Truck size={14} /> Open dispatch</Button>}
        <Button size="sm" onClick={onClose}>Close</Button>
      </>}>
      {err && <Notes items={[err]} tone="error" />}
      {!d && !err && <Spinner />}
      {d && (
        <div className="space-y-4" data-testid="bill-entries">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Stat label="Billed" value={n3(billed)} tone="text-brand-800" />
            <Stat label="FG dispatched" value={rows.length ? n3(fgq) : '—'} />
            <Stat label="Diff" value={diff == null ? '—' : `${diff > 0 ? '+' : ''}${diff.toFixed(3)}`} tone={diff != null && Math.abs(diff) >= 0.0005 ? 'text-amber-700' : 'text-emerald-700'} />
            <Stat label="FG entries" value={rows.length} />
          </div>
          <div>
            <div className="mb-1.5 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">FG entries (already dispatched)</div>
            {rows.length === 0 ? <Notes items={['The dispatch was posted in the app — open it to see its rows.']} /> : (
              <div className="max-h-[34vh] overflow-auto rounded-lg border border-slate-200">
                <table className="w-full text-[12px]">
                  <thead className="sticky top-0 bg-slate-50 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
                    <tr><th className="px-3 py-1.5 text-left">FG row</th><th className="px-3 py-1.5 text-left">Coil</th><th className="px-3 py-1.5 text-left">Size</th>
                      <th className="px-3 py-1.5 text-right">Nos</th><th className="px-3 py-1.5 text-right">Qty</th><th className="px-3 py-1.5 text-left">Dispatched</th><th className="px-3 py-1.5 text-left">Invoice</th></tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {rows.map((r) => (
                      <tr key={r.row}>
                        <td className="tabular px-3 py-1.5 text-slate-500">{r.row}</td>
                        <td className="px-3 py-1.5 font-mono text-[11.5px]">{r.coil}</td>
                        <td className="px-3 py-1.5 text-slate-600">{size(r) || '—'}</td>
                        <td className="tabular px-3 py-1.5 text-right">{r.nos ?? '—'}</td>
                        <td className="tabular px-3 py-1.5 text-right font-semibold">{n3(r.qty)}</td>
                        <td className="px-3 py-1.5 text-slate-600">{r.dispatch_date ? dmy(r.dispatch_date) : '—'}</td>
                        <td className="px-3 py-1.5 text-slate-600">{r.invoice || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
          <div>
            <div className="mb-1.5 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Billed lines (billing details)</div>
            <div className="max-h-[30vh] overflow-auto rounded-lg border border-slate-200">
              <table className="w-full text-[12px]">
                <thead className="sticky top-0 bg-slate-50 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
                  <tr><th className="px-3 py-1.5 text-left">Coil</th><th className="px-3 py-1.5 text-left">Description</th><th className="px-3 py-1.5 text-left">Size</th>
                    <th className="px-3 py-1.5 text-right">Nos</th><th className="px-3 py-1.5 text-right">Qty</th><th className="px-3 py-1.5 text-left">Challan</th></tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {lines.map((l, i) => (
                    <tr key={`${l.r}-${i}`} className={l.scrap ? 'text-slate-400' : ''}>
                      <td className="px-3 py-1.5 font-mono text-[11.5px]">{l.coil || '—'}</td>
                      <td className="max-w-[260px] truncate px-3 py-1.5 text-slate-600" title={l.desc || ''}>{l.desc || '—'}</td>
                      <td className="px-3 py-1.5 text-slate-600">{size(l) || '—'}</td>
                      <td className="tabular px-3 py-1.5 text-right">{l.nos ?? '—'}</td>
                      <td className="tabular px-3 py-1.5 text-right font-semibold">{l.qty != null ? n3(l.qty) : '—'}</td>
                      <td className="px-3 py-1.5 text-[11.5px] text-slate-500">{l.challan || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </Modal>
  )
}

function BillingTables({ onLoad, reloadKey, openDispatch }) {
  const toast = useToast()
  const [data, setData] = useState(null)
  const [status, setStatus] = useState('all')        // every table is listed; done ones are marked, not hidden
  const [cust, setCust] = useState('all')
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(null)
  const [view, setView] = useState(null)
  const [askRemove, setAskRemove] = useState(false)
  const [uploading, setUploading] = useState(false)
  const fileRef = useRef(null)
  const load = useCallback(() => { setData(null); dispatchApi.billing().then(setData).catch((e) => setData({ error: e.message, blocks: [] })) }, [])
  useEffect(() => { load() }, [load, reloadKey])
  const upload = async (f) => {
    if (!f) return
    setUploading(true)
    try {
      const m = await dispatchApi.uploadBilling(f)
      toast.success('Billing details uploaded', `${m.tables} billing tables in ${m.sheets.join(', ')}`)
      load()
    } catch (e) { toast.error('Upload failed', e.message) } finally { setUploading(false); if (fileRef.current) fileRef.current.value = '' }
  }
  const removeFile = async () => {
    try {
      const r = await dispatchApi.removeBilling()
      toast.success('Billing details removed', `${r.removed} · ${r.tables ?? 0} billing tables`)
      setAskRemove(false); load()
    } catch (e) { toast.error('Could not remove', e.message) }
  }
  const prepare = async (b) => {
    setBusy(b.id)
    try { onLoad(await dispatchApi.block(b.id)) } catch (e) { toast.error('Could not load the billing table', e.message) } finally { setBusy(null) }
  }
  const blocks = useMemo(() => {
    const k = q.trim()
    return (data?.blocks || []).filter((b) => (cust === 'all' || b.customer === cust)
      && (status === 'all' || (status === 'open' ? OPEN_ST.includes(b.status)
        : status === 'unmatched' ? !OPEN_ST.includes(b.status) && b.status !== 'dispatched' : b.status === status))
      && (!k || String(b.invoice || '').includes(k) || b.coils.some((c) => c.toUpperCase().includes(k.toUpperCase()))))
      .sort((a, b) => stRank(a.status) - stRank(b.status) || (b.invoice || 0) - (a.invoice || 0) || a.id.localeCompare(b.id))
  }, [data, cust, status, q])
  const all = data?.blocks || []
  const nDone = all.filter((b) => b.status === 'dispatched').length
  const s = data?.summary || {}
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center gap-3 p-4">
        <div className="rounded-lg bg-emerald-50 p-2 text-emerald-600"><FileSpreadsheet size={18} /></div>
        <div className="min-w-0 flex-1">
          {data?.file ? (
            <>
              <div className="text-[13.5px] font-semibold text-slate-900">{data.file.name}</div>
              <div className="text-[12px] text-slate-500">{data.file.tables} billing tables · sheets {data.file.sheets.join(', ')} · uploaded {fmtDT(data.file.uploaded_at)}</div>
            </>
          ) : (
            <>
              <div className="text-[13.5px] font-semibold text-slate-900">No billing details uploaded</div>
              <div className="text-[12px] text-slate-500">Upload BILLING DETAILS.xlsx — each table (invoice number in column A, then COIL / size / QTY lines) becomes a ready-made dispatch.</div>
            </>
          )}
        </div>
        <input ref={fileRef} type="file" accept=".xlsx,.xlsm" className="hidden" onChange={(e) => upload(e.target.files?.[0])} />
        <Button variant={data?.file ? 'secondary' : 'primary'} onClick={() => fileRef.current?.click()} disabled={uploading}>
          {uploading ? <Loader2 size={15} className="animate-spin" /> : <UploadCloud size={15} />} {data?.file ? 'Upload new version' : 'Upload billing details'}
        </Button>
        {data?.file && (
          <Button variant="danger" onClick={() => setAskRemove(true)} disabled={uploading} data-testid="billing-remove" title="Remove the uploaded billing details">
            <Trash2 size={15} /> Remove
          </Button>
        )}
      </Card>
      {data?.file && (
        <div className="stagger grid grid-cols-2 gap-3 lg:grid-cols-4">
          <KpiCard label="Ready to dispatch" value={s.ready ?? 0} unit="tables" icon={CheckCircle2} color="#10b981" sub="every billed line matches pending FG" onClick={() => setStatus('ready')} />
          <KpiCard label="Partly matched" value={s.partial ?? 0} unit="tables" icon={ReceiptText} color="#f59e0b" sub="some lines have no pending FG" onClick={() => setStatus('partial')} />
          <KpiCard label="Waiting for FG" value={s.awaiting_fg ?? 0} unit="tables" icon={Hourglass} color="#0ea5e9" sub="billed coils still in WIP" onClick={() => setStatus('awaiting_fg')} />
          <KpiCard label="Done" value={s.dispatched ?? 0} unit="tables" icon={CheckCheck} color="#64748b" sub="already invoiced — still in the billing file" onClick={() => setStatus('dispatched')} />
        </div>
      )}
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div className="relative w-full max-w-xs">
            <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Invoice no. or coil…"
              className="h-9 w-full rounded-lg border border-slate-200 pr-3 pl-9 text-sm outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10" />
          </div>
          <div className="flex flex-wrap gap-2">
            <Segmented options={[{ id: 'all', label: `All (${all.length})` }, { id: 'open', label: 'To dispatch' }, { id: 'dispatched', label: `Done (${nDone})` }, { id: 'unmatched', label: 'No FG' }]}
              value={['open', 'dispatched', 'unmatched', 'all'].includes(status) ? status : 'all'} onChange={setStatus} />
            <select value={cust} onChange={(e) => setCust(e.target.value)} className="h-9 rounded-lg border border-slate-200 bg-white px-2 text-[13px] outline-none focus:border-brand-500">
              <option value="all">All customers</option>
              {Object.keys(data?.customers || {}).map((c) => <option key={c} value={c}>{c} ({data.customers[c]})</option>)}
            </select>
          </div>
        </div>
        {data?.file && all.length > 0 && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-slate-100 bg-slate-50/60 px-4 py-2 text-[12px] text-slate-600" data-testid="bill-count">
            <span><b className="text-slate-900">{all.length}</b> billing tables in the file</span>
            {Object.entries(data.customers || {}).map(([c, n]) => <span key={c}>{c === '?' ? 'unknown sheet' : c} <b className="tabular text-slate-900">{n}</b></span>)}
            {nDone > 0 && <span className="text-slate-500">· {nDone} done (already invoiced)</span>}
          </div>
        )}
        {!data ? <Spinner /> : data.error ? <div className="p-4"><Notes items={[data.error]} tone="error" /></div> : !data.file ? null : blocks.length === 0 ? (
          <EmptyState icon={ReceiptText} title="No billing tables here" message="Change the filter to see other tables." />
        ) : (
          <div className="max-h-[64vh] overflow-auto">
            <table className="w-full text-[12.5px]">
              <thead className="sticky top-0 z-10 border-b border-slate-100 bg-slate-50 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-2 text-left">Invoice</th><th className="px-3 py-2 text-left">Customer</th><th className="px-3 py-2 text-left">Coils</th>
                  <th className="px-3 py-2 text-right">Lines</th><th className="px-3 py-2 text-right">Billed</th><th className="px-3 py-2 text-right">FG</th><th className="px-3 py-2 text-right">Diff</th>
                  <th className="px-3 py-2 text-left">Challan</th><th className="px-3 py-2 text-left">Status</th><th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {blocks.map((b) => {
                  const st = BSTATUS[b.status] || BSTATUS.unmatched
                  return (
                    <tr key={b.id} className={clsx('hover:bg-slate-50/70', b.status === 'dispatched' && 'bg-slate-50/60 text-slate-500')} data-bill-status={b.status}>
                      <td className="px-4 py-2"><div className="font-semibold text-slate-900">{b.invoice ?? '—'}</div><div className="text-[11px] text-slate-400">{b.sheet} · row {b.row}</div></td>
                      <td className="px-3 py-2"><Badge tone="open">{b.customer || b.sheet}</Badge></td>
                      <td className="max-w-[240px] truncate px-3 py-2 font-mono text-[11.5px] text-slate-600" title={b.coils.join(', ')}>{b.coils.join(', ') || '—'}</td>
                      <td className="tabular px-3 py-2 text-right">{b.lines}</td>
                      <td className="tabular px-3 py-2 text-right font-semibold">{n3(b.qty)}{b.unit === 'kg' && <span className="ml-1 text-[10px] text-slate-400">kg</span>}</td>
                      <td className="tabular px-3 py-2 text-right">{b.fg_qty != null ? n3(b.fg_qty) : '—'}<div className="text-[10.5px] text-slate-400">{b.fg_rows ? `${b.fg_rows} rows` : ''}</div></td>
                      <td className={clsx('tabular px-3 py-2 text-right', b.diff == null ? 'text-slate-300' : Math.abs(b.diff) < 0.0005 ? 'text-emerald-700' : 'text-amber-700')}>{b.diff == null ? '—' : `${b.diff > 0 ? '+' : ''}${b.diff.toFixed(3)}`}</td>
                      <td className="px-3 py-2 text-[11.5px] text-slate-500">{b.challans[0] || '—'}<div>{b.challan_date ? dmy(b.challan_date) : ''}</div></td>
                      <td className="px-3 py-2">
                        <Badge tone={st.tone} dot>{st.label}</Badge>
                        {b.status === 'partial' && <div className="mt-0.5 text-[10.5px] text-slate-500">{b.matched_lines}/{b.matched_lines + b.unmatched_lines} lines{b.wip_lines ? ` · ${b.wip_lines} in WIP` : ''}</div>}
                        {b.status === 'dispatched' && (
                          <div className="mt-0.5 text-[10.5px] text-slate-500">
                            {b.fg_date ? dmy(b.fg_date) : ''}
                            {b.done_how === 'coils' && (b.done_invoices || []).length > 0 && <div>as {b.done_invoices.join(', ')}</div>}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2 text-right whitespace-nowrap">
                        {['ready', 'partial'].includes(b.status) && (
                          <Button size="sm" onClick={() => prepare(b)} disabled={busy === b.id}>{busy === b.id ? <Loader2 size={13} className="animate-spin" /> : <Send size={13} />} Prepare</Button>
                        )}
                        {b.status === 'awaiting_fg' && <Button size="sm" variant="secondary" as={Link} to="/fg"><PackageCheck size={13} /> Enter FG</Button>}
                        {b.status === 'dispatched' && <Button size="sm" variant="secondary" onClick={() => setView(b)} data-testid="bill-entries-btn"><Eye size={13} /> Entries</Button>}
                        {b.dispatch_id && <Button size="sm" variant="secondary" className="ml-1.5" onClick={() => openDispatch(b.dispatch_id)}>Open</Button>}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {view && <BillEntries b={view} onClose={() => setView(null)} openDispatch={openDispatch} />}
      <ConfirmRemove open={askRemove} onClose={() => setAskRemove(false)} onConfirm={removeFile}
        title="Remove the billing details?" confirmLabel="Remove file"
        message={data?.file ? `${data.file.name} — ${data.file.tables} billing tables (${data.file.sheets.join(', ')}) will no longer be listed. Upload it again any time.` : ''} />
    </div>
  )
}

// ---------------------------------------------------------------------------- register
function DispatchDetail({ id, onClose, onChanged }) {
  const toast = useToast()
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  const [rev, setRev] = useState(false)
  const load = useCallback(() => { setD(null); dispatchApi.detail(id).then(setD).catch((e) => setErr(e.message)) }, [id])
  useEffect(() => { load() }, [load])
  const x = d?.dispatch
  return (
    <Modal open onClose={onClose} width="max-w-4xl" icon={Truck}
      title={x ? `Invoice ${x.invoice_text} · ${x.customer_code}` : 'Dispatch'}
      subtitle={x ? `Dispatched ${dmy(x.dispatch_date)} · ${x.billing?.mail_id ? 'from billing email' : x.source === 'billing' ? 'from billing table' : 'manual'} · posted ${fmtDT(x.created_at)} by ${x.created_by_name}${x.note ? ` · ${x.note}` : ''}` : ''}
      footer={x && (
        <>
          <Button as="a" href={authUrl(d.downloads.customer)} variant="secondary" size="sm"><Download size={14} /> {x.customer_code} stock file</Button>
          <Button as="a" href={authUrl(d.downloads.processing)} variant="secondary" size="sm"><Download size={14} /> Processing file</Button>
          <div className="flex-1" />
          {d.can.reverse && <Button variant="danger" size="sm" onClick={() => setRev(true)}><RotateCcw size={14} /> Reverse</Button>}
        </>
      )}>
      {err && <Notes items={[err]} tone="error" />}
      {!d && !err && <Spinner />}
      {x && (
        <div className="space-y-4">
          {x.status === 'reversed' && <Notes tone="warn" items={[`Reversed ${fmtDT(x.reversed_at)} by ${x.reversed_by_name || '—'} — ${x.reversal_reason}`]} />}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Stat label="Quantity" value={n3(x.totals.qty)} tone="text-brand-800" />
            <Stat label="FG rows" value={x.totals.rows} />
            <Stat label="Coils" value={x.totals.coils} />
            <Stat label="Part rows" value={x.totals.partial} />
          </div>
          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-[12.5px]">
              <thead className="bg-slate-50 text-[10.5px] font-semibold text-slate-500 uppercase">
                <tr><th className="px-3 py-1.5 text-left">FG row</th><th className="px-3 py-1.5 text-left">Coil</th><th className="px-3 py-1.5 text-left">Size</th><th className="px-3 py-1.5 text-right">Nos</th><th className="px-3 py-1.5 text-right">QTY</th><th className="px-3 py-1.5 text-left">Balance</th><th className="px-3 py-1.5 text-left">Proc. row</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {d.lines.map((l) => (
                  <tr key={l.id}>
                    <td className="px-3 py-1.5 font-mono text-[11.5px] text-slate-500">{l.fg_row}</td>
                    <td className="px-3 py-1.5 font-mono text-[11.5px]">{l.coil_no}</td>
                    <td className="px-3 py-1.5">{l.width} × {l.length || 'COIL'}</td>
                    <td className="tabular px-3 py-1.5 text-right">{l.nos ?? '—'}</td>
                    <td className="tabular px-3 py-1.5 text-right font-semibold">{n3(l.qty)}</td>
                    <td className="px-3 py-1.5 text-[12px] text-slate-500">{l.full_row ? (Number(l.qty) > Number(l.orig_qty) + 0.0005 ? `FG ${n3(l.orig_qty)} + ${n3(l.qty - l.orig_qty)} MT from scrap` : '—') : `${n3(l.orig_qty - l.qty)} MT stays pending (row ${l.remainder_row})`}</td>
                    <td className="px-3 py-1.5 font-mono text-[11.5px] text-slate-500">{l.proc_row ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            {d.coils.map((k) => (
              <div key={k.id}>
                <div className="mb-1 flex text-[12px]"><span className="font-mono font-semibold text-slate-800">{k.coil_no}</span><span className="tabular ml-auto text-slate-500">RM row {k.rm_row} · {n3(k.qty)} MT</span></div>
                <StockChange before={k.before} after={k.after} fields={['avail_fg', 'dispatched', 'scrap']} />
              </div>
            ))}
          </div>
          <LedgerTable rows={d.ledger} cols={['d_fg', 'd_disp', 'd_scrap']} />
        </div>
      )}
      <ReverseModal open={rev} onClose={() => setRev(false)} title={`Reverse invoice ${x?.invoice_text}`}
        subtitle="Clears the dispatch date and invoice from the FG rows, removes balance rows and restores the RM and processing rows."
        placeholder="e.g. Wrong invoice number" note="Allowed only while the coils are unchanged since this dispatch."
        run={async (reason) => { await dispatchApi.reverse(x.id, reason); toast.success(`Invoice ${x.invoice_text} reversed`, 'FG rows are pending again'); load(); onChanged?.() }} />
    </Modal>
  )
}

function Register({ reloadKey, openId, setOpenId }) {
  const [data, setData] = useState(null)
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('all')
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const t = setTimeout(() => dispatchApi.list({ q, status: status === 'all' ? undefined : status }).then(setData).catch(() => setData({ rows: [], kpis: {} })), 200)
    return () => clearTimeout(t)
  }, [q, status, reloadKey, tick])
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
        <div className="relative w-full max-w-sm">
          <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Invoice no. or coil…"
            className="h-9 w-full rounded-lg border border-slate-200 pr-3 pl-9 text-sm outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10" />
        </div>
        <Segmented options={[{ id: 'all', label: 'All' }, { id: 'posted', label: 'Posted' }, { id: 'reversed', label: 'Reversed' }]} value={status} onChange={setStatus} />
      </div>
      {!data ? <Spinner /> : data.rows.length === 0 ? (
        <EmptyState icon={Truck} title="No dispatches yet" message="Posted invoices appear here with their FG rows, RM changes and a reversal." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead className="border-b border-slate-100 bg-slate-50/60 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
              <tr>
                <th className="px-4 py-2 text-left">Invoice</th><th className="px-4 py-2 text-left">Date</th><th className="px-4 py-2 text-left">Customer</th><th className="px-4 py-2 text-left">Coils</th>
                <th className="px-4 py-2 text-right">Rows</th><th className="px-4 py-2 text-right">QTY</th><th className="px-4 py-2 text-left">Source</th><th className="px-4 py-2 text-left">Status</th><th className="px-4 py-2 text-left">Posted</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.rows.map((r) => (
                <tr key={r.id} onClick={() => setOpenId(r.id)} className={clsx('cursor-pointer transition hover:bg-brand-50/40', r.status === 'reversed' && 'opacity-60')}>
                  <td className="px-4 py-2.5 font-mono text-[12px] font-semibold text-slate-900">{r.invoice_text}</td>
                  <td className="px-4 py-2.5 text-slate-600">{dmy(r.dispatch_date)}</td>
                  <td className="px-4 py-2.5"><Badge tone="open">{r.customer_code}</Badge></td>
                  <td className="max-w-[260px] truncate px-4 py-2.5 font-mono text-[11.5px] text-slate-600" title={r.coils}>{r.coils}</td>
                  <td className="tabular px-4 py-2.5 text-right">{r.totals?.rows}</td>
                  <td className="tabular px-4 py-2.5 text-right font-semibold">{n3(r.totals?.qty)}</td>
                  <td className="px-4 py-2.5 text-[12px] text-slate-500">{r.mail_id ? 'Billing email' : r.source === 'billing' ? 'Billing table' : 'Manual'}</td>
                  <td className="px-4 py-2.5">{r.status === 'posted' ? <Badge tone="ok" dot>Posted</Badge> : <Badge tone="warning" dot>Reversed</Badge>}</td>
                  <td className="px-4 py-2.5 text-[12px] text-slate-500">{fmtDT(r.created_at)}<div>{r.created_by_name}</div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {openId && <DispatchDetail id={openId} onClose={() => setOpenId(null)} onChanged={() => setTick((t) => t + 1)} />}
    </Card>
  )
}

// ---------------------------------------------------------------------------- page
export default function Dispatch() {
  const [sp, setSp] = useSearchParams()
  const tab = ['billing', 'email', 'invoices', 'register'].includes(sp.get('tab')) ? sp.get('tab') : 'new'
  const openId = sp.get('invoice') ? Number(sp.get('invoice')) : null
  const [draft, setDraft] = useState(emptyDraft)
  const [customers, setCustomers] = useState([])
  const [reloadKey, setReloadKey] = useState(0)
  const [kpis, setKpis] = useState(null)
  const [mailCount, setMailCount] = useState(null)
  const toast = useToast()
  useEffect(() => { fetch('/api/config').then((r) => r.json()).then((c) => setCustomers(c.customers || [])).catch(() => {}) }, [])
  useEffect(() => { dispatchApi.list({}).then((d) => setKpis(d.kpis)).catch(() => {}) }, [reloadKey])
  useEffect(() => { mailApi.billQueue({ show: 'open' }).then((d) => setMailCount(d.counts?.open ?? null)).catch(() => {}) }, [reloadKey])
  const upd = (f) => setSp((p) => { const n = new URLSearchParams(p); f(n); return n })
  const setTab = (t) => upd((n) => { n.set('tab', t); n.delete('invoice') })
  const loadBlock = (b) => {
    const sel = {}
    b.proposal.lines.forEach((l) => { sel[l.row] = selOf(l) })
    const fromMail = !!b.block.mail_id
    const inv = b.block.invoice ? String(b.block.invoice) : fromMail && b.suggested_invoice ? String(b.suggested_invoice) : ''
    const dd = fromMail && b.block.dispatch_date && b.block.dispatch_date <= todayIso() ? b.block.dispatch_date : todayIso()
    setDraft({ ...emptyDraft(), customer: b.block.customer, invoice_no: inv, invoice_suggested: fromMail && !b.block.invoice && !!inv,
      dispatch_date: dd, note: fromMail ? b.note || '' : '', sel, billing: b })
    setTab('new')
  }
  // billing email → dispatch form (Dispatch → From email, or the email's "Make dispatch entry")
  const loadMail = useCallback(async (mid) => {
    try {
      const v = await mailApi.billView(mid)
      if (v.kind === 'lodha') { toast.info('Lodha bill', 'Lodha stock sales are booked in the Lodha workbooks, not in Dispatch.'); return }
      if (v.status === 'dispatched' && v.dispatch) {
        toast.info('Already dispatched', `This email is on invoice ${v.dispatch.invoice_text}.`)
        upd((n) => { n.set('tab', 'register'); n.set('invoice', v.dispatch.id); n.delete('mail_bill') })
        return
      }
      if (!v.customer) { toast.error('Customer not known', 'Tag the email with the customer first.'); return }
      if (!v.proposal.lines.length) toast.info('No FG row matched', 'Nothing is ticked — tick the FG rows yourself, or enter the FG first.')
      loadBlock(v)
    } catch (e) { toast.error('Could not read the billing email', e.message) }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  // invoice PDF → its billing details → dispatch form (Dispatch → From invoices)
  const loadInvoice = async (bid, idx, source) => {
    try {
      const v = await invoiceApi.dispatch(bid, idx, source)
      if (v.kind === 'lodha') { toast.info('Lodha bill', 'Lodha stock sales are booked in the Lodha workbooks, not in Dispatch.'); return }
      if (v.status === 'dispatched' && v.dispatch) {
        toast.info('Already dispatched', `These billing details are on invoice ${v.dispatch.invoice_text}.`)
        upd((n) => { n.set('tab', 'register'); n.set('invoice', v.dispatch.id) })
        return
      }
      if (v.already?.length) toast.info('Invoice already in the FG sheet', `${v.invoice_doc.invoice_text} is already written on ${v.already.length} FG row(s) — check before posting.`)
      if (!v.block.customer) { toast.error('Customer not known', `${v.invoice_doc.customer_name} is not set up in the app.`); return }
      if (!v.proposal.lines.length) toast.info('No FG row matched', v.proposal.scrap_qty > 0 && !v.proposal.unmatched.length ? 'Only scrap is billed — nothing to dispatch from FG.' : 'Nothing is ticked — tick the FG rows yourself, or enter the FG first.')
      const sel = {}
      v.proposal.lines.forEach((l) => { sel[l.row] = selOf(l) })
      const dd = v.block.dispatch_date && v.block.dispatch_date <= todayIso() ? v.block.dispatch_date : todayIso()
      setDraft({ ...emptyDraft(), customer: v.block.customer, invoice_no: v.block.invoice ? String(v.block.invoice) : '', dispatch_date: dd,
        note: v.note || '', sel, billing: v })
      setTab('new')
    } catch (e) { toast.error('Could not prepare the dispatch', e.message) }
  }
  const mailBill = sp.get('mail_bill')
  useEffect(() => {
    if (!mailBill) return
    upd((n) => { n.delete('mail_bill') })
    loadMail(Number(mailBill))
  }, [mailBill]) // eslint-disable-line react-hooks/exhaustive-deps
  // links from the assistant: ?billing=<billing table id> · ?inv=<invoice batch>:<idx>[:source]
  const billingParam = sp.get('billing')
  useEffect(() => {
    if (!billingParam) return
    upd((n) => { n.delete('billing') })
    dispatchApi.block(billingParam).then((v) => {
      if (v.already?.length) toast.info('Invoice already in the FG sheet', `Invoice ${v.block.invoice} is already on ${v.already.length} FG row(s) — check before posting.`)
      loadBlock(v)
    }).catch((e) => toast.error('Could not load the billing table', e.message))
  }, [billingParam]) // eslint-disable-line react-hooks/exhaustive-deps
  const invParam = sp.get('inv')
  useEffect(() => {
    if (!invParam) return
    upd((n) => { n.delete('inv') })
    const [bid, idx, source] = invParam.split(':')
    if (bid && idx !== undefined && !Number.isNaN(Number(idx))) loadInvoice(bid, Number(idx), source || undefined)
  }, [invParam]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div>
      <PageHeader
        eyebrow="Production"
        title="Dispatch"
        subtitle="Book an invoice against finished goods — FG dispatch date and invoice, RM dispatched / FG and the processing file are updated together."
        actions={<Button as={Link} to="/fg" variant="secondary"><PackageCheck size={15} /> FG Entry</Button>}
      />
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <Tabs tabs={[{ id: 'new', label: 'New dispatch' }, { id: 'email', label: 'From email', count: mailCount || undefined }, { id: 'invoices', label: 'From invoices' }, { id: 'billing', label: 'Billing tables' }, { id: 'register', label: 'Dispatch register', count: kpis?.posted }]} value={tab} onChange={setTab} />
        {kpis && kpis.posted > 0 && <span className="text-[12px] text-slate-500">{kpis.posted} invoice(s) · {mt(kpis.qty)} dispatched in the app</span>}
      </div>
      {tab === 'new' && <NewDispatch customers={customers} draft={draft} setDraft={setDraft} onPosted={() => { setReloadKey((k) => k + 1); setTab('register') }} />}
      {tab === 'email' && <BillQueue onOpen={loadMail} onCounts={(c) => setMailCount(c.open)} openDispatch={(id) => upd((n) => { n.set('tab', 'register'); n.set('invoice', id) })} />}
      {tab === 'invoices' && <InvoiceDesk onOpen={loadInvoice} />}
      {tab === 'billing' && <BillingTables onLoad={loadBlock} reloadKey={reloadKey} openDispatch={(id) => upd((n) => { n.set('tab', 'register'); n.set('invoice', id) })} />}
      {tab === 'register' && <Register reloadKey={reloadKey} openId={openId} setOpenId={(id) => upd((n) => { if (id) n.set('invoice', id); else n.delete('invoice') })} />}
    </div>
  )
}
