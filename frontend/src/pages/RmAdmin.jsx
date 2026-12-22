import clsx from 'clsx'
import { Activity, Braces, CheckCircle2, FileSpreadsheet, Hash, Loader2, RefreshCw, ShieldCheck, Users } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import RmGate from '../components/rm/RmGate'
import { useToast } from '../components/Toast'
import { Badge, Button, Card, CardHeader, PageHeader, Spinner, Tabs } from '../components/ui'
import { dmy, mt } from '../lib/format'
import { rm } from '../lib/rm'
import { useRmAuth } from '../lib/rmAuth'

const ROLE_TONE = { input: 'open', computed: 'info', lifecycle: 'neutral', system: 'neutral' }
const ROLE_HELP = {
  input: 'typed at RM receipt',
  computed: 'formula in the sheet',
  lifecycle: 'filled later (processing / dispatch)',
  system: 'TODAY() / aging',
}

function Templates() {
  const [customers, setCustomers] = useState(null)
  const [code, setCode] = useState(null)
  const [t, setT] = useState(null)
  useEffect(() => { rm.customers().then((c) => { setCustomers(c); setCode(c[0]?.code) }) }, [])
  useEffect(() => { if (code) { setT(null); rm.template(code).then(setT) } }, [code])
  if (!customers) return <Spinner />
  const tp = t?.template
  const sch = tp?.numbering?.scheme
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      <Card className="h-fit p-2 lg:col-span-3">
        {customers.map((c) => (
          <button key={c.code} onClick={() => setCode(c.code)} className={clsx('flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm transition', code === c.code ? 'bg-brand-950 text-white' : 'hover:bg-slate-50')}>
            <span className="font-medium">{c.code}</span>
            <span className={clsx('text-[11px]', code === c.code ? 'text-white/60' : 'text-slate-400')}>v{c.version} · {c.input_fields} inputs</span>
          </button>
        ))}
      </Card>
      <div className="space-y-4 lg:col-span-9">
        {!t ? <Spinner /> : (
          <>
            <Card className="p-5">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2 text-sm font-semibold text-slate-900"><FileSpreadsheet size={16} className="text-emerald-600" />{tp.source_file}</div>
                  <div className="mt-1 text-xs text-slate-500">Sheet <b>{tp.sheet.trim()}</b> · header row {tp.header_row} · snapshot {dmy(tp.snapshot_date)} · template v{tp.version} · detected {new Date(tp.detected_at).toLocaleString('en-IN')}</div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Badge tone={tp.rules.identity.share > 0.98 ? 'ok' : 'warning'}>Ledger identity holds on {(tp.rules.identity.share * 100).toFixed(1)}% rows</Badge>
                  {tp.rules.receipt.confidence !== null && <Badge tone="ok">Receipt rule {tp.rules.receipt.confirmed}/{tp.rules.receipt.untouched_rows}</Badge>}
                </div>
              </div>
            </Card>

            <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <Card>
                <CardHeader icon={Hash} title="Coil-number scheme" subtitle="Inferred from the coil column of the sheet" />
                <div className="p-5 text-sm">
                  {t.customer.has_parties ? (
                    <div className="max-h-72 overflow-y-auto">
                      <table className="w-full text-[12.5px]">
                        <thead><tr className="text-left text-[10.5px] tracking-wide text-slate-500 uppercase"><th className="pb-2">J/W customer</th><th>Prefix</th><th className="text-right">Last</th><th className="text-right">Coils</th><th className="text-right">Stock</th></tr></thead>
                        <tbody className="divide-y divide-slate-100">
                          {t.parties.map((p) => (
                            <tr key={p.id}><td className="py-1.5 pr-2">{p.name}</td><td className="font-mono">{p.prefix || <span className="text-slate-300">—</span>}</td><td className="text-right tabular">{p.last_num ?? '—'}</td><td className="text-right tabular">{p.coils}</td><td className="text-right tabular">{mt(p.stock)}</td></tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : sch ? (
                    <dl className="grid grid-cols-2 gap-3">
                      <div><dt className="text-[11px] text-slate-400">Prefix / style</dt><dd className="font-mono font-semibold">{sch.prefix}- · {sch.style === 'lead' ? 'PREFIX-NUM-BATCH' : 'BATCH-PREFIX-NUM'}</dd></div>
                      <div><dt className="text-[11px] text-slate-400">Zero padding</dt><dd className="font-semibold">{sch.pad} digits</dd></div>
                      <div><dt className="text-[11px] text-slate-400">Last number</dt><dd className="font-mono font-semibold">{sch.last_coil}</dd></div>
                      <div><dt className="text-[11px] text-slate-400">Mill batch appended</dt><dd className="font-semibold">{Math.round(sch.batch_share * 100)}% of recent coils</dd></div>
                      <div className="col-span-2"><dt className="text-[11px] text-slate-400">Recent examples</dt><dd className="mt-1 flex flex-wrap gap-1">{sch.examples.map((x) => <span key={x} className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11.5px]">{x}</span>)}</dd></div>
                      {sch.other_prefixes?.length > 0 && <div className="col-span-2 text-[11.5px] text-slate-500">Older series in this sheet: {sch.other_prefixes.join(', ')}. Supplier series ignored: {tp.numbering.shared_series.join(', ')}-####.</div>}
                    </dl>
                  ) : <p className="text-slate-500">No series detected.</p>}
                </div>
              </Card>
              <Card>
                <CardHeader icon={Braces} title="Formulas found in the sheet" subtitle="Evaluated by the backend for every entry" />
                <ul className="divide-y divide-slate-100">
                  {Object.entries(tp.formulas).map(([k, f]) => (
                    <li key={k} className="px-5 py-3">
                      <div className="flex items-center justify-between gap-2"><span className="text-sm font-medium text-slate-800">{f.header.replace(/\u00a0/g, ' ')} <span className="font-mono text-[11px] text-slate-400">col {f.column}</span></span><span className="text-[11px] text-slate-400">{f.rows} rows · {(f.coverage * 100).toFixed(0)}%</span></div>
                      <div className="mt-1 font-mono text-[12px] text-brand-700">= {f.display.replace(/\u00a0/g, ' ')}</div>
                      <div className="font-mono text-[10.5px] text-slate-400">{f.excel}</div>
                    </li>
                  ))}
                </ul>
              </Card>
            </div>

            <Card className="overflow-hidden">
              <CardHeader icon={FileSpreadsheet} title={`Columns (${tp.fields.length})`} subtitle="Mapped by header name; unknown columns become custom fields automatically" />
              <div className="overflow-x-auto">
                <table className="w-full min-w-[760px] text-[12.5px]">
                  <thead><tr className="border-b border-slate-200 bg-slate-50/70 text-left text-[10.5px] tracking-wide text-slate-500 uppercase"><th className="px-4 py-2">Col</th><th>Excel header</th><th>Field</th><th>Role</th><th className="text-center">Req.</th><th className="text-right">Filled (recent)</th><th className="px-4">Values seen</th></tr></thead>
                  <tbody className="divide-y divide-slate-100">
                    {tp.fields.map((f) => (
                      <tr key={f.key}>
                        <td className="px-4 py-2 font-mono text-slate-400">{f.column}</td>
                        <td className="font-medium text-slate-800">{f.header.replace(/\u00a0/g, ' ')}</td>
                        <td className="font-mono text-[11.5px] text-slate-500">{f.key}{f.custom && <Badge tone="info" className="ml-1">custom</Badge>}</td>
                        <td><Badge tone={ROLE_TONE[f.role]}>{f.role}</Badge><span className="ml-1 text-[10.5px] text-slate-400">{ROLE_HELP[f.role]}</span></td>
                        <td className="text-center">{f.required ? <CheckCircle2 size={14} className="inline text-emerald-600" /> : <span className="text-slate-300">—</span>}</td>
                        <td className="text-right tabular">{(f.fill_recent * 100).toFixed(0)}%</td>
                        <td className="max-w-[260px] truncate px-4 text-[11.5px] text-slate-500">
                          {f.stats ? `${f.stats.min} – ${f.stats.max}` : f.options ? f.options.slice(0, 6).map((o) => o.value).join(', ') : f.formula ? `= ${f.formula}` : ''}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </>
        )}
      </div>
    </div>
  )
}

const ACTION_TONE = { create: 'ok', update: 'warning', reverse: 'critical', login: 'neutral', login_failed: 'critical', sync: 'info', template_detect: 'info', reconcile: 'info' }

function AuditPanel() {
  const [rows, setRows] = useState(null)
  const [entity, setEntity] = useState('')
  useEffect(() => { setRows(null); rm.audit(200, entity || undefined).then(setRows) }, [entity])
  return (
    <Card className="overflow-hidden">
      <CardHeader icon={Activity} title="Audit trail" subtitle="Append-only history of entries, edits, reversals, sign-ins and Excel syncs"
        action={<select value={entity} onChange={(e) => setEntity(e.target.value)} className="h-8 rounded-md border border-slate-200 bg-white px-2 text-xs"><option value="">All events</option><option value="rm_coil">RM entries</option><option value="user">Users</option><option value="template">Templates</option><option value="snapshot">Syncs</option></select>} />
      {!rows ? <Spinner /> : (
        <div className="max-h-[560px] overflow-y-auto">
          <table className="w-full text-[12.5px]">
            <thead className="sticky top-0 bg-slate-50"><tr className="border-b border-slate-200 text-left text-[10.5px] tracking-wide text-slate-500 uppercase"><th className="px-5 py-2">When</th><th>User</th><th>Action</th><th>Object</th><th className="px-5">Detail</th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((a) => (
                <tr key={a.id} className="align-top">
                  <td className="px-5 py-2 whitespace-nowrap text-slate-500">{new Date(a.at).toLocaleString('en-IN')}</td>
                  <td className="py-2 font-medium">{a.username}</td>
                  <td className="py-2"><Badge tone={ACTION_TONE[a.action] || 'neutral'}>{a.action}</Badge></td>
                  <td className="py-2 font-mono text-[11.5px] text-slate-500">{a.entity}{a.entity_id ? ` #${a.entity_id}` : ''}{a.customer_code ? ` · ${a.customer_code}` : ''}</td>
                  <td className="max-w-[380px] px-5 py-2 text-slate-600">
                    {a.reason && <div>“{a.reason}”</div>}
                    {a.diff && a.action === 'update' && <div className="truncate text-[11px] text-slate-400">{Object.keys(a.diff).join(', ')}</div>}
                    {a.diff && a.action === 'sync' && <div className="text-[11px] text-slate-400">{Object.entries(a.diff).map(([k, s]) => `${k}: +${s.new}/${s.updated}u/${s.reconciled}r`).join(' · ')}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}

function SyncCard() {
  const toast = useToast()
  const { can } = useRmAuth()
  const [st, setSt] = useState(null)
  const load = useCallback(() => rm.status().then(setSt), [])
  useEffect(() => { load() }, [load])
  useEffect(() => {
    if (!st?.sync?.running) return undefined
    const t = setInterval(load, 1500)
    return () => clearInterval(t)
  }, [st?.sync?.running, load])
  const go = async () => {
    try { await rm.sync(); toast.info('Sync started', 'Re-detecting templates and refreshing the register from the latest workbooks…'); setTimeout(load, 400) }
    catch (e) { toast.error('Sync', e.message) }
  }
  const last = st?.sync?.last
  return (
    <Card className="mb-4 p-4">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
        <span className="flex items-center gap-2 font-semibold text-slate-800"><ShieldCheck size={16} className={st?.db ? 'text-emerald-600' : 'text-red-500'} />PostgreSQL {st?.db ? 'connected' : 'offline'}</span>
        {st?.counts && (
          <span className="text-xs text-slate-500">{st.counts.coils.toLocaleString('en-IN')} coils · {st.counts.entries} app entries · {st.counts.movements.toLocaleString('en-IN')} ledger movements · {st.counts.audit.toLocaleString('en-IN')} audit events · {st.counts.templates} templates</span>
        )}
        {last && <span className="text-xs text-slate-500">Last sync: snapshot <b>{dmy(last.snapshot)}</b> at {new Date(last.at).toLocaleString('en-IN')}</span>}
        <div className="ml-auto">
          <Button size="sm" variant="secondary" onClick={go} disabled={!can('rm.sync') || st?.sync?.running}>
            {st?.sync?.running ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />} {st?.sync?.running ? 'Syncing…' : 'Re-sync from Excel'}
          </Button>
        </div>
      </div>
      {st?.sync?.error && <p className="mt-2 text-xs text-red-600">{st.sync.error}</p>}
    </Card>
  )
}

function Admin() {
  const [tab, setTab] = useState('templates')
  const tabs = [{ id: 'templates', label: 'Customer templates' }, { id: 'audit', label: 'Audit trail' }]
  return (
    <>
      <PageHeader eyebrow="Raw material" title="RM templates & control" subtitle="What the system learned from each Excel RM sheet, and every change made." />
      <SyncCard />
      <Tabs tabs={tabs} value={tab} onChange={setTab} />
      <div className="mt-4">
        {tab === 'templates' && <Templates />}
        {tab === 'audit' && <AuditPanel />}
      </div>
    </>
  )
}

export default function RmAdmin() {
  return <RmGate><Admin /></RmGate>
}
