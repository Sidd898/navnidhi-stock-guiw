import { CalendarCheck, Cog, Factory, FileSpreadsheet, Layers, ListChecks, PackageCheck } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import DataTable from '../components/DataTable'
import { Badge, Card, CardHeader, EmptyState, KpiCard, PageHeader, Spinner, Tabs } from '../components/ui'
import { api } from '../lib/api'
import { STOCK_COLORS, dmy, int, longDate, monthLabel, mt } from '../lib/format'
import { useSnapshotData } from '../lib/snapshot'
import { WipTable } from './CustomerDetail'
import { ChartTooltip } from './Overview'

export default function Processing() {
  const { data, loading, error } = useSnapshotData(api.processing)
  const [tab, setTab] = useState('customers')

  if (loading && !data) return <Spinner />
  if (error)
    return (
      <Card>
        <EmptyState icon={Factory} title="No processing file for this snapshot" message={error.message}
          action={<Link to="/uploads" className="text-sm font-medium text-brand-600 hover:underline">Upload processing file</Link>} />
      </Card>
    )
  if (!data) return null

  return (
    <>
      <PageHeader eyebrow="Processing" title="Job-work processing register"
        subtitle={<span className="inline-flex items-center gap-1.5"><FileSpreadsheet size={14} /> {data.file} · {int(data.total_lines)} plan lines · {dmy(data.stats?.first_date)} – {dmy(data.stats?.last_date)}</span>}
        actions={<Link to="/work-orders" className="inline-flex h-9 items-center gap-2 rounded-lg bg-brand-900 px-3.5 text-sm font-medium text-white shadow-sm transition hover:bg-brand-800"><Cog size={15} /> Processing Entry — upload work order</Link>} />
      <div className="stagger grid grid-cols-2 gap-4 xl:grid-cols-4">
        <KpiCard label="WIP on floor" value={mt(data.wip)} icon={Factory} color={STOCK_COLORS.wip} sub={`${int(data.wip_lines)} lines · ${int(data.wip_coils)} coils`} />
        <KpiCard label="Processed, not dispatched" value={mt(data.pending)} icon={PackageCheck} color={STOCK_COLORS.fg} sub="WIP = 0 and blank dispatched qty" />
        <KpiCard label="Planned on snapshot date" value={mt(data.today_planned)} icon={CalendarCheck} color="#1d4f88" sub={`${int(data.today_lines)} lines`} />
        <KpiCard label="Customers in register" unit="" value={int(data.by_customer.filter((c) => c.lines).length)} icon={Layers} color="#6366f1"
          sub={`${int(data.by_customer.filter((c) => !c.has_file).length)} without stock file`} />
      </div>

      <Card className="mt-6">
        <CardHeader title="Planned throughput" subtitle="Planned quantity by plan date, last 12 months (MT)" icon={ListChecks} />
        <div className="h-[240px] px-2 py-4">
          <ResponsiveContainer>
            <AreaChart data={data.trend} margin={{ left: 0, right: 16 }}>
              <defs>
                <linearGradient id="gp" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#1d4f88" stopOpacity={0.25} />
                  <stop offset="100%" stopColor="#1d4f88" stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid vertical={false} stroke="#eef2f7" />
              <XAxis dataKey="month" tickFormatter={monthLabel} tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
              <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
              <Tooltip content={<ChartTooltip labelFormatter={monthLabel} />} />
              <Area dataKey="planned" name="Planned" stroke="#1d4f88" strokeWidth={2} fill="url(#gp)" />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </Card>

      <Card className="mt-6">
        <div className="px-4 pt-2">
          <Tabs value={tab} onChange={setTab} tabs={[
            { id: 'customers', label: 'By customer', count: data.by_customer.filter((c) => c.lines).length },
            { id: 'wip', label: 'WIP lines', count: data.wip_list.length },
            { id: 'recent', label: 'Latest plans', count: data.recent.length },
          ]} />
        </div>
        {tab === 'customers' && (
          <DataTable
            columns={[
              {
                key: 'name', header: 'Customer',
                render: (r) => (
                  <span className="inline-flex items-center gap-2">
                    {r.has_file ? <Link to={`/customers/${encodeURIComponent(r.code)}`} className="font-medium text-slate-900 hover:text-brand-600">{r.name}</Link> : <span className="font-medium text-slate-700">{r.name}</span>}
                    {!r.has_file && <Badge tone="warning">no stock file</Badge>}
                  </span>
                ),
              },
              { key: 'lines', header: 'Plan lines', align: 'right', render: (r) => int(r.lines) },
              { key: 'planned', header: 'Planned', align: 'right', render: (r) => mt(r.planned, 1) },
              { key: 'wip', header: 'WIP', align: 'right', render: (r) => (r.wip ? <span className="font-semibold text-amber-600">{mt(r.wip)}</span> : <span className="text-slate-300">–</span>) },
              { key: 'wip_lines', header: 'WIP lines', align: 'right' },
              { key: 'pending', header: 'Undispatched', align: 'right', render: (r) => mt(r.pending) },
              { key: 'pending_lines', header: 'Undisp. lines', align: 'right' },
              { key: 'disp', header: 'Dispatched', align: 'right', render: (r) => mt(r.disp, 1) },
              { key: 'today_planned', header: 'Planned today', align: 'right', render: (r) => (r.today_planned ? mt(r.today_planned) : <span className="text-slate-300">–</span>) },
              { key: 'last_plan', header: 'Last plan', align: 'right', render: (r) => dmy(r.last_plan) },
            ]}
            rows={data.by_customer.filter((c) => c.lines).map((c) => ({ ...c, id: c.code }))}
            searchKeys={['name']}
            initialSort={{ key: 'wip', dir: 'desc' }}
          />
        )}
        {tab === 'wip' && <WipTable rows={data.wip_list} showCustomer />}
        {tab === 'recent' && <WipTable rows={data.recent} showCustomer />}
      </Card>
      <p className="mt-4 text-xs text-slate-400">Snapshot {longDate(data.stats?.last_date)} · processing lines are linked to customer coils by Navnidhi coil number, with customer name as fallback.</p>
    </>
  )
}
