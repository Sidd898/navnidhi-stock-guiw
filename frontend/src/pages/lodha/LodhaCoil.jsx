import clsx from 'clsx'
import { ArrowLeft, Boxes, Factory, PackageCheck, PackagePlus, ScanSearch, Search, Truck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import DataTable from '../../components/DataTable'
import { NoLodhaData, Stat, ageTone } from '../../components/lodha/parts'
import { Badge, Card, CardHeader, EmptyState, PageHeader, Spinner } from '../../components/ui'
import { dmy, int, mt } from '../../lib/format'
import { BOOK_COLORS, KIND_LABEL, lodhaApi } from '../../lib/lodha'
import { useLodha, useLodhaData } from '../../lib/lodhaCtx'

const EVENT_STYLE = {
  inward: { icon: PackagePlus, color: '#6366f1' },
  processing: { icon: Factory, color: '#f59e0b' },
  stock: { icon: PackageCheck, color: '#10b981' },
  dispatch: { icon: Truck, color: '#0ea5e9' },
  transfer: { icon: Truck, color: '#64748b' },
  replan: { icon: Factory, color: '#a855f7' },
  scrap: { icon: Boxes, color: '#ef4444' },
}

/** /lodha/coils — a big search box with live results */
export function LodhaCoilSearch() {
  const { date, hasData, status } = useLodha()
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [res, setRes] = useState(null)
  const ref = useRef(null)
  useEffect(() => { ref.current?.focus() }, [])
  useEffect(() => {
    if (q.trim().length < 2) { setRes(null); return }
    const ctl = new AbortController()
    const t = setTimeout(() => lodhaApi.search(date, q.trim(), { signal: ctl.signal }).then((r) => setRes(r.results)).catch(() => {}), 200)
    return () => { clearTimeout(t); ctl.abort() }
  }, [q, date])
  if (status && !hasData) return <NoLodhaData />
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader eyebrow="Lodha stock" title="Coil search" subtitle="Type any part of a coil / batch number, then open it to see its full journey — inward, processing, FG and dispatch." />
      <form onSubmit={(e) => { e.preventDefault(); if (q.trim()) nav(`/lodha/coils/${encodeURIComponent(q.trim())}`) }}
        className="relative">
        <Search size={18} className="pointer-events-none absolute top-1/2 left-4 -translate-y-1/2 text-slate-400" />
        <input ref={ref} value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. 7523 or A035CPRA" data-testid="coil-search-input"
          className="h-12 w-full rounded-xl bg-white pr-4 pl-11 text-base shadow-sm ring-1 ring-slate-200 outline-none ring-inset focus:ring-2 focus:ring-brand-400" />
      </form>
      <Card className="mt-4">
        {!res ? <div className="px-5 py-10 text-center text-sm text-slate-400">Start typing — at least 2 characters.</div>
          : res.length === 0 ? <div className="px-5 py-10 text-center text-sm text-slate-500">No coil matches “{q}”.</div>
            : (
              <div className="divide-y divide-slate-100">
                {res.map((r) => (
                  <button key={r.book + r.coil + r.source} onClick={() => nav(`/lodha/coils/${encodeURIComponent(r.coil)}`)}
                    className="flex w-full items-center gap-3 px-5 py-3 text-left hover:bg-slate-50">
                    <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: BOOK_COLORS[r.book] || '#94a3b8' }} />
                    <div className="min-w-0 flex-1">
                      <div className="font-medium text-slate-800">{r.coil}</div>
                      <div className="text-xs text-slate-500">{r.book_label} · {r.grade} {r.thick ? `· ${r.thick} × ${r.width}` : ''} {r.recv ? `· received ${dmy(r.recv)}` : ''}</div>
                    </div>
                    <Badge tone={r.open ? 'open' : 'closed'}>{r.open ? `${mt(r.open_qty)} MT open` : 'closed'}</Badge>
                    <span className="text-[11px] text-slate-400">{r.source}</span>
                  </button>
                ))}
              </div>
            )}
      </Card>
    </div>
  )
}

