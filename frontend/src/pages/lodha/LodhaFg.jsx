import clsx from 'clsx'
import { Download } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import DataTable from '../../components/DataTable'
import { NoLodhaData, SearchInput, Select, Stat, ageTone } from '../../components/lodha/parts'
import { Badge, Button, Card, PageHeader, Segmented, Spinner } from '../../components/ui'
import { dmy, int, mt } from '../../lib/format'
import { BOOK_COLORS, KIND_LABEL, lodhaApi } from '../../lib/lodha'
import { useLodha, useLodhaData } from '../../lib/lodhaCtx'
import { coilLink, useFilters } from './LodhaRm'

const KIND_TONE = { stock: 'open', dispatch: 'info', transfer: 'neutral', replan: 'warning', scrap: 'critical' }

export default function LodhaFg() {
  const { hasData, status, books, date } = useLodha()
  const nav = useNavigate()
  const { f, set, clear, active } = useFilters(['status', 'q', 'customer', 'grade'], { status: 'stock' })
  const params = { books, status: f.status, q: f.q, customer: f.customer, grade: f.grade, limit: 20000 }
  const { data, loading, error } = useLodhaData((d) => lodhaApi.fg(d, params), [JSON.stringify(params)])
  if (status && !hasData) return <NoLodhaData />

  const cols = [
    { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium whitespace-nowrap text-slate-800">{r.coil}</span> },
    { key: 'book_label', header: 'Book', render: (r) => (
      <span className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap"><span className="h-2 w-2 rounded-sm" style={{ background: BOOK_COLORS[r.book] }} />{r.book_label}</span>) },
    { key: 'date', header: 'Processed', render: (r) => <span className="whitespace-nowrap">{dmy(r.date)}</span> },
    { key: 'age', header: 'Age', align: 'right', render: (r) => <span className={ageTone(r.age)}>{r.age ?? '—'}</span> },
    { key: 'grade', header: 'Grade', render: (r) => <span className="whitespace-nowrap">{r.grade}{r.finish && <span className="text-xs text-slate-400"> · {r.finish}</span>}</span> },
    { key: 'thick', header: 'Size', sortValue: (r) => r.thick, render: (r) => <span className="text-xs whitespace-nowrap text-slate-600">{r.thick} × {r.width}{r.length ? ` × ${r.length}` : ''}</span> },
    { key: 'nos', header: 'Nos', align: 'right', render: (r) => (r.nos ? int(r.nos) : '—') },
    { key: 'qty', header: 'Qty MT', align: 'right', render: (r) => <span className="font-semibold text-slate-900">{mt(r.qty)}</span> },
    { key: 'customer', header: 'Customer', render: (r) => <span className="text-xs whitespace-nowrap">{r.customer}</span> },
    { key: 'kind', header: 'Status', render: (r) => (
      <span className="flex items-center gap-1">
        <Badge tone={KIND_TONE[r.kind]}>{KIND_LABEL[r.kind] || r.kind}</Badge>
        {r.hold && <Badge tone="warning">HOLD</Badge>}
      </span>) },
    { key: 'dispatch', header: 'Dispatch / remark', render: (r) => (
      <span className="block max-w-[240px] truncate text-xs text-slate-500" title={[r.dispatch, r.remark].filter(Boolean).join(' · ')}>
        {r.dispatch_date && <b className="mr-1 font-medium text-slate-700">{dmy(r.dispatch_date)}</b>}{r.dispatch || r.remark}</span>) },
  ]

  return (
    <div>
      <PageHeader eyebrow="Lodha stock" title="FG stock — finished goods"
        subtitle="Lines on the FG sheets. A line is in stock until a dispatch / transfer is written against it."
        actions={<Button variant="secondary" as="a" href={lodhaApi.exportUrl(date, 'fg', { ...params, limit: undefined })}><Download size={15} /> Export to Excel</Button>} />
      {data && (
        <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Stat label="Lines" value={int(data.total.count)} unit="" />
          <Stat label="Quantity" value={mt(data.total.qty)} tone="text-emerald-700" />
          <Stat label="Pieces (nos)" value={int(data.total.nos)} unit="" />
          <Stat label="Coils" value={int(data.total.coils)} unit="" />
        </div>
      )}
      <Card className={clsx(loading && data && 'opacity-70')}>
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 p-3">
          <Segmented value={f.status} onChange={(v) => set('status', v)}
            options={[{ id: 'stock', label: 'In stock' }, { id: 'hold', label: 'On hold' }, { id: 'dispatch', label: 'Dispatched' }, { id: 'transfer', label: 'Transferred' }, { id: 'replan', label: 'Re-planned' }, { id: 'all', label: 'All lines' }]} />
          <SearchInput value={f.q} onChange={(v) => set('q', v)} placeholder="Coil, customer, remark…" className="w-56" />
          <Select value={f.customer} onChange={(v) => set('customer', v)} placeholder="All customers" options={data?.customers || []} testid="fg-customer" />
          <Select value={f.grade} onChange={(v) => set('grade', v)} placeholder="All grades" options={data?.grades || []} />
          {active > 0 && <button onClick={clear} className="ml-auto text-xs font-semibold text-slate-500 hover:text-slate-800">Clear filters ({active})</button>}
        </div>
        {error ? <div className="p-8 text-center text-sm text-red-600">{error}</div>
          : !data ? <Spinner />
            : <DataTable columns={cols} rows={data.rows} dense pageSize={50} maxHeight="calc(100vh - 330px)" rowKey={(r) => r.id}
                onRowClick={coilLink(nav)} empty="No FG lines match these filters"
                footer={data.truncated ? <div className="px-4 py-2 text-xs text-amber-700">Showing the first {int(data.rows.length)} lines — narrow the filters or export to Excel for all.</div> : null} />}
      </Card>
    </div>
  )
}
