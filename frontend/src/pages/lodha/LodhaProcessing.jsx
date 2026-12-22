import clsx from 'clsx'
import { Download, Factory } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import DataTable from '../../components/DataTable'
import { BarList, NoLodhaData, SearchInput, Select, Stat } from '../../components/lodha/parts'
import { Button, Card, CardHeader, EmptyState, PageHeader, Segmented, Spinner } from '../../components/ui'
import { dmy, int, longDate, mt } from '../../lib/format'
import { lodhaApi } from '../../lib/lodha'
import { useLodha, useLodhaData } from '../../lib/lodhaCtx'
import { coilLink, useFilters } from './LodhaRm'

export default function LodhaProcessing() {
  const { hasData, status, date } = useLodha()
  const nav = useNavigate()
  const { f, set, clear, active } = useFilters(['wip', 'q', 'loc', 'process', 'date_from', 'date_to'], { wip: '1' })
  const params = { wip: f.wip === '1', q: f.q, loc: f.loc, process: f.process, date_from: f.date_from, date_to: f.date_to, limit: 20000 }
  const { data, loading, error } = useLodhaData((d) => lodhaApi.processing(d, params), [JSON.stringify(params)])
  if (status && !hasData) return <NoLodhaData />
  if (data && !data.has_file) {
    return <div className="pt-8"><EmptyState icon={Factory} title="No processing file" message="Upload the LLP PROCESSING workbook to see work orders and WIP." /></div>
  }

  const cols = [
    { key: 'date', header: 'Date', render: (r) => <span className="whitespace-nowrap">{dmy(r.date)}</span> },
    { key: 'wo', header: 'W/O no', render: (r) => <span className="text-xs whitespace-nowrap">{r.wo}</span> },
    { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium whitespace-nowrap text-slate-800">{r.coil}</span> },
    { key: 'grade', header: 'Grade' },
    { key: 'thick', header: 'Size', sortValue: (r) => r.thick, render: (r) => <span className="text-xs whitespace-nowrap text-slate-600">{r.thick} × {r.width}{r.length ? ` × ${r.length}` : ''}</span> },
    { key: 'slits', header: 'Slits', align: 'right', render: (r) => (r.slits ? int(r.slits) : '—') },
    { key: 'process', header: 'Process', render: (r) => <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">{r.process}</span> },
    { key: 'customer', header: 'Customer', render: (r) => <span className="text-xs whitespace-nowrap">{r.customer}</span> },
    { key: 'loc', header: 'Location', render: (r) => <span className="text-xs">{r.loc}</span> },
    { key: 'net', header: 'Coil net', align: 'right', render: (r) => mt(r.net) },
    { key: 'planned', header: 'Planned', align: 'right', render: (r) => mt(r.planned) },
    { key: 'wip', header: 'WIP', align: 'right', render: (r) => <span className={clsx('font-semibold', r.wip > 0.0005 ? 'text-amber-600' : 'text-slate-300')}>{mt(r.wip)}</span> },
    { key: 'dispatched', header: 'Dispatched', align: 'right', render: (r) => mt(r.dispatched) },
    { key: 'remark', header: 'Remark', render: (r) => <span className="block max-w-[180px] truncate text-xs text-slate-500" title={r.remark}>{r.remark}</span> },
  ]

  return (
    <div>
      <PageHeader eyebrow="Lodha stock" title="Processing & WIP"
        subtitle="Work orders from the LLP PROCESSING file — what was planned on each coil, what is still in process (WIP) and what has been dispatched."
        actions={<Button variant="secondary" as="a" href={lodhaApi.exportUrl(date, 'processing', { ...params, limit: undefined })}><Download size={15} /> Export to Excel</Button>} />

      {data && (
        <div className="mb-6 grid gap-6 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <CardHeader icon={Factory} title="Planned per day" subtitle={`Last 30 days up to ${longDate(data.date)} — click a day to list it`} />
            <div className="h-52 px-2 pt-3 pb-2">
              <ResponsiveContainer>
                <BarChart data={data.daily} margin={{ left: 0, right: 12 }}>
                  <CartesianGrid vertical={false} stroke="#eef2f7" />
                  <XAxis dataKey="date" tickFormatter={(d) => d.slice(8)} tick={{ fontSize: 10, fill: '#64748b' }} axisLine={false} tickLine={false} interval={1} />
                  <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} width={40} />
                  <Tooltip formatter={(v) => [`${mt(v)} MT`, 'Planned']} labelFormatter={(d) => longDate(d)} cursor={{ fill: '#f8fafc' }} />
                  <Bar dataKey="planned" fill="#f59e0b" radius={[3, 3, 0, 0]} className="cursor-pointer"
                    onClick={(d) => set({ wip: '0', date_from: d.date, date_to: d.date })} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>
          <Card>
            <CardHeader title="WIP by location" subtitle="Still in process, all work orders" />
            <div className="p-5"><BarList items={data.wip_by_loc} color="#f59e0b" onPick={(i) => set('loc', i.name)} /></div>
          </Card>
        </div>
      )}

      {data && (
        <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Stat label="Lines" value={int(data.total.count)} unit="" />
          <Stat label="Work orders" value={int(data.total.wos)} unit="" />
          <Stat label="Coils" value={int(data.total.coils)} unit="" />
          <Stat label="Planned" value={mt(data.total.planned)} />
          <Stat label="WIP" value={mt(data.total.wip)} tone="text-amber-600" />
          <Stat label="Dispatched" value={mt(data.total.dispatched)} tone="text-emerald-700" />
        </div>
      )}

      <Card className={clsx(loading && data && 'opacity-70')}>
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 p-3">
          <Segmented value={f.wip} onChange={(v) => set('wip', v)} options={[{ id: '1', label: 'With WIP' }, { id: '0', label: 'All lines' }]} />
          <SearchInput value={f.q} onChange={(v) => set('q', v)} placeholder="Coil, W/O, customer…" className="w-56" />
          <Select value={f.loc} onChange={(v) => set('loc', v)} placeholder="All locations" options={data?.locations || []} />
          <Select value={f.process} onChange={(v) => set('process', v)} placeholder="All processes" options={data?.processes || []} />
          <div className="flex items-center gap-1 text-xs text-slate-500">
            <input type="date" value={f.date_from} onChange={(e) => set('date_from', e.target.value)} className="h-9 rounded-lg px-2 text-sm ring-1 ring-slate-200 outline-none ring-inset" />
            –<input type="date" value={f.date_to} onChange={(e) => set('date_to', e.target.value)} className="h-9 rounded-lg px-2 text-sm ring-1 ring-slate-200 outline-none ring-inset" />
          </div>
          {active > 0 && <button onClick={clear} className="ml-auto text-xs font-semibold text-slate-500 hover:text-slate-800">Clear filters ({active})</button>}
        </div>
        {error ? <div className="p-8 text-center text-sm text-red-600">{error}</div>
          : !data ? <Spinner />
            : <DataTable columns={cols} rows={data.rows} dense pageSize={50} maxHeight="calc(100vh - 330px)" rowKey={(r) => r.id}
                onRowClick={coilLink(nav)} empty="No work-order lines match these filters"
                footer={data.truncated ? <div className="px-4 py-2 text-xs text-amber-700">Showing the first {int(data.rows.length)} lines — narrow the filters or export to Excel for all.</div> : null} />}
      </Card>
    </div>
  )
}
