import clsx from 'clsx'
import { CheckCircle2, ShieldAlert } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import DataTable from '../../components/DataTable'
import { NoLodhaData } from '../../components/lodha/parts'
import { Badge, Card, EmptyState, PageHeader, Spinner } from '../../components/ui'
import { mt } from '../../lib/format'
import { lodhaApi } from '../../lib/lodha'
import { useLodha, useLodhaData } from '../../lib/lodhaCtx'

const HELP = {
  fg_mismatch: 'The “Available FG” on the RM sheet does not equal the FG lines still in stock (no dispatch written) on the FG sheet for that coil.',
  wip_mismatch: 'The WIP on the RM sheet does not equal the open WIP of that coil in the LLP PROCESSING file.',
  closed_with_stock: 'Remarks say CLOSED / COMPLETE but the row still carries RM, WIP or FG.',
  duplicate_coil: 'The same coil number is open on more than one row of the same book.',
  negative: 'A negative RM, WIP or FG value.',
  balance: 'Net weight − dispatched − RM − WIP − FG − scrap is not zero.',
  no_coil: 'A row carries stock but has no coil / batch number.',
}
const TONE = { critical: 'critical', warning: 'warning', review: 'info' }

export default function LodhaChecks() {
  const { hasData, status } = useLodha()
  const nav = useNavigate()
  const [sp, setSp] = useSearchParams()
  const type = sp.get('type') || ''
  const { data, error } = useLodhaData((d, b) => lodhaApi.checks(d, b))
  if (status && !hasData) return <NoLodhaData />
  if (error) return <div className="pt-10 text-center text-sm text-red-600">{error}</div>
  if (!data) return <Spinner label="Checking the workbooks…" />
  const rows = type ? data.items.filter((i) => i.type === type) : data.items
  const types = Object.keys(data.labels).filter((k) => data.counts[k])
  return (
    <div>
      <PageHeader eyebrow="Lodha stock" title="Data checks"
        subtitle="Places where the Lodha workbooks disagree with themselves. Nothing is changed — this is a to-do list for the stock team." />
      {data.items.length === 0 ? (
        <EmptyState icon={CheckCircle2} title="All clear" message="No differences found in the selected books." />
      ) : (
        <>
          <div className="mb-4 flex flex-wrap gap-2">
            <button onClick={() => setSp({}, { replace: true })}
              className={clsx('rounded-lg px-3 py-1.5 text-sm font-medium ring-1', !type ? 'bg-brand-700 text-white ring-brand-700' : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50')}>
              All <span className="ml-1 opacity-70">{data.items.length}</span></button>
            {types.map((k) => (
              <button key={k} onClick={() => setSp({ type: k }, { replace: true })} data-testid={`check-${k}`}
                className={clsx('rounded-lg px-3 py-1.5 text-sm font-medium ring-1', type === k ? 'bg-brand-700 text-white ring-brand-700' : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50')}>
                {data.labels[k]} <span className="ml-1 opacity-70">{data.counts[k]}</span></button>
            ))}
          </div>
          {type && HELP[type] && <div className="mb-4 flex items-start gap-2 rounded-lg bg-slate-50 px-4 py-2.5 text-sm text-slate-600 ring-1 ring-slate-200"><ShieldAlert size={16} className="mt-0.5 shrink-0 text-amber-500" />{HELP[type]}</div>}
          <Card>
            <DataTable dense pageSize={50} rows={rows} rowKey={(r) => `${r.type}|${r.book}|${r.coil}|${r.text}`} maxHeight="calc(100vh - 300px)"
              searchKeys={['coil', 'text', 'book_label']} searchPlaceholder="Search coil or text…"
              onRowClick={(r) => r.coil && !r.coil.startsWith('(') && nav(`/lodha/coils/${encodeURIComponent(r.coil)}`)}
              columns={[
                { key: 'severity', header: '', render: (r) => <Badge tone={TONE[r.severity]}>{r.severity}</Badge> },
                { key: 'type', header: 'Check', render: (r) => <span className="text-xs whitespace-nowrap">{data.labels[r.type] || r.type}</span> },
                { key: 'book_label', header: 'Book', render: (r) => <span className="text-xs whitespace-nowrap">{r.book_label}</span> },
                { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium whitespace-nowrap text-slate-800">{r.coil}</span> },
                { key: 'text', header: 'What is different', render: (r) => <span className="text-xs text-slate-600">{r.text}</span> },
                { key: 'diff', header: 'Diff MT', align: 'right', sortValue: (r) => Math.abs(r.diff ?? 0), render: (r) => (r.diff != null ? mt(r.diff) : '—') },
              ]} />
          </Card>
        </>
      )}
    </div>
  )
}
