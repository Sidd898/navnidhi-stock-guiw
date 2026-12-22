import clsx from 'clsx'
import { AlarmClock, ArrowRight, CalendarClock, PackageCheck, Percent, Store, TrendingUp, UserPlus, Users, Warehouse } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ComposedChart, Legend as RLegend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import DataTable from '../components/DataTable'
import { CoilLabel } from '../components/CoilSearchBox'
import { Badge, Button, Card, CardHeader, EmptyState, KpiCard, PageHeader, ProgressBar, Segmented, Spinner } from '../components/ui'
import { api, coilHref } from '../lib/api'
import { STOCK_COLORS, dmy, int, longDate, monthLabel, mt, pct } from '../lib/format'
import { useSnapshotData } from '../lib/snapshot'
import { ChartTooltip } from './Overview'

export const PARTY_STATUS = {
  holding: { label: 'Holding stock', tone: 'open', color: '#1d4f88' },
  recent: { label: 'Recently active', tone: 'match', color: '#10b981' },
  dormant: { label: 'Dormant', tone: 'closed', color: '#cbd5e1' },
}
export const FREQUENCY = {
  'one-time': { label: 'One-time', color: '#f59e0b' },
  occasional: { label: 'Occasional', color: '#0ea5e9' },
  regular: { label: 'Regular', color: '#6366f1' },
}
export const partyHref = (name) => `/market/${encodeURIComponent(name)}`

export const ageTone = (age, limit = 60) => (age === null || age === undefined ? 'text-slate-400' : age > limit * 3 ? 'text-red-600 font-semibold' : age > limit ? 'text-amber-600 font-semibold' : 'text-slate-700')

export const idleText = (d) => (d === null || d === undefined ? '—' : d === 0 ? 'today' : d < 31 ? `${d} d ago` : d < 365 ? `${Math.round(d / 30)} mo ago` : `${(d / 365).toFixed(1)} yr ago`)

