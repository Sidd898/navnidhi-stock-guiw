import {
  Activity, AlertTriangle, ArrowDownRight, ArrowLeft, ArrowUpRight, BarChart3, CalendarClock, CheckCircle2, ClipboardList,
  Factory, Gauge, Hourglass, Inbox, Info, Layers, Lightbulb, Percent, PieChart as PieIcon, Scale, Timer, Truck,
  Users, Warehouse, XCircle,
} from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  Bar, BarChart, CartesianGrid, Cell, ComposedChart, Legend as RLegend, Line, Pie, PieChart, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from 'recharts'
import DataTable from '../components/DataTable'
import { Badge, Card, CardHeader, EmptyState, KpiCard, Meter, Segmented, Spinner, StatusBadge, Tabs } from '../components/ui'
import { api, coilHref } from '../lib/api'
import { PALETTE, STOCK_COLORS, dmy, int, longDate, monthLabel, mt, pct } from '../lib/format'
import { useSnapshotData } from '../lib/snapshot'
import { ChartTooltip } from './Overview'

const AXIS = { tick: { fontSize: 11, fill: '#94a3b8' }, axisLine: false, tickLine: false }
const GRID = <CartesianGrid vertical={false} stroke="#eef2f7" />
const RANGES = [{ id: '12', label: '12 months' }, { id: '24', label: '24 months' }, { id: 'all', label: 'All history' }]
const TONE = {
  good: { icon: CheckCircle2, cls: 'border-emerald-200 bg-emerald-50/60', ic: 'text-emerald-600' },
  warn: { icon: AlertTriangle, cls: 'border-amber-200 bg-amber-50/60', ic: 'text-amber-600' },
  bad: { icon: XCircle, cls: 'border-red-200 bg-red-50/60', ic: 'text-red-600' },
  info: { icon: Info, cls: 'border-slate-200 bg-slate-50/60', ic: 'text-brand-600' },
}
const SEV_TONE = { critical: 'critical', warning: 'warning', info: 'info' }

/* ---------------------------------------------------------------- small building blocks */
function CountTooltip({ active, payload, label, labelFormatter, unit = '' }) {
  if (!active || !payload?.length) return null
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg">
      <div className="mb-1 font-semibold text-slate-900">{labelFormatter ? labelFormatter(label) : label}</div>
      {payload.filter((p) => p.value !== null && p.value !== undefined).map((p) => (
        <div key={p.dataKey} className="flex items-center justify-between gap-6">
          <span className="flex items-center gap-1.5 text-slate-500">
            <span className="h-2 w-2 rounded-sm" style={{ background: p.color || p.fill }} /> {p.name}
          </span>
          <span className="tabular font-medium text-slate-800">
            {typeof p.value === 'number' && !Number.isInteger(p.value) ? p.value.toFixed(p.unit === '%' ? 2 : 1) : int(p.value)}{p.unit ?? unit}
          </span>
        </div>
      ))}
    </div>
  )
}

function ChartBox({ height = 240, empty, children }) {
  return (
    <div className="px-2 py-4" style={{ height }}>
      {empty ? <div className="flex h-full items-center justify-center text-sm text-slate-400">No data for this period</div> : <ResponsiveContainer>{children}</ResponsiveContainer>}
    </div>
  )
}

function Change({ v, invert }) {
  if (v === null || v === undefined) return <span className="text-slate-400">—</span>
  const up = v >= 0
  const good = invert ? !up : up
  const Icon = up ? ArrowUpRight : ArrowDownRight
  return (
    <span className={`inline-flex items-center gap-0.5 text-xs font-semibold ${Math.abs(v) < 2 ? 'text-slate-500' : good ? 'text-emerald-600' : 'text-red-600'}`}>
      <Icon size={13} />{Math.abs(v).toFixed(0)}%
    </span>
  )
}

