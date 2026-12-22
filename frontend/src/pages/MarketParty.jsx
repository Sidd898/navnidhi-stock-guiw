import { ArrowLeft, CalendarClock, Factory, Inbox, PackageCheck, Percent, Scale, Truck, Warehouse } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Bar, CartesianGrid, ComposedChart, Legend as RLegend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import DataTable from '../components/DataTable'
import IssueTable from '../components/IssueTable'
import { CoilLabel } from '../components/CoilSearchBox'
import { Badge, Card, CardHeader, EmptyState, KpiCard, Segmented, Spinner, Tabs } from '../components/ui'
import { api, coilHref } from '../lib/api'
import { STOCK_COLORS, dmy, longDate, monthLabel, mt, pct } from '../lib/format'
import { useSnapshotData } from '../lib/snapshot'
import { FREQUENCY, PARTY_STATUS, Q, ageTone, idleText } from './Market'
import { ChartTooltip } from './Overview'

const LINE_TONE = { WIP: 'warning', Dispatched: 'match', 'Processed – not dispatched': 'open', 'Cancelled / Replan': 'closed', 'Other status': 'neutral', 'Zero / blank': 'n/a' }
const FG_TONE = { PENDING: 'open', DISPATCHED: 'match', OTHER: 'neutral' }

export default function MarketParty() {
  const { name: raw } = useParams()
  const name = decodeURIComponent(raw)
  const nav = useNavigate()
  const { data, loading, error } = useSnapshotData((d) => api.marketParty(d, name), [name])
  const [tab, setTab] = useState('coils')
  const [coilFilter, setCoilFilter] = useState('all')

  const coils = useMemo(() => {
    if (!data) return []
    return coilFilter === 'open' ? data.coils.filter((c) => c.status === 'OPEN') : data.coils
  }, [data, coilFilter])

  if (loading && !data) return <Spinner />
  if (error)
    return (
      <Card>
        <EmptyState icon={Inbox} title="Party not found" message={error.message}
          action={<Link to="/market" className="text-sm font-medium text-brand-600 hover:underline">Back to market dashboard</Link>} />
      </Card>
    )
  if (!data) return null
  const p = data.party
  const st = PARTY_STATUS[p.status]
  const fq = FREQUENCY[p.frequency]
  const fgPending = data.fg_rows.filter((f) => f.status === 'PENDING')

  return (
    <>
      <Link to="/market" className="mb-3 inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-800">
        <ArrowLeft size={13} /> Market job work
      </Link>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="mb-1 text-xs font-semibold tracking-wider text-brand-600 uppercase">Market party</div>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{p.name}</h1>
            <Badge tone={st.tone} dot>{st.label}</Badge>
            <span className="inline-flex items-center gap-1.5 rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
              <span className="h-2 w-2 rounded-full" style={{ background: fq.color }} />{fq.label} · {p.lots} inward lot{p.lots === 1 ? '' : 's'}
            </span>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-slate-500">
            <span>Customer since <b className="font-medium text-slate-700">{dmy(p.first_inward)}</b></span>
            <span>Last activity <b className="font-medium text-slate-700">{dmy(p.last_activity)}</b> ({idleText(p.idle_days)})</span>
            {p.series.length > 0 && <span>Coil series {p.series.map((x) => <code key={x} className="ml-1 rounded bg-slate-100 px-1 text-xs text-slate-700">{x}-</code>)}</span>}
            {p.aliases.length > 0 && <span className="text-xs">Also written as: {p.aliases.join(', ')}</span>}
          </div>
        </div>
        <div className="ml-auto text-right text-xs text-slate-500">
          <div>Snapshot <b className="text-slate-700">{longDate(data.date)}</b></div>
          <div className="mt-0.5">{data.market.file}</div>
        </div>
      </div>

      <div className="stagger grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        <KpiCard label="Received" value={mt(p.received)} icon={Scale} color="#1d4f88" sub={`${p.coils} coils`} />
        <KpiCard label="Dispatched" value={mt(p.disp)} icon={Truck} color={STOCK_COLORS.disp} sub={p.received ? `${pct((p.disp / p.received) * 100, 1)} of received` : '—'} />
        <KpiCard label="Raw material" value={mt(p.rm)} icon={Warehouse} color={STOCK_COLORS.rm} sub={p.oldest_open_age !== null ? <span className={ageTone(p.oldest_open_age)}>Oldest open coil {p.oldest_open_age} d</span> : 'Nothing open'} />
        <KpiCard label="WIP" value={mt(p.wip)} icon={Factory} color={STOCK_COLORS.wip} sub={`Processing: ${mt(p.proc_wip)}`} />
        <KpiCard label="FG pending" value={mt(p.fg)} icon={PackageCheck} color={STOCK_COLORS.fg} sub={`FG sheet: ${mt(p.fg_sheet_pending)}`} />
        <KpiCard label="Yield" unit="" value={p.scrap_pct === null ? '—' : pct(100 - p.scrap_pct, 2)} icon={Percent} color={STOCK_COLORS.scrap} sub={`Scrap ${mt(p.scrap)} MT`} />
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Business with this party" subtitle="Monthly inward vs FG dispatch over the full history (MT)" icon={CalendarClock} />
          <div className="h-[260px] px-2 py-4">
            {data.activity.length ? (
              <ResponsiveContainer>
                <ComposedChart data={data.activity} margin={{ left: 0, right: 12 }}>
                  <CartesianGrid vertical={false} stroke="#eef2f7" />
                  <XAxis dataKey="month" tickFormatter={monthLabel} tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                  <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                  <Tooltip content={<ChartTooltip labelFormatter={monthLabel} />} />
                  <RLegend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11 }} />
                  <Bar dataKey="received" name="Received" fill="#c7d7ee" radius={[3, 3, 0, 0]} maxBarSize={28} />
                  <Bar dataKey="dispatched" name="Dispatched" fill={STOCK_COLORS.disp} radius={[3, 3, 0, 0]} maxBarSize={28} />
                </ComposedChart>
              </ResponsiveContainer>
            ) : <div className="flex h-full items-center justify-center text-sm text-slate-400">No dated activity</div>}
          </div>
        </Card>
        <Card>
          <CardHeader title="Inward lots" subtitle="Material received, one lot per receipt date" icon={Inbox} />
          <ul className="max-h-[260px] divide-y divide-slate-100 overflow-y-auto">
            {data.inward.map((l) => (
              <li key={l.date} className="flex items-center justify-between gap-3 px-5 py-2.5">
                <div>
                  <div className="text-sm font-medium text-slate-800">{dmy(l.date)}</div>
                  <div className="text-[11px] text-slate-400">{l.coils} coil{l.coils === 1 ? '' : 's'}{l.challans.length ? ` · ${l.challans.join(', ')}` : ''}</div>
                </div>
                <div className="tabular text-sm font-semibold text-slate-700">{mt(l.net)}</div>
              </li>
            ))}
            {!data.inward.length && <li className="px-5 py-8 text-center text-sm text-slate-400">No receipts</li>}
          </ul>
        </Card>
      </div>

      <Card className="mt-6">
        <div className="px-4 pt-2">
          <Tabs value={tab} onChange={setTab} tabs={[
            { id: 'coils', label: 'Coils', count: data.coils.length },
            { id: 'fg', label: 'FG register', count: data.fg_rows.length },
            { id: 'proc', label: 'Processing lines', count: data.proc_lines.length },
            { id: 'issues', label: 'Exceptions', count: data.issues.length },
          ]} />
        </div>
        {tab === 'coils' && (
          <DataTable
            dense
            columns={[
              { key: 'display', header: 'Coil', render: (r) => <div className="flex max-w-[300px]"><CoilLabel r={r} /></div> },
              { key: 'status', header: 'Status', render: (r) => (r.status === 'OPEN' ? <Badge tone="open" dot>Open</Badge> : <Badge tone="closed">Closed</Badge>) },
              { key: 'recv_date', header: 'Received', render: (r) => dmy(r.recv_date) },
              { key: 'age', header: 'Age', align: 'right', render: (r) => (r.status === 'OPEN' ? <span className={ageTone(r.age)}>{r.age} d</span> : <span className="text-slate-400">{r.age} d</span>) },
              { key: 'grade', header: 'Grade · size', render: (r) => <div className="text-xs"><div className="text-slate-700">{r.grade || '—'}</div><div className="text-slate-400">{r.thick} × {r.width}</div></div> },
              { key: 'net', header: 'Net', align: 'right', render: (r) => mt(r.net) },
              { key: 'disp', header: 'Dispatched', align: 'right', render: (r) => mt(r.disp) },
              { key: 'rm', header: 'RM', align: 'right', render: (r) => <Q v={r.rm} c={STOCK_COLORS.rm} /> },
              { key: 'wip', header: 'WIP', align: 'right', render: (r) => <Q v={r.wip} c={STOCK_COLORS.wip} /> },
              { key: 'fg', header: 'FG', align: 'right', render: (r) => <Q v={r.fg} c={STOCK_COLORS.fg} /> },
              { key: 'flags', header: 'Flags', sortValue: (r) => r.flags.length, render: (r) => (r.flags.length ? <Badge tone={r.flags.some((f) => ['WIP_MISMATCH', 'FG_LEDGER_MISMATCH'].includes(f)) ? 'critical' : 'warning'}>{r.flags.length}</Badge> : <span className="text-slate-300">–</span>) },
            ]}
            rows={coils}
            rowKey={(r) => r.key}
            onRowClick={(r) => nav(coilHref(r.key))}
            searchKeys={['coil', 'grade', 'remarks']}
            initialSort={{ key: 'recv_date', dir: 'desc' }}
            toolbar={<Segmented value={coilFilter} onChange={setCoilFilter} options={[{ id: 'all', label: 'All coils' }, { id: 'open', label: 'Open' }]} />}
          />
        )}
        {tab === 'fg' && (
          <>
            <div className="flex flex-wrap gap-x-6 gap-y-1 border-b border-slate-100 px-5 py-3 text-xs text-slate-500">
              <span>Pending <b className="tabular text-slate-800">{mt(fgPending.reduce((a, f) => a + f.qty, 0))}</b> ({fgPending.length} rows)</span>
              <span>Dispatched <b className="tabular text-slate-800">{mt(data.fg_rows.filter((f) => f.status === 'DISPATCHED').reduce((a, f) => a + f.qty, 0))}</b></span>
              {p.fg_by_name > 0 && <span className="text-amber-700">{p.fg_by_name} row{p.fg_by_name === 1 ? '' : 's'} assigned by party name (coil not in RM sheet)</span>}
            </div>
            <DataTable
              dense
              columns={[
                { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium text-slate-800">{r.coil}</span> },
                { key: 'process_date', header: 'Processed', render: (r) => dmy(r.process_date) },
                { key: 'size', header: 'Size', sortable: false, render: (r) => <span className="text-slate-500">{r.size}{r.length && r.length !== 'COIL' ? ` × ${r.length}` : ''}</span> },
                { key: 'nos', header: 'Nos', align: 'right' },
                { key: 'qty', header: 'Qty', align: 'right', render: (r) => <span className="font-semibold">{mt(r.qty)}</span> },
                { key: 'status', header: 'Status', render: (r) => <Badge tone={FG_TONE[r.status]}>{r.status === 'PENDING' ? `Pending${r.age !== null ? ` · ${r.age} d` : ''}` : r.status === 'OTHER' ? r.dispatch_text || 'Other' : 'Dispatched'}</Badge> },
                { key: 'dispatch_date', header: 'Dispatch', render: (r) => dmy(r.dispatch_date) },
                { key: 'invoice', header: 'Invoice', render: (r) => <span className="text-slate-500">{r.invoice || '—'}</span> },
                { key: 'linked_by', header: 'Link', render: (r) => (r.linked_by === 'coil' ? <span className="text-[11px] text-slate-400">coil</span> : <Badge tone="warning">by name</Badge>) },
              ]}
              rows={data.fg_rows}
              rowKey={(r) => r.row}
              searchKeys={['coil', 'invoice']}
              initialSort={{ key: 'process_date', dir: 'desc' }}
              empty="No FG rows for this party"
            />
          </>
        )}
        {tab === 'proc' && (
          <DataTable
            dense
            columns={[
              { key: 'date', header: 'Plan date', render: (r) => dmy(r.date) },
              { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium text-slate-800">{r.coil}</span> },
              { key: 'size', header: 'Size', sortable: false, render: (r) => <span className="text-slate-500">{r.thick} × {r.width}{r.length && r.length !== 'COIL' ? ` × ${r.length}` : ''}</span> },
              { key: 'planned', header: 'Planned', align: 'right', render: (r) => mt(r.planned) },
              { key: 'wip', header: 'WIP', align: 'right', render: (r) => (r.wip > 0 ? <span className="font-semibold text-amber-600">{mt(r.wip)}</span> : <span className="text-slate-300">–</span>) },
              { key: 'disp', header: 'Dispatched', align: 'right', render: (r) => (r.disp !== null ? mt(r.disp) : <span className="text-slate-400">{r.disp_text || '—'}</span>) },
              { key: 'status', header: 'Status', render: (r) => <Badge tone={LINE_TONE[r.status] || 'neutral'}>{r.status}</Badge> },
              { key: 'condition', header: 'Condition', wrap: true, className: 'min-w-[200px]', render: (r) => <span className="text-xs text-slate-500">{r.condition || '—'}</span> },
              { key: 'cus', header: 'Proc. name', render: (r) => <span className="text-xs text-slate-400">{r.cus}</span> },
            ]}
            rows={data.proc_lines}
            rowKey={(r) => r.row}
            searchKeys={['coil', 'condition', 'wo']}
            initialSort={{ key: 'date', dir: 'desc' }}
            empty="No processing lines for this party"
          />
        )}
        {tab === 'issues' && <IssueTable issues={data.issues} hideCustomer />}
      </Card>
    </>
  )
}