export default function Market() {
  const nav = useNavigate()
  const { data, loading, error } = useSnapshotData(api.market)
  const [status, setStatus] = useState('all')
  const [freq, setFreq] = useState('all')

  const parties = useMemo(() => {
    if (!data) return []
    return data.parties
      .filter((p) => (status === 'all' || p.status === status) && (freq === 'all' || p.frequency === freq))
      .map((p) => ({ ...p, id: p.name }))
  }, [data, status, freq])

  if (loading && !data) return <Spinner />
  if (error)
    return (
      <Card>
        <EmptyState icon={Store} title="No market job-work file in this snapshot" message={error.message}
          action={<Link to="/uploads" className="text-sm font-medium text-brand-600 hover:underline">Upload NAVNIDHI MARKET JOB WORK STOCK file</Link>} />
      </Card>
    )
  if (!data) return null
  const s = data.summary
  const top = data.open_coils[0]
  const holders = data.parties.filter((p) => p.status === 'holding')

  return (
    <>
      <PageHeader
        eyebrow="Market job work"
        title="Navnidhi Market Job Work"
        subtitle={`Occasional and walk-in job-work parties · ${data.file} · snapshot ${longDate(data.date)}`}
        actions={<Button variant="secondary" as={Link} to={`/customers/${encodeURIComponent(data.code)}`}>Ledger reconciliation <ArrowRight size={14} /></Button>}
      />

      {/* KPI row */}
      <div className="stagger grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        <KpiCard label="Parties served" unit="" value={int(s.parties)} icon={Users} color="#1d4f88"
          sub={<>{s.one_time} one-time · {s.regular} regular</>} />
        <KpiCard label="New parties" unit="" value={int(s.new_90d)} icon={UserPlus} color="#10b981" sub={`First inward in last ${data.recent_days} days`} />
        <KpiCard label="Stock in hand" value={mt(s.stock)} icon={Warehouse} color={STOCK_COLORS.rm}
          sub={`${s.holding} parties · ${s.open_coils} open coils`} />
        <KpiCard label={`Aged > ${data.aging_days} days`} value={mt(s.aged_stock)} icon={AlarmClock} color="#dc2626"
          sub={`${s.aged_coils} coils not moving`} />
        <KpiCard label="FG pending dispatch" value={mt(s.fg)} icon={PackageCheck} color={STOCK_COLORS.fg}
          sub={`FG sheet: ${mt(s.fg_sheet_pending)}`} />
        <KpiCard label="Received · 12 mo" value={mt(s.received_12m, 1)} icon={TrendingUp} color="#0ea5e9"
          sub={<span className="inline-flex items-center gap-1"><Percent size={11} /> Yield {pct(100 - (s.scrap_pct ?? 0), 2)}</span>} />
      </div>

      {top && (top.age ?? 0) > data.aging_days && (
        <div className="mt-6 flex flex-wrap items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <AlarmClock size={16} className="shrink-0 text-amber-600" />
          <span>
            <b>{s.aged_coils} coils ({mt(s.aged_stock)} MT)</b> from market parties have been lying for more than {data.aging_days} days.
            {' '}Largest holder: <Link to={partyHref(holders[0].name)} className="font-semibold underline">{holders[0].name}</Link> — {mt(holders[0].stock)} MT, oldest {holders[0].oldest_open_age} days.
          </span>
        </div>
      )}

      {/* party mix + monthly */}
      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card>
          <CardHeader title="Party mix" subtitle={`${s.parties} parties in the market ledger`} icon={Users} />
          <div className="space-y-6 px-5 py-5">
            <MixBar title="Activity" items={Object.entries(PARTY_STATUS).map(([k, v]) => ({ key: k, label: v.label, color: v.color, value: s[k] }))}
              onPick={(k) => { setStatus(k); setFreq('all') }} />
            <MixBar title="How often they come" items={Object.entries(FREQUENCY).map(([k, v]) => ({ key: k, label: v.label, color: v.color, value: s[k.replace('-', '_')] }))}
              onPick={(k) => { setFreq(k); setStatus('all') }} />
            <p className="text-[11px] leading-relaxed text-slate-400">
              One-time = a single inward lot · Occasional = 2–3 lots · Regular = 4+ lots. Dormant = no stock and no receipt, plan or dispatch in the last {data.recent_days} days.
            </p>
          </div>
        </Card>
        <Card className="xl:col-span-2">
          <CardHeader title="Monthly market activity" subtitle="Inward vs FG dispatch (MT) and number of parties sending material" icon={CalendarClock} />
          <div className="h-[290px] px-2 py-4">
            <ResponsiveContainer>
              <ComposedChart data={data.monthly} margin={{ left: 0, right: 8 }}>
                <CartesianGrid vertical={false} stroke="#eef2f7" />
                <XAxis dataKey="month" tickFormatter={monthLabel} tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                <YAxis yAxisId="mt" tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                <YAxis yAxisId="n" orientation="right" allowDecimals={false} tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                <Tooltip content={<ChartTooltip labelFormatter={monthLabel} />} />
                <RLegend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11 }} />
                <Bar yAxisId="mt" dataKey="received" name="Received MT" fill="#c7d7ee" radius={[3, 3, 0, 0]} maxBarSize={22} />
                <Bar yAxisId="mt" dataKey="dispatched" name="Dispatched MT" fill={STOCK_COLORS.disp} radius={[3, 3, 0, 0]} maxBarSize={22} />
                <Line yAxisId="n" dataKey="parties" name="Active parties" stroke="#1d4f88" strokeWidth={2} dot={{ r: 3 }} />
                <Line yAxisId="n" dataKey="new" name="New parties" stroke="#10b981" strokeWidth={2} strokeDasharray="4 3" dot={{ r: 3 }} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </Card>
      </div>

      {/* stock lying + concentration */}
      <div className="mt-6 grid gap-6 xl:grid-cols-3">
        <Card className="min-w-0 xl:col-span-2">
          <CardHeader title="Material lying with us" subtitle="Open market coils, oldest first — follow up for processing or return" icon={Warehouse} />
          <DataTable
            dense
            columns={[
              { key: 'party', header: 'Party', render: (r) => <Link to={partyHref(r.party)} onClick={(e) => e.stopPropagation()} className="font-medium text-slate-900 hover:text-brand-600">{r.party}</Link> },
              { key: 'display', header: 'Coil', render: (r) => <div className="flex max-w-[260px]"><CoilLabel r={r} /></div> },
              { key: 'recv_date', header: 'Received', render: (r) => dmy(r.recv_date) },
              { key: 'age', header: 'Age', align: 'right', render: (r) => <span className={ageTone(r.age, data.aging_days)}>{r.age ?? '—'} d</span> },
              {
                key: 'stock', header: 'Stock (MT)', align: 'right',
                render: (r) => (
                  <span className="inline-flex items-center gap-2">
                    {[['RM', r.rm, STOCK_COLORS.rm], ['WIP', r.wip, STOCK_COLORS.wip], ['FG', r.fg, STOCK_COLORS.fg]].filter(([, v]) => v > 0.0005).map(([l, , c]) => (
                      <span key={l} className="rounded px-1 text-[10px] font-semibold" style={{ background: `${c}1a`, color: c }}>{l}</span>
                    ))}
                    <span className="font-semibold">{mt(r.stock)}</span>
                  </span>
                ),
              },
            ]}
            rows={data.open_coils}
            rowKey={(r) => r.key}
            onRowClick={(r) => nav(coilHref(r.key))}
            initialSort={{ key: 'age', dir: 'desc' }}
            pageSize={10}
            empty="No market material in stock"
          />
        </Card>
        <Card>
          <CardHeader title="Top parties · 12 months" subtitle={`Share of ${mt(s.received_12m, 1)} MT received`} icon={TrendingUp} />
          <div className="h-[330px] px-2 py-3">
            <ResponsiveContainer>
              <BarChart data={data.concentration.filter((x) => x.name !== 'Others')} layout="vertical" margin={{ left: 8, right: 24 }}>
                <CartesianGrid horizontal={false} stroke="#eef2f7" />
                <XAxis type="number" tick={{ fontSize: 10, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                <YAxis type="category" dataKey="name" width={118} tick={{ fontSize: 10, fill: '#475569' }} axisLine={false} tickLine={false}
                  tickFormatter={(v) => (v.length > 18 ? `${v.slice(0, 17)}…` : v)} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: '#f1f5f9' }} />
                <Bar dataKey="received" name="Received MT" fill="#1d4f88" radius={[0, 3, 3, 0]} maxBarSize={16}
                  onClick={(d) => nav(partyHref(d.name))} className="cursor-pointer" />
              </BarChart>
            </ResponsiveContainer>
          </div>
          {data.concentration.some((x) => x.name === 'Others') && (
            <div className="border-t border-slate-100 px-5 py-3 text-xs text-slate-500">
              Other parties together: <b className="tabular text-slate-800">{mt(data.concentration.find((x) => x.name === 'Others').received, 1)} MT</b>
              {' '}({pct((data.concentration.find((x) => x.name === 'Others').received / s.received_12m) * 100, 0)}) — the market is spread across many small parties.
            </div>
          )}
        </Card>
      </div>

      {/* party directory */}
      <Card className="mt-6">
        <CardHeader title="Party directory" subtitle="Every market party with their history, stock and last activity. Click a party for full detail." icon={Store} />
        <DataTable
          columns={[
            {
              key: 'name', header: 'Party',
              render: (r) => (
                <div className="min-w-[180px]">
                  <div className="font-medium text-slate-900">{r.name}</div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1">
                    {r.series.filter((x) => x !== 'N').map((x) => <span key={x} className="rounded bg-slate-100 px-1 text-[10px] font-semibold text-slate-500">{x}-</span>)}
                    {r.aliases.length > 0 && <span className="truncate text-[10px] text-slate-400" title={r.aliases.join(', ')}>aka {r.aliases[0]}</span>}
                  </div>
                </div>
              ),
            },
            { key: 'status', header: 'Status', sortValue: (r) => ['holding', 'recent', 'dormant'].indexOf(r.status), render: (r) => <Badge tone={PARTY_STATUS[r.status].tone} dot>{PARTY_STATUS[r.status].label}</Badge> },
            {
              key: 'frequency', header: 'Visits', sortValue: (r) => r.lots,
              render: (r) => (
                <div className="text-xs">
                  <div className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: FREQUENCY[r.frequency].color }} />{FREQUENCY[r.frequency].label}<span className="text-slate-400">· {r.lots} lot{r.lots === 1 ? '' : 's'}</span></div>
                  <div className="text-[11px] text-slate-400">since {dmy(r.first_inward)}</div>
                </div>
              ),
            },
            { key: 'coils', header: 'Coils', align: 'right', render: (r) => <span>{r.open_coils > 0 && <b className="text-brand-700">{r.open_coils}</b>}{r.open_coils > 0 && <span className="text-slate-300"> / </span>}{r.coils}</span> },
            { key: 'last_activity', header: 'Last activity', render: (r) => <div><div>{dmy(r.last_activity)}</div><div className="text-[11px] text-slate-400">{idleText(r.idle_days)}</div></div> },
            { key: 'received', header: 'Received / disp.', align: 'right', render: (r) => <div><div className="font-medium">{mt(r.received)}</div><div className="text-[11px] text-slate-400">{mt(r.disp)}</div></div> },
            {
              key: 'stock', header: 'Stock', align: 'right',
              render: (r) => (r.stock > 0.0005 ? (
                <div className="w-28 text-right">
                  <div className="font-semibold text-slate-900">{mt(r.stock)}</div>
                  <ProgressBar height={4} segments={[{ label: 'RM', value: r.rm, color: STOCK_COLORS.rm }, { label: 'WIP', value: r.wip, color: STOCK_COLORS.wip }, { label: 'FG', value: r.fg, color: STOCK_COLORS.fg }]} />
                </div>
              ) : <span className="text-slate-300">–</span>),
            },
            { key: 'oldest_open_age', header: 'Oldest', align: 'right', render: (r) => (r.oldest_open_age !== null ? <span className={ageTone(r.oldest_open_age, data.aging_days)}>{r.oldest_open_age} d</span> : <span className="text-slate-300">–</span>) },
            {
              key: 'issues', header: 'Flags', align: 'right', sortValue: (r) => r.issues.critical * 1000 + r.issues.warning,
              render: (r) => (
                <span className="inline-flex gap-1">
                  {r.issues.critical > 0 && <Badge tone="critical">{r.issues.critical}</Badge>}
                  {r.issues.warning > 0 && <Badge tone="warning">{r.issues.warning}</Badge>}
                  {!r.issues.critical && !r.issues.warning && <span className="text-slate-300">–</span>}
                </span>
              ),
            },
          ]}
          rows={parties}
          searchKeys={['name', 'aliases', 'series']}
          searchPlaceholder="Search party…"
          onRowClick={(r) => nav(partyHref(r.name))}
          initialSort={{ key: 'status', dir: 'asc' }}
          toolbar={
            <>
              <Segmented value={status} onChange={setStatus} options={[{ id: 'all', label: 'All' }, { id: 'holding', label: 'Holding stock' }, { id: 'recent', label: 'Recent' }, { id: 'dormant', label: 'Dormant' }]} />
              <select value={freq} onChange={(e) => setFreq(e.target.value)} className="h-8 rounded-lg border border-slate-200 bg-white px-2 text-xs text-slate-700 outline-none focus:border-brand-500">
                <option value="all">Any frequency</option>
                {Object.entries(FREQUENCY).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              </select>
            </>
          }
          footer={
            <tr className="bg-slate-50 font-semibold">
              <td className="px-3 py-2.5 text-slate-700" colSpan={5}>{parties.length} parties</td>
              <td className="tabular px-3 py-2.5 text-right">{mt(parties.reduce((a, p) => a + p.received, 0))}<div className="text-[11px] font-normal text-slate-400">{mt(parties.reduce((a, p) => a + p.disp, 0))}</div></td>
              <td className="tabular px-3 py-2.5 text-right">{mt(parties.reduce((a, p) => a + p.stock, 0))}</td>
              <td colSpan={2} />
            </tr>
          }
        />
      </Card>
    </>
  )
}

function MixBar({ title, items, onPick }) {
  const total = items.reduce((a, b) => a + b.value, 0)
  return (
    <div>
      <div className="mb-2 flex items-baseline justify-between">
        <div className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{title}</div>
        <div className="text-xs text-slate-400">{total}</div>
      </div>
      <ProgressBar height={10} segments={items} />
      <div className="mt-3 grid grid-cols-3 gap-2">
        {items.map((i) => (
          <button key={i.key} onClick={() => onPick(i.key)} className="rounded-lg border border-slate-100 px-2.5 py-2 text-left transition hover:border-brand-200 hover:bg-brand-50/40">
            <div className="flex items-center gap-1.5 text-[11px] text-slate-500"><span className="h-2 w-2 rounded-full" style={{ background: i.color }} />{i.label}</div>
            <div className="tabular mt-0.5 text-lg font-semibold text-slate-900">{i.value}</div>
          </button>
        ))}
      </div>
    </div>
  )
}

const Q = ({ v, c }) => (v > 0.0005 ? <span className={clsx('font-medium')} style={{ color: c }}>{mt(v)}</span> : <span className="text-slate-300">–</span>)
export { Q }
