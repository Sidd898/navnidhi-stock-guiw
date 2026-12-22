import clsx from 'clsx'
import {
  AlertOctagon, Archive, ArchiveRestore, BarChart3, Brain, Building2, ChevronDown, ListChecks, Factory, ChevronLeft, ChevronRight, File, Inbox, Loader2, Mail as MailIcon,
  MailOpen, Mails, Menu, Pencil, RefreshCcw, Search, Send, Settings, SlidersHorizontal, Star, Tag, Trash2, Truck, Users, X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import Composer from '../components/mail/Composer'
import GmailList, { Check } from '../components/mail/GmailList'
import MailReader, { ImportantMark } from '../components/mail/MailReader'
import MailSetup from '../components/mail/MailSetup'
import { LabelMenu, labelState, MenuItem, Popover } from '../components/mail/Menus'
import { SyncButton, useCustomers } from '../components/mail/shared'
import { useToast } from '../components/Toast'
import { Button, Card, Spinner } from '../components/ui'
import { BOX_LABEL, CATEGORY, mailApi, mailTime, STOCK } from '../lib/mail'
import { MAIL_EVENT, notifyMailChanged, useMailStatus } from '../lib/useMail'
import { useTabActiveRef } from '../lib/tabs'

export { ConnectionPanel, SyncButton, useCustomers } from '../components/mail/shared'

const MOVING = new Set(['archive', 'inbox', 'trash', 'delete', 'delete_forever', 'spam', 'not_spam', 'untrash'])
const UNDO = { archive: 'inbox', inbox: 'archive', trash: 'untrash', spam: 'not_spam', not_spam: 'spam', untrash: 'trash' }
const DONE = {
  archive: ['Conversation archived', 'Conversations archived'], inbox: ['Moved to Inbox', 'Moved to Inbox'], trash: ['Moved to Trash', 'Moved to Trash'],
  delete_forever: ['Deleted forever', 'Deleted forever'], spam: ['Reported as spam', 'Reported as spam'], not_spam: ['Moved to Inbox', 'Moved to Inbox'],
  untrash: ['Restored to Inbox', 'Restored to Inbox'], read: ['Marked as read', 'Marked as read'], unread: ['Marked as unread', 'Marked as unread'],
  label_add: ['Label added', 'Label added'], label_remove: ['Label removed', 'Label removed'],
}
const PATCH = { read: { seen: true }, unread: { seen: false }, star: { flagged: true }, unstar: { flagged: false }, important: { important: true }, not_important: { important: false } }
const SMART = [
  { id: 'plan', label: 'Work orders & plans' }, { id: 'billing', label: 'Billing' }, { id: 'dispatch', label: 'Dispatch' }, { id: 'stock', label: 'Stock & RM' },
]
const OPERATORS = [
  ['from:ngindia.com', 'Sender (name, address or domain)'], ['to:accounts', 'Recipient'], ['subject:invoice', 'Words in the subject'],
  ['has:attachment', 'Has a file'], ['filename:xlsx', 'File name or type'], ['is:unread', 'unread / read / starred / important'],
  ['in:anywhere', 'inbox / sent / spam / trash / anywhere'], ['label:Accounts', 'With a label'], ['customer:NG', 'Filed under a customer (none = unmatched)'],
  ['type:billing', 'plan / billing / dispatch / stock / other'], ['stock:lodha', 'Lodha stock or jobwork (work orders & billing)'], ['wo:NSL-1320', 'Work order number (brain)'], ['invoice:1450', 'Invoice number (brain)'],
  ['vehicle:MH46AF7781', 'Vehicle number (brain)'], ['coil:12345', 'Coil number (brain)'], ['lr:55120', 'LR number (brain)'], ['has:data', 'Any data found by the brain'],
  ['after:2026/12/01', 'Sent on or after (also before:)'], ['newer_than:7d', 'Last 7 days (d / m / y; also older_than:)'], ['larger:5M', 'Bigger than (also smaller:)'],
  ['-from:newsletter', 'A minus sign excludes'],
]
const SHORTCUTS = [['c', 'Compose'], ['/', 'Search'], ['j / k', 'Older / newer'], ['o or Enter', 'Open'], ['u', 'Back to the list'], ['x', 'Select'], ['e', 'Archive'], ['#', 'Delete'], ['!', 'Report spam'], ['s', 'Star'], ['Shift+I / Shift+U', 'Mark read / unread'], ['r / a / f', 'Reply / reply all / forward'], ['Esc', 'Clear selection']]

// sub-filter inside a folder: Lodha / Job work inside Work orders & Billing, Work orders / Billing inside a stock
const STOCK_SPLIT = new Set(['plan', 'billing'])
function subTabsFor(view) {
  if (view.startsWith('stock:')) return [{ id: '', label: 'All' }, { id: 'plan', label: 'Work orders' }, { id: 'billing', label: 'Billing' }]
  if (view.startsWith('cat:') && STOCK_SPLIT.has(view.slice(4))) return [{ id: '', label: 'All' }, { id: 'lodha', label: 'Lodha stock' }, { id: 'jobwork', label: 'Job work stock' }]
  return null
}
function viewParams(view, q, sub) {
  if (q) return { box: 'all', q }
  if (view.startsWith('label:')) return { box: 'all', label: view.slice(6) }
  if (view.startsWith('stock:')) return { box: 'all', stock: view.slice(6), ...(sub ? { category: sub } : {}) }
  if (view.startsWith('cat:')) return { box: 'all', category: view.slice(4), ...(sub && STOCK_SPLIT.has(view.slice(4)) ? { stock: sub } : {}) }
  if (view.startsWith('cust:')) return { box: 'all', customer: view.slice(5) }
  return { box: view }
}
function viewTitle(view, q, customers) {
  if (q) return 'Search results'
  if (view.startsWith('label:')) return view.slice(6)
  if (view.startsWith('stock:')) return STOCK[view.slice(6)]?.label || 'Stock'
  if (view.startsWith('cat:')) return SMART.find((s) => s.id === view.slice(4))?.label || CATEGORY[view.slice(4)]?.label || 'Category'
  if (view.startsWith('cust:')) { const c = view.slice(5); return customers.find((x) => x.code === c)?.name || c }
  return BOX_LABEL[view] || 'Inbox'
}

function NavItem({ icon: Icon, label, count, bold, active, onClick, testid, iconNode }) {
  return (
    <button onClick={onClick} data-testid={testid}
      className={clsx('flex h-8 w-full items-center gap-3.5 rounded-r-full pr-3 pl-5 text-left text-[13.5px] transition-colors', active ? 'bg-sky-200/70 font-semibold text-slate-900' : 'text-slate-700 hover:bg-slate-200/60')}>
      {iconNode || (Icon && <Icon size={17} className="shrink-0" />)}
      <span className={clsx('min-w-0 flex-1 truncate', bold && !active && 'font-semibold text-slate-900')}>{label}</span>
      {count > 0 && <span className={clsx('text-[12px]', bold ? 'font-semibold text-slate-900' : 'text-slate-500')}>{count > 9999 ? '9999+' : count.toLocaleString('en-IN')}</span>}
    </button>
  )
}

function Section({ title, children, open: initial = true, action }) {
  const [open, setOpen] = useState(initial)
  return (
    <div className="mt-4">
      <div className="flex items-center pr-3 pl-5">
        <button onClick={() => setOpen((v) => !v)} className="flex flex-1 items-center gap-1 text-[12px] font-semibold tracking-wide text-slate-500 hover:text-slate-800">
          <ChevronDown size={13} className={clsx('transition', !open && '-rotate-90')} />{title}
        </button>
        {action}
      </div>
      {open && <div className="mt-1">{children}</div>}
    </div>
  )
}

function Sidebar({ view, q, go, counts, prefs, rights, onCompose, isAdmin }) {
  const b = counts?.boxes || {}
  const cats = counts?.categories || {}
  const item = (id, Icon, label, count, bold, iconNode) => (
    <NavItem key={id} icon={Icon} iconNode={iconNode} label={label} count={count} bold={bold} active={!q && view === id} onClick={() => go(id)} testid={`mail-nav-${id.replace(/[^a-z0-9]+/gi, '-')}`} />
  )
  return (
    <div className="flex h-full flex-col">
      {rights.compose && (
        <div className="px-3 pt-1 pb-3">
          <button onClick={onCompose} data-testid="mail-compose-btn" className="inline-flex h-14 items-center gap-3 rounded-2xl bg-sky-100 pr-6 pl-5 text-[14px] font-semibold text-slate-800 shadow-sm transition hover:bg-sky-200/80 hover:shadow">
            <Pencil size={18} /> Compose
          </button>
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto pr-2 pb-4">
        {item('inbox', Inbox, 'Inbox', b.inbox, b.inbox > 0)}
        {item('starred', Star, 'Starred', b.starred)}
        {item('important', null, 'Important', b.important, b.important > 0, <span className="flex w-[17px] justify-center"><ImportantMark on={false} /></span>)}
        {item('sent', Send, 'Sent', 0)}
        {item('drafts', File, 'Drafts', b.drafts, b.drafts > 0)}
        {item('all', Mails, 'All mail', 0)}
        {prefs.sync_spam_trash !== false && item('spam', AlertOctagon, 'Spam', b.spam, b.spam > 0)}
        {item('trash', Trash2, 'Trash', 0)}
        {prefs.auto_sort !== false && (
          <Section title="Stock" action={<span className="text-[10.5px] font-normal text-slate-400 normal-case" title="Work orders and billing details, sorted into Lodha stock and Job work stock">WO &amp; billing</span>}>
            {item('stock:lodha', null, 'Lodha stock', counts?.stocks?.lodha?.unread, counts?.stocks?.lodha?.unread > 0, <Building2 size={17} className="shrink-0 text-indigo-600" />)}
            {item('stock:jobwork', null, 'Job work stock', counts?.stocks?.jobwork?.unread, counts?.stocks?.jobwork?.unread > 0, <Factory size={17} className="shrink-0 text-teal-600" />)}
            {rights.processing && (
              <Link to="/work-orders?tab=email" data-testid="mail-nav-wo-queue" title="Job-work work orders from email that are not in processing yet — check and add several at once"
                className="flex h-8 w-full items-center gap-3.5 rounded-r-full pr-3 pl-5 text-left text-[13.5px] text-slate-700 transition-colors hover:bg-slate-200/60">
                <ListChecks size={17} className="shrink-0 text-sky-700" /><span className={clsx('min-w-0 flex-1 truncate', counts?.wo_queue > 0 && 'font-semibold text-slate-900')}>WOs to process</span>
                {counts?.wo_queue > 0 && <span className="text-[12px] font-bold text-slate-900">{counts.wo_queue}</span>}
              </Link>
            )}
            {rights.processing && (
              <Link to="/dispatch?tab=email" data-testid="mail-nav-bill-queue" title="Job-work billing emails not dispatched yet — each one opens Dispatch pre-filled"
                className="flex h-8 w-full items-center gap-3.5 rounded-r-full pr-3 pl-5 text-left text-[13.5px] text-slate-700 transition-colors hover:bg-slate-200/60">
                <Truck size={17} className="shrink-0 text-brand-700" /><span className={clsx('min-w-0 flex-1 truncate', counts?.bill_queue > 0 && 'font-semibold text-slate-900')}>Bills to dispatch</span>
                {counts?.bill_queue > 0 && <span className="text-[12px] font-bold text-slate-900">{counts.bill_queue}</span>}
              </Link>
            )}
          </Section>
        )}
        {prefs.smart_labels !== false && (
          <Section title="Smart folders" action={<Brain size={13} className="text-sky-600" title="Sorted by the brain" />}>
            {SMART.map((s) => item(`cat:${s.id}`, null, s.label, cats[s.id]?.unread, cats[s.id]?.unread > 0, <span className={clsx('mx-[3px] h-2.5 w-2.5 shrink-0 rounded-full', CATEGORY[s.id].dot)} />))}
          </Section>
        )}
        {counts?.customers?.length > 0 && (
          <Section title="Customers" open={counts.customers.length <= 8}>
            {counts.customers.map((c) => item(`cust:${c.code}`, null, c.name && c.name !== c.code ? `${c.code} · ${c.name}` : c.code, c.unread, c.unread > 0,
              <span className="flex h-[17px] w-[17px] shrink-0 items-center justify-center rounded bg-brand-900 text-[8px] font-bold text-white">{c.code.slice(0, 2)}</span>))}
          </Section>
        )}
        <Section title="Labels" open={(counts?.labels || []).length <= 12}>
          {(counts?.labels || []).map((l) => item(`label:${l.name}`, Tag, l.name, l.unread, l.unread > 0))}
          {!(counts?.labels || []).length && <div className="pr-3 pl-5 text-[12px] text-slate-400">No labels yet. Select emails and use the label button.</div>}
        </Section>
        <div className="mt-4 border-t border-slate-200 pt-3">
          <Link to="/mail/insights" className="flex h-8 items-center gap-3.5 rounded-r-full pl-5 text-[13.5px] text-slate-700 hover:bg-slate-200/60" data-testid="mail-nav-insights"><BarChart3 size={17} /> Mail insights</Link>
          <Link to="/mail/customers" className="flex h-8 items-center gap-3.5 rounded-r-full pl-5 text-[13.5px] text-slate-700 hover:bg-slate-200/60"><Users size={17} /> Customer Mail</Link>
          {isAdmin && <Link to="/mail/settings" className="flex h-8 items-center gap-3.5 rounded-r-full pl-5 text-[13.5px] text-slate-700 hover:bg-slate-200/60" data-testid="mail-nav-settings"><Settings size={17} /> Settings</Link>}
        </div>
      </div>
    </div>
  )
}

function SearchBar({ q, onSearch, inputRef }) {
  const [v, setV] = useState(q)
  useEffect(() => setV(q), [q])
  const insert = (op, close) => { const nv = `${v.trim()} ${op.split(':')[0]}:`.trim(); setV(nv); close(); setTimeout(() => inputRef.current?.focus(), 0) }
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSearch(v.trim()) }} className="relative min-w-0 flex-1 max-w-3xl">
      <Search size={18} className="pointer-events-none absolute top-1/2 left-4 -translate-y-1/2 text-slate-500" />
      <input ref={inputRef} value={v} onChange={(e) => setV(e.target.value)} placeholder="Search mail — try wo:NSL-1320, from:ngindia.com, has:attachment" data-testid="mail-search"
        onKeyDown={(e) => { if (e.key === 'Escape') { e.currentTarget.blur(); if (q) onSearch('') } }}
        className="h-11 w-full rounded-full bg-slate-200/60 pr-20 pl-12 text-[14px] text-slate-800 outline-none placeholder:text-slate-500 focus:bg-white focus:shadow-md focus:ring-1 focus:ring-slate-200" />
      <div className="absolute top-1/2 right-2 flex -translate-y-1/2 items-center">
        {v && <button type="button" onClick={() => { setV(''); onSearch('') }} className="rounded-full p-2 text-slate-500 hover:bg-slate-200" title="Clear search"><X size={16} /></button>}
        <Popover align="right" width="w-[min(92vw,460px)]" button={({ toggle }) => <button type="button" onClick={toggle} className="rounded-full p-2 text-slate-500 hover:bg-slate-200" title="Search options"><SlidersHorizontal size={16} /></button>}>
          {({ close }) => (
            <div className="max-h-[70vh] overflow-y-auto px-1">
              <div className="px-3 pt-1 pb-2 text-[11px] font-semibold tracking-wide text-slate-400 uppercase">Search operators — click to add</div>
              <div className="grid gap-px">
                {OPERATORS.map(([op, d]) => (
                  <button key={op} type="button" onClick={() => insert(op, close)} className="flex items-baseline gap-3 rounded px-3 py-1 text-left hover:bg-slate-50">
                    <code className="w-40 shrink-0 text-[12px] font-semibold text-brand-700">{op}</code><span className="text-[12px] text-slate-600">{d}</span>
                  </button>
                ))}
              </div>
              <div className="mt-2 border-t border-slate-100 px-3 pt-2 pb-1 text-[11px] font-semibold tracking-wide text-slate-400 uppercase">Keyboard shortcuts</div>
              <div className="grid grid-cols-2 gap-x-4 gap-y-0.5 px-3 pb-2 text-[12px] text-slate-600">
                {SHORTCUTS.map(([k, d]) => <div key={k} className="flex gap-2"><kbd className="shrink-0 rounded bg-slate-100 px-1 font-mono text-[11px] text-slate-700">{k}</kbd>{d}</div>)}
              </div>
            </div>
          )}
        </Popover>
      </div>
    </form>
  )
}

