import clsx from 'clsx'
import {
  Activity, AlertTriangle, Bot, FileText, FolderClock, ChevronDown, Cog, Download, Eye, FileSpreadsheet, KeyRound, Loader2, Mail, Monitor, PackagePlus, PackageCheck, Truck,
  Pencil, RefreshCcw, Search, Server, Settings2, Undo2, Upload, Users, X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AnimatedNumber, Badge, Button, Card, EmptyState, PageHeader, Segmented, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { authUrl } from '../lib/session'

const TZ = 'Asia/Kolkata'
const RANGES = [{ id: 'today', label: 'Today' }, { id: '7d', label: '7 days' }, { id: '30d', label: '30 days' }, { id: 'all', label: 'All time' }]
export const CAT = {
  rm: { label: 'RM entries', icon: PackagePlus, tone: 'bg-emerald-50 text-emerald-700 ring-emerald-200' },
  processing: { label: 'Work orders', icon: Cog, tone: 'bg-blue-50 text-blue-700 ring-blue-200' },
  fg: { label: 'FG entries', icon: PackageCheck, tone: 'bg-lime-50 text-lime-700 ring-lime-200' },
  dispatch: { label: 'Dispatch & billing', icon: Truck, tone: 'bg-orange-50 text-orange-700 ring-orange-200' },
  workbook: { label: 'Excel workbooks', icon: FileSpreadsheet, tone: 'bg-teal-50 text-teal-700 ring-teal-200' },
  files: { label: 'Data uploads', icon: Upload, tone: 'bg-sky-50 text-sky-700 ring-sky-200' },
  assistant: { label: 'AI assistant', icon: Bot, tone: 'bg-violet-50 text-violet-700 ring-violet-200' },
  mail: { label: 'Email', icon: Mail, tone: 'bg-rose-50 text-rose-700 ring-rose-200' },
  session: { label: 'Work sessions', icon: FolderClock, tone: 'bg-cyan-50 text-cyan-700 ring-cyan-200' },
  statement: { label: 'Customer statements', icon: FileText, tone: 'bg-fuchsia-50 text-fuchsia-700 ring-fuchsia-200' },
  admin: { label: 'Settings & admin', icon: Settings2, tone: 'bg-amber-50 text-amber-700 ring-amber-200' },
  access: { label: 'Access & users', icon: KeyRound, tone: 'bg-indigo-50 text-indigo-700 ring-indigo-200' },
  system: { label: 'System', icon: Server, tone: 'bg-slate-100 text-slate-600 ring-slate-200' },
  view: { label: 'Page views', icon: Eye, tone: 'bg-slate-50 text-slate-500 ring-slate-200' },
}
const ACTION_ICON = { update: Pencil, reverse: Undo2, download: Download, upload: Upload, preview: Eye }
const FIELD = {
  net_wt: 'Net wt', recv_date: 'Received', challan_no: 'Challan', grade: 'Grade', thick: 'Thick', width: 'Width', length: 'Length',
  finish: 'Finish', edge: 'Edge', nos: 'Nos', location: 'Location', remarks: 'Remarks', party_name: 'Party', batch_no: 'Batch',
  mother_coil: 'Mother coil', coil_no: 'Coil no.', avail_rm: 'Avail RM', scrap: 'Scrap', bal_scrap: 'Bal scrap', customer_code: 'Customer',
}
const HIDDEN_CHANGES = new Set(['coil_norm', 'serial_key', 'prefix', 'seq_num', 'batch_norm'])

const dayKey = (iso) => new Date(iso).toLocaleDateString('en-CA', { timeZone: TZ })
const timeOf = (iso) => new Date(iso).toLocaleTimeString('en-IN', { timeZone: TZ, hour12: false })
const dayLabel = (key) => {
  const today = new Date().toLocaleDateString('en-CA', { timeZone: TZ })
  const y = new Date(Date.now() - 864e5).toLocaleDateString('en-CA', { timeZone: TZ })
  const nice = new Date(`${key}T12:00:00+05:30`).toLocaleDateString('en-IN', { timeZone: TZ, weekday: 'long', day: 'numeric', month: 'short', year: 'numeric' })
  return key === today ? `Today · ${nice}` : key === y ? `Yesterday · ${nice}` : nice
}
const ago = (iso) => {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return `${Math.floor(s / 86400)} d ago`
}
const show = (v) => (v === null || v === undefined || v === '' ? '—' : String(v))

export function CatIcon({ item }) {
  const c = CAT[item.category] || CAT.system
  const failed = item.status >= 400
  const Icon = failed ? AlertTriangle : (item.category === 'rm' && ACTION_ICON[item.action]) || (item.category !== 'rm' && ACTION_ICON[item.action]) || c.icon
  return (
    <span className={clsx('relative z-10 flex h-8 w-8 shrink-0 items-center justify-center rounded-full ring-1 ring-inset', failed ? 'bg-red-50 text-red-600 ring-red-200' : c.tone)}>
      <Icon size={14} />
    </span>
  )
}

function Details({ item }) {
  const d = item.details || {}
  const changes = Object.entries(d.changes || {}).filter(([k]) => !HIDDEN_CHANGES.has(k))
  const coil = d.coil
  const xl = d.excel
  const cells = Array.isArray(d.cells) ? d.cells : null
  const rest = Object.fromEntries(Object.entries(d).filter(([k]) => !['changes', 'coil', 'excel', 'entry_id', 'reason', 'cells', 'batch'].includes(k)))
  return (
    <div className="animate-fade mt-2.5 space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-[12.5px]">
      {d.reason && <div><span className="text-slate-500">Reason:</span> <b className="font-medium text-slate-800">{d.reason}</b></div>}
      {changes.length > 0 && (
        <table className="w-full overflow-hidden rounded-lg bg-white text-left ring-1 ring-slate-200">
          <thead className="bg-slate-50 text-[11px] text-slate-500 uppercase"><tr><th className="px-3 py-1.5 font-semibold">Field</th><th className="px-3 py-1.5 font-semibold">Before</th><th className="px-3 py-1.5 font-semibold">After</th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {changes.map(([k, ch]) => (
              <tr key={k}>
                <td className="px-3 py-1.5 text-slate-600">{FIELD[k] || k}</td>
                <td className="px-3 py-1.5 text-red-600/80 line-through decoration-red-300">{show(ch.old)}</td>
                <td className="px-3 py-1.5 font-medium text-emerald-700">{show(ch.new)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {cells && cells.length > 0 && (
        <div className="max-h-72 overflow-y-auto rounded-lg bg-white ring-1 ring-slate-200">
          <table className="w-full text-left">
            <thead className="sticky top-0 bg-slate-50 text-[11px] text-slate-500 uppercase"><tr><th className="px-3 py-1.5 font-semibold">Cell</th><th className="px-3 py-1.5 font-semibold">Before</th><th className="px-3 py-1.5 font-semibold">After</th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {cells.map((c, i) => (
                <tr key={`${c.ref}${i}`}>
                  <td className="px-3 py-1.5 font-mono text-[11.5px] text-slate-600">{c.ref}</td>
                  <td className="max-w-[260px] truncate px-3 py-1.5 text-red-600/80 line-through decoration-red-300" title={c.old}>{c.old || '—'}</td>
                  <td className="max-w-[260px] truncate px-3 py-1.5 font-medium text-emerald-700" title={c.new}>{c.new || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {coil && (
        <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 sm:grid-cols-4">
          {Object.entries(coil).map(([k, v]) => (
            <div key={k}><div className="text-[10.5px] tracking-wide text-slate-400 uppercase">{FIELD[k] || k}</div><div className="font-medium text-slate-800">{show(v)}</div></div>
          ))}
        </div>
      )}
      {xl && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-emerald-800">
          <FileSpreadsheet size={14} />
          <span className="min-w-0 flex-1">
            {xl.written ? <>Excel: <b>{xl.sheet}</b> row <b>{xl.row}</b> {xl.action === 'deleted' ? 'removed' : xl.action === 'updated' ? 'updated' : 'added'} · <span className="font-mono text-[11.5px]">{xl.path}</span></> : <>Excel not changed{xl.reason ? ` — ${xl.reason}` : ''}</>}
          </span>
          {xl.download && <a href={authUrl(xl.download)} className="inline-flex items-center gap-1 font-semibold hover:underline"><Download size={12} /> Live workbook</a>}
        </div>
      )}
      {Object.keys(rest).length > 0 && (
        <dl className="grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2">
          {Object.entries(rest).map(([k, v]) => (
            <div key={k} className="flex gap-2"><dt className="shrink-0 text-slate-400">{k.replace(/_/g, ' ')}</dt><dd className="min-w-0 truncate font-medium text-slate-700" title={typeof v === 'object' ? JSON.stringify(v) : String(v)}>{typeof v === 'object' ? JSON.stringify(v) : show(v)}</dd></div>
          ))}
        </dl>
      )}
      <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-slate-200 pt-2 text-[11px] text-slate-400">
        <span>Event #{item.id}</span>
        <span>{new Date(item.at).toLocaleString('en-IN', { timeZone: TZ, dateStyle: 'medium', timeStyle: 'medium' })} IST</span>
        {item.method && <span className="font-mono">{item.method} {item.path}</span>}
        {item.status && <span>HTTP {item.status}</span>}
        {d.entry_id && <Link to={`/rm?q=${encodeURIComponent(coil?.coil_no || '')}`} className="font-medium text-brand-600 hover:underline">Open in RM register →</Link>}
      </div>
    </div>
  )
}

export function Row({ item, fresh, open, onToggle }) {
  const failed = item.status >= 400
  const expandable = item.details && Object.keys(item.details).length > 0
  return (
    <li className={clsx('relative flex gap-3 rounded-xl px-3 py-2.5 transition', fresh && 'row-flash', open ? 'bg-white shadow-sm ring-1 ring-slate-200' : 'hover:bg-white/80')}>
      <div className="w-[62px] shrink-0 pt-1.5 text-right font-mono text-[11.5px] text-slate-500 tabular-nums">{timeOf(item.at)}</div>
      <CatIcon item={item} />
      <div className="min-w-0 flex-1">
        <button type="button" onClick={expandable ? onToggle : undefined} className={clsx('flex w-full items-start gap-2 text-left', expandable ? 'cursor-pointer' : 'cursor-default')}>
          <span className={clsx('min-w-0 flex-1 text-[13.5px] leading-snug', failed ? 'text-red-700' : item.category === 'view' ? 'text-slate-500' : 'text-slate-800')}>{item.summary}</span>
          {expandable && <ChevronDown size={15} className={clsx('mt-0.5 shrink-0 text-slate-400 transition', open && 'rotate-180')} />}
        </button>
        <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11.5px] text-slate-400">
          <span className="inline-flex items-center gap-1 font-medium text-slate-600"><span className="flex h-4 w-4 items-center justify-center rounded-full bg-brand-900 text-[8.5px] font-bold text-white uppercase">{(item.username || '?')[0]}</span>{item.username}</span>
          {item.customer_code && <Badge tone="info" className="!py-0">{item.customer_code}</Badge>}
          {failed && <Badge tone="critical" className="!py-0">Failed · {item.status}</Badge>}
          {item.device && <span className="inline-flex items-center gap-1"><Monitor size={11} />{item.device}</span>}
          {item.ip && <span className="font-mono">{item.ip}</span>}
          <span className="text-slate-300">·</span>
          <span>{ago(item.at)}</span>
        </div>
        {open && <Details item={item} />}
      </div>
    </li>
  )
}

function Stat({ label, value, icon: Icon, tone, sub }) {
  return (
    <Card className="flex items-center gap-3.5 p-4">
      <span className={clsx('flex h-10 w-10 items-center justify-center rounded-xl ring-1 ring-inset', tone)}><Icon size={18} /></span>
      <div>
        <div className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">{label}</div>
        <div className="text-xl font-semibold text-slate-900 tabular-nums"><AnimatedNumber value={value || 0} decimals={0} /></div>
        {sub && <div className="text-[11px] text-slate-400">{sub}</div>}
      </div>
    </Card>
  )
}

export default function History() {
  const [range, setRange] = useState('7d')
  const [cat, setCat] = useState('')
  const [user, setUser] = useState('')
  const [q, setQ] = useState('')
  const [qDebounced, setQDebounced] = useState('')
  const [views, setViews] = useState(false)
  const [data, setData] = useState(null)
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [more, setMore] = useState(false)
  const [error, setError] = useState(null)
  const [openId, setOpenId] = useState(null)
  const [fresh, setFresh] = useState(new Set())
  const [live, setLive] = useState(true)
  const latest = useRef(0)

  useEffect(() => { const t = setTimeout(() => setQDebounced(q.trim()), 300); return () => clearTimeout(t) }, [q])
  const params = useMemo(() => ({ range, user, q: qDebounced, views }), [range, user, qDebounced, views])

  const load = useCallback((signal) => {
    setLoading(true)
    return api.activity({ ...params, category: cat, limit: 100 }, signal)
      .then((r) => { setData(r); setItems(r.items); setMore(r.more); latest.current = r.latest_id || 0; setError(null) })
      .catch((e) => { if (e.name !== 'AbortError') setError(e.message) })
      .finally(() => setLoading(false))
  }, [params, cat])

  useEffect(() => { const ctl = new AbortController(); load(ctl.signal); return () => ctl.abort() }, [load])

  // live updates: poll for new events; refresh fully when filters are active so counts stay correct
  useEffect(() => {
    if (!live) return undefined
    const t = setInterval(async () => {
      if (document.hidden || !latest.current) return
      try {
        const r = await api.activitySince(latest.current, views)
        if (!r.items.length) return
        if (cat || user || qDebounced) { load(); return }
        latest.current = r.latest_id
        setItems((xs) => [...r.items, ...xs])
        setFresh(new Set(r.items.map((x) => x.id)))
        setData((d) => d && ({ ...d, total: d.total + r.items.length, today: { ...d.today, events: (d.today?.events || 0) + r.items.filter((x) => x.category !== 'view').length } }))
      } catch { /* offline — try again next tick */ }
    }, 8000)
    return () => clearInterval(t)
  }, [live, views, cat, user, qDebounced, range, load])

  const loadMore = async () => {
    const last = items[items.length - 1]
    if (!last) return
    const r = await api.activity({ ...params, category: cat, before_id: last.id, limit: 100 })
    setItems((xs) => [...xs, ...r.items])
    setMore(r.more)
  }

  const groups = useMemo(() => {
    const out = []
    for (const it of items) {
      const k = dayKey(it.at)
      if (!out.length || out[out.length - 1].key !== k) out.push({ key: k, items: [] })
      out[out.length - 1].items.push(it)
    }
    return out
  }, [items])

  const t = data?.today || {}
  const counts = data?.categories || {}
  const allCount = Object.entries(counts).filter(([k]) => k !== 'view').reduce((a, [, n]) => a + n, 0)
  const filtersOn = cat || user || q || views

  return (
    <>
      <PageHeader
        eyebrow="Audit"
        title="Activity history"
        subtitle="Every action in the web app — who did it, when, and from which device. Times are in IST."
        actions={
          <>
            <button onClick={() => setLive((x) => !x)} className={clsx('inline-flex h-9 items-center gap-2 rounded-lg px-3 text-xs font-medium ring-1 ring-inset transition', live ? 'bg-emerald-50 text-emerald-700 ring-emerald-200' : 'bg-white text-slate-500 ring-slate-200')} title="Toggle live updates">
              <span className="relative flex h-2 w-2">{live && <span className="live-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400" />}<span className={clsx('relative inline-flex h-2 w-2 rounded-full', live ? 'bg-emerald-500' : 'bg-slate-300')} /></span>
              {live ? 'Live' : 'Paused'}
            </button>
            <Button variant="secondary" onClick={() => load()}><RefreshCcw size={14} /> Refresh</Button>
            <Button as="a" href={api.activityExportUrl({ ...params, category: cat })} variant="primary"><Download size={14} /> Export CSV</Button>
          </>
        }
      />

      <div className="stagger mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Activity today" value={t.events} icon={Activity} tone="bg-brand-50 text-brand-700 ring-brand-100" sub={t.last_at ? `last ${ago(t.last_at)}` : 'nothing yet today'} />
        <Stat label="Active users today" value={t.users} icon={Users} tone="bg-indigo-50 text-indigo-700 ring-indigo-200" />
        <Stat label="RM changes today" value={t.rm} icon={PackagePlus} tone="bg-emerald-50 text-emerald-700 ring-emerald-200" sub="saved · edited · reversed" />
        <Stat label="Failed actions today" value={t.failed} icon={AlertTriangle} tone={t.failed ? 'bg-red-50 text-red-600 ring-red-200' : 'bg-slate-50 text-slate-500 ring-slate-200'} />
      </div>

      <Card className="mb-4 p-3.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <label className="relative min-w-[220px] flex-1">
            <Search size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search activity — coil no., file, customer, reason…"
              className="h-9 w-full rounded-lg border-0 bg-slate-50 pr-8 pl-9 text-sm ring-1 ring-slate-200 ring-inset placeholder:text-slate-400 focus:bg-white focus:ring-2 focus:ring-brand-500 focus:outline-none" />
            {q && <button onClick={() => setQ('')} className="absolute top-1/2 right-2 -translate-y-1/2 rounded p-0.5 text-slate-400 hover:text-slate-700"><X size={14} /></button>}
          </label>
          <Segmented options={RANGES} value={range} onChange={setRange} />
          <select value={user} onChange={(e) => setUser(e.target.value)} className="h-9 rounded-lg border-0 bg-white pr-8 pl-3 text-sm text-slate-700 ring-1 ring-slate-200 ring-inset focus:ring-2 focus:ring-brand-500">
            <option value="">All users</option>
            {(data?.users || []).map((u) => <option key={u} value={u}>{u}</option>)}
          </select>
          {filtersOn && <Button size="sm" variant="ghost" onClick={() => { setCat(''); setUser(''); setQ(''); setViews(false) }}><X size={13} /> Clear filters</Button>}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          <button onClick={() => setCat('')} className={clsx('rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset transition', !cat ? 'bg-brand-900 text-white ring-brand-900' : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50')}>
            All activity <span className="ml-1 opacity-70">{allCount}</span>
          </button>
          {Object.entries(CAT).filter(([k]) => k !== 'view').map(([k, c]) => (
            <button key={k} onClick={() => setCat(cat === k ? '' : k)} disabled={!counts[k] && cat !== k}
              className={clsx('inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset transition disabled:opacity-40', cat === k ? 'bg-brand-900 text-white ring-brand-900' : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50')}>
              <c.icon size={12} />{c.label}<span className="opacity-70">{counts[k] || 0}</span>
            </button>
          ))}
          <label className="ml-auto inline-flex cursor-pointer items-center gap-2 text-xs text-slate-500 select-none">
            <input type="checkbox" checked={views} onChange={(e) => setViews(e.target.checked)} className="h-3.5 w-3.5 rounded border-slate-300 text-brand-600 focus:ring-brand-500" />
            Include page views {counts.view ? <span className="text-slate-400">({counts.view})</span> : null}
          </label>
        </div>
      </Card>

      {error && <Card className="mb-4 border-red-200 bg-red-50 p-4 text-sm text-red-700">Could not load history — {error}</Card>}
      {loading && !items.length ? <Spinner label="Loading activity…" /> : !items.length ? (
        <Card className="p-10"><EmptyState icon={Activity} title="No activity found" message={filtersOn ? 'Nothing matches these filters — try a wider date range or clear the filters.' : 'Actions taken in the app will appear here as they happen.'} /></Card>
      ) : (
        <div className="space-y-5">
          {groups.map((g) => (
            <section key={g.key}>
              <div className="sticky top-16 z-10 -mx-1 mb-1.5 flex items-center gap-3 bg-slate-50/90 px-1 py-1.5 backdrop-blur">
                <h2 className="text-[12.5px] font-semibold text-slate-700">{dayLabel(g.key)}</h2>
                <span className="h-px flex-1 bg-slate-200" />
                <span className="text-[11px] text-slate-400">{g.items.length} {g.items.length === 1 ? 'event' : 'events'}</span>
              </div>
              <ol className="relative space-y-0.5 before:absolute before:top-3 before:bottom-3 before:left-[89px] before:w-px before:bg-slate-200">
                {g.items.map((it) => <Row key={it.id} item={it} fresh={fresh.has(it.id)} open={openId === it.id} onToggle={() => setOpenId(openId === it.id ? null : it.id)} />)}
              </ol>
            </section>
          ))}
          <div className="flex items-center justify-center gap-3 pt-1 pb-6 text-xs text-slate-400">
            {more ? <Button variant="secondary" onClick={loadMore}>{loading ? <Loader2 size={14} className="animate-spin" /> : null} Load older activity</Button>
              : <span>Showing all {items.length} of {data?.total ?? items.length} events</span>}
          </div>
        </div>
      )}
    </>
  )
}
