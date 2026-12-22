import clsx from 'clsx'
import {
  AlertTriangle, ArrowLeft, Boxes, Check, Copy, Factory, FileSpreadsheet, GitCompareArrows, History, Info, PackageCheck,
  PackageOpen, Recycle, Scale, Truck,
} from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import DataTable from '../components/DataTable'
import { CoilLabel } from '../components/CoilSearchBox'
import { CoilStatus, KIND_LABEL } from '../components/coil'
import { Badge, Card, CardHeader, EmptyState, KpiCard, Legend, ProgressBar, SeverityIcon, Spinner, Tabs } from '../components/ui'
import { api, coilHref } from '../lib/api'
import { STOCK_COLORS, dmy, longDate, mt, pct, signed } from '../lib/format'
import { useSnapshotData } from '../lib/snapshot'
import { EditCoilButton } from '../components/sheets/CoilEdit'
import { useTabs } from '../lib/tabs'

const EVENT = {
  received: { color: '#6366f1', icon: PackageOpen },
  plan: { color: '#f59e0b', icon: Factory },
  fg: { color: '#10b981', icon: PackageCheck },
  dispatch: { color: '#0ea5e9', icon: Truck },
}
const LINE_TONE = {
  WIP: 'warning', Dispatched: 'match', 'Processed – not dispatched': 'open', 'Cancelled / Replan': 'closed',
  'Other status': 'neutral', 'Zero / blank': 'n/a',
}
const FG_TONE = { PENDING: 'open', DISPATCHED: 'match', OTHER: 'neutral' }

export default function CoilDetail() {
  const { key: rawKey } = useParams()
  const key = decodeURIComponent(rawKey)
  const nav = useNavigate()
  const appTabs = useTabs()
  const { data: c, loading, error } = useSnapshotData((d) => api.coil(d, key), [key])
  const [tab, setTab] = useState(null)

  if (loading && !c) return <Spinner />
  if (error)
    return (
      <Card>
        <EmptyState icon={Boxes} title="Coil not found in this snapshot" message={error.message}
          action={<Link to="/coils" className="text-sm font-medium text-brand-600 hover:underline">Back to coil search</Link>} />
      </Card>
    )
  if (!c) return null

  const s = c.summary
  const tabs = [
    c.kind !== 'processing' && { id: 'fg', label: 'FG register', count: c.fg_rows.length },
    c.kind !== 'fg' && { id: 'proc', label: 'Processing lines', count: c.proc_lines.length },
    { id: 'issues', label: 'Exceptions', count: c.issues.length },
    { id: 'related', label: 'Related coils', count: c.related.length },
  ].filter(Boolean)
  const curTab = tab && tabs.some((t) => t.id === tab) ? tab : c.issues.length && c.kind !== 'coil' ? 'issues' : tabs[0].id

  return (
    <>
      <button onClick={() => (appTabs?.canGoBack ? nav(-1) : nav('/coils'))}
        className="mb-3 inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-800">
        <ArrowLeft size={13} /> Back
      </button>

      {/* ---------- header */}
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="mb-1 text-xs font-semibold tracking-wider text-brand-600 uppercase">{KIND_LABEL[c.kind]}</div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{c.identity.id || c.identity.display}</h1>
            {c.identity.id && c.identity.batch && <span className="text-lg font-medium text-slate-400">{c.identity.batch}</span>}
            <CoilStatus r={{ kind: c.kind, status: c.status, severity: c.issues.some((i) => i.severity === 'critical') ? 'critical' : null }} />
            {c.issues.some((i) => i.severity === 'critical') && <Badge tone="critical" dot>Critical variance</Badge>}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-slate-500">
            {c.customer?.code ? (
              <Link to={`/customers/${encodeURIComponent(c.customer.code)}`} className="font-medium text-slate-700 hover:text-brand-600">{c.customer.name}</Link>
            ) : c.customer && <span className="font-medium text-slate-700">{c.customer.name}</span>}
            {s?.sub && <span>J/W customer · <b className="font-medium text-slate-700">{s.sub}</b></span>}
            <CopyCoil text={c.coil} />
            {c.identity.ids.length > 1 && <span className="text-xs">Linked IDs: {c.identity.ids.slice(1).join(', ')}</span>}
          </div>
        </div>
        <div className="text-right text-xs text-slate-500">
          {c.customer?.code && c.kind !== 'processing' && <EditCoilButton coil={c.coil} size="sm" className="mb-2" />}
          <div>Snapshot <b className="text-slate-700">{longDate(c.date)}</b></div>
          {c.sources.customer_file && <div className="mt-0.5 inline-flex items-center gap-1"><FileSpreadsheet size={12} /> {c.sources.customer_file}{c.ledger ? ` · row ${c.ledger.sheet_row}` : ''}</div>}
        </div>
      </div>

      {c.notice && (
        <div className="mb-6 flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-600" /> {c.notice}
        </div>
      )}

      {c.kind === 'coil' ? <CoilBody c={c} /> : <OrphanBody c={c} />}

      {/* ---------- timeline + tabs */}
      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-1">
          <CardHeader title="Coil journey" subtitle="Receipt → planning → FG → dispatch" icon={History} />
          <Timeline events={c.timeline} />
        </Card>
        <Card className="min-w-0 xl:col-span-2">
          <div className="px-4 pt-2"><Tabs tabs={tabs} value={curTab} onChange={setTab} /></div>
          {curTab === 'fg' && <FgTable rows={c.fg_rows} totals={c.fg_totals} />}
          {curTab === 'proc' && <ProcTable rows={c.proc_lines} totals={c.proc_totals} />}
          {curTab === 'issues' && <IssueList issues={c.issues} />}
          {curTab === 'related' && <RelatedList rows={c.related} />}
        </Card>
      </div>
    </>
  )
}

