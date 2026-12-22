/** Shared pieces of the production pages (FG entry, dispatch). */
import clsx from 'clsx'
import { AlertTriangle, ArrowRight, Info, Loader2, OctagonAlert, RotateCcw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Modal } from './rm/fields'
import { Badge, Button } from './ui'

export const n3 = (v) => (v === null || v === undefined || v === '' ? '—' : Number(v).toFixed(3))
export const fmtDT = (iso) => {
  if (!iso) return '—'
  const d = new Date(iso)
  return `${d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })} · ${d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`
}

export function Notes({ items, tone }) {
  if (!items?.length) return null
  const Icon = tone === 'error' ? OctagonAlert : tone === 'warn' ? AlertTriangle : Info
  const cls = {
    error: 'border-red-200 bg-red-50/70 text-red-800',
    warn: 'border-amber-200 bg-amber-50/70 text-amber-900',
    info: 'border-sky-200 bg-sky-50/60 text-sky-900',
  }[tone]
  return (
    <ul className={clsx('space-y-1 rounded-lg border px-3 py-2 text-[12.5px]', cls)}>
      {items.map((t, i) => (
        <li key={i} className="flex items-start gap-2">
          <Icon size={14} className="mt-0.5 shrink-0 opacity-80" />
          <span>{t}</span>
        </li>
      ))}
    </ul>
  )
}

const ALL_FIELDS = [
  { key: 'avail_rm', label: 'Available RM' },
  { key: 'wip', label: 'WIP' },
  { key: 'avail_fg', label: 'Available FG' },
  { key: 'dispatched', label: 'Dispatched' },
  { key: 'scrap', label: 'Scrap' },
]

/** Before → after of the RM-sheet stock columns. */
export function StockChange({ before, after, fields = ['avail_rm', 'wip', 'avail_fg', 'scrap'], title = 'RM sheet' }) {
  return (
    <div className="overflow-hidden rounded-lg border border-slate-200">
      <table className="w-full text-[12.5px]">
        <thead className="bg-slate-50 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
          <tr>
            <th className="px-3 py-1.5 text-left">{title}</th>
            <th className="px-3 py-1.5 text-right">Before</th>
            <th className="w-6" />
            <th className="px-3 py-1.5 text-right">After</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {ALL_FIELDS.filter((f) => fields.includes(f.key)).map((f) => {
            const b = Number(before?.[f.key] ?? 0)
            const a = Number(after?.[f.key] ?? 0)
            const ch = Math.abs(a - b) > 0.0005
            return (
              <tr key={f.key} className={clsx(ch && 'bg-brand-50/30')}>
                <td className="px-3 py-1.5 whitespace-nowrap text-slate-600">{f.label}</td>
                <td className="tabular px-3 py-1.5 text-right text-slate-500">{n3(b)}</td>
                <td className="text-center text-slate-300">{ch && <ArrowRight size={12} className="inline" />}</td>
                <td className={clsx('tabular px-3 py-1.5 text-right font-semibold', !ch ? 'text-slate-400' : a > b ? 'text-emerald-700' : 'text-red-600')}>{n3(a)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export function Stat({ label, value, tone, sub }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2">
      <div className="text-[10.5px] font-semibold tracking-wide text-slate-400 uppercase">{label}</div>
      <div className={clsx('tabular text-[15px] font-semibold', tone || 'text-slate-900')}>{value}</div>
      {sub && <div className="text-[11px] text-slate-500">{sub}</div>}
    </div>
  )
}

const MOVE_TONE = { FG: 'ok', DISPATCH: 'open', FG_REVERSAL: 'warning', DISPATCH_REVERSAL: 'warning' }

export function LedgerTable({ rows, cols = ['d_wip', 'd_fg', 'd_disp', 'd_scrap'] }) {
  if (!rows?.length) return null
  const head = { d_rm: 'RM', d_wip: 'WIP', d_fg: 'FG', d_disp: 'Dispatched', d_scrap: 'Scrap' }
  return (
    <div>
      <div className="mb-1.5 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Stock ledger</div>
      <div className="overflow-x-auto rounded-lg border border-slate-200">
        <table className="w-full text-[12px]">
          <thead className="bg-slate-50 text-[10.5px] font-semibold text-slate-500 uppercase">
            <tr>
              <th className="px-3 py-1.5 text-left">When</th><th className="px-3 py-1.5 text-left">Movement</th><th className="px-3 py-1.5 text-left">Coil</th>
              {cols.map((c) => <th key={c} className="px-3 py-1.5 text-right">{head[c]}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((l) => (
              <tr key={l.id}>
                <td className="px-3 py-1.5 whitespace-nowrap text-slate-500">{fmtDT(l.created_at)}</td>
                <td className="px-3 py-1.5"><Badge tone={MOVE_TONE[l.movement] || 'neutral'}>{l.movement.replace('_', ' ')}</Badge></td>
                <td className="px-3 py-1.5 font-mono text-[11.5px]">{l.coil_no}</td>
                {cols.map((k) => (
                  <td key={k} className={clsx('tabular px-3 py-1.5 text-right', l[k] > 0 ? 'text-emerald-700' : l[k] < 0 ? 'text-red-600' : 'text-slate-300')}>{l[k] > 0 ? '+' : ''}{n3(l[k])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/** Reason prompt for a reversal. `run(reason)` must resolve or throw. */
export function ReverseModal({ open, onClose, title, subtitle, note, run, placeholder = 'e.g. Entered against the wrong coil' }) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  useEffect(() => { if (open) { setReason(''); setErr(null) } }, [open])
  const go = async () => {
    setBusy(true)
    setErr(null)
    try {
      await run(reason)
      onClose()
    } catch (e) {
      setErr(e.errors?.[0] || e.message)
    } finally { setBusy(false) }
  }
  const ok = reason.trim().length >= 4
  return (
    <Modal open={open} onClose={onClose} title={title} subtitle={subtitle} icon={RotateCcw} tone="red"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={go} disabled={busy || !ok} variant="destructive">{busy ? <Loader2 size={15} className="animate-spin" /> : <RotateCcw size={15} />} Reverse</Button></>}>
      <label className="text-[12.5px] font-medium text-slate-700">Reason</label>
      <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && ok) go() }}
        placeholder={placeholder} className="mt-1 h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10" />
      {note && <p className="mt-2 text-[12px] text-slate-500">{note}</p>}
      {err && <div className="mt-3"><Notes items={[err]} tone="error" /></div>}
    </Modal>
  )
}

export const inputSm = 'h-8 rounded-md border border-slate-200 bg-white px-2 text-[12.5px] outline-none placeholder:text-slate-300 focus:border-brand-500 focus:ring-2 focus:ring-brand-500/10'
