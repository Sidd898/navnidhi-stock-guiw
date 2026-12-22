import clsx from 'clsx'
import {
  AlertTriangle, ArrowRight, CheckCircle2, ClipboardCheck, Download, Eye, FileSpreadsheet, FileUp, Factory, Info,
  Layers, Loader2, OctagonAlert, RotateCcw, Scissors, Search, Send, Sparkles, UploadCloud, X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Modal } from '../components/rm/fields'
import { useToast } from '../components/Toast'
import { AnimatedNumber, Badge, Button, Card, EmptyState, KpiCard, PageHeader, Segmented, Spinner, Tabs } from '../components/ui'
import { dmy, mt } from '../lib/format'
import { wo } from '../lib/processing'
import { rm } from '../lib/rm'
import { mailApi } from '../lib/mail'
import WorkOrderQueue from '../components/mail/WorkOrderQueue'
import { useSnapshot } from '../lib/snapshot'
import { authUrl } from '../lib/session'

const STOCK_FIELDS = [
  { key: 'avail_rm', label: 'Available RM' },
  { key: 'wip', label: 'WIP' },
  { key: 'avail_fg', label: 'Available FG' },
  { key: 'scrap', label: 'Scrap' },
]
const n3 = (v) => (v === null || v === undefined ? '—' : Number(v).toFixed(3))
const fmtDT = (iso) => {
  if (!iso) return '—'
  const d = new Date(iso)
  return `${d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })} · ${d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`
}
const refText = (s) => (s || '').replace(/^WORK ORDER NO\.?\s*:\s*/i, '')

