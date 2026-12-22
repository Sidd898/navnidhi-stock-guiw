import { Loader2, ScanSearch, Search, Sparkles } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import DataTable from '../components/DataTable'
import { CoilLabel, useCoilSearch } from '../components/CoilSearchBox'
import { CoilStatus } from '../components/coil'
import { Card, PageHeader, Segmented } from '../components/ui'
import { coilHref } from '../lib/api'
import { EditCoilButton } from '../components/sheets/CoilEdit'
import { STOCK_COLORS, dmy, mt } from '../lib/format'
import { useSnapshot } from '../lib/snapshot'

const EXAMPLES = [
  { q: 'l478', note: 'Llabdhi coil 478' },
  { q: 'ng 1417', note: 'NG coil 1417' },
  { q: 'n4654', note: 'Inward no. N-4654' },
  { q: 'bh63', note: 'Bhulni coil 63' },
  { q: 'XY260700101257', note: 'Mill batch' },
  { q: '478', note: 'Number in any series' },
]

const Num = ({ v, color }) =>
  v === null || v === undefined ? <span className="text-slate-300">—</span>
    : v > 0.0005 ? <span className="font-medium" style={{ color }}>{mt(v)}</span> : <span className="text-slate-300">–</span>

export default function CoilSearch() {
  const [params, setParams] = useSearchParams()
  const nav = useNavigate()
  const { date } = useSnapshot()
  const [q, setQ] = useState(params.get('q') || '')
  const [status, setStatus] = useState('all')
  const [customer, setCustomer] = useState('')
  const inputRef = useRef(null)
  const { data, loading } = useCoilSearch(q, { limit: 500, status, customer: customer || undefined, delay: 180 })

  useEffect(() => { inputRef.current?.focus() }, [])
  useEffect(() => {
    const urlQ = params.get('q') || ''
    setQ((cur) => (cur === urlQ ? cur : urlQ))
  }, [params])
  useEffect(() => {
    const t = setTimeout(() => setParams(q ? { q } : {}, { replace: true }), 300)
    return () => clearTimeout(t)
  }, [q, setParams])

  const pq = data?.query
  const facets = (data?.facets || []).filter((f) => f.code)

  return (
    <>
      <PageHeader eyebrow="Coil search" title="Find any coil"
        subtitle="Type a coil the way you say it. Prefix and number are normalised and matched across every customer file, the FG registers and the processing file." />

      <Card className="p-5">
        <div className="relative">
          <Search size={18} className="pointer-events-none absolute top-1/2 left-4 -translate-y-1/2 text-slate-400" />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && data?.results?.[0]) nav(coilHref(data.results[0].key)) }}
            placeholder="e.g. L478, NG 456, N-4654, XY2607…, challan no."
            className="h-12 w-full rounded-xl border border-slate-200 bg-white pr-12 pl-11 text-base text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:ring-4 focus:ring-brand-100"
            spellCheck={false}
            autoComplete="off"
          />
          {loading && <Loader2 size={18} className="absolute top-1/2 right-4 -translate-y-1/2 animate-spin text-slate-400" />}
        </div>

        {pq && (
          <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-slate-500">
            <span className="inline-flex items-center gap-1.5 rounded-md bg-brand-50 px-2 py-1 text-brand-800">
              <Sparkles size={12} />
              Interpreted as{' '}
              {pq.kind === 'id' ? <>coil ID <b>{pq.canonical}</b></> : pq.kind === 'number' ? <>number <b>{pq.num}</b> in any series</> : <>batch / coil text <b>{pq.normalized}</b></>}
            </span>
            {pq.aliases?.length > 0 && <span>also matching series <b className="text-slate-700">{pq.aliases.join(', ')}</b></span>}
            <span className="ml-auto font-medium text-slate-700">{data.total.toLocaleString('en-IN')} result{data.total === 1 ? '' : 's'}</span>
          </div>
        )}

        {!q.trim() && (
          <div className="mt-4">
            <div className="mb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">Try</div>
            <div className="flex flex-wrap gap-2">
              {EXAMPLES.map((e) => (
                <button key={e.q} onClick={() => setQ(e.q)}
                  className="group rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-left transition hover:border-brand-300 hover:bg-brand-50/50">
                  <span className="text-sm font-semibold text-slate-800 group-hover:text-brand-700">{e.q}</span>
                  <span className="ml-2 text-xs text-slate-400">{e.note}</span>
                </button>
              ))}
            </div>
          </div>
        )}
      </Card>

      {!q.trim() && <HowItWorks />}

      {data && q.trim() && (
        <Card className="mt-6">
          <DataTable
            columns={[
              {
                key: 'display', header: 'Coil', sortValue: (r) => r.display,
                render: (r) => (
                  <div className="max-w-[360px]">
                    <div className="flex"><CoilLabel r={r} /></div>
                    {r.coil.replace(/\s+/g, ' ') !== r.display && <div className="truncate text-[11px] text-slate-400">as written: {r.coil}</div>}
                  </div>
                ),
              },
              {
                key: 'customer_name', header: 'Customer',
                render: (r) => <div><div className="text-slate-800">{r.customer_name}</div>{r.sub && <div className="text-[11px] text-slate-400">{r.sub}</div>}</div>,
              },
              { key: 'status', header: 'Status', sortValue: (r) => (r.kind !== 'coil' ? 2 : r.status === 'OPEN' ? 0 : 1), render: (r) => <CoilStatus r={r} /> },
              { key: 'grade', header: 'Grade · size', render: (r) => <div className="text-xs"><div className="text-slate-700">{r.grade || '—'}</div><div className="text-slate-400">{r.size || ''}</div></div> },
              { key: 'recv_date', header: 'Received', render: (r) => dmy(r.recv_date) },
              { key: 'net', header: 'Net wt', align: 'right', render: (r) => (r.net === null ? '—' : mt(r.net)) },
              { key: 'rm', header: 'RM', align: 'right', render: (r) => <Num v={r.rm} color={STOCK_COLORS.rm} /> },
              { key: 'wip', header: 'WIP', align: 'right', render: (r) => <Num v={r.wip} color={STOCK_COLORS.wip} /> },
              { key: 'fg', header: 'FG', align: 'right', render: (r) => <Num v={r.fg} color={STOCK_COLORS.fg} /> },
              { key: 'disp', header: 'Dispatched', align: 'right', render: (r) => (r.disp === null ? '—' : mt(r.disp)) },
              { key: 'score', header: 'Match', align: 'right', render: (r) => <span className="text-[11px] text-slate-400">{r.reason}</span> },
              { key: 'edit', header: '', align: 'right', render: (r) => (r.kind === 'coil' && r.customer ? <EditCoilButton coil={r.coil} size="sm" label="Edit" /> : null) },
            ]}
            rows={data.results}
            rowKey={(r) => r.key}
            onRowClick={(r) => nav(coilHref(r.key))}
            rowClassName={(r) => (r.severity === 'critical' ? 'bg-red-50/30' : '')}
            empty={`No coil matches “${q}” in snapshot ${dmy(date)}`}
            toolbar={
              <>
                <Segmented value={status} onChange={setStatus} options={[
                  { id: 'all', label: 'All' }, { id: 'open', label: 'In stock' }, { id: 'closed', label: 'Closed' }, { id: 'flagged', label: 'Flagged' },
                ]} />
                {(facets.length > 1 || customer) && (
                  <select value={customer} onChange={(e) => setCustomer(e.target.value)}
                    className="h-8 rounded-lg border border-slate-200 bg-white px-2 text-xs text-slate-700 outline-none focus:border-brand-500">
                    <option value="">All customers</option>
                    {facets.map((f) => <option key={f.code} value={f.code}>{f.name} ({f.count})</option>)}
                  </select>
                )}
              </>
            }
          />
        </Card>
      )}
    </>
  )
}

