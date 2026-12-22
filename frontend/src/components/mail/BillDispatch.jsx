import clsx from 'clsx'
import {
  AlertTriangle, Building2, CheckCircle2, CircleDashed, EyeOff, Hourglass, Inbox, Loader2, Mail, OctagonAlert, ReceiptText,
  RefreshCcw, Truck, Undo2,
} from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { mailApi, mailTime } from '../../lib/mail'
import { notifyMailChanged } from '../../lib/useMail'
import { useToast } from '../Toast'
import { Button, Card, Segmented } from '../ui'

/**
 * Billing emails → dispatch entries.
 * "Job Work Billing details for NG / UB …" mails carry the billing table in the mail body. Each one is matched to the
 * customer's pending FG rows exactly like Dispatch → Billing tables; "Open in dispatch" fills the dispatch form and the
 * user checks and posts it. Nothing is posted from here.
 */
export const BILL_ST = {
  ready: { label: 'Ready', cls: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20', icon: CheckCircle2, hint: 'Every billed line has a pending FG row' },
  partial: { label: 'Partly matched', cls: 'bg-amber-50 text-amber-800 ring-amber-600/25', icon: AlertTriangle, hint: 'Some billed lines have no pending FG row' },
  awaiting_fg: { label: 'Waiting for FG', cls: 'bg-sky-50 text-sky-700 ring-sky-600/20', icon: Hourglass, hint: 'The lines not matched are still in WIP — enter FG first' },
  unmatched: { label: 'No pending FG', cls: 'bg-slate-50 text-slate-600 ring-slate-300', icon: CircleDashed, hint: 'None of the billed coils / sizes has a pending FG row' },
  no_fg: { label: 'No stock file', cls: 'bg-red-50 text-red-700 ring-red-600/20', icon: OctagonAlert, hint: 'No stock workbook (FG sheet) uploaded for this customer' },
  no_customer: { label: 'Customer?', cls: 'bg-red-50 text-red-700 ring-red-600/20', icon: OctagonAlert, hint: 'Could not tell the customer — tag the email with one' },
  dispatched: { label: 'Dispatched', cls: 'bg-indigo-50 text-indigo-700 ring-indigo-600/20', icon: Truck, hint: 'A dispatch was posted from this email' },
  scrap_only: { label: 'Scrap only', cls: 'bg-slate-50 text-slate-600 ring-slate-300', icon: CircleDashed, hint: 'Only scrap lines (trimming / end-cut scrap) — no FG rows to dispatch' },
  lodha: { label: 'Lodha bill', cls: 'bg-indigo-50 text-indigo-700 ring-indigo-600/20', icon: Building2, hint: 'Lodha stock sale' },
}
const n3 = (v) => (v == null ? '—' : Number(v).toFixed(3))
const dmy = (iso) => (iso ? iso.slice(0, 10).split('-').reverse().join('.') : '')

export function BillChip({ status, className }) {
  const s = BILL_ST[status] || BILL_ST.unmatched
  const I = s.icon
  return (
    <span data-testid="bq-status" data-status={status} title={s.hint}
      className={clsx('inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ring-1 ring-inset', s.cls, className)}>
      <I size={12} /> {s.label}
    </span>
  )
}

/** What matching found, in one line. */
function matchText(x) {
  if (x.status === 'dispatched') return x.dispatch ? `Invoice ${x.dispatch.invoice_text} · ${n3(x.dispatch.qty)} MT` : 'Dispatched'
  if (x.status === 'no_fg') return `No stock file for ${x.customer}`
  if (x.status === 'no_customer') return 'Customer not known'
  if (x.status === 'scrap_only') return `Scrap only · ${n3(x.qty)} MT — no FG rows`
  const parts = [`${x.matched_rows} FG row(s) · ${n3(x.matched_qty)} MT matched`]
  if (x.unmatched) parts.push(`${x.unmatched} line(s) not found`)
  return parts.join(' · ')
}

// ---------------------------------------------------------------------------- queue (Dispatch → From email)
const SHOWS = [{ id: 'open', label: 'To dispatch' }, { id: 'done', label: 'Dispatched' }, { id: 'dismissed', label: 'Dismissed' }]

export default function BillQueue({ onOpen, openDispatch, onCounts }) {
  const toast = useToast()
  const [show, setShow] = useState('open')
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(null)
  const load = useCallback(() => {
    setErr(null)
    mailApi.billQueue({ show, days: 120 }).then((d) => { setData(d); onCounts?.(d.counts) }).catch((e) => { setErr(e.message); setData({ items: [], counts: {} }) })
  }, [show]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setData(null); load() }, [load])

  const open = async (x) => {
    setBusy(x.message_id)
    try { await onOpen(x.message_id) } finally { setBusy(null) }
  }
  const dismiss = async (x, on) => {
    try {
      await mailApi.billDismiss(x.message_id, on)
      toast.success(on ? 'Dismissed' : 'Back in the list', x.subject)
      notifyMailChanged()
      load()
    } catch (e) { toast.error('Could not change it', e.message) }
  }
  const c = data?.counts || {}
  return (
    <Card data-testid="bill-queue">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
        <div className="flex items-start gap-2.5">
          <div className="rounded-lg bg-brand-50 p-1.5 text-brand-600"><ReceiptText size={16} /></div>
          <div>
            <div className="text-[14px] font-semibold text-slate-900">Billing emails</div>
            <div className="text-[12px] text-slate-500">Job-work billing mails of the last 120 days, matched to pending FG. <b>Open in dispatch</b> fills the form — you check it and post.</div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Segmented options={SHOWS.map((s) => ({ ...s, label: `${s.label}${c[s.id] != null ? ` · ${c[s.id]}` : ''}` }))} value={show} onChange={setShow} />
          <button onClick={() => { setData(null); load() }} className="rounded-lg p-2 text-slate-500 hover:bg-slate-100" title="Refresh"><RefreshCcw size={15} /></button>
        </div>
      </div>
      {err && <div className="border-b border-red-100 bg-red-50 px-4 py-2 text-[12.5px] text-red-700">{err}</div>}
      {!data ? (
        <div className="flex items-center gap-2 px-4 py-10 text-[13px] text-slate-500"><Loader2 size={15} className="animate-spin" /> Matching billing emails to pending FG…</div>
      ) : !data.items.length ? (
        <div className="flex flex-col items-center gap-2 px-4 py-12 text-center">
          <Inbox size={26} className="text-slate-300" />
          <div className="text-[13.5px] font-medium text-slate-700">{show === 'open' ? 'No billing emails waiting' : show === 'done' ? 'No dispatch made from an email yet' : 'Nothing dismissed'}</div>
          <div className="max-w-md text-[12px] text-slate-500">Mails with the subject “Job Work Billing details …” that carry a billing table show up here.{data.lodha_skipped ? ` ${data.lodha_skipped} Lodha billing mail(s) are not listed — they are Lodha stock sales.` : ''}</div>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-[12.5px]" data-testid="bq-table">
            <thead>
              <tr className="border-b border-slate-100 text-left text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                <th className="px-4 py-2">Received</th><th className="px-2 py-2">Customer</th><th className="px-2 py-2">Email</th>
                <th className="px-2 py-2">Vehicle</th><th className="px-2 py-2 text-right">Billed</th><th className="px-2 py-2">Match</th><th className="px-4 py-2 text-right" />
              </tr>
            </thead>
            <tbody>
              {data.items.map((x) => (
                <tr key={x.message_id} data-testid="bq-row" data-mid={x.message_id} className="border-b border-slate-50 align-top hover:bg-slate-50/60">
                  <td className="px-4 py-2.5 whitespace-nowrap text-slate-600">{mailTime(x.sent_at)}</td>
                  <td className="px-2 py-2.5"><span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11.5px] font-semibold text-slate-800">{x.customer || '?'}</span></td>
                  <td className="max-w-[300px] px-2 py-2.5">
                    <div className={clsx('truncate', x.seen ? 'text-slate-700' : 'font-semibold text-slate-900')}>{x.subject}</div>
                    <div className="truncate text-[11.5px] text-slate-500" title={x.coils.join(', ')}>{x.from_} · {x.coil_count} coil(s): {x.coils.slice(0, 3).join(', ')}{x.coil_count > 3 ? ' …' : ''}</div>
                  </td>
                  <td className="px-2 py-2.5 font-mono text-[11.5px] whitespace-nowrap text-slate-700">{x.vehicle || '—'}</td>
                  <td className="tabular px-2 py-2.5 text-right whitespace-nowrap">
                    <div className="font-semibold text-slate-900">{n3(x.qty)} MT</div>
                    <div className="text-[11px] text-slate-500">{x.lines} line(s){x.no_qty ? ` · ${x.no_qty} without weight` : ''}</div>
                  </td>
                  <td className="px-2 py-2.5">
                    <BillChip status={x.status} />
                    <div className="mt-1 text-[11.5px] text-slate-500">{matchText(x)}</div>
                  </td>
                  <td className="px-4 py-2.5 text-right whitespace-nowrap">
                    <div className="flex items-center justify-end gap-1.5">
                      <Button as={Link} to={`/mail?box=all&m=${x.message_id}`} size="sm" variant="ghost" data-testid="bq-show" title="Open the email"><Mail size={14} /></Button>
                      {x.status === 'dispatched' ? (
                        <Button size="sm" variant="secondary" onClick={() => openDispatch?.(x.dispatch.id)} data-testid="bq-invoice"><Truck size={14} /> {x.dispatch.invoice_text}</Button>
                      ) : (
                        <>
                          {show !== 'dismissed'
                            ? <Button size="sm" variant="ghost" onClick={() => dismiss(x, true)} data-testid="bq-dismiss" title="Not a dispatch to make here — hide it"><EyeOff size={14} /></Button>
                            : <Button size="sm" variant="ghost" onClick={() => dismiss(x, false)} data-testid="bq-restore" title="Back to the list"><Undo2 size={14} /></Button>}
                          <Button size="sm" onClick={() => open(x)} disabled={busy === x.message_id || x.status === 'no_fg' || x.status === 'no_customer'} data-testid="bq-open">
                            {busy === x.message_id ? <Loader2 size={14} className="animate-spin" /> : <Truck size={14} />} Open in dispatch
                          </Button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.lodha_skipped > 0 && <div className="px-4 py-2.5 text-[11.5px] text-slate-500">{data.lodha_skipped} Lodha billing mail(s) not listed — Lodha stock sales are booked in the Lodha workbooks.</div>}
        </div>
      )}
    </Card>
  )
}

// ---------------------------------------------------------------------------- mail reader panel
/** Shown above a billing email's body: what the table holds and a button to make the dispatch entry from it. */
export function BillDispatchPanel({ m, canDispatch }) {
  const nav = useNavigate()
  const [v, setV] = useState(null)
  const [hide, setHide] = useState(false)
  useEffect(() => {
    let live = true
    setV(null)
    mailApi.billView(m.id).then((r) => live && setV(r)).catch(() => live && setHide(true))
    return () => { live = false }
  }, [m.id])
  if (hide) return null
  if (!v) return <div className="mb-3 flex items-center gap-2 text-[12px] text-slate-400"><Loader2 size={13} className="animate-spin" /> Reading the billing table…</div>
  const h = v.header || {}
  const b = v.block
  const facts = [h.bill_to || h.name, h.vehicle && `Vehicle ${h.vehicle}`, h.payment_terms && `Terms ${h.payment_terms}`, h.transporter && h.transporter !== '-' && `TRP ${h.transporter}`].filter(Boolean)
  if (v.kind === 'lodha') {
    return (
      <div data-testid="bill-panel" data-kind="lodha" className="mb-4 rounded-xl border border-indigo-200 bg-indigo-50/40 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <Building2 size={16} className="text-indigo-600" />
          <span className="text-[13px] font-semibold text-slate-900">Lodha bill · {v.coils.length} coil(s) · {n3(b.qty)} MT</span>
          <BillChip status="lodha" />
          <span className="text-[12px] text-slate-500">{facts.join(' · ')}</span>
        </div>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {v.coils.map((c) => (c.lodha
            ? <Link key={c.coil} to={`/lodha/coils/${encodeURIComponent(c.coil)}`} data-testid="bill-lodha-coil" className="rounded-md bg-white px-2 py-1 text-[11.5px] ring-1 ring-indigo-200 hover:ring-indigo-400"><b className="font-mono">{c.coil}</b> <span className="text-slate-500">{n3(c.qty)} · {c.lines} line(s){c.grades.length ? ` · ${c.grades.join('/')}` : ''}</span></Link>
            : <span key={c.coil} className="rounded-md bg-white px-2 py-1 text-[11.5px] ring-1 ring-slate-200"><b className="font-mono">{c.coil}</b> <span className="text-slate-500">{n3(c.qty)}</span></span>))}
        </div>
        <div className="mt-1.5 text-[11.5px] text-slate-500">A Lodha stock sale — it is booked in the Lodha workbooks, not in Dispatch.</div>
      </div>
    )
  }
  const p = v.proposal
  const wip = p.unmatched.filter((u) => u.in_wip).length
  const lost = p.unmatched.length - wip
  return (
    <div data-testid="bill-panel" data-kind="jobwork" className="mb-4 rounded-xl border border-brand-200 bg-brand-50/40 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <ReceiptText size={16} className="text-brand-600" />
        <span className="text-[13px] font-semibold text-slate-900">Billing table · {v.customer || '?'} · {b.lines.length} line(s) · {n3(b.qty)} MT</span>
        <BillChip status={v.status} />
        <span className="text-[12px] text-slate-500">{facts.join(' · ')}</span>
        <span className="ml-auto">
          {v.status === 'dispatched' && v.dispatch ? (
            <Button size="sm" variant="secondary" as={Link} to={`/dispatch?tab=register&invoice=${v.dispatch.id}`} data-testid="bill-invoice"><Truck size={14} /> Invoice {v.dispatch.invoice_text}</Button>
          ) : canDispatch && v.has_fg ? (
            <Button size="sm" onClick={() => nav(`/dispatch?mail_bill=${m.id}`)} data-testid="bill-make-dispatch"><Truck size={14} /> Make dispatch entry</Button>
          ) : null}
        </span>
      </div>
      {v.status !== 'dispatched' && (
        <div className="mt-1.5 text-[12px] text-slate-600">
          {!v.has_fg ? `No stock workbook uploaded for ${v.customer || 'this customer'} in this session — the lines cannot be matched to FG.`
            : <>{p.lines.length} pending FG row(s) match ({n3(p.matched_fg)} MT FG for {n3(p.billed_matched)} MT billed){wip ? ` · ${wip} line(s) still in WIP (enter FG first)` : ''}{lost ? ` · ${lost} line(s) not found in FG` : ''}{v.no_qty?.length ? ` · ${v.no_qty.length} line(s) without a weight in the email` : ''}</>}
        </div>
      )}
    </div>
  )
}

