import { ArrowUpRight, FileSpreadsheet } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { Badge, Card, EmptyState, PageHeader, ProgressBar, Spinner, StatusBadge } from '../components/ui'
import { api } from '../lib/api'
import { STOCK_COLORS, int, longDate, mt, pct } from '../lib/format'
import { useSnapshotData } from '../lib/snapshot'

export default function Customers() {
  const { data, loading, error } = useSnapshotData(api.summary)
  const nav = useNavigate()
  if (loading && !data) return <Spinner />
  if (error) return <Card className="p-6 text-sm text-red-600">{error.message}</Card>
  if (!data) return <Card><EmptyState title="No snapshot selected" /></Card>

  return (
    <>
      <PageHeader eyebrow="Customers" title="Customer stock positions"
        subtitle={`${data.customers.length} customer ledgers · snapshot ${longDate(data.date)}`} />
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {data.customers.map((c) => {
          const k = c.kpi
          const wip = c.compare[0]
          const fg = c.compare[1]
          return (
            <Card key={c.code} className="group cursor-pointer p-5 transition hover:border-brand-200 hover:shadow-md"
              onClick={() => nav(`/customers/${encodeURIComponent(c.code)}`)}>
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <h3 className="truncate text-base font-semibold text-slate-900">{c.name}</h3>
                    <ArrowUpRight size={15} className="text-slate-300 transition group-hover:text-brand-600" />
                  </div>
                  <div className="mt-0.5 flex items-center gap-1.5 truncate text-xs text-slate-400">
                    <FileSpreadsheet size={12} /> {c.file}
                  </div>
                </div>
                <StatusBadge status={c.status} />
              </div>

              <div className="mt-4 flex items-baseline justify-between">
                <div>
                  <div className="text-[11px] font-medium tracking-wide text-slate-400 uppercase">Stock in hand</div>
                  <div className="tabular text-xl font-semibold text-slate-900">{mt(k.stock)} <span className="text-xs font-medium text-slate-400">MT</span></div>
                </div>
                <div className="text-right text-xs text-slate-500">
                  <div><span className="font-semibold text-slate-800">{int(k.open_coils)}</span> open coils</div>
                  <div>Yield {pct(k.yield_pct, 2)}</div>
                </div>
              </div>
              <div className="mt-3">
                <ProgressBar segments={[
                  { label: 'RM', value: k.rm, color: STOCK_COLORS.rm },
                  { label: 'WIP', value: k.wip, color: STOCK_COLORS.wip },
                  { label: 'FG', value: k.fg, color: STOCK_COLORS.fg },
                ]} />
              </div>
              <div className="mt-3 grid grid-cols-3 gap-2 text-xs">
                {[['RM', k.rm, STOCK_COLORS.rm], ['WIP', k.wip, STOCK_COLORS.wip], ['FG', k.fg, STOCK_COLORS.fg]].map(([l, v, col]) => (
                  <div key={l} className="rounded-lg bg-slate-50 px-2.5 py-2">
                    <div className="flex items-center gap-1.5 text-slate-500"><span className="h-2 w-2 rounded-sm" style={{ background: col }} />{l}</div>
                    <div className="tabular mt-0.5 font-semibold text-slate-800">{mt(v)}</div>
                  </div>
                ))}
              </div>
              <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
                <span>WIP</span><Badge tone={wip.status} />
                <span className="ml-1">FG</span><Badge tone={fg.status} />
                <span className="ml-auto flex gap-1">
                  {c.issues.critical > 0 && <Badge tone="critical">{c.issues.critical} critical</Badge>}
                  {c.issues.warning > 0 && <Badge tone="warning">{c.issues.warning}</Badge>}
                </span>
              </div>
            </Card>
          )
        })}
      </div>
    </>
  )
}
