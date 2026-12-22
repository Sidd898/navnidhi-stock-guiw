import clsx from 'clsx'
import {
  ArrowDown, ArrowUp, CheckCircle2, ChevronLeft, ChevronRight, Download, FileSpreadsheet, Filter,
  History, Loader2, Pencil, PackagePlus, RotateCcw, Scale, Search, ShieldAlert, Undo2, X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useSearchParams } from 'react-router-dom'
import { Chips, Combo, FieldShell, Modal, TextInput, inputCls } from '../components/rm/fields'
import RmGate from '../components/rm/RmGate'
import { useToast } from '../components/Toast'
import { AnimatedNumber, Badge, Button, Card, EmptyState, PageHeader, Segmented } from '../components/ui'
import { dmy, mt, signed, STOCK_COLORS } from '../lib/format'
import { rm } from '../lib/rm'
import { useRmAuth } from '../lib/rmAuth'
import { useSnapshot } from '../lib/snapshot'
import { usePortalHost, useTabActiveRef } from '../lib/tabs'

const STOCK = [
  { id: '', label: 'All' }, { id: 'rm', label: 'RM available' }, { id: 'open', label: 'Open' },
  { id: 'wip', label: 'In WIP' }, { id: 'fg', label: 'FG' }, { id: 'closed', label: 'Closed' },
]
const SOURCE = [{ id: '', label: 'All sources' }, { id: 'entry', label: 'App entries' }, { id: 'excel', label: 'Excel ledger' }]
const STATUS = [{ id: 'current', label: 'Current' }, { id: 'reversed', label: 'Reversed' }, { id: 'all', label: 'All' }]
const MOVE_TONE = { OPENING: 'neutral', RECEIPT: 'open', ADJUST: 'warning', REVERSAL: 'critical', EXCEL_SYNC: 'info' }
const ACTION_LABEL = { create: 'Created', update: 'Edited', reverse: 'Reversed', reconcile: 'Reconciled with Excel' }

const COLS = [
  { k: 'recv_date', label: 'Received', sort: true },
  { k: 'customer', label: 'Customer', sort: true },
  { k: 'coil_no', label: 'Coil no.', sort: true },
  { k: 'challan_no', label: 'Challan' },
  { k: 'grade', label: 'Grade', sort: true },
  { k: 'size', label: 'Size (T × W × L)' },
  { k: 'net_wt', label: 'Net', sort: true, num: true },
  { k: 'avail_rm', label: 'RM avail.', sort: true, num: true },
  { k: 'wip', label: 'WIP', num: true },
  { k: 'avail_fg', label: 'FG', num: true },
  { k: 'location', label: 'Location' },
  { k: 'source', label: 'Source' },
]

function useFilters() {
  const [params, setParams] = useSearchParams()
  const f = Object.fromEntries(params.entries())
  const set = (patch) => {
    const n = { ...f, ...patch }
    if (!('page' in patch)) n.page = ''
    Object.keys(n).forEach((k) => (n[k] === '' || n[k] === undefined || n[k] === null) && delete n[k])
    setParams(n, { replace: true })
  }
  return [f, set]
}

function SourceBadge({ r }) {
  if (r.status === 'reversed') return <Badge tone="critical">Reversed</Badge>
  if (r.source === 'entry' && r.status === 'active') return <Badge tone="ok" dot>Live entry</Badge>
  if (r.status === 'reconciled') return <Badge tone="info">Reconciled</Badge>
  return <Badge tone="neutral"><FileSpreadsheet size={10} />Excel{r.source_row ? ` r${r.source_row}` : ''}</Badge>
}

