import { CheckCircle2, Info, OctagonAlert, ShieldCheck, TriangleAlert } from 'lucide-react'
import { useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CoilNamesCard } from '../components/CoilNameFix'
import IssueTable from '../components/IssueTable'
import { Card, CardHeader, KpiCard, PageHeader, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { int, longDate, pct } from '../lib/format'
import { useSnapshotData } from '../lib/snapshot'

const RULE_HELP = [
  ['WIP mismatch vs processing', 'Coil WIP in the customer RM sheet must equal the sum of the WIP column for that coil in the processing file.'],
  ['RM-sheet FG ≠ FG-sheet pending', '"Available Qty FG" in the RM sheet must equal the FG-sheet rows for that coil with a blank dispatch date.'],
  ['Processing WIP coil not in customer file', 'A processing line carries WIP, but its coil number cannot be found in the customer stock file.'],
  ['Processing shows undispatched, customer shows closed', 'The processing line has WIP = 0 and a blank DISPATCHED QTY, while the customer ledger has no FG/WIP for the coil. Update the processing file.'],
  ['Customer FG has no pending line in processing', 'The customer holds FG for a coil, but every processing line for it is dispatched, cancelled or missing.'],
  ['Ledger does not balance', 'Net Wt ≠ Dispatched + RM + WIP + FG + Scrap. Usually a hard-coded scrap cell.'],
  ['Output weight exceeds input', 'Negative scrap larger than 3% of the input coil weight.'],
  ['Coil name differs from RM sheet', 'The customer RM sheet name is the correct coil name. Every FG-sheet and processing-file row of that coil must be written exactly the same; any other text is flagged. "Fix coil names" previews and writes the RM name into those rows.'],
  ['Coil name fits several RM coils', 'The RM sheet has more than one coil with this number and dates, weight and size do not show which one the row belongs to. Correct those rows by hand.'],
  ['Workbook not recalculated', 'The cached TODAY() date in the file differs from the date in the file name.'],
]

export default function Reconciliation() {
  const [params] = useSearchParams()
  const { data, loading, error } = useSnapshotData(api.issues)
  const customers = useMemo(() => [...new Set((data?.issues || []).map((i) => i.customer).filter(Boolean))].sort(), [data])

  if (loading && !data) return <Spinner />
  if (error) return <Card className="p-6 text-sm text-red-600">{error.message}</Card>
  if (!data) return null
  const h = data.health

  return (
    <>
      <PageHeader eyebrow="Validation" title="Reconciliation & exceptions"
        subtitle={`Coil-level validation of customer ledgers against the processing register · ${longDate(data.date)}`} />
      <div className="stagger grid grid-cols-2 gap-4 xl:grid-cols-4">
        <KpiCard label="Critical" unit="" value={int(h.issues.critical)} icon={OctagonAlert} color="#dc2626" sub="Quantity mismatches to fix" />
        <KpiCard label="Warnings" unit="" value={int(h.issues.warning)} icon={TriangleAlert} color="#f59e0b" sub="Sync & data-hygiene checks" />
        <KpiCard label="Info" unit="" value={int(h.issues.info)} icon={Info} color="#0284c7" sub="Aging & scrap observations" />
        <KpiCard label="Coil accuracy" unit="" value={pct(h.coil_accuracy, 1)} icon={CheckCircle2} color="#059669"
          sub={`WIP ${h.wip_matched}/${h.customers} · FG ledger ${h.fg_matched}/${h.customers} customers`} />
      </div>
      <CoilNamesCard />
      <Card className="mt-6">
        <CardHeader title="Exception register" subtitle="Filter by severity, rule or customer. Export the full list from 'Export report'." icon={ShieldCheck} />
        <IssueTable issues={data.issues} customers={customers} initialSeverity={params.get('severity') || 'all'} />
      </Card>
      <Card className="mt-6">
        <CardHeader title="Validation rules" subtitle="How each check is evaluated (tolerance ±0.010 MT)" icon={Info} />
        <dl className="grid gap-x-8 gap-y-4 px-5 py-5 md:grid-cols-2">
          {RULE_HELP.map(([t, d]) => (
            <div key={t}>
              <dt className="text-sm font-medium text-slate-900">{t}</dt>
              <dd className="mt-0.5 text-xs leading-relaxed text-slate-500">{d}</dd>
            </div>
          ))}
        </dl>
      </Card>
    </>
  )
}
