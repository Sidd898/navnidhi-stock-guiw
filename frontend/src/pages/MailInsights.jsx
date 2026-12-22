import clsx from 'clsx'
import { ArrowLeft, Brain, Download, FileSpreadsheet, IndianRupee, Mail, MailWarning, Package, Truck } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { inr } from '../components/mail/BrainPanel'
import { CustomerChip } from '../components/mail/MailList'
import { Button, Card, KpiCard, PageHeader, Segmented, Spinner, Tabs } from '../components/ui'
import { mailApi, mailTime, STOCK } from '../lib/mail'

const RANGES = [{ id: 7, label: '7 days' }, { id: 30, label: '30 days' }, { id: 90, label: '90 days' }, { id: 365, label: '1 year' }]
const STOCKS = [{ id: '', label: 'All stock' }, { id: 'lodha', label: 'Lodha stock' }, { id: 'jobwork', label: 'Job work stock' }]
const COLS = {
  work_orders: [['wo', 'Work order'], ['coils', 'Coils'], ['sizes', 'Sizes'], ['wo_date', 'WO date'], ['file', 'File']],
  invoices: [['invoice', 'Invoice'], ['amount', 'Amount'], ['gstin', 'GSTIN'], ['file', 'File']],
  dispatch: [['vehicle', 'Vehicle'], ['lr', 'LR no.'], ['eway', 'E-way bill'], ['weight_mt', 'Weight (MT)']],
  stock: [['file', 'File'], ['coils', 'Coils'], ['weight_mt', 'Weight (MT)']],
}