/** /lodha/coils/:coil — the coil's whole journey */
export default function LodhaCoil() {
  const { coil } = useParams()
  const nav = useNavigate()
  const { hasData, status } = useLodha()
  const { data, error } = useLodhaData((d) => lodhaApi.coil(d, coil), [coil])
  if (status && !hasData) return <NoLodhaData />
  if (error) return <div className="pt-10 text-center text-sm text-red-600">{error}</div>
  if (!data) return <Spinner label="Looking up the coil…" />
  const back = <button onClick={() => nav(-1)} className="mb-3 inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-slate-800"><ArrowLeft size={14} /> Back</button>
  if (!data.found) {
    return (
      <div>{back}
        <EmptyState icon={ScanSearch} title={`Coil “${coil}” not found`} message="It is not on any RM, FG or processing sheet of the selected stock date."
          action={<Link to="/lodha/coils" className="text-sm font-semibold text-brand-700 hover:underline">Search again</Link>} />
      </div>
    )
  }
  const t = data.totals
  const main = data.rm[0]
  return (
    <div data-testid="lodha-coil">
      {back}
      <PageHeader eyebrow="Coil" title={main?.coil || data.fg[0]?.coil || data.processing[0]?.coil || coil}
        subtitle={main ? <>{main.book_label} · {main.make || 'make not given'} · {main.grade} {main.finish} · {main.thick} × {main.width} · received {dmy(main.recv)} <span className={ageTone(main.age)}>({main.age} days)</span></> : 'Only on the FG / processing sheets'} />
      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Stat label="Net weight" value={mt(t.net)} />
        <Stat label="RM left" value={mt(t.rm)} tone="text-[#1d4f88]" />
        <Stat label="WIP" value={mt(t.wip)} tone="text-amber-600" />
        <Stat label="FG (RM sheet)" value={mt(t.fg)} tone="text-emerald-600" />
        <Stat label={`FG lines in stock (${t.fg_stock_lines})`} value={mt(t.fg_stock_qty)} tone="text-emerald-700" />
        <Stat label="Dispatched" value={mt(t.dispatched)} />
      </div>

      <div className="grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-1">
          <CardHeader title="Journey" subtitle="Everything that happened to this coil" />
          <ol className="relative space-y-4 p-5">
            {data.events.map((e, i) => {
              const st = EVENT_STYLE[e.kind] || EVENT_STYLE.stock
              return (
                <li key={i} className="flex gap-3">
                  <div className="flex flex-col items-center">
                    <span className="flex h-7 w-7 items-center justify-center rounded-full" style={{ background: `${st.color}1a`, color: st.color }}><st.icon size={14} /></span>
                    {i < data.events.length - 1 && <span className="mt-1 w-px flex-1 bg-slate-200" />}
                  </div>
                  <div className="pb-1">
                    <div className="text-xs font-semibold text-slate-500">{dmy(e.date)}</div>
                    <div className="text-sm text-slate-700">{e.text}</div>
                  </div>
                </li>
              )
            })}
          </ol>
        </Card>
        <div className="space-y-6 xl:col-span-2">
          {data.rm.length > 0 && (
            <Card>
              <CardHeader icon={Boxes} title="RM sheet rows" />
              <DataTable dense rows={data.rm} rowKey={(r) => r.id} pageSize={10} columns={[
                { key: 'book_label', header: 'Book', render: (r) => <span className="text-xs">{r.book_label} · {r.sheet} row {r.row}</span> },
                { key: 'invoice', header: 'Invoice', render: (r) => <span className="text-xs">{r.invoice}</span> },
                { key: 'net', header: 'Net', align: 'right', render: (r) => mt(r.net) },
                { key: 'disp', header: 'Disp.', align: 'right', render: (r) => mt(r.disp) },
                { key: 'rm', header: 'RM', align: 'right', render: (r) => mt(r.rm) },
                { key: 'wip', header: 'WIP', align: 'right', render: (r) => mt(r.wip) },
                { key: 'fg', header: 'FG', align: 'right', render: (r) => mt(r.fg) },
                { key: 'scrap', header: 'Scrap', align: 'right', render: (r) => mt(r.scrap) },
                { key: 'remarks', header: 'Remarks', render: (r) => <span className="text-xs text-slate-500">{r.loc && <b className="mr-1 font-medium">{r.loc}</b>}{r.remarks}</span> },
              ]} />
            </Card>
          )}
          {data.processing.length > 0 && (
            <Card>
              <CardHeader icon={Factory} title={`Processing (${data.processing.length})`} />
              <DataTable dense rows={data.processing} rowKey={(r) => r.id} pageSize={10} columns={[
                { key: 'date', header: 'Date', render: (r) => dmy(r.date) },
                { key: 'wo', header: 'W/O', render: (r) => <span className="text-xs">{r.wo}</span> },
                { key: 'process', header: 'Process' },
                { key: 'size', header: 'Size', render: (r) => <span className="text-xs">{r.thick} × {r.width}{r.length ? ` × ${r.length}` : ''}{r.slits ? ` · ${r.slits} slit` : ''}</span> },
                { key: 'customer', header: 'Customer', render: (r) => <span className="text-xs">{r.customer}</span> },
                { key: 'planned', header: 'Planned', align: 'right', render: (r) => mt(r.planned) },
                { key: 'wip', header: 'WIP', align: 'right', render: (r) => <span className={clsx(r.wip > 0.0005 && 'font-semibold text-amber-600')}>{mt(r.wip)}</span> },
                { key: 'dispatched', header: 'Disp.', align: 'right', render: (r) => mt(r.dispatched) },
              ]} />
            </Card>
          )}
          {data.fg.length > 0 && (
            <Card>
              <CardHeader icon={PackageCheck} title={`FG lines (${data.fg.length})`} />
              <DataTable dense rows={data.fg} rowKey={(r) => r.id} pageSize={10} columns={[
                { key: 'date', header: 'Processed', render: (r) => dmy(r.date) },
                { key: 'size', header: 'Size', render: (r) => <span className="text-xs">{r.thick} × {r.width}{r.length ? ` × ${r.length}` : ''}</span> },
                { key: 'nos', header: 'Nos', align: 'right', render: (r) => (r.nos ? int(r.nos) : '—') },
                { key: 'qty', header: 'Qty', align: 'right', render: (r) => mt(r.qty) },
                { key: 'customer', header: 'Customer', render: (r) => <span className="text-xs">{r.customer}</span> },
                { key: 'kind', header: 'Status', render: (r) => <Badge tone={r.kind === 'stock' ? 'open' : 'neutral'}>{KIND_LABEL[r.kind] || r.kind}{r.hold ? ' · HOLD' : ''}</Badge> },
                { key: 'dispatch', header: 'Dispatch', render: (r) => <span className="text-xs text-slate-500">{r.dispatch_date ? `${dmy(r.dispatch_date)} · ` : ''}{r.dispatch}</span> },
              ]} />
            </Card>
          )}
        </div>
      </div>
    </div>
  )
}
