import clsx from 'clsx'
import { Download, X } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import DataTable from '../../components/DataTable'
import { NoLodhaData, SearchInput, Select, Stat, ageTone } from '../../components/lodha/parts'
import { Badge, Button, Card, PageHeader, Segmented, Spinner } from '../../components/ui'
import { dmy, int, mt } from '../../lib/format'
import { BOOK_COLORS, lodhaApi } from '../../lib/lodha'
import { useLodha, useLodhaData } from '../../lib/lodhaCtx'

const KEYS = ['status', 'q', 'grade', 'make', 'aging', 'stage', 'book', 'thick_min', 'thick_max']
export function useFilters(keys, defaults = {}) {
  const [sp, setSp] = useSearchParams()
  const f = Object.fromEntries(keys.map((k) => [k, sp.get(k) ?? defaults[k] ?? '']))
  const set = (k, v) => {
    const n = new URLSearchParams(sp)
    const changes = typeof k === 'object' ? k : { [k]: v }
    Object.entries(changes).forEach(([kk, vv]) => {
      if (vv === '' || vv == null || vv === defaults[kk]) n.delete(kk)
      else n.set(kk, vv)
    })
    setSp(n, { replace: true })
  }
  const clear = () => setSp(new URLSearchParams(), { replace: true })
  const active = keys.filter((k) => f[k] !== (defaults[k] ?? '')).length
  return { f, set, clear, active }
}

export const coilLink = (nav) => (r) => nav(`/lodha/coils/${encodeURIComponent(r.coil)}`)
const n3 = (v) => (Math.abs(v || 0) < 0.0005 ? <span className="text-slate-300">—</span> : mt(v))