function DraftsList({ onOpen, reloadKey, rights }) {
  const toast = useToast()
  const [items, setItems] = useState(null)
  const load = useCallback(() => mailApi.drafts().then((r) => setItems(r.items)).catch((e) => toast.error('Could not load drafts', e.message)), [toast])
  useEffect(() => { load() }, [load, reloadKey])
  const del = async (d) => {
    try { await mailApi.draftDelete(d.id); setItems((xs) => xs.filter((x) => x.id !== d.id)); notifyMailChanged(); toast.info('Draft discarded') } catch (e) { toast.error('Could not discard', e.message) }
  }
  if (!items) return <div className="flex items-center justify-center gap-2 py-20 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Loading…</div>
  if (!items.length) return <div className="py-20 text-center text-[13px] text-slate-500">You don't have any saved drafts.<div className="mt-1 text-[12px] text-slate-400">Saving a draft allows you to keep a message you aren't ready to send yet.</div></div>
  return (
    <ul data-testid="drafts-list">
      {items.map((d) => (
        <li key={d.id} onClick={() => onOpen(d)} className="group relative flex h-11 cursor-pointer items-center gap-3 border-b border-slate-100 px-5 text-[13.5px] hover:shadow-[0_1px_2px_0_rgba(60,64,67,.3)]">
          <span className="w-44 shrink-0 truncate"><span className="text-red-600">Draft</span> <span className="text-slate-700">{d.to_addrs || '(no recipient)'}</span></span>
          <span className="min-w-0 flex-1 truncate"><span className="text-slate-900">{d.subject || '(no subject)'}</span> <span className="text-slate-500">– {(d.body || '').replace(/\s+/g, ' ').slice(0, 160)}</span></span>
          <span className="w-16 shrink-0 text-right text-[12px] text-slate-500 group-hover:invisible">{mailTime(d.updated_at)}</span>
          {rights.compose && <button onClick={(e) => { e.stopPropagation(); del(d) }} className="absolute right-3 hidden rounded-full p-1.5 text-slate-600 hover:bg-slate-200 group-hover:block" title="Discard draft"><Trash2 size={16} /></button>}
        </li>
      ))}
    </ul>
  )
}