function Donut({ data, colors, unit = 'MT', height = 220, valueKey = 'qty' }) {
  const total = data.reduce((a, d) => a + (d[valueKey] || 0), 0)
  if (!total) return <div className="flex items-center justify-center text-sm text-slate-400" style={{ height }}>No data</div>
  return (
    <div className="flex items-center gap-4 px-5 py-4">
      <div className="shrink-0" style={{ width: 132, height: 132 }}>
        <ResponsiveContainer>
          <PieChart>
            <Pie data={data} dataKey={valueKey} nameKey="name" innerRadius={40} outerRadius={64} paddingAngle={1.5} stroke="none" isAnimationActive>
              {data.map((d, i) => <Cell key={d.name} fill={colors?.[d.name] || PALETTE[i % PALETTE.length]} />)}
            </Pie>
            <Tooltip content={<ChartTooltip unit={unit} />} />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <ul className="min-w-0 flex-1 space-y-1.5">
        {data.map((d, i) => (
          <li key={d.name} className="flex items-center justify-between gap-3 text-xs">
            <span className="flex min-w-0 items-center gap-2 text-slate-600">
              <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: colors?.[d.name] || PALETTE[i % PALETTE.length] }} />
              <span className="truncate">{d.name}</span>
            </span>
            <span className="tabular shrink-0 text-slate-500">
              <b className="font-semibold text-slate-800">{pct((d[valueKey] / total) * 100, 0)}</b>
              <span className="ml-1.5 text-slate-400">{mt(d[valueKey], 1)}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function Stat({ label, value, sub }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] font-medium tracking-wide text-slate-500 uppercase">{label}</div>
      <div className="tabular mt-0.5 text-lg font-semibold text-slate-900">{value}</div>
      {sub && <div className="mt-0.5 text-[11px] text-slate-500">{sub}</div>}
    </div>
  )
}

const ageCls = (d, warn) => (d > warn * 1.5 ? 'font-semibold text-red-600' : d > warn ? 'font-semibold text-amber-600' : 'text-slate-600')

/* ---------------------------------------------------------------- page */
export default function CustomerAnalysis() {
  const { code: raw } = useParams()
  const code = decodeURIComponent(raw)
  const nav = useNavigate()
  const { data, loading, error } = useSnapshotData((d) => api.customerAnalysis(d, code), [code])
  const [range, setRange] = useState('12')
  const [pendTab, setPendTab] = useState('rm')

  const monthly = useMemo(() => {
    if (!data) return []
    return range === 'all' ? data.monthly : data.monthly.slice(-Number(range))
  }, [data, range])

  if (loading && !data) return <Spinner label="Analysing customer history…" />
  if (error)
    return (
      <Card>
        <EmptyState icon={Inbox} title="Analysis not available" message={error.message}
          action={<Link to={`/customers/${encodeURIComponent(code)}`} className="text-sm font-medium text-brand-600 hover:underline">Back to customer</Link>} />
      </Card>
    )
  if (!data) return null

  const k = data.kpi
  const w = data.windows
  const p = data.pending
  const t = data.turnaround
  const sum = (key) => monthly.reduce((a, m) => a + (m[key] || 0), 0)
  const rangeLabel = range === 'all' ? 'full history' : `last ${range} months`
  const stockMix = [{ name: 'RM', qty: Math.max(0, k.rm) }, { name: 'WIP', qty: Math.max(0, k.wip) }, { name: 'FG', qty: Math.max(0, k.fg) }]
  const stockColors = { RM: STOCK_COLORS.rm, WIP: STOCK_COLORS.wip, FG: STOCK_COLORS.fg }
  const tatDist = t.recv_to_plan.dist.map((d, i) => ({ bucket: d.bucket, plan: d.count, disp: t.proc_to_disp.dist[i].count }))
  const yieldData = monthly.filter((m) => m.yield_pct !== null || m.scrap)
  const yieldMin = Math.min(97, ...monthly.filter((m) => m.yield_pct !== null).map((m) => m.yield_pct))

  return (
    <>
      <Link to={`/customers/${encodeURIComponent(code)}`} className="mb-3 inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-brand-600">
        <ArrowLeft size={14} /> {data.customer.name} dashboard
      </Link>

      {/* header */}
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="mb-1 text-xs font-semibold tracking-wider text-brand-600 uppercase">Detailed analysis</div>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{data.customer.name}</h1>
            {data.customer.status && <StatusBadge status={data.customer.status} />}
            {data.share.rank && (
              <span className="inline-flex items-center gap-1.5 rounded-md bg-brand-50 px-2 py-0.5 text-[11px] font-semibold text-brand-700">
                <Users size={12} /> #{data.share.rank} of {data.share.customers} by inward · {pct(data.share.pct, 1)} share
              </span>
            )}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-slate-500">
            <span>Customer since <b className="font-medium text-slate-700">{dmy(k.first_receipt)}</b></span>
            <span>Last receipt <b className="font-medium text-slate-700">{dmy(k.last_receipt)}</b></span>
            <span>Last plan <b className="font-medium text-slate-700">{dmy(k.last_plan)}</b></span>
            <span>Last dispatch <b className="font-medium text-slate-700">{dmy(k.last_dispatch)}</b></span>
          </div>
        </div>
        <div className="flex flex-col items-end gap-2">
          <div className="text-xs text-slate-500">Snapshot <b className="text-slate-700">{longDate(data.date)}</b></div>
          <Segmented value={range} onChange={setRange} options={RANGES} />
        </div>
      </div>

      {/* headline KPIs */}
      <div className="stagger grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        <KpiCard label="Total received" value={mt(k.received, 1)} icon={Scale} color="#1d4f88" sub={`${int(k.coils)} coils · ${int(k.lots)} lots`} />
        <KpiCard label="Dispatched" value={mt(k.dispatched, 1)} icon={Truck} color={STOCK_COLORS.disp} sub={`${int(data.dispatch.invoices)} invoices`} />
        <KpiCard label="Processed" value={mt(k.processed, 1)} icon={Factory} color="#14b8a6" sub={`${int(k.work_orders)} work orders · ${int(k.proc_lines)} lines`} />
        <KpiCard label="Open stock" value={mt(k.stock)} icon={Warehouse} color={STOCK_COLORS.rm} sub={k.cover_days !== null ? `≈ ${int(k.cover_days)} days of dispatch` : `${int(k.open_coils)} open coils`} />
        <KpiCard label="Avg lot size" value={mt(k.avg_lot, 2)} icon={Inbox} color="#a855f7" sub={k.lot_gap_median !== null ? `A lot every ~${k.lot_gap_median} d` : 'Single lot'} />
        <KpiCard label="Yield" unit="" value={k.yield_pct === null ? '—' : pct(k.yield_pct, 2)} icon={Percent} color={STOCK_COLORS.scrap} sub={`Scrap ${mt(k.scrap)} MT`} />
      </div>

      {/* pulse: last 90 days vs the 90 before */}
      <Card className="mt-6">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3">
          <div className="flex items-center gap-2.5">
            <div className="rounded-lg bg-brand-50 p-1.5 text-brand-600"><Activity size={16} /></div>
            <div>
              <h3 className="text-sm font-semibold text-slate-900">Last {w.days} days</h3>
              <p className="text-xs text-slate-500">Compared with the {w.days} days before</p>
            </div>
          </div>
          <div className="flex gap-6 text-xs text-slate-500">
            <span>Avg / month in <b className="tabular text-slate-800">{mt(k.avg_monthly_received, 1)} MT</b></span>
            <span>Avg / month out <b className="tabular text-slate-800">{mt(k.avg_monthly_dispatched, 1)} MT</b></span>
          </div>
        </div>
        <div className="grid grid-cols-2 divide-slate-100 md:grid-cols-3 xl:grid-cols-5 xl:divide-x">
          {[
            ['Received', 'received', true], ['Dispatched', 'dispatched', true], ['Processed', 'processed', true],
            ['Inward lots', 'lots', false], ['Work orders', 'work_orders', false],
          ].map(([label, key, isMt]) => (
            <div key={key} className="px-5 py-4">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-medium tracking-wide text-slate-500 uppercase">{label}</span>
                <Change v={w.change[key]} />
              </div>
              <div className="tabular mt-1 text-xl font-semibold text-slate-900">
                {isMt ? mt(w.current[key], 1) : int(w.current[key])}{isMt && <span className="ml-1 text-xs font-medium text-slate-400">MT</span>}
              </div>
              <div className="tabular mt-0.5 text-[11px] text-slate-400">was {isMt ? `${mt(w.previous[key], 1)} MT` : int(w.previous[key])}</div>
            </div>
          ))}
        </div>
      </Card>

      {/* insights */}
      <Card className="mt-6">
        <CardHeader title="Key insights" subtitle="Generated from this customer's files: trends, risks and patterns worth acting on" icon={Lightbulb} />
        <div className="grid gap-3 p-4 md:grid-cols-2 xl:grid-cols-3">
          {data.insights.map((it, i) => {
            const tn = TONE[it.tone] || TONE.info
            const Icon = tn.icon
            return (
              <div key={i} className={`flex gap-3 rounded-lg border px-3.5 py-3 ${tn.cls}`}>
                <Icon size={16} className={`mt-0.5 shrink-0 ${tn.ic}`} />
                <div className="min-w-0">
                  <div className="text-[13px] font-semibold text-slate-800">{it.title}</div>
                  <div className="mt-0.5 text-xs leading-relaxed text-slate-500">{it.text}</div>
                </div>
              </div>
            )
          })}
        </div>
      </Card>

      {/* business + inward lots */}
      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title={`Business with ${data.customer.name}`} subtitle={`Monthly inward, processing and FG dispatch, ${rangeLabel} (MT)`} icon={CalendarClock}
            action={<div className="hidden text-right text-[11px] text-slate-500 sm:block">In <b className="tabular text-slate-800">{mt(sum('received'), 1)}</b> · Out <b className="tabular text-slate-800">{mt(sum('dispatched'), 1)}</b></div>} />
          <ChartBox height={300} empty={!monthly.length}>
            <ComposedChart data={monthly} margin={{ left: 0, right: 12 }}>
              {GRID}
              <XAxis dataKey="month" tickFormatter={monthLabel} {...AXIS} />
              <YAxis {...AXIS} />
              <Tooltip content={<ChartTooltip labelFormatter={monthLabel} />} />
              <RLegend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11 }} />
              <Bar dataKey="received" name="Received" fill="#c7d7ee" radius={[3, 3, 0, 0]} maxBarSize={26} />
              <Bar dataKey="dispatched" name="Dispatched" fill={STOCK_COLORS.disp} radius={[3, 3, 0, 0]} maxBarSize={26} />
              <Line dataKey="processed" name="Processed" stroke="#14b8a6" strokeWidth={2} dot={false} type="monotone" />
            </ComposedChart>
          </ChartBox>
        </Card>
        <Card>
          <CardHeader title="Inward lots" subtitle={`${int(data.inward.length)} receipts · open balance per lot`} icon={Inbox} />
          <ul className="max-h-[300px] divide-y divide-slate-100 overflow-y-auto">
            {data.inward.map((l) => (
              <li key={l.date} className="px-5 py-2.5">
                <div className="flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-slate-800">{dmy(l.date)} <span className="ml-1 text-[11px] font-normal text-slate-400">{l.grades.join(' · ')}</span></div>
                    <div className="truncate text-[11px] text-slate-400" title={l.challans.join(', ')}>
                      {l.coils} coil{l.coils === 1 ? '' : 's'}{l.challans.length ? ` · ${l.challans.length > 2 ? `${l.challans.slice(0, 2).join(', ')} +${l.challans.length - 2}` : l.challans.join(', ')}` : ''}
                    </div>
                  </div>
                  <div className="text-right">
                    <div className="tabular text-sm font-semibold text-slate-700">{mt(l.net)}</div>
                    <div className={`text-[10px] font-medium ${l.open > 0.0005 ? 'text-amber-600' : 'text-emerald-600'}`}>
                      {l.open > 0.0005 ? `${mt(l.open)} open` : 'Cleared'}
                    </div>
                  </div>
                </div>
                {l.open > 0.0005 && <Meter value={l.cleared_pct} color="#10b981" height={3} className="mt-1.5" />}
              </li>
            ))}
            {!data.inward.length && <li className="px-5 py-8 text-center text-sm text-slate-400">No receipts</li>}
          </ul>
        </Card>
      </div>

      {/* lots / work orders / lot size */}
      <div className="mt-6 grid gap-6 lg:grid-cols-2 xl:grid-cols-3">
        <Card>
          <CardHeader title="Inward lots per month" subtitle="Receipt days and coils received" icon={Layers} />
          <ChartBox empty={!monthly.length}>
            <ComposedChart data={monthly} margin={{ left: -12, right: 8 }}>
              {GRID}
              <XAxis dataKey="month" tickFormatter={monthLabel} {...AXIS} />
              <YAxis yAxisId="l" allowDecimals={false} {...AXIS} />
              <YAxis yAxisId="r" orientation="right" allowDecimals={false} {...AXIS} />
              <Tooltip content={<CountTooltip labelFormatter={monthLabel} />} />
              <RLegend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11 }} />
              <Bar yAxisId="l" dataKey="lots" name="Lots" fill="#a855f7" radius={[3, 3, 0, 0]} maxBarSize={20} />
              <Line yAxisId="r" dataKey="coils_in" name="Coils" stroke="#1d4f88" strokeWidth={2} dot={false} type="monotone" />
            </ComposedChart>
          </ChartBox>
        </Card>
        <Card>
          <CardHeader title="Work orders & invoices" subtitle="Distinct NSL work orders planned vs dispatch invoices raised" icon={ClipboardList} />
          <ChartBox empty={!monthly.length}>
            <BarChart data={monthly} margin={{ left: -12, right: 8 }}>
              {GRID}
              <XAxis dataKey="month" tickFormatter={monthLabel} {...AXIS} />
              <YAxis allowDecimals={false} {...AXIS} />
              <Tooltip content={<CountTooltip labelFormatter={monthLabel} />} />
              <RLegend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11 }} />
              <Bar dataKey="work_orders" name="Work orders" fill="#14b8a6" radius={[3, 3, 0, 0]} maxBarSize={16} />
              <Bar dataKey="invoices" name="Invoices" fill={STOCK_COLORS.disp} radius={[3, 3, 0, 0]} maxBarSize={16} />
            </BarChart>
          </ChartBox>
        </Card>
        <Card className="lg:col-span-2 xl:col-span-1">
          <CardHeader title="Lot size profile" subtitle={data.lots.largest ? `Lots by size (MT) · largest ${mt(data.lots.largest.net, 1)} MT on ${dmy(data.lots.largest.date)}` : 'Lots by received weight (MT)'} icon={BarChart3} />
          <ChartBox>
            <BarChart data={data.lots.size_dist.map((d) => ({ ...d, bucket: d.bucket.replace(' MT', '') }))} margin={{ left: -12, right: 8 }}>
              {GRID}
              <XAxis dataKey="bucket" {...AXIS} />
              <YAxis allowDecimals={false} {...AXIS} />
              <Tooltip content={<CountTooltip />} cursor={{ fill: '#f1f5f9' }} />
              <Bar dataKey="count" name="Lots" fill="#6366f1" radius={[4, 4, 0, 0]} maxBarSize={44} />
            </BarChart>
          </ChartBox>
        </Card>
      </div>

      {/* pending work */}
      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Pending work by age" subtitle="RM by receipt date, WIP by plan date, FG by processing date (MT)" icon={Hourglass}
            action={<div className="hidden text-right text-[11px] text-slate-500 sm:block">
              {p.rm_old_coils > 0 && <div className="text-amber-700">{p.rm_old_coils} RM coil{p.rm_old_coils === 1 ? '' : 's'} &gt; {p.rm_warn} d</div>}
              {p.fg_old_rows > 0 && <div className="text-amber-700">{mt(p.fg_old)} FG &gt; {p.fg_warn} d</div>}
            </div>} />
          <ChartBox height={260}>
            <BarChart data={p.aging} margin={{ left: 0, right: 12 }}>
              {GRID}
              <XAxis dataKey="bucket" {...AXIS} />
              <YAxis {...AXIS} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: '#f8fafc' }} />
              <RLegend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11 }} />
              <Bar dataKey="rm" name="Raw material" stackId="a" fill={STOCK_COLORS.rm} maxBarSize={56} />
              <Bar dataKey="wip" name="WIP" stackId="a" fill={STOCK_COLORS.wip} maxBarSize={56} />
              <Bar dataKey="fg" name="FG pending" stackId="a" fill={STOCK_COLORS.fg} radius={[4, 4, 0, 0]} maxBarSize={56} />
            </BarChart>
          </ChartBox>
        </Card>
        <Card>
          <CardHeader title="Open stock mix" subtitle={`${mt(k.stock)} MT across ${int(k.open_coils)} open coils`} icon={PieIcon} />
          <Donut data={stockMix} colors={stockColors} />
          <div className="grid grid-cols-2 gap-4 border-t border-slate-100 px-5 py-4">
            <Stat label="Receipt → plan" value={t.recv_to_plan.median !== null ? `${t.recv_to_plan.median} d` : '—'} sub="median" />
            <Stat label="Process → dispatch" value={t.proc_to_disp.median !== null ? `${t.proc_to_disp.median} d` : '—'} sub="median" />
          </div>
        </Card>
      </div>

      <Card className="mt-6">
        <div className="px-4 pt-2">
          <Tabs value={pendTab} onChange={setPendTab} tabs={[
            { id: 'rm', label: 'Oldest RM coils', count: p.oldest_rm.length },
            { id: 'wip', label: 'Oldest WIP lines', count: p.wip_lines.length },
            { id: 'fg', label: 'Oldest FG pending', count: p.oldest_fg.length },
            { id: 'top', label: 'Largest open coils', count: p.top_open.length },
          ]} />
        </div>
        {pendTab === 'rm' && (
          <DataTable dense rows={p.oldest_rm} rowKey={(r) => r.key} onRowClick={(r) => nav(coilHref(r.key))} empty="No raw material waiting"
            initialSort={{ key: 'age', dir: 'desc' }}
            columns={[
              { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium text-slate-800">{r.coil}</span> },
              { key: 'recv_date', header: 'Received', render: (r) => dmy(r.recv_date) },
              { key: 'age', header: 'Waiting', align: 'right', render: (r) => <span className={ageCls(r.age, p.rm_warn)}>{r.age} d</span> },
              { key: 'grade', header: 'Grade · size', render: (r) => <span className="text-xs text-slate-500">{r.grade} · {r.size}</span> },
              { key: 'net', header: 'Net', align: 'right', render: (r) => mt(r.net) },
              { key: 'rm', header: 'RM open', align: 'right', render: (r) => <span className="font-semibold" style={{ color: STOCK_COLORS.rm }}>{mt(r.rm)}</span> },
            ]} />
        )}
        {pendTab === 'wip' && (
          <DataTable dense rows={p.wip_lines} rowKey={(r) => `${r.coil}-${r.date}-${r.size}`} empty="No WIP on the floor"
            initialSort={{ key: 'age', dir: 'desc' }}
            columns={[
              { key: 'date', header: 'Plan date', render: (r) => dmy(r.date) },
              { key: 'age', header: 'Age', align: 'right', render: (r) => <span className={ageCls(r.age, 15)}>{r.age} d</span> },
              { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium text-slate-800">{r.coil}</span> },
              { key: 'size', header: 'Size', sortable: false, render: (r) => <span className="text-xs text-slate-500">{r.size}</span> },
              { key: 'wip', header: 'WIP', align: 'right', render: (r) => <span className="font-semibold text-amber-600">{mt(r.wip)}</span> },
              { key: 'condition', header: 'Condition', wrap: true, className: 'min-w-[220px]', render: (r) => <span className="text-xs text-slate-500">{r.condition || '—'}</span> },
            ]} />
        )}
        {pendTab === 'fg' && (
          <DataTable dense rows={p.oldest_fg} rowKey={(r) => `${r.coil}-${r.process_date}-${r.size}-${r.qty}`} empty="No FG pending dispatch"
            initialSort={{ key: 'age', dir: 'desc' }}
            columns={[
              { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium text-slate-800">{r.coil}</span> },
              { key: 'process_date', header: 'Processed', render: (r) => dmy(r.process_date) },
              { key: 'age', header: 'Waiting', align: 'right', render: (r) => <span className={ageCls(r.age, p.fg_warn)}>{r.age} d</span> },
              { key: 'size', header: 'Grade · size', sortable: false, render: (r) => <span className="text-xs text-slate-500">{r.grade} · {r.size}</span> },
              { key: 'nos', header: 'Nos', align: 'right' },
              { key: 'qty', header: 'Qty', align: 'right', render: (r) => <span className="font-semibold text-emerald-600">{mt(r.qty)}</span> },
            ]} />
        )}
        {pendTab === 'top' && (
          <DataTable dense rows={p.top_open} rowKey={(r) => r.key} onRowClick={(r) => nav(coilHref(r.key))} empty="No open coils"
            initialSort={{ key: 'open', dir: 'desc' }}
            columns={[
              { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium text-slate-800">{r.coil}</span> },
              { key: 'recv_date', header: 'Received', render: (r) => dmy(r.recv_date) },
              { key: 'age', header: 'Age', align: 'right', render: (r) => `${r.age} d` },
              { key: 'grade', header: 'Grade · size', render: (r) => <span className="text-xs text-slate-500">{r.grade} · {r.size}</span> },
              { key: 'rm', header: 'RM', align: 'right', render: (r) => (r.rm > 0.0005 ? <span style={{ color: STOCK_COLORS.rm }}>{mt(r.rm)}</span> : <span className="text-slate-300">–</span>) },
              { key: 'wip', header: 'WIP', align: 'right', render: (r) => (r.wip > 0.0005 ? <span style={{ color: STOCK_COLORS.wip }}>{mt(r.wip)}</span> : <span className="text-slate-300">–</span>) },
              { key: 'fg', header: 'FG', align: 'right', render: (r) => (r.fg > 0.0005 ? <span style={{ color: STOCK_COLORS.fg }}>{mt(r.fg)}</span> : <span className="text-slate-300">–</span>) },
              { key: 'open', header: 'Open total', align: 'right', render: (r) => <span className="font-semibold">{mt(r.open)}</span> },
            ]} />
        )}
      </Card>

      {/* material mix */}
      <h2 className="mt-8 mb-3 text-sm font-semibold tracking-wide text-slate-500 uppercase">Material profile</h2>
      <div className="grid gap-6 lg:grid-cols-2 xl:grid-cols-3">
        <Card>
          <CardHeader title="Grade mix" subtitle="Share of received weight" icon={PieIcon} />
          <Donut data={data.mix.grade} />
        </Card>
        <Card>
          <CardHeader title="Thickness profile" subtitle="Received weight by thickness (mm)" icon={Layers} />
          <ChartBox height={230} empty={!data.mix.thickness.length}>
            <BarChart data={data.mix.thickness} margin={{ left: -8, right: 8 }}>
              {GRID}
              <XAxis dataKey="name" {...AXIS} interval={0} />
              <YAxis {...AXIS} />
              <Tooltip content={<ChartTooltip labelFormatter={(l) => (l === 'Other' ? 'Other thicknesses' : `${l} mm`)} />} cursor={{ fill: '#f8fafc' }} />
              <Bar dataKey="qty" name="Received" fill="#1d4f88" radius={[4, 4, 0, 0]} maxBarSize={30} />
            </BarChart>
          </ChartBox>
        </Card>
        <Card className="lg:col-span-2 xl:col-span-1">
          <CardHeader title="Mother coil width" subtitle="Received weight by width band (mm)" icon={BarChart3} />
          <ChartBox height={Math.max(200, data.mix.width.length * 34 + 30)} empty={!data.mix.width.length}>
            <BarChart data={data.mix.width} layout="vertical" margin={{ left: 4, right: 16 }}>
              <CartesianGrid horizontal={false} stroke="#eef2f7" />
              <XAxis type="number" {...AXIS} />
              <YAxis type="category" dataKey="name" width={76} {...AXIS} tick={{ fontSize: 11, fill: '#475569' }} />
              <Tooltip content={<ChartTooltip labelFormatter={(l) => `${l} mm`} />} cursor={{ fill: '#f8fafc' }} />
              <Bar dataKey="qty" name="Received" fill="#0ea5e9" radius={[0, 4, 4, 0]} maxBarSize={18} />
            </BarChart>
          </ChartBox>
        </Card>
      </div>

      {/* processing profile */}
      <h2 className="mt-8 mb-3 text-sm font-semibold tracking-wide text-slate-500 uppercase">Processing profile</h2>
      <div className="grid gap-6 lg:grid-cols-2 xl:grid-cols-3">
        <Card>
          <CardHeader title="Operations performed" subtitle="Processed MT through each operation (a line can have several)" icon={Factory} />
          {data.mix.process.length ? (
            <ul className="space-y-3 px-5 py-4">
              {data.mix.process.map((o, i) => (
                <li key={o.name}>
                  <div className="mb-1 flex items-center justify-between text-xs">
                    <span className="font-medium text-slate-700">{o.name}</span>
                    <span className="tabular text-slate-500"><b className="text-slate-800">{mt(o.qty, 1)}</b> MT · {int(o.lines)} lines</span>
                  </div>
                  <Meter value={o.share} color={PALETTE[i % PALETTE.length]} />
                </li>
              ))}
            </ul>
          ) : <div className="px-5 py-10 text-center text-sm text-slate-400">No processing lines</div>}
        </Card>
        <Card>
          <CardHeader title="Output form" subtitle="Slit coils vs sheets cut to length" icon={PieIcon} />
          <Donut data={data.mix.form.map((x) => ({ ...x, name: x.name.startsWith('Slit') ? 'Coils' : 'Sheets' }))} colors={{ Coils: '#1d4f88', Sheets: '#14b8a6' }} />
          {data.mix.packing.length > 0 && (
            <div className="border-t border-slate-100 px-5 py-3">
              <div className="mb-2 text-[11px] font-medium tracking-wide text-slate-500 uppercase">Packing</div>
              <div className="flex flex-wrap gap-1.5">
                {data.mix.packing.map((x) => <Badge key={x.name} tone="neutral">{x.name} · {mt(x.qty, 0)} MT</Badge>)}
              </div>
            </div>
          )}
        </Card>
        <Card className="lg:col-span-2 xl:col-span-1">
          <CardHeader title="Output width" subtitle="Processed MT by finished width (mm)" icon={BarChart3} />
          <ChartBox height={Math.max(200, data.mix.output_width.length * 34 + 30)} empty={!data.mix.output_width.length}>
            <BarChart data={data.mix.output_width} layout="vertical" margin={{ left: 4, right: 16 }}>
              <CartesianGrid horizontal={false} stroke="#eef2f7" />
              <XAxis type="number" {...AXIS} />
              <YAxis type="category" dataKey="name" width={76} {...AXIS} tick={{ fontSize: 11, fill: '#475569' }} />
              <Tooltip content={<ChartTooltip labelFormatter={(l) => `${l} mm`} />} cursor={{ fill: '#f8fafc' }} />
              <Bar dataKey="qty" name="Processed" fill="#14b8a6" radius={[0, 4, 4, 0]} maxBarSize={18} />
            </BarChart>
          </ChartBox>
        </Card>
      </div>

      {/* turnaround */}
      <h2 className="mt-8 mb-3 text-sm font-semibold tracking-wide text-slate-500 uppercase">Speed &amp; quality</h2>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="Turnaround distribution" subtitle={`Receipt → first plan (${int(t.recv_to_plan.n)} coils) and processing → dispatch (${int(t.proc_to_disp.n)} FG rows)`} icon={Timer} />
          <div className="grid grid-cols-3 gap-4 border-b border-slate-100 px-5 py-3">
            <Stat label="Plan median / p90" value={t.recv_to_plan.median !== null ? `${t.recv_to_plan.median} / ${t.recv_to_plan.p90} d` : '—'} />
            <Stat label="Dispatch median / p90" value={t.proc_to_disp.median !== null ? `${t.proc_to_disp.median} / ${t.proc_to_disp.p90} d` : '—'} />
            <Stat label="Recent lots to plan" value={t.recv_to_plan_recent !== null ? `${t.recv_to_plan_recent} d` : '—'} sub={`last ${w.days} days, median`} />
          </div>
          <ChartBox height={220}>
            <BarChart data={tatDist} margin={{ left: -12, right: 8 }}>
              {GRID}
              <XAxis dataKey="bucket" {...AXIS} />
              <YAxis allowDecimals={false} {...AXIS} />
              <Tooltip content={<CountTooltip />} cursor={{ fill: '#f8fafc' }} />
              <RLegend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11 }} />
              <Bar dataKey="plan" name="Receipt → plan (coils)" fill="#6366f1" radius={[3, 3, 0, 0]} maxBarSize={22} />
              <Bar dataKey="disp" name="Process → dispatch (rows)" fill="#10b981" radius={[3, 3, 0, 0]} maxBarSize={22} />
            </BarChart>
          </ChartBox>
        </Card>
        <Card>
          <CardHeader title="Turnaround trend" subtitle="Monthly median days, last 12 months" icon={Gauge} />
          <ChartBox height={290} empty={!t.trend.some((x) => x.recv_to_plan !== null || x.proc_to_disp !== null)}>
            <ComposedChart data={t.trend} margin={{ left: -12, right: 12 }}>
              {GRID}
              <XAxis dataKey="month" tickFormatter={monthLabel} {...AXIS} />
              <YAxis {...AXIS} />
              <Tooltip content={<CountTooltip labelFormatter={monthLabel} unit=" d" />} />
              <RLegend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11 }} />
              <Line dataKey="recv_to_plan" name="Receipt → plan" stroke="#6366f1" strokeWidth={2} dot={{ r: 3 }} connectNulls type="linear" />
              <Line dataKey="proc_to_disp" name="Process → dispatch" stroke="#10b981" strokeWidth={2} dot={{ r: 3 }} connectNulls type="linear" />
            </ComposedChart>
          </ChartBox>
        </Card>
        <Card>
          <CardHeader title="Yield & scrap" subtitle={`By month of coil closure, ${rangeLabel}`} icon={Percent} />
          <ChartBox height={250} empty={!yieldData.length}>
            <ComposedChart data={monthly} margin={{ left: -12, right: 0 }}>
              {GRID}
              <XAxis dataKey="month" tickFormatter={monthLabel} {...AXIS} />
              <YAxis yAxisId="l" {...AXIS} />
              <YAxis yAxisId="r" orientation="right" domain={[Math.floor(yieldMin), 100]} {...AXIS} tickFormatter={(v) => `${v}%`} />
              <Tooltip content={<CountTooltip labelFormatter={monthLabel} />} />
              <RLegend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11 }} />
              <Bar yAxisId="l" dataKey="scrap" name="Scrap (MT)" fill="#fecdd3" radius={[3, 3, 0, 0]} maxBarSize={20} />
              <Line yAxisId="r" dataKey="yield_pct" name="Yield" unit="%" stroke={STOCK_COLORS.scrap} strokeWidth={2} dot={{ r: 2.5 }} connectNulls type="linear" />
            </ComposedChart>
          </ChartBox>
        </Card>
        <Card>
          <CardHeader title="Dispatch pattern" subtitle={`${int(data.dispatch.invoices)} invoices · avg ${mt(data.dispatch.avg_invoice, 2)} MT · largest ${mt(data.dispatch.max_invoice, 2)} MT`} icon={Truck} />
          <ChartBox height={250} empty={!data.dispatch.invoices}>
            <BarChart data={data.dispatch.weekday} margin={{ left: -12, right: 8 }}>
              {GRID}
              <XAxis dataKey="day" {...AXIS} />
              <YAxis allowDecimals={false} {...AXIS} />
              <Tooltip content={<CountTooltip />} cursor={{ fill: '#f8fafc' }} />
              <Bar dataKey="count" name="Invoices" radius={[4, 4, 0, 0]} maxBarSize={40}>
                {data.dispatch.weekday.map((d) => <Cell key={d.day} fill={d.count === Math.max(...data.dispatch.weekday.map((x) => x.count)) ? '#0ea5e9' : '#bae6fd'} />)}
              </Bar>
            </BarChart>
          </ChartBox>
        </Card>
      </div>

      {/* share + exceptions */}
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="Share of Navnidhi inward" subtitle={`Material received from each customer, last 12 months (${mt(data.share.total_12m, 0)} MT total)`} icon={Users} />
          <ChartBox height={Math.max(200, data.share.by_customer.length * 30 + 30)} empty={!data.share.by_customer.length}>
            <BarChart data={data.share.by_customer} layout="vertical" margin={{ left: 8, right: 16 }}>
              <CartesianGrid horizontal={false} stroke="#eef2f7" />
              <XAxis type="number" {...AXIS} />
              <YAxis type="category" dataKey="code" width={78} {...AXIS} tick={{ fontSize: 11, fill: '#475569' }} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: '#f8fafc' }} />
              <Bar dataKey="qty" name="Received" radius={[0, 4, 4, 0]} maxBarSize={18}>
                {data.share.by_customer.map((d) => <Cell key={d.code} fill={d.me ? '#1d4f88' : '#cbd5e1'} />)}
              </Bar>
            </BarChart>
          </ChartBox>
        </Card>
        <Card>
          <CardHeader title="Exceptions summary" subtitle={`${int(data.issues.total)} open reconciliation exceptions for this customer`} icon={AlertTriangle}
            action={<Link to={`/customers/${encodeURIComponent(code)}`} className="text-xs font-medium text-brand-600 hover:underline">Review on dashboard</Link>} />
          <div className="grid grid-cols-3 gap-4 border-b border-slate-100 px-5 py-4">
            {Object.entries(data.issues.by_severity).map(([s, n]) => (
              <div key={s}>
                <Badge tone={SEV_TONE[s]} dot>{s[0].toUpperCase() + s.slice(1)}</Badge>
                <div className="tabular mt-1.5 text-xl font-semibold text-slate-900">{int(n)}</div>
              </div>
            ))}
          </div>
          <ul className="divide-y divide-slate-100">
            {data.issues.top.map((x) => (
              <li key={x.code} className="flex items-center justify-between gap-3 px-5 py-2.5 text-sm">
                <span className="flex min-w-0 items-center gap-2">
                  <Badge tone={SEV_TONE[x.severity]}>{x.severity}</Badge>
                  <span className="truncate text-slate-700">{x.title}</span>
                </span>
                <span className="tabular font-semibold text-slate-800">{int(x.count)}</span>
              </li>
            ))}
            {!data.issues.top.length && <li className="flex items-center gap-2 px-5 py-8 text-sm text-emerald-700"><CheckCircle2 size={16} /> No exceptions. The files reconcile.</li>}
          </ul>
        </Card>
      </div>

      <p className="mt-6 text-center text-[11px] text-slate-400">
        Source: {data.customer.file} and the job-work processing file. Dispatch volumes come from the FG register; volumes exclude cancelled / re-planned lines.
      </p>
    </>
  )
}
