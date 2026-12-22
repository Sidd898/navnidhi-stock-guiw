import {
  AlertOctagon, ArrowRight, Boxes, CheckCircle2, Factory, Layers, PackageCheck, PackageOpen, Recycle, Truck, Upload,
} from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import {
  Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import DataTable from '../components/DataTable'
import {
  Badge, Button, Card, CardHeader, EmptyState, KpiCard, Legend, PageHeader, ProgressBar, SeverityIcon, Spinner, StatusBadge,
} from '../components/ui'
import { api } from '../lib/api'
import { PALETTE, STOCK_COLORS, int, longDate, monthLabel, mt, pct, signed } from '../lib/format'
import { useSnapshot, useSnapshotData } from '../lib/snapshot'

export function ChartTooltip({ active, payload, label, labelFormatter, unit = 'MT' }) {
  if (!active || !payload?.length) return null
  const total = payload.reduce((a, p) => a + (Number(p.value) || 0), 0)
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg">
      <div className="mb-1 font-semibold text-slate-900">{labelFormatter ? labelFormatter(label) : label}</div>
      {payload.filter((p) => Number(p.value)).map((p) => (
        <div key={p.dataKey} className="flex items-center justify-between gap-6">
          <span className="flex items-center gap-1.5 text-slate-500">
            <span className="h-2 w-2 rounded-sm" style={{ background: p.color || p.fill }} /> {p.name}
          </span>
          <span className="tabular font-medium text-slate-800">{mt(p.value)} {unit}</span>
        </div>
      ))}
      {payload.length > 1 && (
        <div className="mt-1 flex justify-between border-t border-slate-100 pt-1 font-semibold">
          <span>Total</span><span className="tabular">{mt(total)} {unit}</span>
        </div>
      )}
    </div>
  )
}

function CheckCell({ row }) {
  if (!row) return <Badge tone="n/a" />
  return (
    <div className="flex items-center justify-end gap-2">
      {row.status !== 'match' && row.variance !== null && (
        <span className={`tabular text-xs ${row.status === 'mismatch' ? 'text-red-600' : 'text-slate-400'}`}>{signed(row.variance)}</span>
      )}
      <Badge tone={row.status} />
    </div>
  )
}