function GmailApp({ mail, customers }) {
  const toast = useToast()
  const { isAdmin } = useAuth()
  const st = mail.status
  const prefs = st.prefs || {}
  const rights = st.rights || {}
  const conv = prefs.conversation_view !== false
  const split = prefs.reading_pane === 'right'
  const [sp, setSp] = useSearchParams()
  const view = sp.get('box') || 'inbox'
  const q = sp.get('q') || ''
  const sub = sp.get('sub') || ''
  const page = Math.max(1, Number(sp.get('p')) || 1)
  const openId = sp.get('m') ? Number(sp.get('m')) : null
  const [counts, setCounts] = useState(null)
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)
  const [selected, setSelected] = useState(() => new Set())
  const [cursor, setCursor] = useState(null)
  const [compose, setCompose] = useState(null)
  const [navOpen, setNavOpen] = useState(false)
  const [reload, setReload] = useState(0)
  const [readerKey, setReaderKey] = useState(0)
  const lastClicked = useRef(null)
  const searchRef = useRef(null)
  const ctl = useRef(null)
  const params = useMemo(() => viewParams(view, q, sub), [view, q, sub])
  const key = JSON.stringify(params)

  const upd = useCallback((f, replace = false) => setSp((p) => { const n = new URLSearchParams(p); f(n); return n }, { replace }), [setSp])
  const go = (v) => { setNavOpen(false); upd((n) => { n.set('box', v); n.delete('q'); n.delete('p'); n.delete('m'); n.delete('sub') }) }
  const setSub = (v) => upd((n) => { if (v) n.set('sub', v); else n.delete('sub'); n.delete('p'); n.delete('m') })
  const search = (text) => upd((n) => { if (text) n.set('q', text); else n.delete('q'); n.delete('p'); n.delete('m') })
  const setPage = (p) => upd((n) => { if (p > 1) n.set('p', p); else n.delete('p'); n.delete('m') })
  const openMsg = useCallback((id) => upd((n) => { if (id) n.set('m', id); else n.delete('m') }, !!split), [upd, split])

  const loadCounts = useCallback(() => mailApi.counts().then(setCounts).catch(() => {}), [])
  useEffect(() => {
    loadCounts()
    window.addEventListener(MAIL_EVENT, loadCounts)
    return () => window.removeEventListener(MAIL_EVENT, loadCounts)
  }, [loadCounts])

  const load = useCallback((silent) => {
    if (view === 'drafts' && !q) { setData(null); return }
    ctl.current?.abort()
    const c = new AbortController()
    ctl.current = c
    if (!silent) setLoading(true)
    setError(null)
    mailApi.list({ ...params, page, conversations: conv ? 'true' : 'false' }, c.signal)
      .then((r) => { setData(r); setLoading(false) })
      .catch((e) => { if (e.name !== 'AbortError') { setError(e.message); setLoading(false) } })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, page, conv])
  useEffect(() => { setSelected(new Set()); setCursor(null); load(false) }, [load])
  useEffect(() => { if (mail.tick || reload) { load(true); loadCounts() } }, [mail.tick, reload]) // eslint-disable-line react-hooks/exhaustive-deps

  const items = useMemo(() => data?.items || [], [data])
  const byId = useMemo(() => Object.fromEntries(items.map((m) => [m.id, m])), [items])
  const selItems = items.filter((m) => selected.has(m.id))
  const allSel = items.length > 0 && selItems.length === items.length

  const patchItems = (ids, patch) => setData((d) => (d ? { ...d, items: d.items.map((x) => (ids.includes(x.id) ? { ...x, ...(typeof patch === 'function' ? patch(x) : patch) } : x)) } : d))
  const removeItems = (ids) => setData((d) => (d ? { ...d, items: d.items.filter((x) => !ids.includes(x.id)), total: Math.max(0, d.total - ids.filter((i) => d.items.some((x) => x.id === i)).length) } : d))

  /** Every action goes through here: optimistic update, server call, undo toast, auto-advance. */
  const doAct = useCallback(async (action, ids, extra = {}) => {
    ids = ids.filter(Boolean)
    if (!ids.length) return
    let real = action
    if (action === 'delete') real = prefs.delete_action === 'forever' ? 'delete_forever' : 'trash'
    const n = ids.length
    const what = n === 1 ? 'this conversation' : `${n} conversations`
    if (!extra.confirmed && !extra.undo) {
      if (real === 'delete_forever' && !window.confirm(`Delete ${what} forever? This cannot be undone.`)) return
      if (real === 'trash' && prefs.confirm_delete && !window.confirm(`Delete ${what}?`)) return
    }
    // where to go next if the open email leaves the list
    let next = null
    const leaves = MOVING.has(real) && !((real === 'archive' || real === 'inbox') && view !== 'inbox' && !q)
    const goneFromView = leaves || (real === 'label_remove' && view === `label:${extra.label}`) || (view === 'starred' && real === 'unstar') || (view === 'important' && real === 'not_important')
    if (openId && ids.includes(openId) && goneFromView) {
      const idx = items.findIndex((x) => x.id === openId)
      const newer = items.slice(0, Math.max(0, idx)).reverse().find((x) => !ids.includes(x.id))
      const older = items.slice(idx + 1).find((x) => !ids.includes(x.id))
      next = prefs.auto_advance === 'list' ? null : prefs.auto_advance === 'previous' ? (older || null) : (newer || older || null)
    }
    const before = data
    if (goneFromView) removeItems(ids)
    else if (PATCH[real]) patchItems(ids, PATCH[real])
    else if (real === 'archive' || real === 'inbox') patchItems(ids, { box: real === 'archive' ? 'archive' : 'inbox' })
    else if (real === 'label_add') patchItems(ids, (x) => ({ labels: Array.from(new Set([...(x.labels || []), extra.label])) }))
    else if (real === 'label_remove') patchItems(ids, (x) => ({ labels: (x.labels || []).filter((l) => l !== extra.label) }))
    setSelected((s) => { const ns = new Set(s); ids.forEach((i) => ns.delete(i)); return ns })
    if (openId && ids.includes(openId) && goneFromView) openMsg(next?.id || null)
    try {
      await mailApi.act(ids, real, { threads: extra.threads ?? conv, label: extra.label })
      notifyMailChanged()
      if (!extra.undo && DONE[real]) {
        const undo = UNDO[real]
        const msg = DONE[real][n === 1 ? 0 : 1] + (n > 1 ? ` (${n})` : '')
        toast.info(msg, extra.label ? `“${extra.label}”` : undefined, undo ? { duration: 6000, action: { label: 'Undo', onClick: () => doAct(undo, ids, { undo: true }).then(() => setReload((k) => k + 1)) } } : undefined)
      }
    } catch (e) {
      toast.error('Could not update', e.message)
      setData(before)
      load(true)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefs, view, q, openId, items, data, conv, openMsg, toast, load])

  const quick = (action, m) => doAct(action, [m.id])
  const toggle = (id, shift) => {
    setSelected((s) => {
      const ns = new Set(s)
      if (shift && lastClicked.current != null) {
        const a = items.findIndex((x) => x.id === lastClicked.current)
        const b = items.findIndex((x) => x.id === id)
        if (a >= 0 && b >= 0) { const on = !s.has(id); items.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((x) => (on ? ns.add(x.id) : ns.delete(x.id))); lastClicked.current = id; return ns }
      }
      if (ns.has(id)) ns.delete(id); else ns.add(id)
      lastClicked.current = id
      return ns
    })
  }
  const selectBy = (f) => setSelected(new Set(items.filter(f).map((x) => x.id)))
  const open = (m) => { setCursor(m.id); openMsg(m.id) }
  const openIdx = openId ? items.findIndex((x) => x.id === openId) : -1
  const position = openIdx >= 0 ? {
    index: (data.offset || 0) + openIdx, total: data.total,
    onNewer: openIdx > 0 ? () => openMsg(items[openIdx - 1].id) : null,
    onOlder: openIdx < items.length - 1 ? () => openMsg(items[openIdx + 1].id) : null,
  } : null

  // keyboard shortcuts (Gmail's)
  const tabOn = useTabActiveRef()      // hidden app tab: ignore keys
  useEffect(() => {
    if (!prefs.keyboard_shortcuts) return undefined
    const k = (e) => { if (!tabOn.current) return;
      const t = e.target
      if (e.ctrlKey || e.metaKey || e.altKey || t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || compose) return
      if (document.querySelector('[aria-modal="true"]')) return   // a dialog is open (e.g. Show work order) — leave the keys to it
      const target = selected.size ? [...selected] : openId ? [openId] : cursor ? [cursor] : []
      const curIdx = items.findIndex((x) => x.id === (openId || cursor))
      const one = byId[target[0]]
      const keyMap = {
        c: () => rights.compose && setCompose({ mode: 'new' }),
        '/': () => searchRef.current?.focus(),
        j: () => { const nx = items[Math.min(items.length - 1, curIdx + 1)]; if (nx) { if (openId) openMsg(nx.id); else setCursor(nx.id) } },
        k: () => { const nx = items[Math.max(0, curIdx - 1)]; if (nx) { if (openId) openMsg(nx.id); else setCursor(nx.id) } },
        o: () => cursor && !openId && openMsg(cursor),
        Enter: () => cursor && !openId && openMsg(cursor),
        u: () => openId && openMsg(null),
        x: () => cursor && toggle(cursor, false),
        e: () => rights.archive && target.length && doAct(view === 'inbox' || (one && one.box === 'inbox') ? 'archive' : 'inbox', target),
        '#': () => rights.delete && target.length && doAct(view === 'trash' || view === 'spam' ? 'delete_forever' : 'delete', target),
        '!': () => rights.delete && target.length && view !== 'spam' && doAct('spam', target),
        s: () => rights.label && one && doAct(one.flagged ? 'unstar' : 'star', target),
        I: () => rights.label && target.length && doAct('read', target),
        U: () => rights.label && target.length && doAct('unread', target),
        Escape: () => setSelected(new Set()),
      }
      const f = keyMap[e.key]
      if (f) { e.preventDefault(); f() }
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  })

  const title = viewTitle(view, q, customers)
  const from = data ? (data.offset || 0) + 1 : 0
  const to = data ? (data.offset || 0) + items.length : 0
  const pages = data ? Math.max(1, Math.ceil(data.total / (data.limit || 50))) : 1
  const iconBtn = 'rounded-full p-2 text-slate-600 hover:bg-slate-200/70 hover:text-slate-900 disabled:opacity-30 disabled:hover:bg-transparent'
  const anyUnread = selItems.some((m) => !m.seen)
  const anyInbox = selItems.some((m) => m.box === 'inbox')
  const selIds = [...selected]
  const readerOpen = !!openId
  const showList = split || !readerOpen
  const box = params.box

  const toolbar = (
    <div className="flex h-12 shrink-0 items-center gap-0.5 border-b border-slate-100 pr-3 pl-2">
      <div className="flex items-center">
        <Check on={allSel} some={selected.size > 0 && !allSel} onClick={() => setSelected(allSel || selected.size ? new Set() : new Set(items.map((x) => x.id)))} label="Select all" />
        <Popover width="w-36" button={({ toggle: t }) => <button onClick={t} className="-ml-1.5 rounded p-0.5 text-slate-500 hover:bg-slate-200/70"><ChevronDown size={14} /></button>}>
          {({ close }) => (
            <>
              {[['All', () => true], ['None', () => false], ['Read', (m) => m.seen], ['Unread', (m) => !m.seen], ['Starred', (m) => m.flagged], ['Unstarred', (m) => !m.flagged]].map(([l, f]) => (
                <MenuItem key={l} onClick={() => { selectBy(f); close() }}>{l}</MenuItem>
              ))}
            </>
          )}
        </Popover>
      </div>
      {selected.size === 0 ? (
        <>
          <button onClick={() => { mail.sync().then(() => setReload((k) => k + 1)).catch((e) => toast.error('Sync failed', e.message)) }} className={iconBtn} title="Refresh — check for new mail" data-testid="mail-refresh">
            {mail.syncing ? <Loader2 size={17} className="animate-spin" /> : <RefreshCcw size={17} />}
          </button>
          {rights.label && box === 'inbox' && !q && items.some((m) => !m.seen) && (
            <button onClick={() => doAct('read', items.filter((m) => !m.seen).map((m) => m.id))} className={iconBtn} title="Mark all on this page as read"><MailOpen size={17} /></button>
          )}
        </>
      ) : (
        <div className="flex items-center gap-0.5" data-testid="mail-bulk-actions">
          {box === 'trash' ? (
            <>
              {rights.archive && <button onClick={() => doAct('untrash', selIds)} className={iconBtn} title="Restore to Inbox"><ArchiveRestore size={17} /></button>}
              {rights.delete_forever && <button onClick={() => doAct('delete_forever', selIds)} className="rounded-md px-2.5 py-1.5 text-[13px] font-medium text-slate-700 hover:bg-slate-200/70">Delete forever</button>}
            </>
          ) : box === 'spam' ? (
            <>
              {rights.archive && <button onClick={() => doAct('not_spam', selIds)} className="rounded-md px-2.5 py-1.5 text-[13px] font-medium text-slate-700 hover:bg-slate-200/70">Not spam</button>}
              {rights.delete_forever && <button onClick={() => doAct('delete_forever', selIds)} className="rounded-md px-2.5 py-1.5 text-[13px] font-medium text-slate-700 hover:bg-slate-200/70">Delete forever</button>}
            </>
          ) : (
            <>
              {rights.archive && anyInbox && <button onClick={() => doAct('archive', selIds.filter((i) => byId[i]?.box === 'inbox'))} className={iconBtn} title="Archive (e)" data-testid="bulk-archive"><Archive size={17} /></button>}
              {rights.archive && !anyInbox && <button onClick={() => doAct('inbox', selIds)} className={iconBtn} title="Move to Inbox"><Inbox size={17} /></button>}
              {rights.delete && <button onClick={() => doAct('spam', selIds)} className={iconBtn} title="Report spam (!)"><AlertOctagon size={17} /></button>}
              {(prefs.delete_action === 'forever' ? rights.delete_forever : rights.delete) && <button onClick={() => doAct('delete', selIds)} className={iconBtn} title="Delete (#)" data-testid="bulk-delete"><Trash2 size={17} /></button>}
            </>
          )}
          <span className="mx-1 h-5 w-px bg-slate-300" />
          {rights.label && <button onClick={() => doAct(anyUnread ? 'read' : 'unread', selIds)} className={iconBtn} title={anyUnread ? 'Mark as read' : 'Mark as unread'} data-testid="bulk-read">{anyUnread ? <MailOpen size={17} /> : <MailIcon size={17} />}</button>}
          {rights.label && box !== 'trash' && box !== 'spam' && (
            <LabelMenu labels={counts?.labels || []} current={labelState(selItems)} onApply={(a, label) => doAct(a, selIds, { label })}
              button={({ toggle: t }) => <button onClick={t} className={iconBtn} title="Labels" data-testid="bulk-label"><Tag size={17} /></button>} />
          )}
          {rights.label && (
            <Popover width="w-52" button={({ toggle: t }) => <button onClick={t} className={iconBtn} title="More"><ChevronDown size={17} /></button>}>
              {({ close }) => (
                <>
                  <MenuItem icon={MailOpen} onClick={() => { doAct('read', selIds); close() }}>Mark as read</MenuItem>
                  <MenuItem icon={MailIcon} onClick={() => { doAct('unread', selIds); close() }}>Mark as unread</MenuItem>
                  <MenuItem icon={Star} onClick={() => { doAct('star', selIds); close() }}>Add star</MenuItem>
                  <MenuItem icon={Star} onClick={() => { doAct('unstar', selIds); close() }}>Remove star</MenuItem>
                  <MenuItem onClick={() => { doAct('important', selIds); close() }}>Mark as important</MenuItem>
                  <MenuItem onClick={() => { doAct('not_important', selIds); close() }}>Mark as not important</MenuItem>
                </>
              )}
            </Popover>
          )}
          <span className="ml-2 text-[12px] text-slate-500">{selected.size} selected</span>
        </div>
      )}
      <div className="ml-auto flex items-center gap-1 text-[12px] text-slate-600">
        {data && data.total > 0 && <span className="mr-1 whitespace-nowrap" data-testid="mail-range">{from.toLocaleString('en-IN')}–{to.toLocaleString('en-IN')} of {data.total.toLocaleString('en-IN')}</span>}
        <button onClick={() => setPage(page - 1)} disabled={page <= 1} className={iconBtn} title="Newer"><ChevronLeft size={17} /></button>
        <button onClick={() => setPage(page + 1)} disabled={page >= pages} className={iconBtn} title="Older" data-testid="mail-next-page"><ChevronRight size={17} /></button>
      </div>
    </div>
  )

  const emptyBanner = (box === 'trash' || box === 'spam') && !q && data?.total > 0 && rights.delete_forever && (
    <div className="flex items-center justify-center gap-3 border-b border-slate-100 bg-slate-50 px-4 py-2.5 text-[13px] text-slate-600">
      {box === 'trash' ? 'Emails in Trash can be restored until you empty it.' : 'Emails in Spam are not shown anywhere else.'}
      <button onClick={async () => {
        if (!window.confirm(`Delete all ${data.total} email(s) in ${box === 'trash' ? 'Trash' : 'Spam'} forever? This cannot be undone.`)) return
        try { const r = await mailApi.empty(box); toast.success(`${box === 'trash' ? 'Trash' : 'Spam'} emptied`, `${r.count} email(s) deleted forever`); setReload((x) => x + 1); notifyMailChanged() } catch (e) { toast.error('Could not empty', e.message) }
      }} className="font-semibold text-brand-700 hover:underline" data-testid="mail-empty-box">Empty {box === 'trash' ? 'Trash' : 'Spam'} now</button>
    </div>
  )

  const listBody = view === 'drafts' && !q ? (
    <DraftsList reloadKey={reload + (counts?.boxes?.drafts || 0)} rights={rights} onOpen={(d) => setCompose({ mode: d.mode, draft_id: d.id })} />
  ) : error ? <div className="p-6 text-sm text-red-600">{error}</div>
    : !data ? <div className="flex items-center justify-center gap-2 py-20 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Loading…</div>
      : items.length === 0 ? (
        <div className="px-6 py-20 text-center">
          <div className="text-[14px] text-slate-600">{q ? 'No emails match your search.' : view === 'inbox' ? 'Your inbox is empty. 🎉' : `No emails in ${title}.`}</div>
          {q && <div className="mt-2 text-[12.5px] text-slate-500">Try fewer words, or <button onClick={() => search(`${q} in:anywhere`)} className="font-medium text-brand-700 hover:underline">search Spam and Trash too</button>.</div>}
          {!q && view === 'inbox' && !st.counts?.total && <div className="mt-2 text-[12.5px] text-slate-500">Press the refresh button to download your mail.</div>}
        </div>
      ) : (
        <GmailList items={items} box={box} selected={selected} onToggle={toggle} onOpen={open} activeId={openId} cursorId={cursor} wide={!split}
          prefs={prefs} rights={rights} onQuick={quick} showCustomer={!view.startsWith('cust:')} showStock={!view.startsWith('stock:')}
          onChanged={() => setReload((x) => x + 1)} />
      )

  return (
    <div className="flex h-[calc(100vh-5rem)] min-h-[560px] flex-col lg:h-[calc(100vh-5.5rem)]" data-testid="gmail">
      {/* top bar */}
      <div className="flex shrink-0 items-center gap-2 pb-2">
        <button onClick={() => setNavOpen((v) => !v)} className="rounded-full p-2.5 text-slate-600 hover:bg-slate-200/70 lg:hidden" title="Folders"><Menu size={19} /></button>
        <div className="hidden w-[244px] shrink-0 items-center gap-2 pl-4 lg:flex">
          <div className="rounded-lg bg-brand-900 p-1.5 text-white"><MailIcon size={16} /></div>
          <div className="min-w-0">
            <div className="text-[15px] leading-tight font-semibold text-slate-900">Email</div>
            <div className="truncate text-[11px] text-slate-500" title={st.settings?.address}>{st.settings?.address}</div>
          </div>
        </div>
        <SearchBar q={q} onSearch={search} inputRef={searchRef} />
        <div className="ml-auto flex items-center gap-1">
          <div className="max-md:hidden"><SyncButton mail={mail} /></div>
          {isAdmin && <Button variant="ghost" as={Link} to="/mail/settings" title="Email settings" className="rounded-full px-2.5"><Settings size={18} /></Button>}
        </div>
      </div>
      {st.sync?.last_error && (
        <div className="mb-2 flex items-start gap-2 rounded-lg bg-red-50 px-4 py-2 text-[12.5px] text-red-700 ring-1 ring-red-200">
          <span className="font-semibold">Mail sync problem:</span> <span className="min-w-0 flex-1">{st.sync.last_error}</span>
          {isAdmin && <Link to="/mail/settings?tab=account" className="shrink-0 font-medium underline">Check the connection</Link>}
        </div>
      )}
      {st.actions?.last_error && (
        <div className="mb-2 rounded-lg bg-amber-50 px-4 py-2 text-[12.5px] text-amber-800 ring-1 ring-amber-200">Some changes could not be saved to the mail server yet ({st.actions.last_error}). They are kept in the app and retried on the next sync.</div>
      )}
      <div className="flex min-h-0 flex-1">
        {/* sidebar */}
        <aside className={clsx('w-[244px] shrink-0', navOpen ? 'fixed inset-y-0 left-0 z-[65] bg-[#f6f8fc] pt-4 shadow-2xl' : 'max-lg:hidden')} data-testid="mail-sidebar">
          <Sidebar view={view} q={q} go={go} counts={counts} prefs={prefs} rights={rights} isAdmin={isAdmin} onCompose={() => { setNavOpen(false); setCompose({ mode: 'new' }) }} />
        </aside>
        {navOpen && <div className="fixed inset-0 z-[64] bg-black/30 lg:hidden" onClick={() => setNavOpen(false)} />}
        {/* main card */}
        <Card className="flex min-w-0 flex-1 overflow-hidden rounded-2xl">
          {showList && (
            <div className={clsx('flex min-w-0 flex-col', split && readerOpen ? 'w-[40%] max-w-[560px] min-w-[340px] border-r border-slate-200 max-lg:hidden' : 'flex-1')}>
              {toolbar}
              {q && data?.search?.length > 0 && (
                <div className="border-b border-slate-100 px-5 py-1.5 text-[12px] text-slate-500">Searching for {data.search.map((s) => <code key={s} className="mr-1 rounded bg-slate-100 px-1 text-slate-700">{s}</code>)}</div>
              )}
              {!q && view !== 'inbox' && <div className="px-5 pt-2 text-[12.5px] font-semibold text-slate-700">{title}</div>}
              {!q && subTabsFor(view) && (
                <div className="flex gap-1 border-b border-slate-100 px-4 pt-1.5 pb-2" data-testid="mail-subtabs">
                  {subTabsFor(view).map((t) => (
                    <button key={t.id || 'all'} onClick={() => setSub(t.id)} data-testid={`mail-subtab-${t.id || 'all'}`}
                      className={clsx('rounded-full px-3 py-1 text-[12px] font-medium ring-1 ring-inset transition',
                        sub === t.id ? (STOCK[t.id]?.tone || 'bg-sky-100 text-sky-800 ring-sky-600/20') : 'text-slate-600 ring-slate-200 hover:bg-slate-100')}>
                      {t.label}
                    </button>
                  ))}
                </div>
              )}
              {emptyBanner}
              <div className={clsx('min-h-0 flex-1 overflow-y-auto', loading && 'opacity-60')}>{listBody}</div>
            </div>
          )}
          {readerOpen && (
            <div className="min-w-0 flex-1">
              <MailReader key={`${openId}-${readerKey}`} id={openId} customers={customers} prefs={prefs} rights={rights} labels={counts?.labels || []} conversations={conv}
                onReply={(s) => setCompose(s)} onAct={(a, ids, extra) => doAct(a, ids, extra)} onSearch={(text) => search(text)}
                onChanged={(id, patch) => patchItems([id], patch)} onSelect={openMsg} onBack={() => openMsg(null)} position={position} />
            </div>
          )}
          {split && !readerOpen && items.length > 0 && view !== 'drafts' && (
            <div className="hidden w-[45%] flex-col items-center justify-center border-l border-slate-200 text-center xl:flex">
              <MailIcon size={36} className="text-slate-300" />
              <div className="mt-2 text-[13px] text-slate-500">No conversation selected</div>
            </div>
          )}
        </Card>
      </div>
      {compose && (
        <Composer key={compose.draft_id || compose.id || 'new'} start={compose} prefs={prefs} rights={rights}
          onClose={() => setCompose(null)} onReopen={(s) => setCompose(s)}
          onSent={() => { setReload((k) => k + 1); setReaderKey((k) => k + 1); loadCounts() }} />
      )}
    </div>
  )
}

export default function Mail() {
  const mail = useMailStatus()
  const customers = useCustomers()
  const st = mail.status
  if (!st && !mail.error) return <Spinner />
  if (mail.error && !st) {
    return (
      <Card className="mx-auto mt-10 max-w-lg p-8 text-center">
        <MailIcon size={28} className="mx-auto text-slate-300" />
        <div className="mt-3 text-sm font-semibold text-slate-800">Email is not available</div>
        <div className="mt-1 text-[13px] text-slate-500">The admin has not shared the company mailbox with your account. Ask them to allow it in Email → Settings → Who can do what.</div>
      </Card>
    )
  }
  if (!st.settings?.configured) {
    return (
      <div className="pt-4">
        <div className="mb-5">
          <div className="text-[12px] font-semibold tracking-wide text-brand-600 uppercase">Communication</div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Email</h1>
        </div>
        <MailSetup status={st} onRecheck={mail.refresh} />
      </div>
    )
  }
  return <GmailApp mail={mail} customers={customers} />
}