export default function LodhaRm() {
  const { hasData, status, books, date } = useLodha()
  const nav = useNavigate()
  const { f, set, clear, active } = useFilters(KEYS, { status: 'open' })
  const scope = f.book || books
  const params = { books: scope, status: f.status, q: f.q, grade: f.grade, make: f.make, aging: f.aging, stage: f.stage, thick_min: f.thick_min, thick_max: f.thick_max, limit: 20000 }
  const { data, loading, error } = useLodhaData((d) => lodhaApi.rm(d, params), [JSON.stringify(params)])
  if (status && !hasData) return <NoLodhaData />

  const cols = [
    { key: 'coil', header: 'Coil / batch', render: (r) => (
      <div className="min-w-[150px]"><div className="font-medium text-slate-800">{r.coil}</div>
        {r.alt && <div className="text-[11px] text-slate-400">{r.alt}</div>}</div>) },
    { key: 'book_label', header: 'Book', render: (r) => (
      <span className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap"><span className="h-2 w-2 rounded-sm" style={{ background: BOOK_COLORS[r.book] }} />{r.book_label}</span>) },
    { key: 'recv', header: 'Received', render: (r) => <span className="whitespace-nowrap">{dmy(r.recv)}</span> },
    { key: 'age', header: 'Age', align: 'right', render: (r) => <span className={ageTone(r.age)}>{r.age ?? '—'}</span> },
    { key: 'make', header: 'Make', render: (r) => <span className="text-xs">{r.make}</span> },
    { key: 'grade', header: 'Grade', render: (r) => <span className="whitespace-nowrap">{r.grade}{r.finish && <span className="text-xs text-slate-400"> · {r.finish}</span>}</span> },
    { key: 'thick', header: 'Size', sortValue: (r) => r.thick, render: (r) => <span className="text-xs whitespace-nowrap text-slate-600">{r.thick} × {r.width}{r.length && r.length !== 'COIL' ? ` × ${r.length}` : ''}</span> },
    { key: 'net', header: 'Net', align: 'right', render: (r) => mt(r.net) },
    { key: 'disp', header: 'Dispatched', align: 'right', render: (r) => n3(r.disp) },
    { key: 'rm', header: 'RM', align: 'right', render: (r) => <span className="font-medium text-[#1d4f88]">{n3(r.rm)}</span> },
    { key: 'wip', header: 'WIP', align: 'right', render: (r) => <span className="font-medium text-amber-600">{n3(r.wip)}</span> },
    { key: 'fg', header: 'FG', align: 'right', render: (r) => <span className="font-medium text-emerald-600">{n3(r.fg)}</span> },
    { key: 'open_qty', header: 'Open', align: 'right', render: (r) => <span className="font-semibold text-slate-900">{n3(r.open_qty)}</span> },
    { key: 'loc', header: 'Point', render: (r) => <span className="text-xs whitespace-nowrap">{r.loc}</span> },
    { key: 'remarks', header: 'Remarks', render: (r) => (
      <span className="block max-w-[220px] truncate text-xs text-slate-500" title={r.remarks}>
        {r.closed_mark && <Badge tone="closed" className="mr-1">closed</Badge>}{r.remarks}</span>) },
  ]

  return (
    <div>
      <PageHeader eyebrow="Lodha stock" title="RM stock — coils"
        subtitle="Every coil on the RM sheets with what is left as raw coil, in process and as finished goods. Click a coil for its full history."
        actions={<Button variant="secondary" as="a" href={lodhaApi.exportUrl(date, 'rm', { ...params, limit: undefined })}><Download size={15} /> Export to Excel</Button>} />

      {data && (
        <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Stat label="Coils" value={int(data.total.count)} unit="" />
          <Stat label="Net weight" value={mt(data.total.net)} />
          <Stat label="RM" value={mt(data.total.rm)} tone="text-[#1d4f88]" />
          <Stat label="WIP" value={mt(data.total.wip)} tone="text-amber-600" />
          <Stat label="FG" value={mt(data.total.fg)} tone="text-emerald-600" />
          <Stat label="Total open" value={mt(data.total.open_qty)} />
        </div>
      )}

      <Card className={clsx(loading && data && 'opacity-70')}>
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 p-3">
          <Segmented value={f.status} onChange={(v) => set('status', v)}
            options={[{ id: 'open', label: 'Open' }, { id: 'closed', label: 'Closed' }, { id: 'all', label: 'All' }]} />
          <SearchInput value={f.q} onChange={(v) => set('q', v)} placeholder="Coil, invoice, remarks…" className="w-56" />
          <Select value={f.stage} onChange={(v) => set('stage', v)} placeholder="Any stage"
            options={[{ value: 'rm', label: 'Has RM' }, { value: 'wip', label: 'Has WIP' }, { value: 'fg', label: 'Has FG' }]} />
          <Select value={f.grade} onChange={(v) => set('grade', v)} placeholder="All grades" options={(data?.grades || []).map((g) => ({ value: g, label: g }))} testid="rm-grade" />
          <Select value={f.make} onChange={(v) => set('make', v)} placeholder="All makes" options={(data?.makes || []).map((g) => ({ value: g, label: g }))} />
          <Select value={f.aging} onChange={(v) => set('aging', v)} placeholder="Any age" options={(data?.aging_buckets || []).map((g) => ({ value: g, label: g }))} />
          <div className="flex items-center gap-1 text-xs text-slate-500">
            <input type="number" step="0.1" min="0" value={f.thick_min} onChange={(e) => set('thick_min', e.target.value)} placeholder="Thk from" className="h-9 w-20 rounded-lg px-2 text-sm ring-1 ring-slate-200 outline-none ring-inset" />
            –<input type="number" step="0.1" min="0" value={f.thick_max} onChange={(e) => set('thick_max', e.target.value)} placeholder="to" className="h-9 w-16 rounded-lg px-2 text-sm ring-1 ring-slate-200 outline-none ring-inset" />
          </div>
          {f.book && <span className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-brand-50 px-2.5 text-xs font-medium text-brand-800 ring-1 ring-brand-200">
            Book: {f.book}<button onClick={() => set('book', '')}><X size={13} /></button></span>}
          {active > 0 && <button onClick={clear} className="ml-auto text-xs font-semibold text-slate-500 hover:text-slate-800">Clear filters ({active})</button>}
        </div>
        {error ? <div className="p-8 text-center text-sm text-red-600">{error}</div>
          : !data ? <Spinner />
            : <DataTable columns={cols} rows={data.rows} dense pageSize={50} maxHeight="calc(100vh - 330px)" rowKey={(r) => r.id}
                onRowClick={coilLink(nav)} empty="No coils match these filters"
                footer={data.truncated ? <div className="px-4 py-2 text-xs text-amber-700">Showing the first {int(data.rows.length)} coils — narrow the filters or export to Excel for all.</div> : null} />}
      </Card>
    </div>
  )
}
