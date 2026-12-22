import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { coilHref, coilSearchHref } from '../lib/api'
import { mt, signed } from '../lib/format'
import DataTable from './DataTable'
import { SeverityIcon } from './ui'

const SEV_RANK = { critical: 0, warning: 1, info: 2 }

export default function IssueTable({ issues, hideCustomer, initialSeverity = 'all', customers }) {
  const [sev, setSev] = useState(initialSeverity)
  const [rule, setRule] = useState('all')
  const [cust, setCust] = useState('all')

  const rules = useMemo(() => {
    const m = new Map()
    issues.forEach((i) => m.set(i.code, { code: i.code, title: i.title, n: (m.get(i.code)?.n || 0) + 1 }))
    return [...m.values()].sort((a, b) => b.n - a.n)
  }, [issues])

  const rows = useMemo(
    () => issues.filter((i) => (sev === 'all' || i.severity === sev) && (rule === 'all' || i.code === rule) && (cust === 'all' || i.customer === cust)),
    [issues, sev, rule, cust],
  )
  const counts = useMemo(() => {
    const c = { all: issues.length, critical: 0, warning: 0, info: 0 }
    issues.forEach((i) => { c[i.severity] += 1 })
    return c
  }, [issues])

  const select = 'h-8 rounded-lg border border-slate-200 bg-white px-2 text-xs text-slate-700 outline-none focus:border-brand-500'

  return (
    <DataTable
      columns={[
        {
          key: 'severity', header: 'Severity', sortValue: (r) => SEV_RANK[r.severity],
          render: (r) => (
            <span className="inline-flex items-center gap-1.5 capitalize">
              <SeverityIcon severity={r.severity} size={14} />
              <span className="text-xs font-medium text-slate-700">{r.severity}</span>
            </span>
          ),
        },
        { key: 'title', header: 'Rule', render: (r) => <span className="font-medium text-slate-900">{r.title}</span> },
        ...(hideCustomer ? [] : [{ key: 'customer', header: 'Customer', render: (r) => r.customer || '—' }]),
        { key: 'coil', header: 'Coil', render: (r) => (r.coil ? <Link to={r.coil_key ? coilHref(r.coil_key) : coilSearchHref(r.coil)} className="font-medium text-slate-800 hover:text-brand-600 hover:underline">{r.coil}</Link> : '—') },
        {
          key: 'message', header: 'Detail', sortable: false, wrap: true, className: 'min-w-[300px] max-w-[520px]',
          render: (r) => (
            <div>
              <div className="text-xs leading-relaxed text-slate-600">{r.message}</div>
              {r.source && <div className="mt-0.5 text-[10px] tracking-wide text-slate-400 uppercase">{r.source}</div>}
            </div>
          ),
        },
        { key: 'expected', header: 'Expected', align: 'right', render: (r) => mt(r.expected) },
        { key: 'actual', header: 'Actual', align: 'right', render: (r) => mt(r.actual) },
        {
          key: 'variance', header: 'Variance', align: 'right', sortValue: (r) => Math.abs(r.variance ?? 0),
          render: (r) => <span className={r.variance ? 'font-semibold text-red-600' : 'text-slate-300'}>{r.variance === null ? '—' : signed(r.variance)}</span>,
        },
      ]}
      rows={rows}
      searchKeys={['coil', 'message', 'customer', 'title']}
      searchPlaceholder="Search coil, customer, detail…"
      initialSort={{ key: 'severity', dir: 'asc' }}
      empty="No exceptions for the selected filters 🎉"
      toolbar={
        <>
          <div className="inline-flex rounded-lg bg-slate-100 p-0.5">
            {['all', 'critical', 'warning', 'info'].map((s) => (
              <button key={s} onClick={() => setSev(s)}
                className={`rounded-md px-2.5 py-1 text-xs font-medium capitalize transition ${sev === s ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}>
                {s} <span className="tabular ml-0.5 text-slate-400">{counts[s]}</span>
              </button>
            ))}
          </div>
          <select value={rule} onChange={(e) => setRule(e.target.value)} className={`${select} max-w-[260px]`}>
            <option value="all">All rules</option>
            {rules.map((r) => <option key={r.code} value={r.code}>{r.title} ({r.n})</option>)}
          </select>
          {!hideCustomer && customers && (
            <select value={cust} onChange={(e) => setCust(e.target.value)} className={select}>
              <option value="all">All customers</option>
              {customers.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          )}
          {(sev !== 'all' || rule !== 'all' || cust !== 'all') && (
            <button onClick={() => { setSev('all'); setRule('all'); setCust('all') }} className="text-xs font-medium text-brand-600 hover:underline">
              Clear
            </button>
          )}
        </>
      }
    />
  )
}
