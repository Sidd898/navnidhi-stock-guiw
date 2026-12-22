import { AlertTriangle, ArrowLeft, ArrowRight, BarChart3, Store, Boxes, CalendarClock, Factory, FileSpreadsheet, PackageCheck, PackageOpen, Recycle, Scale, Truck } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Legend as RLegend, Line, ComposedChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import DataTable from '../components/DataTable'
import IssueTable from '../components/IssueTable'
import { Badge, Card, CardHeader, KpiCard, Segmented, Spinner, StatusBadge, Tabs } from '../components/ui'
import { api, coilHref, coilSearchHref } from '../lib/api'
import { STOCK_COLORS, dmy, int, longDate, monthLabel, mt, pct, signed } from '../lib/format'
import { useSnapshotData } from '../lib/snapshot'
import { ChartTooltip } from './Overview'

const RULE_TONE = (code) =>
  ['WIP_MISMATCH', 'FG_LEDGER_MISMATCH', 'NEGATIVE_VALUE', 'PROC_WIP_UNMATCHED'].includes(code) ? 'critical'
    : ['HIGH_SCRAP', 'RM_AGING', 'FG_AGING'].includes(code) ? 'info' : 'warning'

const FLAG_SHORT = {
  WIP_MISMATCH: 'WIP ≠ proc', FG_LEDGER_MISMATCH: 'FG ledger', NEGATIVE_VALUE: 'Negative', PROC_WIP_UNMATCHED: 'Unmatched',
  PROC_DISPATCH_NOT_UPDATED: 'Proc not updated', FG_NOT_IN_PROCESSING: 'FG not in proc', BALANCE_BREAK: 'Balance',
  WEIGHT_GAIN: 'Weight gain', DUPLICATE_COIL: 'Duplicate', HIGH_SCRAP: 'High scrap', RM_AGING: 'RM aging', FG_AGING: 'FG aging',
}

