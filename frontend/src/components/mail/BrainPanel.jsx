import clsx from 'clsx'
import { ArrowRight, Brain, Copy, Loader2, RefreshCcw, Search, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { mailApi } from '../../lib/mail'
import { useStockMode } from '../../lib/stockMode'
import { useToast } from '../Toast'

export const inr = (v) => (v == null ? '' : `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`)

/** What the brain pulled out of an email: [label, values, search operator, tone]. */
export function dataGroups(x = {}) {
  const g = []
  const push = (label, vals, op, tone) => { const v = (vals || []).filter(Boolean); if (v.length) g.push({ label, vals: v, op, tone }) }
  push('Work order', [...(x.work_orders || []), ...((x.work_order_files || []).map((w) => w.wo_key).filter((k) => k && !(x.work_orders || []).includes(k)))], 'wo', 'blue')
  push('Invoice', x.invoices, 'invoice', 'orange')
  if (x.amount) push('Amount', [inr(x.amount)], null, 'orange')
  push('Vehicle', x.vehicles, 'vehicle', 'violet')
  push('LR no.', x.lr_numbers, 'lr', 'violet')
  push('E-way bill', x.eway_bills, null, 'violet')
  push('Weight', (x.weights || []).map((w) => `${w.mt} MT`), null, 'emerald')
  push('Coil', x.coils, 'coil', 'emerald')
  push('Size', x.sizes, null, 'slate')
  push('GSTIN', x.gstin, 'gstin', 'slate')
  push('PO', x.po_numbers, null, 'slate')
  push('Date', x.dates, null, 'slate')
  push('Phone', x.phones, null, 'slate')
  return g
}

const TONE = {
  blue: 'bg-blue-50 text-blue-800 ring-blue-600/15 hover:bg-blue-100',
  orange: 'bg-orange-50 text-orange-800 ring-orange-600/15 hover:bg-orange-100',
  violet: 'bg-violet-50 text-violet-800 ring-violet-600/15 hover:bg-violet-100',
  emerald: 'bg-emerald-50 text-emerald-800 ring-emerald-600/15 hover:bg-emerald-100',
  slate: 'bg-slate-100 text-slate-700 ring-slate-500/10 hover:bg-slate-200',
}

function parseSummary(raw) {
  if (!raw) return null
  try { return typeof raw === 'string' ? JSON.parse(raw) : raw } catch { return null }
}

/** The "brain" box at the top of an email: headline, next step, extracted data and an optional AI summary. */
export default function BrainPanel({ m, prefs = {}, onSearch }) {
  const toast = useToast()
  const nav = useNavigate()
  const { choose } = useStockMode()
  const [sum, setSum] = useState(() => parseSummary(m.ai_summary))
  const [busy, setBusy] = useState(false)
  const x = m.extracted || {}
  const groups = dataGroups(x)
  const step = x.next_step
  if (!prefs.extract_data && !prefs.ai_summary) return null
  if (!groups.length && !step && !prefs.ai_summary) return null

  const ask = async (refresh) => {
    setBusy(true)
    try { setSum(await mailApi.summary(m.id, refresh)) } catch (e) { toast.error('No summary', e.message) } finally { setBusy(false) }
  }
  const doStep = async () => {
    if (!step) return
    if (step.action === 'work_order' && step.attachment_id) nav(`/work-orders?mail_att=${step.attachment_id}`)
    else if (step.action === 'billing' && step.attachment_id) {
      if (!window.confirm('Use this workbook as the BILLING DETAILS for Dispatch? It replaces the current billing tables.')) return
      try { const r = await mailApi.billing(step.attachment_id); toast.success('Billing tables updated', `${r.tables} billing tables loaded`, { action: { label: 'Open', onClick: () => nav('/dispatch?tab=billing') } }) } catch (e) { toast.error('Could not load the billing details', e.message) }
    } else if (step.action === 'stock') nav('/uploads')
    else if (step.action === 'dispatch') nav('/dispatch')
    else if (step.action === 'plan') nav('/work-orders')
    // Lodha stock mails: switch to the Lodha stock book (company coils), not the job-work screens
    else if (step.action === 'lodha_coil' && step.coil) choose('lodha', `/lodha/coils/${encodeURIComponent(step.coil)}`)
    else if (step.action === 'lodha') choose('lodha', '/lodha')
  }
  const copy = (v) => navigator.clipboard?.writeText(v).then(() => toast.info('Copied', v)).catch(() => {})
  const stepLabel = { work_order: 'Open in Processing Entry', billing: 'Use for Dispatch', stock: 'Open Data Uploads', dispatch: 'Open Dispatch', plan: 'Open Processing Entry', lodha_coil: 'Open in Lodha stock', lodha: 'Open Lodha stock' }[step?.action]

  return (
    <div className="mt-4 overflow-hidden rounded-xl bg-gradient-to-br from-sky-50/80 to-indigo-50/60 ring-1 ring-sky-200/70" data-testid="mail-brain">
      <div className="flex flex-wrap items-center gap-2 px-4 pt-3">
        <Brain size={15} className="text-sky-700" />
        <span className="text-[12px] font-semibold tracking-wide text-sky-900 uppercase">Brain</span>
        {x.headline && <span className="text-[13px] font-medium text-slate-800">{x.headline}</span>}
        {prefs.ai_summary && !sum && (
          <button onClick={() => ask(false)} disabled={busy} className="ml-auto inline-flex items-center gap-1.5 rounded-full bg-white px-3 py-1 text-[12px] font-medium text-indigo-700 ring-1 ring-indigo-200 hover:bg-indigo-50 disabled:opacity-60" data-testid="mail-ai-summary">
            {busy ? <Loader2 size={12} className="animate-spin" /> : <Sparkles size={12} />} Summarise with AI
          </button>
        )}
      </div>
      {step?.text && (
        <div className="mx-4 mt-2 flex flex-wrap items-center gap-2 rounded-lg bg-white/80 px-3 py-2 ring-1 ring-sky-100">
          <ArrowRight size={14} className="shrink-0 text-sky-600" />
          <span className="min-w-0 flex-1 text-[12.5px] text-slate-700"><b className="font-semibold text-slate-900">Next step:</b> {step.text}</span>
          {stepLabel && <button onClick={doStep} className="rounded-md bg-sky-700 px-2.5 py-1 text-[11.5px] font-semibold text-white hover:bg-sky-800">{stepLabel}</button>}
        </div>
      )}
      {prefs.extract_data !== false && groups.length > 0 && (
        <div className="flex flex-wrap gap-x-4 gap-y-2 px-4 pt-2.5 pb-3">
          {groups.map((g) => (
            <div key={g.label} className="flex min-w-0 flex-wrap items-center gap-1">
              <span className="text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">{g.label}</span>
              {g.vals.slice(0, 6).map((v) => (
                <button key={v} onClick={() => (g.op && onSearch ? onSearch(`${g.op}:${String(v).replace(/\s+/g, '')}`) : copy(v))}
                  title={g.op && onSearch ? `Find every email about ${v}` : 'Copy'}
                  className={clsx('group inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 font-mono text-[11.5px] ring-1 ring-inset', TONE[g.tone])}>
                  {v}{g.op && onSearch ? <Search size={10} className="opacity-0 group-hover:opacity-60" /> : <Copy size={10} className="opacity-0 group-hover:opacity-60" />}
                </button>
              ))}
              {g.vals.length > 6 && <span className="text-[11px] text-slate-400">+{g.vals.length - 6}</span>}
            </div>
          ))}
        </div>
      )}
      {!groups.length && !step && !sum && <div className="px-4 pt-1 pb-3 text-[12px] text-slate-500">No work order, invoice, vehicle or coil numbers found in this email.</div>}
      {sum && (
        <div className="border-t border-sky-100 bg-white/70 px-4 py-3">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-indigo-700 uppercase"><Sparkles size={12} /> AI summary
            <button onClick={() => ask(true)} disabled={busy} className="ml-auto rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700" title="Summarise again">{busy ? <Loader2 size={12} className="animate-spin" /> : <RefreshCcw size={12} />}</button>
          </div>
          <p className="mt-1 text-[13px] leading-relaxed text-slate-800">{sum.summary}</p>
          {sum.points?.length > 0 && <ul className="mt-1.5 list-disc space-y-0.5 pl-5 text-[12.5px] text-slate-700">{sum.points.map((p, i) => <li key={i}>{p}</li>)}</ul>}
          {sum.action && <div className="mt-1.5 text-[12.5px] text-slate-700"><b className="font-semibold">To do:</b> {sum.action}</div>}
        </div>
      )}
    </div>
  )
}
