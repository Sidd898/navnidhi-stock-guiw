import clsx from 'clsx'
import {
  AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, CircleDashed, Download, FileText, Loader2, Mail, OctagonAlert, ReceiptText, RotateCcw, Search, Trash2, Truck, UploadCloud, X,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Button, Card, EmptyState } from './ui'
import { Notes } from './prod'
import ConfirmRemove from './ConfirmRemove'
import { useToast } from './Toast'
import { invoiceApi } from '../lib/fg'
import { mailApi } from '../lib/mail'
import { authUrl } from '../lib/session'

/**
 * Dispatch → From invoices: upload up to 10 invoice PDFs; for each one the app finds its billing details (billing emails
 * and the uploaded billing tables) by invoice number, total quantity and coils, checks every invoice item against them,
 * exports everything customer-wise to Excel and opens the dispatch form pre-filled. One request per invoice, so the
 * progress bar is real: "NG Found 20%", "UB Found 40%" …
 */
const MAX = 10
const LAST_KEY = 'nv.invoiceBatch'
const n3 = (v) => (v == null || v === '' ? '—' : Number(v).toFixed(3))
const dmy = (iso) => (iso ? String(iso).slice(0, 10).split('-').reverse().join('.') : '')
export const INV_ST = {
  found: { label: 'Found', cls: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20', icon: CheckCircle2 },
  not_found: { label: 'Not found', cls: 'bg-amber-50 text-amber-800 ring-amber-600/25', icon: AlertTriangle },
  dispatched: { label: 'Already dispatched', cls: 'bg-indigo-50 text-indigo-700 ring-indigo-600/20', icon: Truck },
  error: { label: 'Error', cls: 'bg-red-50 text-red-700 ring-red-600/20', icon: OctagonAlert },
  pending: { label: 'Waiting', cls: 'bg-slate-50 text-slate-500 ring-slate-300', icon: CircleDashed },
  searching: { label: 'Searching…', cls: 'bg-sky-50 text-sky-700 ring-sky-600/20', icon: Loader2 },
}
const CHK = {
  ok: { label: 'OK', cls: 'text-emerald-700 bg-emerald-50' },
  mismatch: { label: 'Check pcs / qty', cls: 'text-amber-800 bg-amber-50' },
  missing: { label: 'Not in billing', cls: 'text-red-700 bg-red-50' },
  extra: { label: 'Billed, not on invoice', cls: 'text-amber-800 bg-amber-50' },
}

function StChip({ status }) {
  const s = INV_ST[status] || INV_ST.pending
  const I = s.icon
  return (
    <span data-testid="inv-status" data-status={status} className={clsx('inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ring-1 ring-inset', s.cls)}>
      <I size={12} className={status === 'searching' ? 'animate-spin' : ''} /> {s.label}
    </span>
  )
}

function stOf(inv, busyIdx) {
  if (inv.status === 'error') return 'error'
  if (busyIdx === inv.idx) return 'searching'
  return inv.result?.status || 'pending'
}

/** Invoice items vs billing lines. */
export function CheckTable({ check }) {
  if (!check?.length) return null
  return (
    <div className="overflow-x-auto rounded-lg ring-1 ring-slate-200">
      <table className="w-full text-[12px]" data-testid="inv-check">
        <thead className="bg-slate-50 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
          <tr><th className="px-2 py-1.5 text-left">Item</th><th className="px-2 py-1.5 text-left">Coils</th><th className="px-2 py-1.5 text-left">Size</th>
            <th className="px-2 py-1.5 text-right">Invoice pcs</th><th className="px-2 py-1.5 text-right">Invoice qty</th>
            <th className="px-2 py-1.5 text-right">Billing pcs</th><th className="px-2 py-1.5 text-right">Billing qty</th><th className="px-2 py-1.5 text-left">Check</th></tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {check.map((x, i) => (
            <tr key={i} data-state={x.state}>
              <td className="px-2 py-1 text-slate-500">{x.sr ?? '—'}</td>
              <td className="px-2 py-1 font-mono text-[11.5px]">{x.coils?.join(', ') || '—'}</td>
              <td className="px-2 py-1 whitespace-nowrap">{x.size}</td>
              <td className="tabular px-2 py-1 text-right">{x.inv_pcs ?? '—'}</td>
              <td className="tabular px-2 py-1 text-right">{n3(x.inv_qty)}</td>
              <td className={clsx('tabular px-2 py-1 text-right', !x.pcs_ok && 'font-semibold text-amber-800')}>{x.bill_pcs ?? '—'}</td>
              <td className={clsx('tabular px-2 py-1 text-right', Math.abs(x.diff || 0) > 0.0015 && 'font-semibold text-amber-800')}>{n3(x.bill_qty)}</td>
              <td className="px-2 py-1"><span className={clsx('rounded px-1.5 py-0.5 text-[11px] font-medium', CHK[x.state]?.cls)}>{CHK[x.state]?.label}{x.state !== 'ok' && Math.abs(x.diff || 0) > 0.0015 ? ` (${x.diff > 0 ? '+' : ''}${n3(x.diff)})` : ''}</span></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function InvoiceRow({ batch, inv, busyIdx, onOpen, opening, onRemove, locked }) {
  const [open, setOpen] = useState(false)
  const st = stOf(inv, busyIdx)
  const res = inv.result || {}
  const src = res.source
  const [pick, setPick] = useState(null)
  const cur = (pick && res.candidates?.find((c) => c.id === pick)) || src
  const chk = cur?.check || []
  const okN = chk.filter((x) => x.state === 'ok').length
  const scrapOnly = inv.scrap_only
  const canDispatch = inv.status !== 'error' && st !== 'searching' && st !== 'pending' && st !== 'dispatched' && !scrapOnly
  return (
    <div className="border-t border-slate-100 first:border-t-0" data-testid="inv-row" data-invoice={inv.invoice_no} data-status={st}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-4 py-2.5">
        <button onClick={() => setOpen((o) => !o)} className="text-slate-400 hover:text-slate-700" title="Details">{open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}</button>
        <div className="min-w-[180px]">
          <div className="font-mono text-[13px] font-semibold text-slate-900">{inv.invoice_text || inv.file}</div>
          <div className="text-[11.5px] text-slate-500">{inv.date ? dmy(inv.date) : ''}{inv.total_qty != null ? ` · ${n3(inv.total_qty)} MT` : ''}{inv.items ? ` · ${inv.items.length} item(s)` : ''}{inv.vehicle ? ` · ${inv.vehicle}` : ''}</div>
        </div>
        <StChip status={st} />
        <div className="min-w-0 flex-1 text-[12px] text-slate-600">
          {inv.status === 'error' ? <span className="text-red-700">{inv.error}</span>
            : cur ? (
              <span className="inline-flex min-w-0 items-center gap-1.5">
                {cur.kind === 'mail' ? <Mail size={13} className="shrink-0 text-brand-600" /> : <ReceiptText size={13} className="shrink-0 text-brand-600" />}
                <span className="truncate">{cur.kind === 'mail' ? 'Email' : 'Billing table'}: {cur.label}</span>
                {chk.length > 0 && <span className={clsx('ml-1 shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium', okN === chk.length ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-800')}>{okN}/{chk.length} items match</span>}
              </span>
            ) : st === 'not_found' ? <span>No billing email or billing table found — the invoice lines can be used instead</span>
              : st === 'dispatched' ? <span>Invoice {inv.invoice_no} is already in the {res.used_in_fg?.customers?.join(', ')} FG sheet ({res.used_in_fg?.rows} rows · {n3(res.used_in_fg?.qty)} MT)</span> : null}
          {scrapOnly && st === 'found' && <span className="ml-2 text-[11.5px] text-slate-500">· scrap only — nothing to dispatch from FG</span>}
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <a href={authUrl(invoiceApi.pdfUrl(batch, inv.idx))} target="_blank" rel="noreferrer" className="rounded-md px-2 py-1 text-[12px] font-medium text-slate-600 hover:bg-slate-100" data-testid="inv-pdf"><FileText size={13} className="mr-1 inline" />PDF</a>
          {!locked && <button onClick={() => onRemove(inv)} className="rounded-md p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600" title="Remove this invoice" aria-label={`Remove ${inv.file}`} data-testid="inv-remove"><Trash2 size={14} /></button>}
          {canDispatch && (cur ? (
            <Button size="sm" onClick={() => onOpen(inv.idx, cur.id)} disabled={opening === inv.idx} data-testid="inv-dispatch">
              {opening === inv.idx ? <Loader2 size={14} className="animate-spin" /> : <Truck size={14} />} Prepare dispatch
            </Button>
          ) : st === 'not_found' && inv.customer ? (
            <Button size="sm" variant="secondary" onClick={() => onOpen(inv.idx, 'invoice')} disabled={opening === inv.idx} data-testid="inv-dispatch-lines">
              {opening === inv.idx ? <Loader2 size={14} className="animate-spin" /> : <Truck size={14} />} Use invoice lines
            </Button>
          ) : null)}
        </div>
      </div>
      {open && (
        <div className="space-y-2.5 bg-slate-50/60 px-4 pt-1 pb-3">
          {inv.warnings?.length > 0 && <Notes tone="warn" items={inv.warnings} />}
          {inv.customer_name && <div className="text-[12px] text-slate-600">Billed to <b>{inv.customer_name}</b>{inv.gstin ? ` · GSTIN ${inv.gstin}` : ''}{inv.order ? ` · order ${inv.order}` : ''}{!inv.customer && ' · not a customer in the app'}</div>}
          {res.candidates?.length > 1 && (
            <label className="block text-[12px] text-slate-600">Billing details
              <select value={cur?.id || ''} onChange={(e) => setPick(e.target.value)} className="ml-2 rounded-md border border-slate-200 bg-white px-2 py-1 text-[12px]" data-testid="inv-source">
                {res.candidates.map((c) => <option key={c.id} value={c.id}>{c.kind === 'mail' ? 'Email' : 'Billing table'} · {c.label.slice(0, 70)} · {n3(c.qty)} MT · match {c.why.join(', ')}</option>)}
              </select>
            </label>
          )}
          {cur && <div className="text-[11.5px] text-slate-500">Matched on {cur.why.join(' · ')}{cur.sent_at ? ` · email of ${dmy(cur.sent_at)}` : ''}{cur.dispatch?.status === 'posted' ? ` · already dispatched on ${cur.dispatch.invoice_text}` : ''}</div>}
          {chk.length > 0 ? <CheckTable check={chk} /> : (
            <div className="overflow-x-auto rounded-lg ring-1 ring-slate-200">
              <table className="w-full text-[12px]"><thead className="bg-slate-50 text-[10.5px] font-semibold text-slate-500 uppercase"><tr><th className="px-2 py-1.5 text-left">Item</th><th className="px-2 py-1.5 text-left">Coils</th><th className="px-2 py-1.5 text-right">Pcs</th><th className="px-2 py-1.5 text-right">Qty</th></tr></thead>
                <tbody className="divide-y divide-slate-100">{(inv.items || []).map((it) => <tr key={it.sr}><td className="px-2 py-1">{it.sr} · {it.desc?.slice(0, 50)}</td><td className="px-2 py-1 font-mono text-[11.5px]">{it.coils.join(', ') || (it.scrap ? 'scrap' : '—')}</td><td className="tabular px-2 py-1 text-right">{it.pcs ?? '—'}</td><td className="tabular px-2 py-1 text-right">{n3(it.qty)}</td></tr>)}</tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default function InvoiceDesk({ onOpen }) {
  const toast = useToast()
  const [files, setFiles] = useState([])
  const [batch, setBatch] = useState(null)
  const [busy, setBusy] = useState(false)
  const [busyIdx, setBusyIdx] = useState(null)
  const [steps, setSteps] = useState([])
  const [stage, setStage] = useState(null)
  const [pct, setPct] = useState(0)
  const [recent, setRecent] = useState(null)
  const [checkMail, setCheckMail] = useState(true)
  const [opening, setOpening] = useState(null)
  const [drag, setDrag] = useState(false)
  const [ask, setAsk] = useState(null)        // { kind: 'batch' | 'one' | 'recent', id, inv?, files }
  const inputRef = useRef(null)
  const alive = useRef(true)
  useEffect(() => () => { alive.current = false }, [])

  useEffect(() => {
    invoiceApi.batches().then((r) => setRecent(r.batches)).catch(() => setRecent([]))
    let last = null
    try { last = localStorage.getItem(LAST_KEY) } catch { /* storage blocked */ }
    if (last) invoiceApi.get(last).then((b) => { if (alive.current) setBatch(b) }).catch(() => {})
  }, [])

  const addFiles = (list) => {
    const pdf = Array.from(list || []).filter((f) => /\.pdf$/i.test(f.name) || f.type === 'application/pdf')
    const skipped = (list?.length || 0) - pdf.length
    if (skipped) toast.error('Only PDF files', `${skipped} file(s) skipped`)
    setFiles((cur) => {
      const names = new Set(cur.map((f) => `${f.name}|${f.size}`))
      const all = [...cur, ...pdf.filter((f) => !names.has(`${f.name}|${f.size}`))]
      if (all.length > MAX) toast.error(`Up to ${MAX} invoices at a time`, `${all.length - MAX} file(s) left out`)
      return all.slice(0, MAX)
    })
  }

  const searchAll = async (b) => {
    const todo = b.invoices.filter((x) => x.status !== 'error')
    const total = b.invoices.length
    let done = b.invoices.length - todo.length
    setSteps(b.invoices.filter((x) => x.status === 'error').map((x) => ({ label: x.customer_label || x.file, status: 'error', pct: 0, inv: x.file })))
    if (checkMail) {
      setStage('Checking the mailbox for new billing emails…')
      try { await mailApi.sync() } catch (e) { toast.info('Mailbox not refreshed', `${e.message} — searching the emails already downloaded`) }
    }
    let cur = b
    for (const inv of todo) {
      if (!alive.current) return
      setBusyIdx(inv.idx)
      setStage(`Searching ${inv.customer_label} · ${inv.invoice_text}…`)
      let status = 'error'
      try {
        const r = await invoiceApi.search(b.id, inv.idx)
        status = r.result.status
        cur = { ...cur, invoices: cur.invoices.map((x) => (x.idx === inv.idx ? { ...x, result: r.result } : x)) }
        if (alive.current) setBatch(cur)
      } catch (e) { toast.error(`${inv.customer_label} ${inv.invoice_no}: search failed`, e.message) }
      done += 1
      const p = Math.round((done / total) * 100)
      if (alive.current) {
        setPct(p)
        setSteps((s) => [...s, { label: inv.customer_label, status, pct: p, inv: inv.invoice_text }])
      }
    }
    if (!alive.current) return
    setBusyIdx(null)
    setStage(null)
    setPct(100)
    const found = cur.invoices.filter((x) => ['found', 'dispatched'].includes(x.result?.status)).length
    toast.success('Search finished', `${found} of ${cur.invoices.length} invoice(s) have billing details`)
    invoiceApi.batches().then((r) => setRecent(r.batches)).catch(() => {})
  }

  const start = async () => {
    if (!files.length) return
    setBusy(true)
    setSteps([])
    setPct(0)
    setStage(`Reading ${files.length} invoice PDF(s)…`)
    try {
      const b = await invoiceApi.upload(files)
      try { localStorage.setItem(LAST_KEY, b.id) } catch { /* storage blocked */ }
      setBatch(b)
      setFiles([])
      await searchAll(b)
    } catch (e) {
      toast.error('Invoices not uploaded', e.message)
      setStage(null)
    } finally { if (alive.current) { setBusy(false); setBusyIdx(null) } }
  }

  const research = async () => {
    if (!batch) return
    setBusy(true)
    setPct(0)
    try { await searchAll(batch) } finally { if (alive.current) { setBusy(false); setBusyIdx(null) } }
  }

  const openOne = async (idx, source) => {
    setOpening(idx)
    try { await onOpen(batch.id, idx, source) } finally { if (alive.current) setOpening(null) }
  }

  const refreshRecent = () => invoiceApi.batches().then((r) => setRecent(r.batches)).catch(() => {})
  const clearBatch = () => { setBatch(null); setSteps([]); setPct(0); try { localStorage.removeItem(LAST_KEY) } catch { /* */ } }
  const doRemove = async () => {
    try {
      if (ask.kind === 'one') {
        const r = await invoiceApi.removeInvoice(ask.id, ask.inv.idx)
        toast.success('Invoice removed', r.removed)
        if (r.batch) setBatch(r.batch); else clearBatch()
      } else {
        const r = await invoiceApi.removeBatch(ask.id)
        toast.success('Upload removed', `${r.count} invoice PDF(s)`)
        if (batch?.id === ask.id) clearBatch()
      }
      setAsk(null); refreshRecent()
    } catch (e) { toast.error('Could not remove', e.message) }
  }

  const loadBatch = (id) => invoiceApi.get(id).then((b) => {
    setBatch(b); setSteps([]); setPct(0)
    try { localStorage.setItem(LAST_KEY, b.id) } catch { /* storage blocked */ }
  }).catch((e) => toast.error('Could not open', e.message))

  const groups = {}
  ;(batch?.invoices || []).forEach((x) => { (groups[x.customer_label || 'Unreadable'] ||= []).push(x) })
  const showProgress = busy || steps.length > 0
  return (
    <div className="space-y-4">
      <Card className="p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-[14px] font-semibold text-slate-900">Invoices → billing details → dispatch</div>
            <div className="text-[12px] text-slate-500">Upload up to {MAX} invoice PDFs. For each one the app finds its billing details in the billing emails and the uploaded billing tables, checks the coils, pcs and quantities, exports them customer-wise to Excel and pre-fills the dispatch.</div>
          </div>
          {batch && !busy && <Button variant="secondary" size="sm" onClick={() => { setBatch(null); setSteps([]); setPct(0); try { localStorage.removeItem(LAST_KEY) } catch { /* */ } }} data-testid="inv-new"><UploadCloud size={14} /> New upload</Button>}
        </div>
        {(!batch || busy) && (
          <div className="mt-3 space-y-3">
            <div onDragOver={(e) => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)}
              onDrop={(e) => { e.preventDefault(); setDrag(false); addFiles(e.dataTransfer.files) }}
              onClick={() => !busy && inputRef.current?.click()}
              className={clsx('flex cursor-pointer flex-col items-center justify-center gap-1.5 rounded-xl border-2 border-dashed px-4 py-6 text-center transition', drag ? 'border-brand-400 bg-brand-50/60' : 'border-slate-200 hover:border-brand-300 hover:bg-slate-50', busy && 'pointer-events-none opacity-60')}>
              <UploadCloud size={22} className="text-brand-600" />
              <div className="text-[13px] font-medium text-slate-800">Drop invoice PDFs here or click to choose</div>
              <div className="text-[11.5px] text-slate-500">PDF from the billing software (NS/JW/… e-invoice) · up to {MAX} files · 15 MB each</div>
              <input ref={inputRef} type="file" accept=".pdf,application/pdf" multiple hidden data-testid="inv-input" onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
            </div>
            {files.length > 0 && (
              <div className="flex flex-wrap gap-1.5" data-testid="inv-files">
                {files.map((f, i) => (
                  <span key={`${f.name}${f.size}`} className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-1 text-[12px] text-slate-700">
                    <FileText size={12} /> {f.name}
                    {!busy && <button onClick={() => setFiles((cur) => cur.filter((_, j) => j !== i))} className="text-slate-400 hover:text-slate-700"><X size={12} /></button>}
                  </span>
                ))}
                <span className="self-center text-[11.5px] text-slate-500">{files.length}/{MAX}</span>
              </div>
            )}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <label className="flex items-center gap-2 text-[12px] text-slate-600"><input type="checkbox" checked={checkMail} onChange={(e) => setCheckMail(e.target.checked)} className="h-4 w-4 accent-brand-600" /> Check the mailbox for new emails first</label>
              <Button onClick={start} disabled={!files.length || busy} data-testid="inv-start">
                {busy ? <Loader2 size={15} className="animate-spin" /> : <Search size={15} />} {busy ? 'Working…' : `Upload & find billing details${files.length ? ` (${files.length})` : ''}`}
              </Button>
            </div>
          </div>
        )}
        {showProgress && (
          <div className="mt-4 space-y-2" data-testid="inv-progress">
            <div className="flex items-center justify-between text-[12px]">
              <span className="font-medium text-slate-700">{stage || (pct >= 100 ? 'Done' : '')}</span>
              <span className="tabular font-semibold text-slate-900" data-testid="inv-pct">{pct}%</span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
              <div className={clsx('h-full rounded-full transition-all duration-500', pct >= 100 ? 'bg-emerald-500' : 'bg-brand-600')} style={{ width: `${pct}%` }} />
            </div>
            {steps.length > 0 && (
              <div className="flex flex-wrap gap-1.5" data-testid="inv-steps">
                {steps.map((s, i) => (
                  <span key={i} data-testid="inv-step" className={clsx('inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[12px] font-medium ring-1 ring-inset', INV_ST[s.status]?.cls || INV_ST.pending.cls)}>
                    <b>{s.label}</b> {INV_ST[s.status]?.label || s.status} <span className="tabular opacity-80">{s.pct}%</span>
                  </span>
                ))}
              </div>
            )}
          </div>
        )}
      </Card>

      {batch && (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
            <div>
              <div className="text-[13.5px] font-semibold text-slate-900">{batch.invoices.length} invoice(s) · {Object.keys(groups).length} customer(s)</div>
              <div className="text-[12px] text-slate-500">Uploaded {batch.created_at.replace('T', ' ').slice(0, 16)}{batch.created_by ? ` by ${batch.created_by}` : ''}</div>
            </div>
            <div className="flex items-center gap-2">
              <Button variant="secondary" size="sm" onClick={research} disabled={busy} data-testid="inv-research"><RotateCcw size={14} /> Search again</Button>
              <Button as="a" size="sm" href={authUrl(invoiceApi.excelUrl(batch.id))} data-testid="inv-excel"><Download size={14} /> Excel (customer-wise)</Button>
              <Button variant="danger" size="sm" onClick={() => setAsk({ kind: 'batch', id: batch.id, files: batch.invoices.map((x) => x.file) })} disabled={busy} data-testid="inv-remove-batch"><Trash2 size={14} /> Remove upload</Button>
            </div>
          </div>
          {Object.keys(groups).sort().map((label) => {
            const list = groups[label]
            const found = list.filter((x) => ['found', 'dispatched'].includes(x.result?.status)).length
            return (
              <div key={label} data-testid="inv-customer" data-customer={label}>
                <div className="flex items-center justify-between bg-slate-50 px-4 py-1.5 text-[12px]">
                  <span className="font-semibold text-slate-800">{label}</span>
                  <span className="text-slate-500">{list.length} invoice(s) · {found} found · {n3(list.reduce((s, x) => s + (x.total_qty || 0), 0))} MT</span>
                </div>
                {list.map((inv) => <InvoiceRow key={inv.idx} batch={batch.id} inv={inv} busyIdx={busyIdx} onOpen={openOne} opening={opening} locked={busy}
                  onRemove={(x) => setAsk({ kind: 'one', id: batch.id, inv: x, files: [x.invoice_text ? `${x.invoice_text} · ${x.file}` : x.file] })} />)}
              </div>
            )
          })}
        </Card>
      )}

      {!batch && !busy && recent?.length > 0 && (
        <Card>
          <div className="border-b border-slate-100 px-4 py-2.5 text-[13px] font-semibold text-slate-800">Earlier uploads</div>
          <div className="divide-y divide-slate-100">
            {recent.map((r) => (
              <div key={r.id} className="flex items-center hover:bg-slate-50">
                <button onClick={() => loadBatch(r.id)} className="flex min-w-0 flex-1 items-center justify-between px-4 py-2 text-left text-[12.5px]" data-testid="inv-recent">
                  <span><b>{r.count}</b> invoice(s) · {r.customers.join(', ')}</span>
                  <span className="text-slate-500">{r.found}/{r.count} found · {r.created_at.replace('T', ' ').slice(0, 16)}</span>
                </button>
                <button onClick={() => setAsk({ kind: 'recent', id: r.id, files: [`${r.count} invoice(s) · ${r.customers.join(', ')}`] })} className="mr-2 rounded-md p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600" title="Remove this upload" aria-label="Remove this upload" data-testid="inv-recent-remove"><Trash2 size={14} /></button>
              </div>
            ))}
          </div>
        </Card>
      )}
      <ConfirmRemove open={!!ask} onClose={() => setAsk(null)} onConfirm={doRemove} items={ask?.files || []}
        title={ask?.kind === 'one' ? 'Remove this invoice?' : 'Remove this invoice upload?'}
        confirmLabel={ask?.kind === 'one' ? 'Remove invoice' : 'Remove upload'}
        message={ask?.kind === 'one' ? 'The PDF and its billing-details result are deleted from this upload.' : 'All PDFs of this upload and their billing-details results are deleted.'} />
      {!batch && !busy && recent?.length === 0 && !files.length && (
        <Card><EmptyState icon={ReceiptText} title="No invoices yet" message="Upload the invoice PDFs (e.g. from the Invoice folder in Drive) to find their billing details." /></Card>
      )}
    </div>
  )
}
