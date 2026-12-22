import clsx from 'clsx'
import { Inbox, Loader2, Mail, Search, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { mailApi } from '../../lib/mail'
import { Card } from '../ui'
import MailList from './MailList'
import MailReader from './MailReader'

const PAGE = 50

/** Two-pane mailbox: searchable list on the left, reader on the right (one pane at a time on small screens). */
export default function MailWorkspace({ params, header, customers, selectedId, setSelectedId, reloadKey, onReply, onChanged, showCustomer = true, emptyTitle = 'No emails here', emptyText, prefs = {}, rights = {} }) {
  const [q, setQ] = useState('')
  const [qd, setQd] = useState('')
  const [unread, setUnread] = useState(false)
  const [data, setData] = useState(null)
  const [more, setMore] = useState(false)
  const [error, setError] = useState(null)
  const ctl = useRef(null)
  const nav = useNavigate()
  const key = JSON.stringify(params)

  useEffect(() => { const t = setTimeout(() => setQd(q.trim()), 250); return () => clearTimeout(t) }, [q])

  const load = useCallback((silent) => {
    ctl.current?.abort()
    const c = new AbortController()
    ctl.current = c
    if (!silent) setData(null)
    setError(null)
    mailApi.list({ ...params, q: qd, unread, limit: PAGE, offset: 0 }, c.signal)
      .then(setData)
      .catch((e) => { if (e.name !== 'AbortError') setError(e.message) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, qd, unread])

  useEffect(() => { load(false) }, [load])
  useEffect(() => { if (reloadKey) load(true) }, [reloadKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const loadMore = async () => {
    setMore(true)
    try {
      const r = await mailApi.list({ ...params, q: qd, unread, limit: PAGE, offset: data.items.length })
      setData((d) => ({ ...r, items: [...d.items, ...r.items.filter((x) => !d.items.some((y) => y.id === x.id))] }))
    } finally { setMore(false) }
  }

  const changed = (id, patch) => {
    if (patch.box && ['archive', 'inbox', 'trash', 'delete', 'delete_forever', 'spam', 'not_spam', 'untrash'].includes(patch.box) && !['archive', 'inbox'].includes(patch.box)) {
      setData((d) => (d ? { ...d, items: d.items.filter((x) => x.id !== id), total: d.total - 1 } : d))
      onChanged?.(id, patch)
      return
    }
    setData((d) => (d ? { ...d, items: d.items.map((x) => (x.id === id ? { ...x, ...patch } : x)), unread: patch.seen === true ? Math.max(0, d.unread - (d.items.find((x) => x.id === id && !x.seen) ? 1 : 0)) : d.unread } : d))
    onChanged?.(id, patch)
  }

  return (
    <Card className="flex h-[calc(100vh-14rem)] min-h-[560px] overflow-hidden">
      {/* list */}
      <div className={clsx('flex w-full shrink-0 flex-col border-r border-slate-200 lg:w-[380px] xl:w-[420px]', selectedId && 'max-lg:hidden')}>
        {header}
        <div className="flex items-center gap-2 border-b border-slate-200 px-3 py-2.5">
          <div className="relative flex-1">
            <Search size={14} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search sender, subject, coil, file…" className="h-8 w-full rounded-md bg-slate-100 pr-7 pl-8 text-[13px] outline-none placeholder:text-slate-400 focus:bg-white focus:ring-2 focus:ring-brand-500" />
            {q && <button onClick={() => setQ('')} className="absolute top-1/2 right-1.5 -translate-y-1/2 rounded p-0.5 text-slate-400 hover:text-slate-700"><X size={13} /></button>}
          </div>
          <button onClick={() => setUnread((v) => !v)} className={clsx('h-8 shrink-0 rounded-md px-2.5 text-[12px] font-medium ring-1 ring-inset', unread ? 'bg-brand-900 text-white ring-brand-900' : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50')}>
            Unread{data ? ` · ${data.unread}` : ''}
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {error && <div className="p-6 text-sm text-red-600">{error}</div>}
          {!data && !error && <div className="flex items-center justify-center gap-2 py-20 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Loading…</div>}
          {data && data.items.length === 0 && (
            <div className="flex flex-col items-center px-6 py-16 text-center">
              <div className="mb-3 rounded-2xl bg-slate-100 p-3.5 text-slate-400"><Inbox size={24} /></div>
              <div className="text-sm font-semibold text-slate-800">{qd || unread ? 'Nothing matches' : emptyTitle}</div>
              {(emptyText && !qd && !unread) && <div className="mt-1 max-w-xs text-[12.5px] text-slate-500">{emptyText}</div>}
            </div>
          )}
          {data && data.items.length > 0 && (
            <>
              <MailList items={data.items} selectedId={selectedId} onSelect={setSelectedId} showCustomer={showCustomer} />
              {data.items.length < data.total && (
                <div className="p-3 text-center">
                  <button onClick={loadMore} disabled={more} className="text-[12.5px] font-medium text-brand-600 hover:underline">
                    {more ? 'Loading…' : `Show more (${data.total - data.items.length} older)`}
                  </button>
                </div>
              )}
            </>
          )}
        </div>
        {data && <div className="border-t border-slate-100 px-4 py-1.5 text-[11px] text-slate-400">{data.total} email{data.total === 1 ? '' : 's'}</div>}
      </div>
      {/* reader */}
      <div className={clsx('min-w-0 flex-1', !selectedId && 'max-lg:hidden')}>
        {selectedId ? (
          <MailReader key={selectedId} id={selectedId} customers={customers} prefs={prefs} rights={rights} onReply={onReply} onChanged={changed} onSelect={setSelectedId} onBack={() => setSelectedId(null)}
            onSearch={(text) => nav(`/mail?q=${encodeURIComponent(text)}`)} />
        ) : (
          <div className="flex h-full flex-col items-center justify-center text-center">
            <div className="mb-3 rounded-2xl bg-brand-50 p-4 text-brand-600"><Mail size={26} /></div>
            <div className="text-sm font-semibold text-slate-800">Select an email to read</div>
            <div className="mt-1 text-[12.5px] text-slate-500">Reply, forward or file it under a customer from here.</div>
          </div>
        )}
      </div>
    </Card>
  )
}