function CopyCoil({ text }) {
  const [ok, setOk] = useState(false)
  return (
    <button
      onClick={() => { navigator.clipboard?.writeText(text); setOk(true); setTimeout(() => setOk(false), 1200) }}
      className="inline-flex max-w-full items-center gap-1.5 rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-600 hover:bg-slate-200"
      title="Copy coil number as written in the file"
    >
      <span className="truncate">As written: {text.replace(/\s+/g, ' ')}</span>
      {ok ? <Check size={12} className="text-emerald-600" /> : <Copy size={12} />}
    </button>
  )
}

// --------------------------------------------------------------------------- customer coil body
function CoilBody({ c }) {
  const s = c.summary
  const l = c.ledger
  const wipCheck = c.checks.find((x) => x.label === 'WIP')
  const fgCheck = c.checks.find((x) => x.label === 'FG pending')
  return (
    <>
      <div className="stagger grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        <KpiCard label="Net received" value={mt(s.net)} icon={Scale} color="#1d4f88" sub={`${dmy(s.recv_date)}${s.age !== null ? ` · ${s.age} d ago` : ''}`} />
        <KpiCard label="Dispatched" value={mt(s.disp)} icon={Truck} color={STOCK_COLORS.disp} sub={s.net ? `${pct((s.disp / s.net) * 100, 1)} of input` : '—'} />
        <KpiCard label="Raw material" value={mt(s.rm)} icon={PackageOpen} color={STOCK_COLORS.rm} sub={s.rm > 0 ? `Unprocessed ${s.age ?? '—'} d` : 'Fully planned'} />
        <KpiCard label="WIP" value={mt(s.wip)} icon={Factory} color={STOCK_COLORS.wip}
          sub={wipCheck?.other !== null && wipCheck?.other !== undefined ? <>Processing: {mt(wipCheck.other)} <StatusDot status={wipCheck.status} /></> : 'No processing file'} />
        <KpiCard label="Finished goods" value={mt(s.fg)} icon={PackageCheck} color={STOCK_COLORS.fg}
          sub={fgCheck?.other !== null && fgCheck?.other !== undefined ? <>FG sheet: {mt(fgCheck.other)} <StatusDot status={fgCheck.status} /></> : 'No FG sheet'} />
        <KpiCard label="Scrap" value={mt(s.scrap)} icon={Recycle} color={STOCK_COLORS.scrap} sub={`${pct(s.scrap_pct, 2)} of input`} />
      </div>

      <Card className="mt-6 p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="text-sm font-semibold text-slate-900">Where the {mt(s.net)} MT went</div>
          <Legend items={[
            { label: `Dispatched ${mt(s.disp)}`, color: STOCK_COLORS.disp }, { label: `RM ${mt(s.rm)}`, color: STOCK_COLORS.rm },
            { label: `WIP ${mt(s.wip)}`, color: STOCK_COLORS.wip }, { label: `FG ${mt(s.fg)}`, color: STOCK_COLORS.fg },
            { label: `Scrap ${mt(s.scrap)}`, color: STOCK_COLORS.scrap },
          ]} />
        </div>
        <ProgressBar height={12} segments={[
          { label: 'Dispatched', value: s.disp, color: STOCK_COLORS.disp }, { label: 'RM', value: s.rm, color: STOCK_COLORS.rm },
          { label: 'WIP', value: s.wip, color: STOCK_COLORS.wip }, { label: 'FG', value: s.fg, color: STOCK_COLORS.fg },
          { label: 'Scrap', value: s.scrap, color: STOCK_COLORS.scrap },
        ]} />
      </Card>

      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card className="min-w-0 xl:col-span-2">
          <CardHeader title="Coil reconciliation" subtitle="Customer ledger vs FG register vs processing file (MT)" icon={GitCompareArrows} />
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50/80 text-[11px] tracking-wide text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-2 text-left font-semibold">Check</th>
                  <th className="px-3 py-2 text-right font-semibold">Customer file</th>
                  <th className="px-3 py-2 text-right font-semibold">Compared with</th>
                  <th className="px-3 py-2 text-right font-semibold">Variance</th>
                  <th className="px-4 py-2 text-right font-semibold">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {c.checks.map((x) => (
                  <tr key={x.label}>
                    <td className="min-w-[220px] px-4 py-3">
                      <div className="font-medium text-slate-900">{x.label}</div>
                      <div className="text-[11px] text-slate-400">{x.note}</div>
                    </td>
                    <td className="tabular px-3 text-right font-medium">{mt(x.customer)}</td>
                    <td className="px-3 text-right">
                      <div className="tabular font-medium">{x.other === null ? '—' : mt(x.other)}</div>
                      <div className="text-[11px] text-slate-400">{x.other_label}{x.third !== null && x.third !== undefined ? ` · FG sheet ${mt(x.third)}` : ''}</div>
                    </td>
                    <td className={clsx('tabular px-3 text-right font-semibold', x.status === 'mismatch' ? 'text-red-600' : x.status === 'review' ? 'text-amber-600' : 'text-slate-300')}>
                      {x.variance === null ? '—' : signed(x.variance)}
                    </td>
                    <td className="px-4 text-right"><Badge tone={x.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        <Card>
          <CardHeader title="Coil details" subtitle="From the customer RM sheet" icon={Info} />
          <dl className="divide-y divide-slate-100 text-sm">
            {[
              ['Grade', l.grade],
              ['Size', [l.thick, l.width, l.length && l.length !== 'COIL' ? l.length : null].filter(Boolean).join(' × ') + (l.length === 'COIL' ? ' · coil' : '')],
              ['Received', l.recv_date ? `${dmy(l.recv_date)} (${l.age} days)` : null],
              ['Challan / invoice', l.challan],
              ['Mother coil', l.mother],
              ['Unloading point', l.point],
              ['J/W customer', l.sub],
              ['Last processing plan', dmy(l.last_plan)],
              ['Remarks', l.remarks],
              ['Ledger balance', l.balance_diff === 0 ? 'Balanced' : `Off by ${signed(l.balance_diff)} MT`],
            ].filter(([, v]) => v && v !== '—').map(([k, v]) => (
              <div key={k} className="flex items-start justify-between gap-4 px-5 py-2.5">
                <dt className="shrink-0 text-slate-500">{k}</dt>
                <dd className={clsx('text-right font-medium text-slate-800', k === 'Ledger balance' && l.balance_diff !== 0 && 'text-red-600')}>{v}</dd>
              </div>
            ))}
          </dl>
        </Card>
      </div>
    </>
  )
}

function StatusDot({ status }) {
  if (status === 'match') return <Check size={12} className="inline text-emerald-600" />
  if (status === 'mismatch') return <AlertTriangle size={12} className="inline text-red-600" />
  if (status === 'review') return <AlertTriangle size={12} className="inline text-amber-500" />
  return null
}

// --------------------------------------------------------------------------- orphan body
function OrphanBody({ c }) {
  const t = c.kind === 'processing' ? c.proc_totals : c.fg_totals
  return (
    <div className="stagger grid grid-cols-2 gap-4 xl:grid-cols-4">
      {c.kind === 'processing' ? (
        <>
          <KpiCard label="Plan lines" unit="" value={t.lines} icon={Factory} color="#1d4f88" />
          <KpiCard label="Planned" value={mt(t.planned)} icon={Scale} color="#6366f1" />
          <KpiCard label="WIP" value={mt(t.wip)} icon={Factory} color={STOCK_COLORS.wip} />
          <KpiCard label="Dispatched" value={mt(t.disp)} icon={Truck} color={STOCK_COLORS.disp} sub={`Undispatched ${mt(t.pending)} MT`} />
        </>
      ) : (
        <>
          <KpiCard label="FG rows" unit="" value={t.rows} icon={PackageCheck} color="#1d4f88" />
          <KpiCard label="Pending dispatch" value={mt(t.pending)} icon={PackageCheck} color={STOCK_COLORS.fg} />
          <KpiCard label="Dispatched" value={mt(t.dispatched)} icon={Truck} color={STOCK_COLORS.disp} />
          <KpiCard label="Other (replan / transfer)" value={mt(t.other)} icon={Info} color="#64748b" />
        </>
      )}
    </div>
  )
}

// --------------------------------------------------------------------------- timeline & tabs
function Timeline({ events }) {
  if (!events.length) return <div className="px-5 py-10 text-center text-sm text-slate-400">No dated events</div>
  return (
    <ol className="max-h-[520px] overflow-y-auto px-5 py-4">
      {events.map((e, i) => {
        const E = EVENT[e.type]
        return (
          <li key={i} className="relative flex gap-3 pb-5 last:pb-0">
            {i < events.length - 1 && <span className="absolute top-7 bottom-0 left-[13px] w-px bg-slate-200" />}
            <span className="relative z-10 flex h-7 w-7 shrink-0 items-center justify-center rounded-full ring-4 ring-white" style={{ background: `${E.color}1a`, color: E.color }}>
              <E.icon size={14} />
            </span>
            <div className="min-w-0 flex-1 pt-0.5">
              <div className="flex items-baseline justify-between gap-2">
                <div className="text-sm font-medium text-slate-900">{e.title}</div>
                <div className="tabular shrink-0 text-sm font-semibold text-slate-700">{mt(e.qty)}</div>
              </div>
              <div className="text-[11px] text-slate-500">{dmy(e.date)}{e.detail ? ` · ${e.detail}` : ''}</div>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

function FgTable({ rows, totals }) {
  return (
    <>
      {totals && (
        <div className="flex flex-wrap gap-x-6 gap-y-1 border-b border-slate-100 px-5 py-3 text-xs text-slate-500">
          <span>Pending <b className="tabular text-slate-800">{mt(totals.pending)}</b></span>
          <span>Dispatched <b className="tabular text-slate-800">{mt(totals.dispatched)}</b></span>
          {totals.other > 0 && <span>Other <b className="tabular text-slate-800">{mt(totals.other)}</b></span>}
        </div>
      )}
      <DataTable
        dense
        columns={[
          { key: 'process_date', header: 'Processed', render: (r) => dmy(r.process_date) },
          { key: 'size', header: 'Size', sortable: false, render: (r) => <span className="text-slate-600">{r.size}{r.length && r.length !== 'COIL' ? ` × ${r.length}` : ''}</span> },
          { key: 'grade', header: 'Grade' },
          { key: 'nos', header: 'Nos', align: 'right' },
          { key: 'qty', header: 'Qty', align: 'right', render: (r) => <span className="font-semibold">{mt(r.qty)}</span> },
          { key: 'status', header: 'Status', render: (r) => <Badge tone={FG_TONE[r.status]}>{r.status === 'OTHER' ? r.dispatch_text || 'Other' : r.status === 'PENDING' ? `Pending${r.age !== null ? ` · ${r.age} d` : ''}` : 'Dispatched'}</Badge> },
          { key: 'dispatch_date', header: 'Dispatch', render: (r) => dmy(r.dispatch_date) },
          { key: 'invoice', header: 'Invoice', render: (r) => <span className="text-slate-500">{r.invoice || '—'}</span> },
          { key: 'row', header: 'Row', align: 'right', render: (r) => <span className="text-slate-400">{r.row}</span> },
        ]}
        rows={rows.map((r) => ({ ...r, id: r.row }))}
        initialSort={{ key: 'process_date', dir: 'asc' }}
        empty="No FG rows linked to this coil"
      />
    </>
  )
}

function ProcTable({ rows, totals }) {
  return (
    <>
      {totals && (
        <div className="flex flex-wrap gap-x-6 gap-y-1 border-b border-slate-100 px-5 py-3 text-xs text-slate-500">
          <span>Planned <b className="tabular text-slate-800">{mt(totals.planned)}</b></span>
          <span>WIP <b className="tabular text-amber-600">{mt(totals.wip)}</b></span>
          <span>Undispatched <b className="tabular text-slate-800">{mt(totals.pending)}</b></span>
          <span>Dispatched <b className="tabular text-slate-800">{mt(totals.disp)}</b></span>
        </div>
      )}
      <DataTable
        dense
        columns={[
          { key: 'date', header: 'Plan date', render: (r) => dmy(r.date) },
          { key: 'size', header: 'Size', sortable: false, render: (r) => <span className="text-slate-600">{r.thick} × {r.width}{r.length && r.length !== 'COIL' ? ` × ${r.length}` : ''}</span> },
          { key: 'input', header: 'Input', align: 'right', render: (r) => mt(r.input) },
          { key: 'planned', header: 'Planned', align: 'right', render: (r) => <span className="font-medium">{mt(r.planned)}</span> },
          { key: 'wip', header: 'WIP', align: 'right', render: (r) => (r.wip > 0 ? <span className="font-semibold text-amber-600">{mt(r.wip)}</span> : <span className="text-slate-300">–</span>) },
          { key: 'disp', header: 'Dispatched', align: 'right', render: (r) => (r.disp !== null ? mt(r.disp) : <span className="text-slate-400">{r.disp_text || '—'}</span>) },
          { key: 'status', header: 'Status', render: (r) => <Badge tone={LINE_TONE[r.status] || 'neutral'}>{r.status}</Badge> },
          { key: 'condition', header: 'Condition / WO', wrap: true, className: 'min-w-[220px]', render: (r) => <div className="text-xs"><div className="text-slate-600">{r.condition || '—'}</div><div className="text-slate-400">{r.wo}</div></div> },
          { key: 'row', header: 'Row', align: 'right', render: (r) => <span className="text-slate-400">{r.row}</span> },
        ]}
        rows={rows.map((r) => ({ ...r, id: r.row }))}
        initialSort={{ key: 'date', dir: 'asc' }}
        empty="No processing lines for this coil"
      />
    </>
  )
}

function IssueList({ issues }) {
  if (!issues.length) return <EmptyState icon={Check} title="No exceptions" message="This coil passed every validation rule." />
  return (
    <ul className="divide-y divide-slate-100">
      {issues.map((i) => (
        <li key={i.id} className="flex items-start gap-3 px-5 py-3.5">
          <span className="mt-0.5"><SeverityIcon severity={i.severity} /></span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium text-slate-900">{i.title}</span>
              <Badge tone={i.severity}>{i.severity}</Badge>
            </div>
            <div className="mt-0.5 text-sm text-slate-600">{i.message}</div>
            {i.source && <div className="mt-0.5 text-[10px] tracking-wide text-slate-400 uppercase">{i.source}</div>}
          </div>
          {i.variance !== null && <div className="tabular shrink-0 text-sm font-semibold text-red-600">{signed(i.variance)}</div>}
        </li>
      ))}
    </ul>
  )
}

function RelatedList({ rows }) {
  if (!rows.length) return <EmptyState icon={Boxes} title="No related coils" message="No other entry shares this coil ID or mill batch." />
  return (
    <ul className="divide-y divide-slate-100">
      {rows.map((r) => (
        <li key={r.key}>
          <Link to={coilHref(r.key)} className="flex items-center gap-3 px-5 py-3 hover:bg-slate-50">
            <div className="min-w-0 flex-1">
              <div className="flex"><CoilLabel r={r} /></div>
              <div className="text-[11px] text-slate-500">{r.customer_name} · {r.relation}</div>
            </div>
            {r.stock > 0 && <span className="tabular text-xs font-medium text-slate-600">{mt(r.stock)} MT</span>}
            <CoilStatus r={r} />
          </Link>
        </li>
      ))}
    </ul>
  )
}