export default function Overview() {
  const { snapshots, loading: snapLoading } = useSnapshot()
  const { data, loading, error } = useSnapshotData(api.summary)
  const nav = useNavigate()

  if (snapLoading || (loading && !data)) return <Spinner />
  if (!snapshots.length)
    return (
      <Card>
        <EmptyState
          icon={Upload}
          title="Welcome to Navnidhi Stock Management"
          message="Upload the JOB WORK PROCESSING file and the customer stock files. The date and customer are detected automatically from each file name."
          action={<Button onClick={() => nav('/uploads')}><Upload size={15} /> Upload files</Button>}
        />
      </Card>
    )
  if (error) return <Card className="p-6 text-sm text-red-600">{error.message}</Card>
  if (!data) return null

  const t = data.totals
  const h = data.health
  const custs = data.customers
  const stockData = custs
    .map((c) => ({ name: c.name, code: c.code, RM: c.kpi.rm, WIP: c.kpi.wip, FG: c.kpi.fg }))
    .filter((c) => c.RM + c.WIP + c.FG > 0)
    .sort((a, b) => b.RM + b.WIP + b.FG - (a.RM + a.WIP + a.FG))
  const trendKeys = custs.map((c) => c.code)
  const procStatus = data.processing?.status_counts || []

  const columns = [
    {
      key: 'name', header: 'Customer',
      render: (r) => (
        <div>
          <div className="font-medium text-slate-900">{r.name}</div>
          <div className="text-[11px] text-slate-400">{int(r.kpi.open_coils)} open / {int(r.kpi.coils)} coils</div>
        </div>
      ),
    },
    { key: 'rm', header: 'RM', align: 'right', sortValue: (r) => r.kpi.rm, render: (r) => mt(r.kpi.rm) },
    { key: 'wip', header: 'WIP', align: 'right', sortValue: (r) => r.kpi.wip, render: (r) => mt(r.kpi.wip) },
    { key: 'fg', header: 'FG', align: 'right', sortValue: (r) => r.kpi.fg, render: (r) => mt(r.kpi.fg) },
    {
      key: 'stock', header: 'Stock in hand', align: 'right', sortValue: (r) => r.kpi.stock,
      render: (r) => (
        <div className="flex items-center justify-end gap-3">
          <div className="hidden w-20 xl:block">
            <ProgressBar height={6} segments={[
              { label: 'RM', value: r.kpi.rm, color: STOCK_COLORS.rm },
              { label: 'WIP', value: r.kpi.wip, color: STOCK_COLORS.wip },
              { label: 'FG', value: r.kpi.fg, color: STOCK_COLORS.fg },
            ]} />
          </div>
          <span className="font-semibold text-slate-900">{mt(r.kpi.stock)}</span>
        </div>
      ),
    },
    { key: 'disp', header: 'Dispatched', align: 'right', sortValue: (r) => r.kpi.disp, render: (r) => mt(r.kpi.disp, 1) },
    { key: 'proc', header: 'Proc. WIP', align: 'right', sortValue: (r) => r.proc?.wip ?? -1, render: (r) => mt(r.proc?.wip) },
    { key: 'wipchk', header: 'WIP check', align: 'right', sortable: false, render: (r) => <CheckCell row={r.compare[0]} /> },
    { key: 'fgchk', header: 'FG ledger', align: 'right', sortable: false, render: (r) => <CheckCell row={r.compare[1]} /> },
    {
      key: 'issues', header: 'Issues', align: 'right', sortValue: (r) => r.issues.critical * 1000 + r.issues.warning,
      render: (r) => (
        <div className="flex justify-end gap-1">
          {r.issues.critical > 0 && <Badge tone="critical">{r.issues.critical}</Badge>}
          {r.issues.warning > 0 && <Badge tone="warning">{r.issues.warning}</Badge>}
          {!r.issues.critical && !r.issues.warning && <span className="text-slate-300">—</span>}
        </div>
      ),
    },
    { key: 'status', header: 'Status', align: 'right', sortable: false, render: (r) => <StatusBadge status={r.status} /> },
  ]

  return (
    <>
      <PageHeader
        eyebrow="Overview"
        title="Stock Dashboard"
        subtitle={`Snapshot ${longDate(data.date)} · ${t.customers} customers · ${int(t.coils)} coils tracked`}
      />

      {!data.has_processing && (
        <Card className="mb-6 flex items-center gap-3 border-red-200 bg-red-50 px-5 py-3 text-sm text-red-800">
          <AlertOctagon size={18} /> No JOB WORK PROCESSING file for this date. Comparison against processing is disabled.
          <Link to="/uploads" className="ml-auto font-semibold underline">Upload</Link>
        </Card>
      )}
      {data.missing_customers?.length > 0 && (
        <Card className="mb-6 flex flex-wrap items-center gap-2 border-amber-200 bg-amber-50 px-5 py-3 text-sm text-amber-900">
          <SeverityIcon severity="warning" /> The processing file has WIP for customers with no uploaded stock file:
          {data.missing_customers.map((m) => <Badge key={m} tone="warning">{m}</Badge>)}
        </Card>
      )}

      {/* KPI row */}
      <div className="stagger grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        <KpiCard
          label="Stock in hand" value={mt(t.stock)} icon={Boxes} color="#1d4f88"
          sub={`${int(t.open_coils)} open coils`}
          footer={<ProgressBar segments={[
            { label: 'RM', value: t.rm, color: STOCK_COLORS.rm },
            { label: 'WIP', value: t.wip, color: STOCK_COLORS.wip },
            { label: 'FG', value: t.fg, color: STOCK_COLORS.fg },
          ]} />}
        />
        <KpiCard label="Raw material" value={mt(t.rm)} icon={PackageOpen} color={STOCK_COLORS.rm}
          sub={`${pct((t.rm / (t.stock || 1)) * 100)} of stock`} />
        <KpiCard
          label="Work in progress" value={mt(t.wip)} icon={Factory} color={STOCK_COLORS.wip}
          sub={t.proc_wip !== null ? `Processing file: ${mt(t.proc_wip)}` : 'No processing file'}
          footer={t.proc_wip !== null && (Math.abs(t.proc_wip - t.wip) <= 0.01
            ? <span className="flex items-center gap-1 font-medium text-emerald-600"><CheckCircle2 size={13} /> Matches processing</span>
            : <span className="font-medium text-red-600">Variance {signed(t.proc_wip - t.wip)} MT</span>)}
        />
        <KpiCard label="Finished goods" value={mt(t.fg)} icon={PackageCheck} color={STOCK_COLORS.fg}
          sub={`${h.fg_matched}/${h.customers} FG ledgers reconciled`} />
        <KpiCard label="Dispatched" value={mt(t.disp, 1)} icon={Truck} color={STOCK_COLORS.disp}
          sub={`of ${mt(t.received, 1)} MT received`} />
        <KpiCard label="Scrap" value={mt(t.scrap)} icon={Recycle} color={STOCK_COLORS.scrap}
          sub={`${pct((t.scrap / (t.received || 1)) * 100, 2)} of input`} />
      </div>

      {/* Health + stock by customer */}
      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card>
          <CardHeader title="Reconciliation health" subtitle="Customer ledgers vs processing file" icon={Layers}
            action={<Link to="/reconciliation" className="text-xs font-medium text-brand-600 hover:underline">View all</Link>} />
          <div className="grid grid-cols-3 divide-x divide-slate-100 border-b border-slate-100">
            {[['critical', 'Critical'], ['warning', 'Warnings'], ['info', 'Info']].map(([k, l]) => (
              <Link key={k} to={`/reconciliation?severity=${k}`} className="px-4 py-4 text-center hover:bg-slate-50">
                <div className={`tabular text-2xl font-semibold ${k === 'critical' ? 'text-red-600' : k === 'warning' ? 'text-amber-600' : 'text-sky-600'}`}>
                  {int(h.issues[k])}
                </div>
                <div className="text-xs text-slate-500">{l}</div>
              </Link>
            ))}
          </div>
          <div className="space-y-3 px-5 py-4 text-sm">
            <HealthRow label="WIP matched with processing" value={`${h.wip_matched} / ${h.customers}`} ok={h.wip_matched === h.customers} />
            <HealthRow label="FG ledger (RM sheet ↔ FG sheet)" value={`${h.fg_matched} / ${h.customers}`} ok={h.fg_matched === h.customers} />
            <HealthRow label="Coil-level accuracy" value={pct(h.coil_accuracy, 1)} ok={h.critical_coils === 0}
              hint={`${h.critical_coils} coils with critical variance`} />
          </div>
          <div className="border-t border-slate-100 px-5 py-3">
            <div className="mb-2 text-[11px] font-semibold tracking-wide text-slate-400 uppercase">Top exceptions</div>
            <ul className="space-y-2">
              {data.top_issues.slice(0, 4).map((i) => (
                <li key={i.id} className="flex items-start gap-2 text-xs">
                  <span className="mt-0.5"><SeverityIcon severity={i.severity} size={13} /></span>
                  <span className="text-slate-600"><span className="font-medium text-slate-800">{i.customer}</span>{i.coil ? ` · ${i.coil}` : ''} — {i.title}</span>
                </li>
              ))}
              {data.top_issues.length === 0 && <li className="text-xs text-emerald-600">No exceptions found.</li>}
            </ul>
          </div>
        </Card>

        <Card className="xl:col-span-2">
          <CardHeader title="Stock in hand by customer" subtitle="RM · WIP · FG (MT)" icon={Boxes}
            action={<Legend items={[{ label: 'RM', color: STOCK_COLORS.rm }, { label: 'WIP', color: STOCK_COLORS.wip }, { label: 'FG', color: STOCK_COLORS.fg }]} />} />
          <div className="h-[340px] px-2 py-4">
            <ResponsiveContainer>
              <BarChart data={stockData} layout="vertical" margin={{ left: 8, right: 24 }} barSize={18}>
                <CartesianGrid horizontal={false} stroke="#eef2f7" />
                <XAxis type="number" tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                <YAxis type="category" dataKey="name" width={150} tick={{ fontSize: 12, fill: '#334155' }} axisLine={false} tickLine={false} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: '#f8fafc' }} />
                <Bar dataKey="RM" stackId="a" fill={STOCK_COLORS.rm} onClick={(d) => nav(`/customers/${encodeURIComponent(d.code)}`)} className="cursor-pointer" />
                <Bar dataKey="WIP" stackId="a" fill={STOCK_COLORS.wip} onClick={(d) => nav(`/customers/${encodeURIComponent(d.code)}`)} className="cursor-pointer" />
                <Bar dataKey="FG" stackId="a" fill={STOCK_COLORS.fg} radius={[0, 4, 4, 0]} onClick={(d) => nav(`/customers/${encodeURIComponent(d.code)}`)} className="cursor-pointer" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
      </div>

      {/* Customer table */}
      <Card className="mt-6">
        <CardHeader title="Customer KPI & reconciliation" subtitle="Customer ledger figures compared with the job-work processing file (MT)" icon={Layers}
          action={<Link to="/customers" className="inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:underline">Customer details <ArrowRight size={12} /></Link>} />
        <DataTable
          columns={columns}
          rows={custs.map((c) => ({ ...c, id: c.code }))}
          onRowClick={(r) => nav(`/customers/${encodeURIComponent(r.code)}`)}
          pageSize={50}
          footer={
            <tfoot className="border-t-2 border-slate-200 bg-slate-50 text-sm font-semibold">
              <tr>
                <td className="px-3 py-2.5">Total</td>
                <td className="px-3 text-right tabular">{mt(t.rm)}</td>
                <td className="px-3 text-right tabular">{mt(t.wip)}</td>
                <td className="px-3 text-right tabular">{mt(t.fg)}</td>
                <td className="px-3 text-right tabular">{mt(t.stock)}</td>
                <td className="px-3 text-right tabular">{mt(t.disp, 1)}</td>
                <td className="px-3 text-right tabular">{mt(t.proc_wip)}</td>
                <td colSpan={4} />
              </tr>
            </tfoot>
          }
        />
      </Card>

      {/* Trends */}
      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Monthly FG dispatch" subtitle="Dispatched quantity from customer FG registers, last 12 months (MT)" icon={Truck} />
          <div className="h-[300px] px-2 py-4">
            <ResponsiveContainer>
              <BarChart data={data.dispatch_trend} margin={{ left: 0, right: 16 }}>
                <CartesianGrid vertical={false} stroke="#eef2f7" />
                <XAxis dataKey="month" tickFormatter={monthLabel} tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                <Tooltip content={<ChartTooltip labelFormatter={monthLabel} />} cursor={{ fill: '#f8fafc' }} />
                {trendKeys.map((k, i) => (
                  <Bar key={k} dataKey={k} name={custs.find((c) => c.code === k)?.name || k} stackId="d" fill={PALETTE[i % PALETTE.length]}
                    radius={i === trendKeys.length - 1 ? [4, 4, 0, 0] : 0} maxBarSize={38} />
                ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="px-5 pb-4">
            <Legend items={trendKeys.map((k, i) => ({ label: custs.find((c) => c.code === k)?.name || k, color: PALETTE[i % PALETTE.length] }))} />
          </div>
        </Card>
        <Card>
          <CardHeader title="Processing register status" subtitle={data.processing ? `${int(data.processing.total_lines)} plan lines` : 'No processing file'} icon={Factory}
            action={data.processing && <Link to="/processing" className="text-xs font-medium text-brand-600 hover:underline">Open</Link>} />
          {data.processing ? (
            <div className="px-5 py-4">
              <div className="relative h-[180px]">
                <ResponsiveContainer>
                  <PieChart>
                    <Pie data={procStatus} dataKey="lines" nameKey="status" innerRadius={55} outerRadius={80} paddingAngle={2} stroke="none">
                      {procStatus.map((s, i) => <Cell key={s.status} fill={STATUS_COLORS[s.status] || PALETTE[i]} />)}
                    </Pie>
                    <Tooltip formatter={(v, n) => [`${int(v)} lines`, n]} />
                  </PieChart>
                </ResponsiveContainer>
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                  <div className="tabular text-lg font-semibold">{mt(data.processing.wip)}</div>
                  <div className="text-[11px] text-slate-500">MT in WIP</div>
                </div>
              </div>
              <ul className="mt-3 space-y-1.5">
                {procStatus.map((s, i) => (
                  <li key={s.status} className="flex items-center justify-between text-xs">
                    <span className="flex items-center gap-2 text-slate-600">
                      <span className="h-2 w-2 rounded-sm" style={{ background: STATUS_COLORS[s.status] || PALETTE[i] }} /> {s.status}
                    </span>
                    <span className="tabular font-medium">{int(s.lines)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <EmptyState title="Processing file missing" message="Upload the JOB WORK PROCESSING file for this date." />
          )}
        </Card>
      </div>
    </>
  )
}

export const STATUS_COLORS = {
  Dispatched: '#0ea5e9',
  WIP: '#f59e0b',
  'Processed – not dispatched': '#10b981',
  'Cancelled / Replan': '#94a3b8',
  'Other status': '#a855f7',
  'Zero / blank': '#e2e8f0',
}

function HealthRow({ label, value, ok, hint }) {
  return (
    <div className="flex items-center justify-between">
      <div>
        <div className="text-slate-600">{label}</div>
        {hint && <div className="text-[11px] text-slate-400">{hint}</div>}
      </div>
      <div className="flex items-center gap-2">
        <span className="tabular font-semibold text-slate-900">{value}</span>
        <SeverityIcon severity={ok ? 'ok' : 'warning'} size={15} />
      </div>
    </div>
  )
}
