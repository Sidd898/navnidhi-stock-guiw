import clsx from 'clsx'
import { HelpCircle, Inbox, PenSquare, Settings2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Composer from '../components/mail/Composer'
import MailSetup from '../components/mail/MailSetup'
import MailWorkspace from '../components/mail/MailWorkspace'
import { Button, Card, PageHeader, Spinner } from '../components/ui'
import { CATEGORY, CATEGORY_IDS, mailApi, mailTime } from '../lib/mail'
import { notifyMailChanged, useMailStatus } from '../lib/useMail'
import { ConnectionPanel, SyncButton, useCustomers } from './Mail'

function CustomerCard({ c, active, onClick, label, sub }) {
  const cats = CATEGORY_IDS.filter((k) => c.categories?.[k]?.n)
  return (
    <button onClick={onClick}
      className={clsx('flex w-44 shrink-0 flex-col rounded-xl border p-3 text-left transition',
        active ? 'border-brand-600 bg-brand-900 text-white shadow-md' : 'border-slate-200 bg-white hover:border-brand-200 hover:shadow-sm',
        !c.total && !active && 'opacity-60')}>
      <div className="flex items-center gap-2">
        <span className={clsx('truncate text-sm font-semibold', active ? 'text-white' : 'text-slate-900')}>{label}</span>
        {c.unread > 0 && <span className={clsx('ml-auto rounded-full px-1.5 py-px text-[10.5px] font-semibold', active ? 'bg-white text-brand-900' : 'bg-brand-600 text-white')}>{c.unread}</span>}
      </div>
      <div className={clsx('truncate text-[11px]', active ? 'text-brand-100/80' : 'text-slate-500')}>{sub}</div>
      <div className="mt-2 flex items-baseline gap-1.5">
        <span className={clsx('text-xl font-semibold tabular-nums', active ? 'text-white' : 'text-slate-900')}>{c.total}</span>
        <span className={clsx('text-[11px]', active ? 'text-brand-100/80' : 'text-slate-500')}>email{c.total === 1 ? '' : 's'}{c.latest ? ` · ${mailTime(c.latest)}` : ''}</span>
      </div>
      <div className="mt-2 flex h-1.5 w-full overflow-hidden rounded-full bg-slate-200/60">
        {cats.map((k) => <span key={k} className={CATEGORY[k].dot} style={{ width: `${(100 * c.categories[k].n) / c.total}%` }} />)}
      </div>
    </button>
  )
}

export default function CustomerMail() {
  const mail = useMailStatus()
  const customers = useCustomers()
  const [sp, setSp] = useSearchParams()
  const cust = sp.get('c') || 'all'
  const cat = sp.get('cat') || 'all'
  const selected = sp.get('m') ? Number(sp.get('m')) : null
  const [sum, setSum] = useState(null)
  const [compose, setCompose] = useState(null)
  const [panel, setPanel] = useState(false)
  const [reload, setReload] = useState(0)
  const upd = (f) => setSp((p) => { const n = new URLSearchParams(p); f(n); return n }, { replace: true })
  const loadSum = useCallback(() => { mailApi.customers().then(setSum).catch(() => {}) }, [])
  useEffect(() => { loadSum() }, [loadSum, mail.tick, reload])

  const st = mail.status
  if (!st && !mail.error) return <Spinner />
  const s = st?.settings

  const all = sum && {
    total: sum.customers.reduce((a, c) => a + c.total, 0), unread: sum.customers.reduce((a, c) => a + c.unread, 0),
    latest: sum.customers.map((c) => c.latest).filter(Boolean).sort().at(-1),
    categories: Object.fromEntries(CATEGORY_IDS.map((k) => [k, { n: sum.customers.reduce((a, c) => a + (c.categories[k]?.n || 0), 0) }])),
  }
  const current = cust === 'all' ? all : cust === 'none' ? sum?.unassigned : sum?.customers.find((c) => c.code === cust)
  const params = cust === 'all' ? { box: 'customers', category: cat } : cust === 'none' ? { box: 'unassigned', category: cat } : { box: 'all', customer: cust, category: cat }
  const catOptions = [{ id: 'all', label: 'All', n: current?.total }, ...CATEGORY_IDS.map((k) => ({ id: k, label: CATEGORY[k].label, n: current?.categories?.[k]?.n || 0 }))]

  return (
    <div>
      <PageHeader
        eyebrow="Communication"
        title="Customer Mail"
        subtitle="Job-work customer emails sorted by customer — plans & work orders, billing, dispatch and stock kept apart."
        actions={s?.configured && (
          <>
            <SyncButton mail={mail} />
            {st.rights?.settings && <Button variant="ghost" onClick={() => setPanel((v) => !v)} title="Connection & sorting settings"><Settings2 size={15} /></Button>}
            <Button variant="secondary" as={Link} to="/mail"><Inbox size={15} /> All email</Button>
            {st.rights?.compose !== false && <Button onClick={() => setCompose({ mode: 'new' })}><PenSquare size={15} /> Compose</Button>}
          </>
        )}
      />
      {mail.error && !st && <Card className="p-6 text-sm text-slate-600">Email is not available for your account — ask the admin to share it in Email → Settings → Who can do what.</Card>}
      {s && !s.configured && (st.rights?.settings ? <MailSetup status={st} onRecheck={mail.refresh} /> : <Card className="p-6 text-sm text-slate-600">The company mailbox is not connected yet — ask the admin.</Card>)}
      {s?.configured && (
        <>
          {panel && <ConnectionPanel status={st} onClose={() => setPanel(false)} onResorted={() => setReload((k) => k + 1)} />}
          <div className="no-scrollbar -mx-1 mb-4 flex gap-2.5 overflow-x-auto px-1 pb-1">
            {sum ? (
              <>
                <CustomerCard c={all} label="All customers" sub="Every matched email" active={cust === 'all'} onClick={() => upd((n) => { n.delete('c'); n.delete('m') })} />
                {sum.customers.map((c) => (
                  <CustomerCard key={c.code} c={c} label={c.code} sub={c.name !== c.code ? c.name : 'Job work customer'} active={cust === c.code} onClick={() => upd((n) => { n.set('c', c.code); n.delete('m') })} />
                ))}
                <CustomerCard c={sum.unassigned} label="Not matched" sub="File these by hand" active={cust === 'none'} onClick={() => upd((n) => { n.set('c', 'none'); n.delete('m') })} />
              </>
            ) : <div className="h-[118px]" />}
          </div>
          <MailWorkspace
            params={params}
            header={(
              <div className="border-b border-slate-200 px-3 py-2.5">
                <div className="flex flex-wrap gap-1">
                  {catOptions.map((o) => (
                    <button key={o.id} onClick={() => upd((n) => { if (o.id === 'all') n.delete('cat'); else n.set('cat', o.id); n.delete('m') })}
                      className={clsx('inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[12px] font-medium transition',
                        cat === o.id ? 'bg-brand-900 text-white' : 'text-slate-600 hover:bg-slate-100')}>
                      {o.id !== 'all' && <span className={clsx('h-1.5 w-1.5 rounded-full', CATEGORY[o.id].dot)} />}
                      {o.label}
                      {o.n !== undefined && <span className={clsx('tabular-nums', cat === o.id ? 'text-white/70' : 'text-slate-400')}>{o.n}</span>}
                    </button>
                  ))}
                </div>
              </div>
            )}
            customers={customers}
            showCustomer={cust === 'all'}
            selectedId={selected}
            setSelectedId={(id) => upd((n) => { if (id) n.set('m', id); else n.delete('m') })}
            reloadKey={mail.tick + reload}
            prefs={st.prefs}
            rights={st.rights}
            onReply={setCompose}
            onChanged={(id, patch) => { notifyMailChanged(); if ('customer_code' in patch || 'category' in patch || 'seen' in patch) loadSum() }}
            emptyTitle={cust === 'none' ? 'Every email is matched to a customer' : 'No emails for this selection'}
            emptyText={cust === 'none' ? undefined : 'Emails are matched by customer name, attached work orders, coil numbers and the domains in .env (MAIL_CUSTOMER_DOMAINS).'}
          />
          <div className="mt-3 flex items-start gap-1.5 text-[12px] text-slate-500">
            <HelpCircle size={13} className="mt-px shrink-0" />
            <span>Sorting uses the sender, customer names in the subject and attachments, work orders attached to the mail, coil numbers from the RM register and earlier mail in the same conversation. Use <b>Change</b> on any email to file it by hand — the app keeps your choice.</span>
          </div>
        </>
      )}
      {compose && <Composer key={compose.draft_id || compose.id || 'new'} start={compose} prefs={st?.prefs} rights={st?.rights} onClose={() => setCompose(null)} onReopen={setCompose} onSent={() => { setReload((k) => k + 1); notifyMailChanged() }} />}
    </div>
  )
}