function Register() {
  const [f, setF] = useFilters()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [customers, setCustomers] = useState([])
  const [q, setQ] = useState(f.q || '')
  const [openId, setOpenId] = useState(null)
  const toast = useToast()

  useEffect(() => { rm.customers().then(setCustomers).catch(() => {}) }, [])
  useEffect(() => { setQ(f.q || '') }, [f.q])

  const load = useCallback((signal) => {
    setLoading(true)
    return rm.entries({ ...f, size: f.size || 50 }, signal).then((d) => { setData(d); setLoading(false) })
      .catch((e) => { if (e.name !== 'AbortError') { setLoading(false); toast.error('Could not load register', e.message) } })
  }, [JSON.stringify(f)]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { const ctl = new AbortController(); load(ctl.signal); return () => ctl.abort() }, [load])
  useEffect(() => { const t = setTimeout(() => { if ((f.q || '') !== q) setF({ q }) }, 300); return () => clearTimeout(t) }, [q]) // eslint-disable-line

  const sortBy = (k) => setF({ sort: k, dir: f.sort === k && f.dir !== 'asc' ? 'asc' : '' })
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1
  const active = ['customer', 'grade', 'date_from', 'date_to', 'min_avail', 'batch', 'stock', 'source', 'q'].filter((k) => f[k]).length + (f.status && f.status !== 'current' ? 1 : 0)

  const exportCsv = () => {
    if (!data?.rows?.length) return
    const head = ['Received', 'Customer', 'Party', 'Coil no', 'Batch', 'Challan', 'Grade', 'Thick', 'Width', 'Length', 'Nos', 'Net MT', 'Dispatched', 'RM', 'WIP', 'FG', 'Scrap', 'Location', 'Source', 'Status']
    const rows = data.rows.map((r) => [r.recv_date, r.customer_code, r.party_name, r.coil_no, r.batch_no, r.challan_no, r.grade, r.thick, r.width, r.length, r.nos, r.net_wt, r.dispatched, r.avail_rm, r.wip, r.avail_fg, r.scrap, r.location, r.source, r.status])
    const csv = [head, ...rows].map((r) => r.map((x) => `"${String(x ?? '').replace(/"/g, '""')}"`).join(',')).join('\n')
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }))
    a.download = `rm-register-${f.customer || 'all'}.csv`
    a.click()
  }

  return (
    <>
      <PageHeader
        eyebrow="Raw material"
        title="RM register"
        subtitle="Every coil in the PostgreSQL register — Excel opening balances plus live app entries, with movement ledger and audit."
        actions={<><Link to="/rm/new"><Button><PackagePlus size={15} /> New entry</Button></Link></>}
      />

      {/* filters */}
      <Card className="mb-4 p-4">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-12">
          <div className="relative xl:col-span-4">
            <Search size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Coil, mill batch or challan — e.g. ng 1514, H1A08…" className={inputCls(false, false, 'pl-9')} />
            {q && <button onClick={() => setQ('')} className="absolute top-1/2 right-2.5 -translate-y-1/2 text-slate-400 hover:text-slate-600"><X size={14} /></button>}
          </div>
          <select value={f.customer || ''} onChange={(e) => setF({ customer: e.target.value, party: '' })} className={inputCls(false, false, 'xl:col-span-2')}>
            <option value="">All customers</option>
            {customers.map((c) => <option key={c.code} value={c.code}>{c.code} — {c.name}</option>)}
          </select>
          <div className="flex items-center gap-2 xl:col-span-3">
            <input type="date" value={f.date_from || ''} onChange={(e) => setF({ date_from: e.target.value })} className={inputCls(false, false, 'min-w-0 flex-1')} title="Received from" />
            <span className="text-slate-300">–</span>
            <input type="date" value={f.date_to || ''} onChange={(e) => setF({ date_to: e.target.value })} className={inputCls(false, false, 'min-w-0 flex-1')} title="Received to" />
          </div>
          <div className="relative xl:col-span-2">
            <input value={f.min_avail || ''} onChange={(e) => setF({ min_avail: e.target.value.replace(/[^0-9.]/g, '') })} placeholder="Min RM avail." className={inputCls(false, false, 'pr-10 text-right tabular')} />
            <span className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-xs text-slate-400">MT</span>
          </div>
          <input value={f.batch || ''} onChange={(e) => setF({ batch: e.target.value })} placeholder="Batch" className={inputCls(false, false, 'uppercase xl:col-span-1')} />
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Segmented options={STOCK} value={f.stock || ''} onChange={(x) => setF({ stock: x })} />
          <Segmented options={SOURCE} value={f.source || ''} onChange={(x) => setF({ source: x })} />
          <Segmented options={STATUS} value={f.status || 'current'} onChange={(x) => setF({ status: x === 'current' ? '' : x })} />
          <div className="ml-auto flex items-center gap-2">
            {active > 0 && <Button size="sm" variant="ghost" onClick={() => { setQ(''); setF({ customer: '', grade: '', date_from: '', date_to: '', min_avail: '', batch: '', stock: '', source: '', status: '', q: '', party: '' }) }}><RotateCcw size={13} /> Reset ({active})</Button>}
            <Button size="sm" variant="secondary" onClick={exportCsv} disabled={!data?.rows?.length}><Download size={13} /> CSV</Button>
          </div>
        </div>
        {data?.facets?.grades?.length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-3">
            <span className="mr-1 flex items-center gap-1 text-[11px] font-medium text-slate-500"><Filter size={12} /> Grade</span>
            {data.facets.grades.slice(0, 14).map((g) => {
              const sel = (f.grade || '').split(',').includes(g.value)
              return (
                <button key={g.value} onClick={() => {
                  const cur = (f.grade || '').split(',').filter(Boolean)
                  setF({ grade: (sel ? cur.filter((x) => x !== g.value) : [...cur, g.value]).join(',') })
                }} className={clsx('rounded-md px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset transition', sel ? 'bg-brand-900 text-white ring-brand-900' : 'bg-white text-slate-600 ring-slate-200 hover:ring-brand-300')}>
                  {g.value} <span className={sel ? 'text-white/60' : 'text-slate-400'}>{g.n}</span>
                </button>
              )
            })}
          </div>
        )}
      </Card>

      {/* totals */}
      <div className="stagger mb-4 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Total label="Coils" value={data?.total} digits={0} />
        <Total label="Net received" value={data?.totals.net} />
        <Total label="Available RM" value={data?.totals.rm} color={STOCK_COLORS.rm} />
        <Total label="WIP" value={data?.totals.wip} color={STOCK_COLORS.wip} />
        <Total label="FG" value={data?.totals.fg} color={STOCK_COLORS.fg} />
        <Total label="Live app entries" value={data?.totals.live} digits={0} color="#10b981" />
      </div>

      <Card className="overflow-hidden">
        <div className="relative overflow-x-auto">
          {loading && <div className="absolute inset-x-0 top-0 z-10 h-0.5 overflow-hidden bg-brand-100"><div className="loading-bar h-full w-1/3 bg-brand-600" /></div>}
          <table className="w-full min-w-[1100px] text-sm">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                {COLS.map((c) => (
                  <th key={c.k} className={clsx('px-3 py-2.5 whitespace-nowrap', c.num ? 'text-right' : 'text-left')}>
                    {c.sort ? (
                      <button onClick={() => sortBy(c.k)} className="inline-flex items-center gap-1 hover:text-slate-800">
                        {c.label}
                        {(f.sort || 'recv_date') === c.k && ((f.dir === 'asc') ? <ArrowUp size={11} /> : <ArrowDown size={11} />)}
                      </button>
                    ) : c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className={clsx('divide-y divide-slate-100 transition-opacity', loading && 'opacity-60')}>
              {data?.rows.map((r) => (
                <tr key={r.id} onClick={() => setOpenId(r.id)} className={clsx('cursor-pointer transition hover:bg-brand-50/40', r.status === 'reversed' && 'text-slate-400', openId === r.id && 'bg-brand-50/60')}>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <div className="tabular">{dmy(r.recv_date)}</div>
                    {r.age !== null && <div className="text-[10.5px] text-slate-400">{r.age} d</div>}
                  </td>
                  <td className="px-3 py-2">
                    <div className="font-medium text-slate-800">{r.customer_code}</div>
                    {r.party_name && <div className="max-w-[140px] truncate text-[11px] text-slate-400">{r.party_name}</div>}
                  </td>
                  <td className={clsx('px-3 py-2 font-mono text-[12.5px] font-semibold', r.status === 'reversed' ? 'line-through' : 'text-slate-900')}>{r.coil_no}</td>
                  <td className="max-w-[150px] truncate px-3 py-2 text-[12px] text-slate-500">{r.challan_no || '—'}</td>
                  <td className="px-3 py-2">{r.grade || '—'}</td>
                  <td className="px-3 py-2 whitespace-nowrap text-slate-600 tabular">{r.thick ?? '—'} × {r.width ?? '—'} × {r.length || '—'}</td>
                  <td className="px-3 py-2 text-right font-medium tabular">{mt(r.net_wt)}</td>
                  <td className={clsx('px-3 py-2 text-right font-semibold tabular', r.avail_rm > 0 ? 'text-indigo-700' : 'text-slate-300')}>{mt(r.avail_rm)}</td>
                  <td className={clsx('px-3 py-2 text-right tabular', r.wip > 0 ? 'text-amber-700' : 'text-slate-300')}>{mt(r.wip)}</td>
                  <td className={clsx('px-3 py-2 text-right tabular', r.avail_fg > 0 ? 'text-emerald-700' : 'text-slate-300')}>{mt(r.avail_fg)}</td>
                  <td className="px-3 py-2 text-[12px] whitespace-nowrap text-slate-500">{r.location || '—'}</td>
                  <td className="px-3 py-2"><SourceBadge r={r} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          {data && !data.rows.length && <EmptyState icon={Search} title="No coils match these filters" message="Clear a filter or search by coil / batch / challan." />}
        </div>
        {data && data.total > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">
            <span>{((data.page - 1) * data.size + 1).toLocaleString('en-IN')}–{Math.min(data.page * data.size, data.total).toLocaleString('en-IN')} of {data.total.toLocaleString('en-IN')}</span>
            <div className="flex items-center gap-2">
              <select value={data.size} onChange={(e) => setF({ size: e.target.value })} className="h-8 rounded-md border border-slate-200 bg-white px-2 text-xs">
                {[25, 50, 100, 200].map((n) => <option key={n} value={n}>{n} / page</option>)}
              </select>
              <Button size="sm" variant="secondary" disabled={data.page <= 1} onClick={() => setF({ page: data.page - 1 })}><ChevronLeft size={14} /></Button>
              <span className="tabular">Page {data.page} / {pages}</span>
              <Button size="sm" variant="secondary" disabled={data.page >= pages} onClick={() => setF({ page: data.page + 1 })}><ChevronRight size={14} /></Button>
            </div>
          </div>
        )}
      </Card>

      <EntryDrawer id={openId} onClose={() => setOpenId(null)} onChanged={() => load()} />
    </>
  )
}

function Total({ label, value, digits = 3, color }) {
  return (
    <Card className="relative overflow-hidden px-4 py-3">
      {color && <div className="absolute inset-y-0 left-0 w-1" style={{ background: color }} />}
      <div className="text-[11px] font-medium tracking-wide text-slate-500 uppercase">{label}</div>
      <div className="mt-1 tabular text-lg font-semibold text-slate-900">
        {value === undefined || value === null ? '—' : <AnimatedNumber value={value} decimals={digits} duration={600} />}
        {digits === 3 && <span className="ml-1 text-[10px] font-medium text-slate-400">MT</span>}
      </div>
    </Card>
  )
}

// ---------------------------------------------------------------------------- detail drawer
function EntryDrawer({ id, onClose, onChanged }) {
  const [d, setD] = useState(null)
  const [tab, setTab] = useState('details')
  const [edit, setEdit] = useState(false)
  const [rev, setRev] = useState(false)
  const { can } = useRmAuth()
  const load = useCallback(() => { if (id) rm.entry(id).then(setD).catch(() => setD(null)) }, [id])
  useEffect(() => { setD(null); setTab('details'); load() }, [id, load])
  const tabOn = useTabActiveRef()      // hidden app tab: ignore keys
  const portalHost = usePortalHost()   // the drawer lives inside its tab
  useEffect(() => {
    if (!id) return undefined
    const h = (e) => { if (!tabOn.current) return; if (e.key === 'Escape' && !edit && !rev) onClose() }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [id, edit, rev, onClose])
  if (!id) return null
  const e = d?.entry
  const fieldLabel = Object.fromEntries((d?.fields || []).map((f) => [f.key, f.header]))
  return createPortal(
    <div className="fixed inset-0 z-[60] flex justify-end">
      <div className="animate-fade absolute inset-0 bg-slate-900/30" onClick={onClose} />
      <aside className="drawer-in relative flex h-full w-full max-w-xl flex-col bg-white shadow-2xl">
        <div className="relative overflow-hidden bg-brand-950 px-5 py-4 text-white">
          <div className="steel-sheen absolute inset-0 opacity-40" />
          <div className="relative flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="text-[10.5px] font-semibold tracking-widest text-brand-200/70 uppercase">{e ? `${e.customer_code}${e.party_name ? ` · ${e.party_name}` : ''}` : 'Loading…'}</div>
              <div className={clsx('mt-1 font-mono text-lg font-semibold break-all', e?.status === 'reversed' && 'line-through opacity-70')}>{e?.coil_no || '…'}</div>
              {e && <div className="mt-1.5"><SourceBadge r={e} /> <span className="ml-1 text-[11px] text-white/50">v{e.version}</span></div>}
            </div>
            <button onClick={onClose} className="rounded-md p-1 text-white/60 hover:bg-white/10 hover:text-white"><X size={18} /></button>
          </div>
          {e && (
            <div className="relative mt-4 grid grid-cols-4 gap-2 text-center">
              {[['Net', e.net_wt, '#fff'], ['RM', e.avail_rm, '#a5b4fc'], ['WIP', e.wip, '#fcd34d'], ['FG', e.avail_fg, '#6ee7b7']].map(([l, val, c]) => (
                <div key={l} className="rounded-lg bg-white/5 px-2 py-2 ring-1 ring-white/10">
                  <div className="text-[10px] text-white/50">{l}</div>
                  <div className="tabular text-[15px] font-semibold" style={{ color: c }}>{mt(val)}</div>
                </div>
              ))}
            </div>
          )}
        </div>
        <div className="flex gap-1 border-b border-slate-200 px-4">
          {[['details', 'Details'], ['ledger', `Ledger (${d?.ledger?.length ?? 0})`], ['audit', `Audit (${d?.audit?.length ?? 0})`]].map(([k, l]) => (
            <button key={k} onClick={() => setTab(k)} className={clsx('-mb-px border-b-2 px-3 py-2.5 text-sm font-medium', tab === k ? 'border-brand-600 text-brand-700' : 'border-transparent text-slate-500 hover:text-slate-800')}>{l}</button>
          ))}
        </div>
        <div className="flex-1 overflow-y-auto p-5">
          {!d && <div className="flex justify-center py-16 text-slate-400"><Loader2 className="animate-spin" /></div>}
          {d && tab === 'details' && (
            <div className="animate-fade space-y-4">
              <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
                {[
                  ['Received', dmy(e.recv_date)], ['Challan', e.challan_no], ['Mill batch', e.batch_no], ['Mother coil', e.mother_coil],
                  ['Grade', e.grade], ['Thickness', e.thick !== null ? `${e.thick} mm` : null], ['Width', e.width !== null ? `${e.width} mm` : null],
                  ['Length', e.length], ['Finish', e.finish], ['Edge', e.edge], ['Quantity', e.nos], ['Location', e.location],
                  ['Dispatched', `${mt(e.dispatched)} MT`], ['Scrap', `${mt(e.scrap)} MT`],
                  ...(e.bal_scrap !== null ? [['Balance scrap', `${mt(e.bal_scrap)} MT`]] : []),
                  ...Object.entries(e.extra || {}).map(([k, val]) => [fieldLabel[k] || k.replace(/^x_/, '').replace(/_/g, ' '), String(val)]),
                ].filter(([, val]) => val !== null && val !== undefined && val !== '').map(([k, val]) => (
                  <div key={k}><dt className="text-[11px] text-slate-400">{k}</dt><dd className="font-medium break-words text-slate-800">{val}</dd></div>
                ))}
              </dl>
              {e.remarks && <div className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-600"><span className="text-[11px] text-slate-400">Remarks</span><div>{e.remarks}</div></div>}
              {e.status === 'reversed' && (
                <div className="rounded-lg border border-red-100 bg-red-50 px-3 py-2.5 text-sm text-red-800">
                  <b>Reversed</b> by {e.reversed_by_name} on {new Date(e.reversed_at).toLocaleString('en-IN')} — {e.reversal_reason}
                </div>
              )}
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-700"><Scale size={13} className="text-brand-600" /> Ledger ↔ register balance</div>
                <div className="grid grid-cols-3 gap-2">
                  {Object.entries(d.balance_check).map(([k, c]) => (
                    <div key={k} className={clsx('rounded-md px-2 py-1.5 text-[11px]', c.ok ? 'bg-emerald-50 text-emerald-800' : 'bg-red-50 text-red-800')}>
                      <div className="flex items-center gap-1 font-semibold">{c.ok ? <CheckCircle2 size={11} /> : <ShieldAlert size={11} />}{k.replace('avail_', '').replace('_wt', '').toUpperCase()}</div>
                      <div className="tabular">{mt(c.ledger)}</div>
                    </div>
                  ))}
                </div>
              </div>
              <div className="text-[11px] text-slate-400">
                {e.source === 'excel' ? <>Loaded from <b>{e.source_file}</b> row {e.source_row} (snapshot {dmy(e.snapshot_date)}). Corrections are made in the workbook and re-uploaded.</>
                  : <>Entered by <b>{e.created_by_name}</b> on {new Date(e.created_at).toLocaleString('en-IN')}{e.updated_by_name && e.version > 1 ? <> · last change by <b>{e.updated_by_name}</b></> : null}.</>}
              </div>
              {e.source === 'entry' && d.excel && (
                <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2 text-[12px] text-emerald-800">
                  <FileSpreadsheet size={14} className="shrink-0" />
                  <span className="min-w-0 flex-1">
                    {d.excel.row ? <>Written to <b>{d.excel.sheet}</b> row <b>{d.excel.row}</b> of {d.excel.filename}</> : <>Removed from {d.excel.filename}</>}
                  </span>
                  <a href={rm.workbookUrl(e.customer_code)} download className="inline-flex shrink-0 items-center gap-1 font-semibold hover:underline"><Download size={12} /> Download</a>
                </div>
              )}
            </div>
          )}
          {d && tab === 'ledger' && (
            <div className="animate-fade">
              <table className="w-full text-[12.5px]">
                <thead><tr className="border-b border-slate-200 text-[10.5px] tracking-wide text-slate-500 uppercase"><th className="py-2 text-left">Movement</th><th className="text-right">Net</th><th className="text-right">RM</th><th className="text-right">WIP</th><th className="text-right">FG</th><th className="text-right">Disp.</th></tr></thead>
                <tbody className="divide-y divide-slate-100">
                  {d.ledger.map((l) => (
                    <tr key={l.id} className="align-top">
                      <td className="py-2 pr-2">
                        <Badge tone={MOVE_TONE[l.movement]}>{l.movement}</Badge>
                        <div className="mt-1 text-[10.5px] text-slate-400">{new Date(l.created_at).toLocaleString('en-IN')}{l.username ? ` · ${l.username}` : ''}</div>
                        {(l.note || l.ref) && <div className="text-[10.5px] text-slate-500">{l.note}{l.ref ? ` · ${l.ref}` : ''}</div>}
                      </td>
                      {['d_net', 'd_rm', 'd_wip', 'd_fg', 'd_disp'].map((k) => (
                        <td key={k} className={clsx('py-2 text-right tabular', l[k] > 0 ? 'text-emerald-700' : l[k] < 0 ? 'text-red-600' : 'text-slate-300')}>{signed(l[k])}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {d && tab === 'audit' && (
            <ol className="animate-fade relative ml-2 space-y-4 border-l border-slate-200 pl-5">
              {d.audit.length === 0 && <li className="text-sm text-slate-400">No audit events — this coil was loaded from the Excel ledger.</li>}
              {d.audit.map((a) => (
                <li key={a.id} className="relative">
                  <span className={clsx('absolute top-1 -left-[27px] h-3 w-3 rounded-full ring-4 ring-white', a.action === 'reverse' ? 'bg-red-500' : a.action === 'update' ? 'bg-amber-500' : 'bg-emerald-500')} />
                  <div className="text-sm font-semibold text-slate-800">{ACTION_LABEL[a.action] || a.action} <span className="font-normal text-slate-500">by {a.username}</span></div>
                  <div className="text-[11px] text-slate-400">{new Date(a.at).toLocaleString('en-IN')}</div>
                  {a.reason && <div className="mt-1 text-[12.5px] text-slate-600">“{a.reason}”</div>}
                  {a.diff && a.action === 'update' && (
                    <ul className="mt-1.5 space-y-0.5 rounded-md bg-slate-50 p-2 text-[11.5px]">
                      {Object.entries(a.diff).map(([k, x]) => (
                        <li key={k}><span className="text-slate-500">{k}</span>: <span className="text-red-600 line-through">{String(x.old ?? '—')}</span> → <span className="font-semibold text-emerald-700">{String(x.new ?? '—')}</span></li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ol>
          )}
        </div>
        {d?.can && (d.can.edit || d.can.reverse) && (
          <div className="flex items-center justify-end gap-2 border-t border-slate-100 bg-slate-50/60 px-5 py-3">
            {d.can.reverse && can('rm.reverse') && <Button variant="danger" onClick={() => setRev(true)}><Undo2 size={15} /> Reverse</Button>}
            {d.can.edit && can('rm.edit') && <Button onClick={() => setEdit(true)}><Pencil size={15} /> Edit entry</Button>}
          </div>
        )}
        {d?.entry?.source === 'excel' && (
          <div className="border-t border-slate-100 bg-slate-50/60 px-5 py-3 text-[11.5px] text-slate-500"><History size={12} className="mr-1 inline" />Excel-ledger coil · read-only here</div>
        )}
      </aside>
      {edit && d && <EditModal d={d} onClose={() => setEdit(false)} onSaved={() => { setEdit(false); load(); onChanged() }} />}
      {rev && d && <ReverseModal e={d.entry} onClose={() => setRev(false)} onDone={() => { setRev(false); load(); onChanged() }} />}
    </div>,
    portalHost,
  )
}

const EDIT_KEYS = ['recv_date', 'challan', 'batch_no', 'mother_coil', 'grade', 'thick', 'width', 'length', 'finish', 'edge', 'nos', 'net_wt', 'location', 'remarks']
const FROM_ENTRY = { challan: 'challan_no', party: 'party_name' }

function EditModal({ d, onClose, onSaved }) {
  const e = d.entry
  const toast = useToast()
  const { refresh } = useSnapshot()
  const fields = useMemo(() => Object.fromEntries(d.fields.map((f) => [f.key, f])), [d.fields])
  const keys = EDIT_KEYS.filter((k) => fields[k]?.role === 'input')
  const [vals, setVals] = useState(() => Object.fromEntries(keys.map((k) => { const x = e[FROM_ENTRY[k] || k]; return [k, x === null || x === undefined ? '' : String(x)] })))
  const [coil, setCoil] = useState(e.coil_no)
  const [reason, setReason] = useState('')
  const [check, setCheck] = useState(null)
  const [busy, setBusy] = useState(false)
  const [acks, setAcks] = useState([])

  useEffect(() => {
    const t = setTimeout(() => {
      rm.validate({ customer: e.customer_code, values: { ...vals, party: e.party_name, coil_no: coil }, coil_mode: 'manual', exclude_id: e.id }).then(setCheck).catch(() => {})
    }, 250)
    return () => clearTimeout(t)
  }, [vals, coil]) // eslint-disable-line

  const save = async () => {
    setBusy(true)
    try {
      const r = await rm.update(e.id, { version: e.version, reason, coil_no: coil, values: vals, ack: acks })
      toast.success('Entry updated', `${coil} · change recorded in the audit trail${r.excel?.written ? ` · ${r.excel.sheet} row ${r.excel.row} updated` : ''}`)
      refresh?.()
      onSaved()
    } catch (ex) {
      if (ex.status === 409 && ex.pendingAck) { setAcks(ex.pendingAck); toast.warning('Confirm the warnings', 'Review the warnings below and save again.') }
      else toast.error('Not saved', ex.errors ? Object.values(ex.errors)[0] : ex.message)
    } finally { setBusy(false) }
  }
  const err = (k) => check?.errors?.[k]
  const warn = (k) => check?.warnings?.find((w) => w.field === k)?.message
  return (
    <Modal open onClose={onClose} title={`Edit ${e.coil_no}`} subtitle="Validated against the customer's template. Weight changes post an ADJUST movement." icon={Pencil} width="max-w-2xl"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy || reason.trim().length < 4 || (check && Object.keys(check.errors).length > 0)}>{busy && <Loader2 size={14} className="animate-spin" />}Save changes</Button></>}>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <FieldShell label="Coil no." error={err('coil_no')} warn={warn('coil_no')} className="sm:col-span-2">
          <TextInput value={coil} onChange={(x) => setCoil(x.toUpperCase())} upper className="font-mono" error={err('coil_no')} />
        </FieldShell>
        {keys.map((k) => {
          const f = fields[k]
          const opts = f.options?.map((o) => o.value)
          return (
            <FieldShell key={k} name={k} label={f.label || f.header} error={err(k)} warn={warn(k)} className={k === 'remarks' ? 'sm:col-span-2' : ''}>
              {k === 'recv_date' ? <input type="date" value={vals[k] || ''} onChange={(ev) => setVals((s) => ({ ...s, [k]: ev.target.value }))} className={inputCls(err(k))} />
                : opts ? <><Combo value={vals[k]} onChange={(x) => setVals((s) => ({ ...s, [k]: x }))} options={opts} error={err(k)} />{k === 'location' && <Chips options={opts} value={vals[k]} onPick={(x) => setVals((s) => ({ ...s, [k]: x }))} max={4} />}</>
                  : <TextInput value={vals[k] ?? ''} numeric={['thick', 'width', 'nos', 'net_wt'].includes(k)} upper={k !== 'remarks'} onChange={(x) => setVals((s) => ({ ...s, [k]: x }))} error={err(k)} />}
            </FieldShell>
          )
        })}
        <FieldShell label="Reason for change" required className="sm:col-span-2" hint="Stored in the audit trail with the before/after values">
          <TextInput value={reason} onChange={setReason} placeholder="e.g. weighbridge slip corrected" />
        </FieldShell>
      </div>
      {check?.warnings?.length > 0 && (
        <ul className="mt-3 space-y-1">
          {check.warnings.map((w) => <li key={w.code} className="rounded-md bg-amber-50 px-2.5 py-1.5 text-[12px] text-amber-800">{w.message}{acks.includes(w.code) && <b> · will be confirmed on save</b>}</li>)}
        </ul>
      )}
    </Modal>
  )
}

function ReverseModal({ e, onClose, onDone }) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const toast = useToast()
  const { refresh } = useSnapshot()
  const go = async () => {
    setBusy(true)
    try {
      const r = await rm.reverse(e.id, reason)
      toast.success(`${e.coil_no} reversed`, `RM −${mt(e.net_wt)} MT · REVERSAL movement posted${r.excel?.written ? ` · row ${r.excel.row} removed from ${r.excel.sheet}` : ''}`)
      refresh?.()
      onDone()
    } catch (ex) { toast.error('Reversal failed', ex.message) } finally { setBusy(false) }
  }
  return (
    <Modal open onClose={onClose} title={`Reverse ${e.coil_no}?`} icon={Undo2} tone="red" width="max-w-md"
      subtitle="Posts an equal and opposite REVERSAL movement. The entry stays in the register (struck through) for audit."
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={go} disabled={busy || reason.trim().length < 4} variant="destructive">{busy && <Loader2 size={14} className="animate-spin" />}Reverse entry</Button></>}>
      <div className="mb-3 grid grid-cols-3 gap-2 text-center text-xs">
        <div className="rounded-lg bg-slate-50 p-2"><div className="text-slate-400">Net</div><div className="font-semibold tabular">−{mt(e.net_wt)}</div></div>
        <div className="rounded-lg bg-slate-50 p-2"><div className="text-slate-400">RM</div><div className="font-semibold tabular">−{mt(e.avail_rm)}</div></div>
        <div className="rounded-lg bg-slate-50 p-2"><div className="text-slate-400">Customer</div><div className="font-semibold">{e.customer_code}</div></div>
      </div>
      <FieldShell label="Reason" required>
        <TextInput value={reason} onChange={setReason} autoFocus placeholder="e.g. entered against wrong customer" onKeyDown={(ev) => ev.key === 'Enter' && reason.trim().length >= 4 && go()} />
      </FieldShell>
    </Modal>
  )
}

export default function RmRegister() {
  return <RmGate><Register /></RmGate>
}