function HowItWorks() {
  const rows = [
    ['l478', 'L-478', 'L-478-XY260623901048-02-04'],
    ['ng 456', 'NG-456', 'NG-456-H6YD2970AB'],
    ['n4654', 'N-4654', 'WT84297902-N-4654  →  N-4654-WT84297902'],
    ['m66e', 'M-66-E', 'M-066-E'],
    ['llabdhi 478', 'L-478', 'customer name maps to its coil series'],
  ]
  return (
    <Card className="mt-6">
      <div className="flex items-center gap-3 border-b border-slate-100 px-5 py-4">
        <div className="rounded-lg bg-brand-50 p-2 text-brand-700"><ScanSearch size={16} /></div>
        <div>
          <div className="text-sm font-semibold text-slate-900">How coil numbers are normalised</div>
          <div className="text-xs text-slate-500">Spaces, dashes, case and leading zeros are ignored. The Navnidhi coil ID is detected anywhere in the number — at the start or after the mill batch.</div>
        </div>
      </div>
      <table className="w-full text-sm">
        <thead><tr className="text-left text-[11px] tracking-wide text-slate-400 uppercase">
          <th className="px-5 py-2 font-semibold">You type</th><th className="px-3 py-2 font-semibold">Read as</th><th className="px-3 py-2 font-semibold">Finds</th></tr></thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map(([a, b, c]) => (
            <tr key={a}><td className="px-5 py-2.5"><code className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-800">{a}</code></td>
              <td className="px-3 py-2.5 font-semibold text-brand-700">{b}</td><td className="px-3 py-2.5 text-slate-500">{c}</td></tr>
          ))}
        </tbody>
      </table>
    </Card>
  )
}