export default function CustomerDetail() {
  const { code } = useParams()
  const nav = useNavigate()
  const { data, loading, error } = useSnapshotData((d) => api.customer(d, code), [code])
  const [tab, setTab] = useState('coils')
  const [coilFilter, setCoilFilter] = useState('open')

  const coils = useMemo(() => {
    if (!data) return []
    const all = data.detail.coils.map((c) => ({ ...c, id: c.idx }))
    if (coilFilter === 'open') return all.filter((c) => c.status === 'OPEN')
    if (coilFilter === 'flagged') return all.filter((c) => c.flags.some((f) => RULE_TONE(f) !== 'info'))
    return all
  }, [data, coilFilter])

  if (loading && !data) return <Spinner />
  if (error) return <Card className="p-6 text-sm text-red-600">{error.message}</Card>
  if (!data) return null

  const c = data.customer
  const k = c.kpi
  const d = data.detail
  const stale = c.calc_date && c.calc_date !== data.date

  const coilCols = [
    { key: 'coil', header: 'Coil no.', render: (r) => <Link to={coilHref(`c:${code}:${r.idx}`)} onClick={(e) => e.stopPropagation()} className="font-medium text-slate-900 hover:text-brand-600 hover:underline">{r.coil}</Link> },
    ...(d.subcustomers ? [{ key: 'sub', header: 'J/W customer', render: (r) => <span className="text-slate-600">{r.sub || '—'}</span> }] : []),
    { key: 'recv_date', header: 'Received', render: (r) => dmy(r.recv_date) },
    { key: 'age', header: 'Age', align: 'right', render: (r) => (r.age === null ? '—' : `${r.age} d`) },
    { key: 'grade', header: 'Grade' },
    { key: 'size', header: 'Size', sortable: false, render: (r) => <span className="text-slate-500">{r.thick} × {r.width}</span> },
    { key: 'net', header: 'Net wt', align: 'right', render: (r) => mt(r.net) },
    { key: 'rm', header: 'RM', align: 'right', render: (r) => <Num v={r.rm} color={STOCK_COLORS.rm} /> },
    { key: 'wip', header: 'WIP', align: 'right', render: (r) => <Num v={r.wip} color={STOCK_COLORS.wip} /> },
    { key: 'fg', header: 'FG', align: 'right', render: (r) => <Num v={r.fg} color={STOCK_COLORS.fg} /> },
    { key: 'disp', header: 'Dispatched', align: 'right', render: (r) => mt(r.disp) },
    { key: 'scrap', header: 'Scrap', align: 'right', render: (r) => <span className={r.scrap < 0 ? 'text-amber-600' : ''}>{mt(r.scrap)}</span> },
    { key: 'proc_wip', header: 'Proc WIP', align: 'right', render: (r) => <Cmp a={r.wip} b={r.proc_wip} /> },
    { key: 'fg_sheet_pending', header: 'FG sheet', align: 'right', render: (r) => <Cmp a={r.fg} b={r.fg_sheet_pending} /> },
    { key: 'proc_pending', header: 'Proc undisp.', align: 'right', render: (r) => <span className="text-slate-500">{r.proc_pending ? mt(r.proc_pending) : '—'}</span> },
    {
      key: 'flags', header: 'Flags', sortValue: (r) => r.flags.length,
      render: (r) => (
        <div className="flex gap-1">
          {r.flags.slice(0, 3).map((f) => <Badge key={f} tone={RULE_TONE(f)}>{FLAG_SHORT[f] || f}</Badge>)}
          {r.flags.length > 3 && <Badge>+{r.flags.length - 3}</Badge>}
          {!r.flags.length && <span className="text-emerald-500">✓</span>}
        </div>
      ),
    },
  ]

  const tabs = [
    { id: 'coils', label: 'Coil ledger', count: k.open_coils },
    { id: 'fg', label: 'FG pending dispatch', count: d.fg_pending.length },
    { id: 'wip', label: 'WIP in processing', count: d.wip_lines.length },
    { id: 'issues', label: 'Exceptions', count: data.issues.length },
    ...(d.subcustomers ? [{ id: 'subs', label: 'J/W customers', count: d.subcustomers.length }] : []),
  ]

  return (
    <>
      <Link to="/customers" className="mb-3 inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-brand-600">
        <ArrowLeft size={14} /> All customers
      </Link>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{c.name}</h1>
            <StatusBadge status={c.status} />
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-slate-500">
            <span className="inline-flex items-center gap-1.5"><FileSpreadsheet size={14} /> {c.file}</span>
            <span className="inline-flex items-center gap-1.5"><CalendarClock size={14} /> Snapshot {longDate(data.date)}</span>
            {c.proc?.last_plan && <span className="inline-flex items-center gap-1.5"><Factory size={14} /> Last plan {dmy(c.proc.last_plan)}</span>}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <a href={api.fileUrl(c.file_id)} className="text-xs font-medium text-slate-500 hover:text-brand-600 hover:underline">Download source file</a>
          <Link to={`/customers/${encodeURIComponent(code)}/analysis`}
            className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-medium text-white shadow-sm transition hover:bg-brand-700">
            <BarChart3 size={15} /> Detailed analysis <ArrowRight size={14} />
          </Link>
        </div>
      </div>

      {d.subcustomers && (
        <Link to="/market" className="mb-4 flex items-center gap-3 rounded-xl border border-brand-100 bg-brand-50/60 px-4 py-3 text-sm text-brand-900 transition hover:bg-brand-50">
          <Store size={16} className="shrink-0 text-brand-600" />
          <span>This ledger holds <b>{d.subcustomers.length} occasional job-work parties</b>. Open the Market Job Work dashboard for party-wise stock, activity and aging.</span>
          <ArrowRight size={15} className="ml-auto shrink-0" />
        </Link>
      )}
      {stale && (
        <Card className="mb-6 flex items-center gap-3 border-amber-200 bg-amber-50 px-5 py-3 text-sm text-amber-900">
          <AlertTriangle size={17} className="text-amber-500" />
          This workbook was last recalculated on <b>{dmy(c.calc_date)}</b>, but the file name says {dmy(data.date)}. Please confirm the file is current.
        </Card>
      )}

      <div className="stagger grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        <KpiCard label="Received" value={mt(k.received, 1)} icon={Scale} color="#1d4f88" sub={`${int(k.coils)} coils`} />
        <KpiCard label="Raw material" value={mt(k.rm)} icon={PackageOpen} color={STOCK_COLORS.rm} sub={`${int(k.rm_coils)} coils`} />
        <KpiCard label="WIP" value={mt(k.wip)} icon={Factory} color={STOCK_COLORS.wip} sub={c.proc ? `Processing: ${mt(c.proc.wip)}` : `${int(k.wip_coils)} coils`} />
        <KpiCard label="Finished goods" value={mt(k.fg)} icon={PackageCheck} color={STOCK_COLORS.fg} sub={`FG sheet: ${mt(k.fg_sheet_pending)}`} />
        <KpiCard label="Dispatched" value={mt(k.disp, 1)} icon={Truck} color={STOCK_COLORS.disp} sub={`${pct((k.disp / (k.received || 1)) * 100)} of received`} />
        <KpiCard label="Scrap" value={mt(k.scrap)} icon={Recycle} color={STOCK_COLORS.scrap} sub={`Yield ${pct(k.yield_pct, 2)} (closed coils)`} />
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-5">
        <Card className="xl:col-span-3">
          <CardHeader title="Reconciliation" subtitle="Customer ledger vs FG register vs job-work processing file (MT)" icon={Boxes} />
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-2 text-left">Metric</th>
                  <th className="px-3 py-2 text-right">Customer file</th>
                  <th className="px-3 py-2 text-right">FG sheet</th>
                  <th className="px-3 py-2 text-right">Processing</th>
                  <th className="px-3 py-2 text-right">Variance</th>
                  <th className="px-4 py-2 text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {c.compare.map((m) => (
                  <tr key={m.metric}>
                    <td className="min-w-[240px] px-4 py-3">
                      <div className="font-medium text-slate-900">{m.metric}</div>
                      <div className="max-w-sm text-[11px] whitespace-normal text-slate-400">{m.note}</div>
                    </td>
                    <td className="px-3 text-right tabular font-medium">{mt(m.customer)}</td>
                    <td className="px-3 text-right tabular text-slate-600">{mt(m.fg_sheet)}</td>
                    <td className="px-3 text-right tabular text-slate-600">{mt(m.processing)}</td>
                    <td className={`px-3 text-right tabular font-medium ${m.status === 'mismatch' ? 'text-red-600' : m.status === 'review' ? 'text-amber-600' : 'text-slate-400'}`}>
                      {signed(m.variance)}
                    </td>
                    <td className="px-4 text-right"><Badge tone={m.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {c.proc && (
            <div className="grid grid-cols-2 gap-px border-t border-slate-100 bg-slate-100 sm:grid-cols-4">
              {[
                ['Plan lines', int(c.proc.lines)], ['WIP lines', int(c.proc.wip_lines)],
                ['Undispatched lines', int(c.proc.pending_lines)], ['Planned today', `${mt(c.proc.today_planned)} MT`],
              ].map(([l, v]) => (
                <div key={l} className="bg-white px-4 py-3">
                  <div className="text-[11px] text-slate-400">{l}</div>
                  <div className="tabular text-sm font-semibold text-slate-800">{v}</div>
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card className="xl:col-span-2">
          <CardHeader title="Stock aging" subtitle="RM by receipt date · FG by process date (MT)" icon={CalendarClock} />
          <div className="h-[250px] px-2 py-4">
            <ResponsiveContainer>
              <BarChart data={d.rm_aging.map((b, i) => ({ bucket: b.bucket, RM: b.qty, FG: d.fg_aging[i].qty }))} margin={{ left: 0, right: 12 }}>
                <CartesianGrid vertical={false} stroke="#eef2f7" />
                <XAxis dataKey="bucket" tick={{ fontSize: 11, fill: '#64748b' }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: '#f8fafc' }} />
                <RLegend iconType="square" iconSize={9} wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="RM" fill={STOCK_COLORS.rm} radius={[3, 3, 0, 0]} maxBarSize={26} />
                <Bar dataKey="FG" fill={STOCK_COLORS.fg} radius={[3, 3, 0, 0]} maxBarSize={26} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
      </div>

      <Card className="mt-6">
        <CardHeader title="Material flow" subtitle="Monthly coil receipts vs FG dispatch, last 12 months (MT)" icon={Truck} />
        <div className="h-[240px] px-2 py-4">
          <ResponsiveContainer>
            <ComposedChart data={d.trend} margin={{ left: 0, right: 16 }}>
              <CartesianGrid vertical={false} stroke="#eef2f7" />
              <XAxis dataKey="month" tickFormatter={monthLabel} tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
              <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
              <Tooltip content={<ChartTooltip labelFormatter={monthLabel} />} cursor={{ fill: '#f8fafc' }} />
              <RLegend iconType="square" iconSize={9} wrapperStyle={{ fontSize: 11 }} />
              <Bar dataKey="received" name="Received" fill="#c7d7ee" radius={[3, 3, 0, 0]} maxBarSize={30} />
              <Line dataKey="dispatched" name="Dispatched" stroke={STOCK_COLORS.disp} strokeWidth={2.5} dot={{ r: 3 }} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </Card>

      <Card className="mt-6">
        <div className="px-4 pt-2"><Tabs tabs={tabs} value={tab} onChange={setTab} /></div>
        {tab === 'coils' && (
          <DataTable
            columns={coilCols}
            rows={coils}
            searchKeys={['coil', 'grade', 'sub', 'remarks']}
            searchPlaceholder="Search coil, grade…"
            initialSort={{ key: 'age', dir: 'desc' }}
            dense
            toolbar={<Segmented value={coilFilter} onChange={setCoilFilter}
              options={[{ id: 'open', label: 'Open' }, { id: 'flagged', label: 'Flagged' }, { id: 'all', label: 'All coils' }]} />}
            rowClassName={(r) => (r.flags.some((f) => RULE_TONE(f) === 'critical') ? 'bg-red-50/40' : '')}
            onRowClick={(r) => nav(coilHref(`c:${code}:${r.idx}`))}
          />
        )}
        {tab === 'fg' && (
          <DataTable
            columns={[
              { key: 'coil', header: 'Coil no.', render: (r) => <Link to={coilSearchHref(r.coil)} onClick={(e) => e.stopPropagation()} className="font-medium text-slate-900 hover:text-brand-600 hover:underline">{r.coil}</Link> },
              { key: 'process_date', header: 'Processed', render: (r) => dmy(r.process_date) },
              { key: 'age', header: 'Waiting', align: 'right', render: (r) => (r.age === null ? '—' : <span className={r.age > 30 ? 'font-medium text-amber-600' : ''}>{r.age} d</span>) },
              { key: 'grade', header: 'Grade' },
              { key: 'thick', header: 'Thick', align: 'right' },
              { key: 'width', header: 'Width', align: 'right' },
              { key: 'length', header: 'Length', align: 'right' },
              { key: 'nos', header: 'Nos', align: 'right' },
              { key: 'qty', header: 'Qty (MT)', align: 'right', render: (r) => <span className="font-semibold">{mt(r.qty)}</span> },
            ]}
            rows={d.fg_pending.map((r, i) => ({ ...r, id: i }))}
            searchKeys={['coil', 'grade']}
            initialSort={{ key: 'age', dir: 'desc' }}
            empty="No FG awaiting dispatch"
            dense
          />
        )}
        {tab === 'wip' && <WipTable rows={d.wip_lines} />}
        {tab === 'issues' && <IssueTable issues={data.issues} hideCustomer />}
        {tab === 'subs' && d.subcustomers && (
          <DataTable
            columns={[
              { key: 'name', header: 'J/W customer', render: (r) => <Link to={`/market/${encodeURIComponent(r.name)}`} className="font-medium text-slate-900 hover:text-brand-600 hover:underline">{r.name}</Link> },
              { key: 'coils', header: 'Coils', align: 'right' },
              { key: 'received', header: 'Received', align: 'right', render: (r) => mt(r.received) },
              { key: 'rm', header: 'RM', align: 'right', render: (r) => <Num v={r.rm} color={STOCK_COLORS.rm} /> },
              { key: 'wip', header: 'WIP', align: 'right', render: (r) => <Num v={r.wip} color={STOCK_COLORS.wip} /> },
              { key: 'fg', header: 'FG', align: 'right', render: (r) => <Num v={r.fg} color={STOCK_COLORS.fg} /> },
              { key: 'stock', header: 'Stock', align: 'right', render: (r) => <span className="font-semibold">{mt(r.stock)}</span> },
              { key: 'disp', header: 'Dispatched', align: 'right', render: (r) => mt(r.disp) },
              { key: 'scrap', header: 'Scrap', align: 'right', render: (r) => mt(r.scrap) },
            ]}
            rows={d.subcustomers.map((r) => ({ ...r, id: r.name }))}
            searchKeys={['name']}
            dense
          />
        )}
      </Card>
    </>
  )
}

export function WipTable({ rows, showCustomer }) {
  return (
    <DataTable
      columns={[
        { key: 'date', header: 'Plan date', render: (r) => dmy(r.date) },
        { key: 'coil', header: 'Coil no.', render: (r) => <Link to={coilSearchHref(r.coil)} onClick={(e) => e.stopPropagation()} className="font-medium text-slate-900 hover:text-brand-600 hover:underline">{r.coil}</Link> },
        ...(showCustomer ? [{ key: 'customer', header: 'Customer', render: (r) => <span>{r.customer.replace('MISSING:', '')}{r.customer.startsWith('MISSING:') && <Badge tone="warning" className="ml-2">no file</Badge>}</span> }] : []),
        { key: 'cus', header: 'Proc. name', render: (r) => <span className="text-slate-500">{r.cus}</span> },
        { key: 'grade', header: 'Grade' },
        { key: 'size', header: 'Size', sortable: false, render: (r) => <span className="text-slate-500">{r.thick} × {r.width}{r.length && r.length !== 'COIL' ? ` × ${r.length}` : ''}</span> },
        { key: 'input', header: 'Input wt', align: 'right', render: (r) => mt(r.input) },
        { key: 'planned', header: 'Planned', align: 'right', render: (r) => mt(r.planned) },
        { key: 'wip', header: 'WIP', align: 'right', render: (r) => <span className="font-semibold text-amber-600">{mt(r.wip)}</span> },
        { key: 'matched', header: 'Match', sortValue: (r) => (r.matched_coil ? 1 : 0), render: (r) => (r.matched_coil ? <Badge tone="match">Linked</Badge> : <Badge tone="critical">Not found</Badge>) },
        { key: 'condition', header: 'Processing condition', render: (r) => <span className="text-xs text-slate-500">{r.condition || '—'}</span> },
      ]}
      rows={rows.map((r) => ({ ...r, id: r.row }))}
      searchKeys={['coil', 'grade', 'condition', 'customer', 'cus']}
      initialSort={{ key: 'date', dir: 'desc' }}
      empty="No WIP lines in the processing file"
      dense
    />
  )
}

function Num({ v, color }) {
  if (!v) return <span className="text-slate-300">–</span>
  return <span className="font-medium" style={{ color }}>{mt(v)}</span>
}

function Cmp({ a, b }) {
  if (!a && !b) return <span className="text-slate-300">–</span>
  const ok = Math.abs((a || 0) - (b || 0)) <= 0.01
  return <span className={ok ? 'text-slate-600' : 'font-semibold text-red-600'}>{mt(b)}</span>
}