// ---------------------------------------------------------------------------- small pieces
function Notes({ items, tone }) {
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

function StockChange({ before, after }) {
  return (
    <div className="overflow-hidden rounded-lg border border-slate-200">
      <table className="w-full text-[12.5px]">
        <thead className="bg-slate-50 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
          <tr>
            <th className="px-3 py-1.5 text-left">RM sheet</th>
            <th className="px-3 py-1.5 text-right">Before</th>
            <th className="w-6" />
            <th className="px-3 py-1.5 text-right">After</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {STOCK_FIELDS.map((f) => {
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
          <tr>
            <td className="px-3 py-1.5 align-top text-slate-600">Remarks</td>
            <td colSpan={3} className="px-3 py-1.5 text-right">
              {before?.remarks && before.remarks !== after?.remarks && <div className="text-[11.5px] text-slate-400 line-through">{before.remarks}</div>}
              <div className="font-mono text-[11.5px] font-semibold text-brand-800">{after?.remarks || '—'}</div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  )
}

function LinesTable({ lines, editable, overrides, setOverride, coilIndex, rows }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200">
      <table className="w-full text-[12.5px]">
        <thead className="bg-slate-50 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
          <tr>
            {rows && <th className="px-3 py-1.5 text-left">Row</th>}
            <th className="px-3 py-1.5 text-left">Width</th>
            <th className="px-3 py-1.5 text-left">Length</th>
            <th className="px-3 py-1.5 text-right">Nos</th>
            <th className="px-3 py-1.5 text-right">Planned / WIP</th>
            <th className="px-3 py-1.5 text-left">Processing condition</th>
            <th className="px-3 py-1.5 text-left">PVC remarks</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {lines.map((l, j) => {
            const key = `${coilIndex}:${l.index ?? j}`
            return (
              <tr key={key} className="hover:bg-slate-50/60">
                {rows && <td className="px-3 py-1.5 font-mono text-[11.5px] text-slate-500">{l.wb_row}</td>}
                <td className="tabular px-3 py-1.5 font-medium text-slate-800">{l.width}</td>
                <td className="px-3 py-1.5 text-slate-600">{l.length}</td>
                <td className="tabular px-3 py-1.5 text-right text-slate-600">{l.nos ?? '—'}</td>
                <td className="tabular px-3 py-1.5 text-right font-semibold text-slate-900">{n3(l.qty ?? l.planned)}</td>
                <td className="max-w-[260px] truncate px-3 py-1.5 text-slate-600" title={l.condition}>{l.condition || '—'}</td>
                <td className="px-3 py-1.5">
                  {editable ? (
                    <input
                      value={overrides[key]?.pvc_remarks ?? ''}
                      onChange={(e) => setOverride(key, { pvc_remarks: e.target.value.toUpperCase() })}
                      placeholder="optional"
                      className="h-7 w-28 rounded-md border border-slate-200 px-2 text-[12px] uppercase outline-none placeholder:normal-case placeholder:text-slate-300 focus:border-brand-500 focus:ring-2 focus:ring-brand-500/10"
                    />
                  ) : <span className="text-slate-500">{l.pvc_remarks || '—'}</span>}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function CoilCard({ c, editable, overrides, setOverride }) {
  const reg = c.register
  const typed = reg && c.coil !== reg.coil_no
  const planKind = !reg || c.errors?.length ? null : c.take_fg > 0.0005 ? 'Re-plan from FG' : c.full ? 'Full coil' : 'Partial plan'
  return (
    <div className={clsx('rounded-xl border bg-white p-4', c.errors?.length ? 'border-red-200' : 'border-slate-200')}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[14px] font-semibold text-slate-900">{reg?.coil_no || c.coil}</span>
            {planKind && <Badge tone={c.take_fg > 0.0005 ? 'warning' : c.full ? 'open' : 'info'}>{planKind}</Badge>}
            {reg?.source === 'entry' && <Badge tone="ok">App entry</Badge>}
          </div>
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[11.5px] text-slate-500">
            {typed && <span>WO says <span className="font-mono text-slate-700">{c.coil}</span></span>}
            <span>{c.wo?.grade || '—'} · {c.wo?.thick ?? '—'} mm × {c.wo?.width ?? '—'}</span>
            <span>Coil wt {n3(c.wo?.coil_wt)} MT</span>
            {c.wo?.plan && <span className="font-mono">{c.wo.plan}</span>}
            {c.sheet && reg && <span>{c.sheet.trim()} row {reg.wb_row || reg.source_row || '—'}</span>}
          </div>
        </div>
        <div className="grid grid-cols-3 gap-4 text-right">
          <div><div className="text-[10px] font-semibold tracking-wide text-slate-400 uppercase">From RM</div><div className="tabular text-[13px] font-semibold text-slate-800">{n3(c.take_rm)}</div></div>
          <div><div className="text-[10px] font-semibold tracking-wide text-slate-400 uppercase">To WIP</div><div className="tabular text-[13px] font-semibold text-emerald-700">+{n3(c.outputs_total)}</div></div>
          <div><div className="text-[10px] font-semibold tracking-wide text-slate-400 uppercase">Scrap</div><div className="tabular text-[13px] font-semibold text-slate-500">{n3(c.scrap_total)}</div></div>
        </div>
      </div>
      <div className="mt-3 space-y-2">
        <Notes items={c.errors} tone="error" />
        <Notes items={c.warnings} tone="warn" />
        <Notes items={c.info} tone="info" />
      </div>
      <div className="mt-3 grid gap-3 xl:grid-cols-[minmax(0,320px)_1fr]">
        {c.before ? <StockChange before={c.before} after={c.after} /> : <div className="rounded-lg border border-dashed border-slate-200 p-4 text-center text-xs text-slate-400">No register match</div>}
        <LinesTable lines={c.lines} editable={editable} overrides={overrides} setOverride={setOverride} coilIndex={c.index} />
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------- upload + preview
function DropZone({ onFiles, busy }) {
  const ref = useRef(null)
  const [over, setOver] = useState(false)
  const take = (list) => {
    const files = [...list].filter((f) => /\.xlsx?$|\.xlsm$/i.test(f.name))
    if (files.length) onFiles(files)
  }
  return (
    <div
      onDragOver={(e) => { e.preventDefault(); setOver(true) }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files) }}
      onClick={() => !busy && ref.current?.click()}
      className={clsx(
        'group relative cursor-pointer overflow-hidden rounded-2xl border-2 border-dashed px-6 py-10 text-center transition',
        over ? 'border-brand-500 bg-brand-50/60' : 'border-slate-200 bg-white hover:border-brand-300 hover:bg-slate-50/60',
      )}
    >
      <input ref={ref} type="file" accept=".xlsx,.xlsm" multiple className="hidden" onChange={(e) => { take(e.target.files); e.target.value = '' }} />
      <div className="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-2xl bg-brand-950 text-sky-200 shadow-lg shadow-brand-900/20">
        {busy ? <Loader2 size={24} className="animate-spin" /> : <UploadCloud size={24} />}
      </div>
      <div className="text-[15px] font-semibold text-slate-900">{busy ? 'Reading work order…' : 'Drop job work order files here'}</div>
      <p className="mx-auto mt-1 max-w-lg text-[13px] text-slate-500">
        or click to choose · <span className="font-medium text-slate-600">JOB WORK ORDER NSL-xxxx.xlsx</span> · several at once is fine.
        Nothing is saved until you press <span className="font-medium text-slate-700">Post</span>.
      </p>
    </div>
  )
}

function Stat({ label, value, tone, sign }) {
  return (
    <div className="min-w-0">
      <div className="text-[10px] font-semibold tracking-widest text-brand-200/70 uppercase">{label}</div>
      <div className={clsx('tabular mt-0.5 text-[17px] font-semibold', tone || 'text-white')}>
        {sign}<AnimatedNumber value={Number(value || 0)} decimals={typeof value === 'number' && !Number.isInteger(value) ? 3 : 0} />
      </div>
    </div>
  )
}

function PreviewCard({ p, onDone, onDiscard }) {
  const toast = useToast()
  const { refresh } = useSnapshot()
  const [overrides, setOverrides] = useState({})
  const [ack, setAck] = useState(false)
  const [posting, setPosting] = useState(false)
  const [result, setResult] = useState(null)
  const w = p.wo
  const coilWarn = (p.coils || []).reduce((s, c) => s + (c.warnings?.length || 0), 0)
  const warnCount = (p.warnings?.length || 0) + coilWarn
  const errCount = (p.errors?.length || 0)
  const setOverride = useCallback((k, v) => setOverrides((o) => ({ ...o, [k]: { ...o[k], ...v } })), [])

  const post = async () => {
    setPosting(true)
    try {
      const ov = Object.fromEntries(Object.entries(overrides).filter(([, v]) => v.pvc_remarks?.trim()))
      const r = await wo.post(p.token, ov)
      setResult(r)
      toast.success(`${r.work_order.wo_key} posted`,
        `${r.excel.processing.count} processing line(s) added · ${r.excel.rm.length} RM row(s) updated · WIP +${mt(r.totals.wip_added)} MT`)
      refresh?.()
      onDone?.(r)
    } catch (e) {
      toast.error('Work order not posted', e.errors?.[0] || e.message)
    } finally { setPosting(false) }
  }

  if (!w) {
    return (
      <Card className="animate-pop border-red-200 p-5">
        <div className="flex items-start gap-3">
          <div className="rounded-lg bg-red-50 p-2 text-red-600"><OctagonAlert size={18} /></div>
          <div className="min-w-0 flex-1">
            <div className="font-semibold text-slate-900">{p.filename}</div>
            <div className="mt-2"><Notes items={p.errors} tone="error" /></div>
          </div>
          <Button variant="ghost" size="sm" onClick={onDiscard}><X size={14} /></Button>
        </div>
      </Card>
    )
  }

  if (result) {
    const r = result
    return (
      <Card className="animate-pop overflow-hidden border-emerald-200">
        <div className="flex flex-wrap items-center gap-4 bg-emerald-50/70 px-5 py-4">
          <div className="flex h-11 w-11 items-center justify-center rounded-full bg-emerald-600 text-white shadow-md shadow-emerald-600/30"><CheckCircle2 size={22} /></div>
          <div className="min-w-0 flex-1">
            <div className="text-[15px] font-semibold text-slate-900">{r.work_order.wo_key} posted</div>
            <div className="text-[12.5px] text-slate-600">
              {r.excel.processing.count} line(s) appended to <span className="font-medium">{r.excel.processing.file}</span> (rows {r.excel.processing.rows[0]}–{r.excel.processing.rows[1]})
              {' · '}RM sheet updated for {r.excel.rm.map((x) => `${x.coil} (row ${x.row})`).join(', ')}
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button as="a" href={wo.workbookUrl} variant="secondary" size="sm"><Download size={14} /> Processing file</Button>
            {[...new Set(r.excel.rm.map((x) => x.customer))].map((c) => (
              <Button key={c} as="a" href={rm.workbookUrl(c)} variant="secondary" size="sm"><Download size={14} /> {c} stock file</Button>
            ))}
            <Button variant="ghost" size="sm" onClick={onDiscard}><X size={14} /></Button>
          </div>
        </div>
      </Card>
    )
  }

  return (
    <Card className="animate-pop overflow-hidden">
      <div className="relative overflow-hidden bg-brand-950 px-5 py-4 text-white">
        <div className="steel-sheen absolute inset-0 opacity-40" />
        <div className="relative flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[18px] font-semibold tracking-tight">{w.wo_key}</span>
              <span className="rounded-md bg-white/10 px-2 py-0.5 text-[11px] font-semibold text-sky-200 ring-1 ring-white/15">{p.customer_code || w.customer}{p.party ? ` · ${p.party}` : ''}</span>
              {errCount ? <span className="rounded-md bg-red-500/20 px-2 py-0.5 text-[11px] font-semibold text-red-200 ring-1 ring-red-400/30">Blocked</span>
                : <span className="rounded-md bg-emerald-500/20 px-2 py-0.5 text-[11px] font-semibold text-emerald-200 ring-1 ring-emerald-400/30">Ready to post</span>}
            </div>
            <div className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[12px] text-brand-100/70">
              <span>Dated {dmy(w.wo_date)}</span>
              {w.customer_ref && <span>Customer ref {refText(w.customer_ref)}</span>}
              {w.cutter?.name && <span>Cutter {w.cutter.name}</span>}
              <span className="truncate">{p.filename}</span>
            </div>
            {w.instructions?.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {w.instructions.map((t, i) => <span key={i} className="rounded bg-amber-400/15 px-1.5 py-0.5 text-[11px] font-medium text-amber-200">{t}</span>)}
              </div>
            )}
          </div>
          <button onClick={onDiscard} className="rounded-md p-1 text-white/50 hover:bg-white/10 hover:text-white" title="Discard"><X size={16} /></button>
        </div>
        <div className="relative mt-4 grid grid-cols-3 gap-4 border-t border-white/10 pt-3 sm:grid-cols-6">
          <Stat label="Coils" value={p.totals.coils} />
          <Stat label="Lines" value={p.totals.lines} />
          <Stat label="From RM" value={p.totals.take_rm} />
          <Stat label="From FG" value={p.totals.take_fg} tone={p.totals.take_fg > 0 ? 'text-amber-200' : 'text-white/60'} />
          <Stat label="WIP added" value={p.totals.wip_added} tone="text-emerald-300" sign="+" />
          <Stat label="Scrap" value={p.totals.scrap} tone="text-white/70" />
        </div>
      </div>

      <div className="space-y-3 p-4">
        <Notes items={p.errors} tone="error" />
        <Notes items={p.warnings} tone="warn" />
        {(p.coils || []).map((c) => (
          <CoilCard key={c.index} c={c} editable={!errCount} overrides={overrides} setOverride={setOverride} />
        ))}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 bg-slate-50/70 px-5 py-3">
        <div className="text-[12px] text-slate-500">
          <FileSpreadsheet size={13} className="mr-1 inline text-slate-400" />
          Will append <span className="font-semibold text-slate-700">{p.totals.lines}</span> row(s) to {p.processing_file?.filename || 'the processing file'}
          {' '}and update {p.totals.coils} row(s) in the {p.customer_code} RM sheet.
        </div>
        <div className="flex items-center gap-3">
          {warnCount > 0 && !errCount && (
            <label className="flex cursor-pointer items-center gap-2 text-[12.5px] text-amber-800">
              <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} className="h-4 w-4 rounded border-amber-300 accent-amber-600" />
              I have checked {warnCount} warning{warnCount > 1 ? 's' : ''}
            </label>
          )}
          <Button onClick={post} disabled={!!errCount || posting || (warnCount > 0 && !ack)}>
            {posting ? <Loader2 size={15} className="animate-spin" /> : <Send size={15} />}
            {posting ? 'Posting…' : 'Post work order'}
          </Button>
        </div>
      </div>
    </Card>
  )
}

function NewWorkOrder({ onPosted }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const [previews, setPreviews] = useState([])
  const upload = async (files) => {
    setBusy(true)
    try {
      const r = await wo.preview(files)
      setPreviews((cur) => {
        const keep = cur.filter((x) => !r.previews.some((n) => n.token && n.token === x.token))
        return [...r.previews.map((x) => ({ ...x, _id: `${x.token || x.filename}-${Date.now()}` })), ...keep]
      })
    } catch (e) {
      toast.error('Could not read the work order', e.message)
    } finally { setBusy(false) }
  }
  // opened from an email attachment (Email → "Processing Entry")
  const [sp, setSp] = useSearchParams()
  const mailAtt = sp.get('mail_att')
  useEffect(() => {
    if (!mailAtt) return
    setSp((p) => { const n = new URLSearchParams(p); n.delete('mail_att'); return n }, { replace: true })
    setBusy(true)
    mailApi.workOrder(mailAtt).then((r) => {
      setPreviews((cur) => [...r.previews.map((x) => ({ ...x, _id: `${x.token || x.filename}-${Date.now()}` })), ...cur.filter((x) => !r.previews.some((n) => n.token && n.token === x.token))])
      toast.info('Work order loaded from email', 'Check the preview below, then post it.')
    }).catch((e) => toast.error('Could not open the work order from the email', e.message)).finally(() => setBusy(false))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mailAtt])
  return (
    <div className="space-y-5">
      <DropZone onFiles={upload} busy={busy} />
      {previews.length === 0 && !busy && <HowItWorks />}
      <div className="space-y-5">
        {previews.map((p) => (
          <PreviewCard key={p._id} p={p} onDone={onPosted} onDiscard={() => setPreviews((cur) => cur.filter((x) => x._id !== p._id))} />
        ))}
      </div>
    </div>
  )
}

function HowItWorks() {
  const steps = [
    { icon: FileUp, title: 'Upload the work order', text: 'The COIL sheet is read: header, customer, date, every coil and every finish size.' },
    { icon: Eye, title: 'Check the preview', text: 'Each coil is matched to the RM register; before → after stock and all checks are shown.' },
    { icon: Layers, title: 'Processing file', text: 'One row per finish size is appended — Planned = WIP, scrap/trim excluded, exactly like the existing rows.' },
    { icon: ClipboardCheck, title: 'Customer RM sheet', text: "Available RM goes to 0 (or drops by the planned weight), WIP is added and 'PLAN dd.mm.yyyy' goes into Remarks." },
  ]
  return (
    <div className="stagger grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {steps.map((s, i) => (
        <Card key={i} className="p-4">
          <div className="flex items-center gap-2.5">
            <div className="rounded-lg bg-brand-50 p-1.5 text-brand-600"><s.icon size={16} /></div>
            <span className="text-[11px] font-semibold text-slate-400">STEP {i + 1}</span>
          </div>
          <div className="mt-2.5 text-[13.5px] font-semibold text-slate-900">{s.title}</div>
          <p className="mt-1 text-[12.5px] leading-relaxed text-slate-500">{s.text}</p>
        </Card>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------------------- posted list + detail
function ReverseModal({ open, onClose, w, onDone }) {
  const toast = useToast()
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) setReason('') }, [open])
  const go = async () => {
    setBusy(true)
    try {
      const r = await wo.reverse(w.id, reason)
      toast.success(`${w.wo_key} reversed`, `${r.excel.processing.removed} processing row(s) removed · RM sheet restored for ${r.excel.rm.length} coil(s)`)
      onDone?.()
      onClose()
    } catch (e) {
      toast.error('Not reversed', e.errors?.[0] || e.message)
    } finally { setBusy(false) }
  }
  return (
    <Modal open={open} onClose={onClose} title={`Reverse ${w?.wo_key}`} subtitle="Removes its processing rows and restores each coil's RM, WIP, FG and remarks." icon={RotateCcw} tone="red"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={go} disabled={busy || reason.trim().length < 4} variant="destructive">{busy ? <Loader2 size={15} className="animate-spin" /> : <RotateCcw size={15} />} Reverse</Button></>}>
      <label className="text-[12.5px] font-medium text-slate-700">Reason</label>
      <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && reason.trim().length >= 4) go() }}
        placeholder="e.g. Wrong work order uploaded" className="mt-1 h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10" />
      <p className="mt-2 text-[12px] text-slate-500">Allowed only while the coils are unchanged since this work order (no later plan, dispatch or edit).</p>
    </Modal>
  )
}

function WoDetail({ id, onClose, onChanged }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  const [rev, setRev] = useState(false)
  const load = useCallback(() => { setD(null); wo.detail(id).then(setD).catch((e) => setErr(e.message)) }, [id])
  useEffect(() => { if (id) load() }, [id, load])
  const w = d?.work_order
  const coils = useMemo(() => (d?.coils || []).map((k, i) => ({
    ...k, index: i, coil: k.coil_text, register: { coil_no: k.coil_no, source: k.source, wb_row: k.wb_row },
    lines: (d.lines || []).filter((l) => l.wo_coil_id === k.id),
  })), [d])
  return (
    <Modal open={!!id} onClose={onClose} width="max-w-5xl" icon={Factory}
      title={w ? `${w.wo_key} · ${w.customer_code}` : 'Work order'}
      subtitle={w ? `Dated ${dmy(w.wo_date)} · ${refText(w.customer_ref) || 'no customer ref'} · posted ${fmtDT(w.created_at)} by ${w.created_by_name}` : ''}
      footer={w && (
        <>
          <Button as="a" href={authUrl(d.downloads.original)} variant="secondary" size="sm"><FileSpreadsheet size={14} /> Original WO</Button>
          <Button as="a" href={authUrl(d.downloads.processing)} variant="secondary" size="sm"><Download size={14} /> Processing file</Button>
          {Object.entries(d.downloads.rm || {}).map(([c, u]) => <Button key={c} as="a" href={authUrl(u)} variant="secondary" size="sm"><Download size={14} /> {c} stock file</Button>)}
          <div className="flex-1" />
          {w.status === 'posted' && d.can?.reverse && <Button variant="danger" size="sm" onClick={() => setRev(true)}><RotateCcw size={14} /> Reverse</Button>}
        </>
      )}>
      {err && <Notes items={[err]} tone="error" />}
      {!d && !err && <Spinner />}
      {w && (
        <div className="space-y-4">
          {w.status === 'reversed' && <Notes tone="warn" items={[`Reversed ${fmtDT(w.reversed_at)} by ${w.reversed_by_name || '—'} — ${w.reversal_reason}`]} />}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            {[['Coils', w.totals.coils, 0], ['Lines', w.totals.lines, 0], ['From RM', w.totals.take_rm, 3], ['From FG', w.totals.take_fg, 3], ['WIP added', w.totals.wip_added, 3]].map(([l, v, dd]) => (
              <div key={l} className="rounded-lg border border-slate-200 px-3 py-2">
                <div className="text-[10.5px] font-semibold tracking-wide text-slate-400 uppercase">{l}</div>
                <div className="tabular text-[15px] font-semibold text-slate-900">{dd ? n3(v) : v}</div>
              </div>
            ))}
          </div>
          {(d.header?.instructions?.length > 0 || d.header?.tolerances?.length > 0) && (
            <div className="flex flex-wrap gap-1.5">
              {(d.header.instructions || []).map((t, i) => <Badge key={`i${i}`} tone="warning">{t}</Badge>)}
              {(d.header.tolerances || []).map((t, i) => <Badge key={`t${i}`}>{t}</Badge>)}
            </div>
          )}
          {coils.map((c) => (
            <div key={c.id} className="rounded-xl border border-slate-200 p-4">
              <div className="flex flex-wrap items-center gap-2">
                <Link to={`/coils?q=${encodeURIComponent(c.coil_no)}`} className="font-mono text-[14px] font-semibold text-brand-800 hover:underline">{c.coil_no}</Link>
                <Badge tone={c.take_fg > 0.0005 ? 'warning' : 'open'}>{c.take_fg > 0.0005 ? 'Re-plan from FG' : Number(c.after?.avail_rm) < 0.0005 ? 'Full coil' : 'Partial plan'}</Badge>
                <span className="text-[11.5px] text-slate-500">RM sheet row {c.wb_row || '—'} · now RM {n3(c.avail_rm)} · WIP {n3(c.wip)} · FG {n3(c.avail_fg)}</span>
              </div>
              <div className="mt-3 grid gap-3 lg:grid-cols-[minmax(0,320px)_1fr]">
                <StockChange before={c.before} after={c.after} />
                <LinesTable lines={c.lines} rows coilIndex={c.index} overrides={{}} />
              </div>
            </div>
          ))}
          {d.ledger?.length > 0 && (
            <div>
              <div className="mb-1.5 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Stock ledger</div>
              <div className="overflow-x-auto rounded-lg border border-slate-200">
                <table className="w-full text-[12px]">
                  <thead className="bg-slate-50 text-[10.5px] font-semibold text-slate-500 uppercase">
                    <tr><th className="px-3 py-1.5 text-left">When</th><th className="px-3 py-1.5 text-left">Movement</th><th className="px-3 py-1.5 text-left">Coil</th><th className="px-3 py-1.5 text-right">RM</th><th className="px-3 py-1.5 text-right">WIP</th><th className="px-3 py-1.5 text-right">FG</th><th className="px-3 py-1.5 text-right">Scrap</th></tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {d.ledger.map((l) => (
                      <tr key={l.id}>
                        <td className="px-3 py-1.5 text-slate-500">{fmtDT(l.created_at)}</td>
                        <td className="px-3 py-1.5"><Badge tone={l.movement === 'PLAN' ? 'open' : 'warning'}>{l.movement.replace('_', ' ')}</Badge></td>
                        <td className="px-3 py-1.5 font-mono text-[11.5px]">{l.coil_no}</td>
                        {['d_rm', 'd_wip', 'd_fg', 'd_scrap'].map((k) => (
                          <td key={k} className={clsx('tabular px-3 py-1.5 text-right', l[k] > 0 ? 'text-emerald-700' : l[k] < 0 ? 'text-red-600' : 'text-slate-300')}>{l[k] > 0 ? '+' : ''}{n3(l[k])}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
      <ReverseModal open={rev} onClose={() => setRev(false)} w={w} onDone={() => { load(); onChanged?.() }} />
    </Modal>
  )
}

function PostedList({ reloadKey, openId, setOpenId }) {
  const [data, setData] = useState(null)
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('all')
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const t = setTimeout(() => {
      wo.list({ q, status: status === 'all' ? undefined : status }).then(setData).catch(() => setData({ rows: [], kpis: {} }))
    }, 200)
    return () => clearTimeout(t)
  }, [q, status, reloadKey, tick])
  const k = data?.kpis || {}
  return (
    <div className="space-y-5">
      <div className="stagger grid grid-cols-2 gap-3 lg:grid-cols-4">
        <KpiCard label="Work orders posted" value={k.posted ?? 0} unit="" icon={ClipboardCheck} color="#1d4f88" sub={k.reversed ? `${k.reversed} reversed` : 'none reversed'} />
        <KpiCard label="RM planned" value={mt(k.rm_planned ?? 0)} icon={Layers} color="#0ea5e9" sub={`${k.coils ?? 0} coils`} />
        <KpiCard label="WIP added" value={mt(k.wip_added ?? 0)} icon={Factory} color="#10b981" sub="sum of planned finish sizes" />
        <KpiCard label="Processing lines" value={k.lines ?? 0} unit="rows" icon={Scissors} color="#6366f1" sub="appended to the processing file" />
      </div>
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div className="relative w-full max-w-sm">
            <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search WO no., customer ref or coil…"
              className="h-9 w-full rounded-lg border border-slate-200 pr-3 pl-9 text-sm outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10" />
          </div>
          <Segmented options={[{ id: 'all', label: 'All' }, { id: 'posted', label: 'Posted' }, { id: 'reversed', label: 'Reversed' }]} value={status} onChange={setStatus} />
        </div>
        {!data ? <Spinner /> : data.rows.length === 0 ? (
          <EmptyState icon={Factory} title="No work orders yet" message="Posted work orders appear here with their processing rows, RM changes and a one-click reversal." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-[13px]">
              <thead className="border-b border-slate-100 bg-slate-50/60 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-2 text-left">Work order</th><th className="px-4 py-2 text-left">Date</th><th className="px-4 py-2 text-left">Customer</th>
                  <th className="px-4 py-2 text-left">Coils</th><th className="px-4 py-2 text-right">Lines</th><th className="px-4 py-2 text-right">From RM</th>
                  <th className="px-4 py-2 text-right">WIP added</th><th className="px-4 py-2 text-left">Status</th><th className="px-4 py-2 text-left">Posted</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.rows.map((r) => (
                  <tr key={r.id} onClick={() => setOpenId(r.id)} className={clsx('cursor-pointer transition hover:bg-brand-50/40', r.status === 'reversed' && 'opacity-60')}>
                    <td className="px-4 py-2.5"><div className="font-semibold text-slate-900">{r.wo_key}</div><div className="text-[11.5px] text-slate-500">{refText(r.customer_ref)}</div></td>
                    <td className="px-4 py-2.5 text-slate-600">{dmy(r.wo_date)}</td>
                    <td className="px-4 py-2.5"><Badge tone="open">{r.customer_code}</Badge></td>
                    <td className="max-w-[280px] truncate px-4 py-2.5 font-mono text-[11.5px] text-slate-600" title={r.coils}>{r.coils}</td>
                    <td className="tabular px-4 py-2.5 text-right">{r.totals?.lines}</td>
                    <td className="tabular px-4 py-2.5 text-right">{n3(r.totals?.take_rm)}</td>
                    <td className="tabular px-4 py-2.5 text-right font-semibold text-emerald-700">+{n3(r.totals?.wip_added)}</td>
                    <td className="px-4 py-2.5">{r.status === 'posted' ? <Badge tone="ok" dot>Posted</Badge> : <Badge tone="warning" dot>Reversed</Badge>}</td>
                    <td className="px-4 py-2.5 text-[12px] text-slate-500">{fmtDT(r.created_at)}<div>{r.created_by_name}</div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {openId && <WoDetail id={openId} onClose={() => setOpenId(null)} onChanged={() => setTick((t) => t + 1)} />}
    </div>
  )
}

// ---------------------------------------------------------------------------- page
export default function ProcessingEntry() {
  const [sp, setSp] = useSearchParams()
  const tab = ['posted', 'email'].includes(sp.get('tab')) ? sp.get('tab') : 'new'
  const [queued, setQueued] = useState(undefined)
  const openId = sp.get('wo') ? Number(sp.get('wo')) : null
  const [reloadKey, setReloadKey] = useState(0)
  const [count, setCount] = useState(undefined)
  const [file, setFile] = useState(null)
  useEffect(() => { wo.list({}).then((d) => setCount(d.kpis?.posted)).catch(() => {}) }, [reloadKey])
  useEffect(() => { wo.status().then(setFile).catch(() => {}) }, [reloadKey])
  useEffect(() => { mailApi.woQueue({ show: 'open' }).then((d) => setQueued(d.counts?.open)).catch(() => {}) }, [reloadKey])
  const setTab = (t) => setSp((p) => { const n = new URLSearchParams(p); n.set('tab', t); n.delete('wo'); return n })
  const setOpenId = (id) => setSp((p) => { const n = new URLSearchParams(p); if (id) n.set('wo', id); else n.delete('wo'); return n })
  return (
    <div>
      <PageHeader
        eyebrow="Production"
        title="Processing Entry"
        subtitle="Upload a job work order — processing rows, WIP, RM and the PLAN remark are posted automatically."
        actions={(
          <>
            {file && <span className="hidden text-[12px] text-slate-500 lg:inline"><Sparkles size={12} className="mr-1 inline text-brand-500" />Live copy of {file.file}</span>}
            <Button as="a" href={wo.workbookUrl} variant="secondary"><Download size={15} /> Processing file</Button>
          </>
        )}
      />
      <div className="mb-5">
        <Tabs tabs={[{ id: 'new', label: 'Upload work order' }, { id: 'email', label: 'From email', count: queued }, { id: 'posted', label: 'Posted work orders', count }]} value={tab} onChange={setTab} />
      </div>
      {tab === 'new'
        ? <NewWorkOrder onPosted={() => setReloadKey((k) => k + 1)} />
        : tab === 'email' ? <WorkOrderQueue onPosted={() => setReloadKey((k) => k + 1)} />
        : <PostedList reloadKey={reloadKey} openId={openId} setOpenId={setOpenId} />}
    </div>
  )
}