function csv(rows, cols) {
  const head = ['Date', 'Stock', 'Customer', 'From', 'Subject', ...cols.map((c) => c[1])]
  const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`
  return [head.map(esc).join(','), ...rows.map((r) => [r.date, STOCK[r.stock]?.label || '', r.customer, r.from, r.subject, ...cols.map((c) => r[c[0]])].map(esc).join(','))].join('\r\n')
}

export default function MailInsights() {
  const nav = useNavigate()
  const [days, setDays] = useState(30)
  const [customer, setCustomer] = useState('')
  const [stock, setStock] = useState('')
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [tab, setTab] = useState('work_orders')
  useEffect(() => {
    setData(null)
    mailApi.insights({ days, customer, stock }).then(setData).catch((e) => setErr(e.message))
  }, [days, customer, stock])

  if (err) return <Card className="mt-6 p-6 text-sm text-red-600">{err}</Card>
  const rows = data?.tables?.[tab] || []
  const cols = COLS[tab]
  const download = () => {
    const blob = new Blob([`\ufeff${csv(rows, cols)}`], { type: 'text/csv;charset=utf-8' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `mail-${tab}-${days}d${stock ? `-${stock}` : ''}${customer ? `-${customer}` : ''}.csv`
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 1000)
  }
  const cell = (r, k) => {
    const v = r[k]
    if (v == null || v === '') return <span className="text-slate-300">—</span>
    if (k === 'amount') return <span className="font-medium text-slate-900 tabular-nums">{inr(v)}</span>
    if (k === 'weight_mt') return <span className="tabular-nums">{Number(v).toFixed(3)}</span>
    if (k === 'file') return <span className="inline-flex max-w-[240px] items-center gap-1 truncate"><FileSpreadsheet size={12} className="shrink-0 text-emerald-600" />{v}</span>
    if (['wo', 'invoice', 'vehicle', 'lr', 'eway', 'gstin'].includes(k)) return <span className="font-mono text-[12px] text-slate-800">{v}</span>
    return String(v)
  }

  return (
    <div>
      <PageHeader eyebrow="Email · Brain" title="Mail insights"
        subtitle="What the brain found in your email — work orders, invoices, vehicles and stock statements, ready to use."
        actions={<Button variant="secondary" as={Link} to="/mail"><ArrowLeft size={15} /> Back to Email</Button>} />
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <Segmented options={RANGES} value={days} onChange={setDays} />
        <span data-testid="insights-stock"><Segmented options={STOCKS} value={stock} onChange={setStock} /></span>
        <select value={customer} onChange={(e) => setCustomer(e.target.value)} className="h-8 rounded-lg bg-white px-2.5 text-[12.5px] ring-1 ring-slate-200 outline-none" data-testid="insights-customer">
          <option value="">All customers</option>
          {(data?.by_customer || []).filter((c) => c.customer).map((c) => <option key={c.customer} value={c.customer}>{c.customer} · {c.name}</option>)}
          {customer && !(data?.by_customer || []).some((c) => c.customer === customer) && <option value={customer}>{customer}</option>}
        </select>
      </div>
      {!data ? <Spinner /> : (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-5" data-testid="insights-kpis">
            <KpiCard label="Emails" value={data.emails} unit="" icon={Mail} sub={`${data.unread} unread`} />
            <KpiCard label="Work orders" value={data.tables.work_orders.length} unit="" icon={FileSpreadsheet} color="#2563eb" onClick={() => setTab('work_orders')} />
            <KpiCard label="Billing (sum)" value={data.billing_amount} unit="INR" icon={IndianRupee} color="#ea580c" sub={`${data.tables.invoices.length} invoice mails`} onClick={() => setTab('invoices')} />
            <KpiCard label="Dispatch mails" value={data.tables.dispatch.length} unit="" icon={Truck} color="#7c3aed" onClick={() => setTab('dispatch')} />
            <KpiCard label="Stock statements" value={data.tables.stock.length} unit="" icon={Package} color="#059669" sub={data.stock_weight_mt ? `${data.stock_weight_mt} MT mentioned` : undefined} onClick={() => setTab('stock')} />
          </div>
          <div className="mt-6 grid gap-5 xl:grid-cols-[1fr_360px]">
            <Card className="min-w-0 overflow-hidden">
              <div className="flex items-center gap-2 px-4 pt-2">
                <div className="min-w-0 flex-1"><Tabs tabs={Object.keys(COLS).map((k) => ({ id: k, label: data.labels?.[k] || k, count: data.tables[k].length }))} value={tab} onChange={setTab} /></div>
                <Button size="sm" variant="ghost" onClick={download} disabled={!rows.length} title="Download as CSV (opens in Excel)"><Download size={14} /> CSV</Button>
              </div>
              {rows.length === 0 ? (
                <div className="flex flex-col items-center py-16 text-center">
                  <MailWarning size={26} className="text-slate-300" />
                  <div className="mt-2 text-[13px] text-slate-500">Nothing found in the last {days} days.</div>
                </div>
              ) : (
                <div className="max-h-[60vh] overflow-auto">
                  <table className="w-full text-left text-[12.5px]" data-testid="insights-table">
                    <thead className="sticky top-0 bg-slate-50 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                      <tr><th className="px-4 py-2">Date</th><th className="px-2 py-2">Stock</th><th className="px-2 py-2">Customer</th>{cols.map((c) => <th key={c[0]} className="px-2 py-2 whitespace-nowrap">{c[1]}</th>)}<th className="px-2 py-2">Email</th></tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {rows.map((r, i) => (
                        <tr key={`${r.id}-${i}`} onClick={() => nav(`/mail?box=all&m=${r.id}`)} className={clsx('cursor-pointer hover:bg-sky-50/60', !r.seen && 'font-semibold')}>
                          <td className="px-4 py-2 whitespace-nowrap text-slate-500">{mailTime(r.date)}</td>
                          <td className="px-2 py-2">{STOCK[r.stock] ? <span className={clsx('rounded px-1.5 py-px text-[11px] font-semibold ring-1 ring-inset', STOCK[r.stock].tone)}>{STOCK[r.stock].short}</span> : <span className="text-slate-300">—</span>}</td>
                          <td className="px-2 py-2">{r.customer ? <CustomerChip code={r.customer} /> : <span className="text-slate-300">—</span>}</td>
                          {cols.map((c) => <td key={c[0]} className="px-2 py-2 text-slate-700">{cell(r, c[0])}</td>)}
                          <td className="max-w-[280px] truncate px-2 py-2 text-slate-600" title={r.subject}>{r.from} — {r.subject}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
            <Card className="p-5">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-900"><Brain size={16} className="text-sky-600" /> By customer</div>
              <div className="mt-3 divide-y divide-slate-100">
                {data.by_customer.map((c) => (
                  <button key={c.customer || 'none'} onClick={() => c.customer && setCustomer(c.customer === customer ? '' : c.customer)} className="flex w-full items-center gap-3 py-2.5 text-left hover:bg-slate-50">
                    {c.customer ? <CustomerChip code={c.customer} /> : <span className="rounded bg-slate-100 px-1.5 py-px text-[10.5px] text-slate-500">none</span>}
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[13px] font-medium text-slate-800">{c.name}</div>
                      <div className="text-[11.5px] text-slate-500">{c.work_orders} WO · {c.invoices} bills · {c.dispatch} dispatch · {c.stock} stock</div>
                    </div>
                    <div className="text-right">
                      <div className="text-[13px] font-semibold text-slate-900 tabular-nums">{c.emails}</div>
                      {c.amount > 0 && <div className="text-[11px] text-orange-700 tabular-nums">{inr(c.amount)}</div>}
                    </div>
                  </button>
                ))}
                {!data.by_customer.length && <div className="py-6 text-center text-[12.5px] text-slate-400">No emails in this period.</div>}
              </div>
            </Card>
          </div>
        </>
      )}
    </div>
  )
}
