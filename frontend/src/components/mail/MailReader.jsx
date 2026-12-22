import clsx from 'clsx'
import {
  AlertOctagon, Archive, ArchiveRestore, ArrowLeft, Check, ChevronDown, ChevronLeft, ChevronRight, Cog, CornerUpLeft, Download, FileSpreadsheet,
  FileText, Forward, HelpCircle, Image as ImageIcon, Inbox, Loader2, MailOpen, MoreVertical, Paperclip, Pencil, ReplyAll, ShieldCheck, Star,
  Tag, Trash2, Truck,
} from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CATEGORY, CATEGORY_IDS, fileSize, mailApi, mailFullTime, STOCK } from '../../lib/mail'
import { useToast } from '../Toast'
import { Button } from '../ui'
import { Avatar, CategoryChip, CustomerChip } from './MailList'
import BrainPanel from './BrainPanel'
import { LabelMenu, MenuItem, Popover } from './Menus'
import { notifyMailChanged } from '../../lib/useMail'
import { authUrl } from '../../lib/session'
import { useWorkOrderActions, WoButtons, woFromAttachment } from './WorkOrderActions'
import { BillDispatchPanel } from './BillDispatch'
import { useTabActiveRef } from '../../lib/tabs'

// inline images point at /api/mail/attachments/…; the iframe loads them itself, so they carry the session token
const withInlineAuth = (html) => (html || '').replace(/\/api\/mail\/attachments\/(\d+)\?inline=1/g, (u) => authUrl(u))

const REMOTE_IMG = /(<img\b[^>]*?\s)src\s*=\s*(["'])(https?:\/\/[^"']+)\2/gi
export function blockRemote(html) {
  let n = 0
  const out = (html || '').replace(REMOTE_IMG, (m, pre, q) => { n += 1; return `${pre}data-nv-blocked=${q}1${q} src=${q}data:image/gif;base64,R0lGODlhAQABAAAAACw=${q}` })
  return { html: out, blocked: n }
}

export function HtmlBody({ html: rawHtml, images = 'always' }) {
  const [allow, setAllow] = useState(images === 'always')
  const gated = allow ? { html: rawHtml, blocked: 0 } : blockRemote(rawHtml)
  const html = gated.html
  const ref = useRef(null)
  const [h, setH] = useState(160)
  const doc = `<!doctype html><html><head><meta charset="utf-8"><base target="_blank"><style>
    html,body{margin:0;padding:0;background:#fff} body{display:flow-root}
    body{font:14px/1.55 "Segoe UI",system-ui,-apple-system,Arial,sans-serif;color:#0f172a;word-wrap:break-word;overflow-wrap:anywhere}
    img{max-width:100%;height:auto} table{max-width:100%} pre{white-space:pre-wrap}
    a{color:#1d4f88} blockquote{margin:0 0 0 .6em;padding-left:.8em;border-left:2px solid #cbd5e1;color:#475569}
  </style></head><body>${withInlineAuth(html)}</body></html>`
  useEffect(() => {
    const el = ref.current
    if (!el) return undefined
    let ro
    const fit = () => {
      try {
        const b = el.contentDocument?.body
        if (b) setH(Math.max(40, Math.ceil(b.getBoundingClientRect().height) + 8))
      } catch { /* cross-origin — keep default */ }
    }
    const onLoad = () => {
      fit()
      try {
        ro = new ResizeObserver(fit)
        ro.observe(el.contentDocument.body)
        el.contentDocument.querySelectorAll('img').forEach((img) => img.addEventListener('load', fit))
      } catch { /* ignore */ }
    }
    el.addEventListener('load', onLoad)
    return () => { el.removeEventListener('load', onLoad); ro?.disconnect() }
  }, [html])
  // scripts are never allowed; same-origin only so the frame can be sized to its content
  return (
    <>
      {gated.blocked > 0 && (
        <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 px-3 py-2 text-[12.5px] text-slate-600 ring-1 ring-slate-200" data-testid="mail-images-blocked">
          <ImageIcon size={14} className="text-slate-400" /> {gated.blocked} picture{gated.blocked > 1 ? 's' : ''} from outside this email {gated.blocked > 1 ? 'are' : 'is'} hidden (they can tell the sender you opened it).
          <button onClick={() => setAllow(true)} className="font-medium text-brand-600 hover:underline">Show pictures</button>
        </div>
      )}
      <iframe ref={ref} title="Email content" sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox" srcDoc={doc} style={{ height: h }} className="w-full border-0" />
    </>
  )
}

export function TextBody({ text }) {
  const lines = (text || '').split('\n')
  const out = []
  let quote = []
  const flush = (i) => {
    if (!quote.length) return
    out.push(<div key={`q${i}`} className="my-1 border-l-2 border-slate-200 pl-3 text-slate-500">{quote.join('\n')}</div>)
    quote = []
  }
  lines.forEach((l, i) => {
    if (/^\s*>/.test(l)) { quote.push(l.replace(/^\s*>\s?/, '')); return }
    flush(i)
    out.push(<div key={i}>{l || '\u00a0'}</div>)
  })
  flush('end')
  return <div className="text-[14px] leading-relaxed whitespace-pre-wrap text-slate-800">{out}</div>
}

const KIND_ICON = { work_order: FileSpreadsheet, billing: FileSpreadsheet, stock: FileSpreadsheet, processing: FileSpreadsheet }

export function Attachment({ a, local, canDownload = true, m, canProcess = false }) {
  const toast = useToast()
  const nav = useNavigate()
  const [busy, setBusy] = useState(false)
  const [w, setW] = useState(() => woFromAttachment(a, m))
  useEffect(() => { setW(woFromAttachment(a, m)) }, [a, m])
  const woAct = useWorkOrderActions({ canProcess, onChanged: (wo) => setW((x) => (x ? { ...x, posted: { id: wo?.id } } : x)) })
  const img = (a.content_type || '').startsWith('image/')
  const Icon = KIND_ICON[a.kind] || (img ? ImageIcon : (a.content_type || '').includes('pdf') ? FileText : Paperclip)
  const special = ['work_order', 'billing', 'stock', 'processing'].includes(a.kind)
  const useBilling = async () => {
    if (!window.confirm(`Use "${a.filename}" as the billing details workbook for Dispatch? It replaces the current billing tables.`)) return
    setBusy(true)
    try {
      const m = await mailApi.billing(a.id)
      toast.success('Billing tables updated', `${m.tables} billing tables from ${a.filename}`, { action: { label: 'Open billing tables', onClick: () => nav('/dispatch?tab=billing') } })
    } catch (e) { toast.error('Could not load the billing details', e.message) } finally { setBusy(false) }
  }
  return (
    <div className={clsx('flex min-w-0 items-center gap-3 rounded-lg border px-3 py-2.5', special ? 'border-emerald-200 bg-emerald-50/50' : 'border-slate-200 bg-white')}>
      <div className={clsx('rounded-md p-2', special ? 'bg-emerald-100 text-emerald-700' : 'bg-slate-100 text-slate-500')}><Icon size={16} /></div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13px] font-medium text-slate-800" title={a.filename}>{a.filename}</div>
        <div className="truncate text-[11px] text-slate-500">{a.info?.label ? `${a.info.label} · ` : ''}{fileSize(a.size)}</div>
      </div>
      {local && <span className="text-[11px] text-slate-400">Copy in your Sent folder</span>}
      {!local && w && (
        <div className="flex shrink-0 items-center gap-1.5" data-testid="att-wo-actions">
          <WoButtons w={w} actions={woAct} canProcess={canProcess} size="card" />
          {a.kind === 'work_order' && !w.posted && canProcess && (
            <button onClick={() => nav(`/work-orders?mail_att=${a.id}`)} title="Check or edit it in Processing Entry first (nothing is posted until you confirm there)"
              className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"><Cog size={15} /></button>
          )}
          {woAct.element}
        </div>
      )}
      {!local && a.kind === 'billing' && (
        <Button size="sm" variant="secondary" onClick={useBilling} disabled={busy} title="Use as the BILLING DETAILS workbook in Dispatch">
          {busy ? <Loader2 size={13} className="animate-spin" /> : <Truck size={13} />} Use for Dispatch
        </Button>
      )}
      {!local && canDownload && <a href={mailApi.attachmentUrl(a.id)} className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800" title="Download"><Download size={15} /></a>}
    </div>
  )
}

export function TagEditor({ m, customers, onSaved, onCancel }) {
  const toast = useToast()
  const [cust, setCust] = useState(m.customer_code || '')
  const [cat, setCat] = useState(m.category || 'other')
  const [stk, setStk] = useState(m.stock || '')
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    try {
      const out = {}
      if ((cust || null) !== (m.customer_code || null) || cat !== m.category) {
        await mailApi.update(m.id, { customer_code: cust || null, category: cat })
        Object.assign(out, { customer_code: cust || null, category: cat, manual: true, reasons: ['Set by a user'] })
      }
      if ((stk || null) !== (m.stock || null)) {
        await mailApi.setStock(m.id, stk || null)
        Object.assign(out, { stock: stk || null, stock_manual: true })
      }
      toast.success('Email filed', [cust || 'No customer', CATEGORY[cat].label, STOCK[stk]?.label].filter(Boolean).join(' · '))
      onSaved(out)
    } catch (e) { toast.error('Could not change the filing', e.message) } finally { setBusy(false) }
  }
  const sel = 'h-8 max-w-[220px] rounded-md border-0 bg-white px-2 text-[13px] ring-1 ring-slate-200 ring-inset focus:ring-2 focus:ring-brand-500'
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 p-2.5 ring-1 ring-slate-200">
      <span className="text-[12px] font-medium text-slate-600">File under</span>
      <select value={cust} onChange={(e) => setCust(e.target.value)} className={sel}>
        <option value="">No customer</option>
        {customers.map((c) => <option key={c.code} value={c.code}>{c.code}{c.name && c.name !== c.code ? ` — ${c.name}` : ''}</option>)}
      </select>
      <select value={cat} onChange={(e) => setCat(e.target.value)} className={sel}>
        {CATEGORY_IDS.map((k) => <option key={k} value={k}>{CATEGORY[k].label}</option>)}
      </select>
      <select value={stk} onChange={(e) => setStk(e.target.value)} className={sel} data-testid="tag-stock" title="Which stock this work order / billing mail is about">
        <option value="">No stock</option>
        {Object.entries(STOCK).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
      </select>
      <Button size="sm" onClick={save} disabled={busy}>{busy ? <Loader2 size={13} className="animate-spin" /> : <Check size={13} />} Save</Button>
      <Button size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>
    </div>
  )
}

const MOVES = { archive: 'archive', inbox: 'inbox', trash: 'trash', delete: 'trash', delete_forever: 'delete_forever', spam: 'spam', not_spam: 'not_spam', untrash: 'untrash' }
const MOVE_TEXT = { archive: 'Conversation archived', inbox: 'Moved to Inbox', trash: 'Moved to Trash', delete: 'Deleted', delete_forever: 'Deleted forever', spam: 'Reported as spam', not_spam: 'Moved to Inbox', untrash: 'Restored to Inbox' }

/** One message inside the conversation (expanded or a one-line summary). */
function ThreadMessage({ m, open, onToggle, prefs, rights, onReply, last }) {
  const [showDetails, setShowDetails] = useState(false)
  const me = m.direction === 'out'
  if (!open) {
    return (
      <button onClick={onToggle} className="flex w-full items-center gap-3 border-t border-slate-100 px-1 py-2.5 text-left hover:bg-slate-50">
        <Avatar name={me ? 'Me' : m.from_name} addr={me ? 'me' : m.from_addr} size="sm" />
        <span className={clsx('w-40 shrink-0 truncate text-[13px]', m.seen ? 'text-slate-700' : 'font-semibold text-slate-900')}>{me ? 'me' : m.from_name || m.from_addr}</span>
        <span className="min-w-0 flex-1 truncate text-[12.5px] text-slate-500">{m.snippet}</span>
        {m.has_attachments && <Paperclip size={12} className="shrink-0 text-slate-400" />}
        <span className="shrink-0 text-[11.5px] text-slate-400">{mailFullTime(m.sent_at)}</span>
      </button>
    )
  }
  if (m.loading) {
    return <div className="flex items-center gap-2 border-t border-slate-100 px-1 py-4 text-[12.5px] text-slate-500"><Loader2 size={14} className="animate-spin" /> Opening…</div>
  }
  return (
    <div className={clsx('border-t border-slate-100 pt-4', last ? 'pb-2' : 'pb-5')} data-testid="mail-thread-message">
      <div className="flex items-start gap-3">
        <Avatar name={me ? 'Me' : m.from_name} addr={me ? 'me' : m.from_addr} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-x-2">
            <button onClick={onToggle} className="text-sm font-semibold text-slate-900 hover:underline">{me ? 'me' : m.from_name || m.from_addr}</button>
            {!me && m.from_name && <span className="text-[12px] text-slate-500">&lt;{m.from_addr}&gt;</span>}
            <span className="ml-auto flex items-center gap-1 text-[12px] text-slate-500">
              {m.has_attachments && <Paperclip size={12} />}{mailFullTime(m.sent_at)}
              {rights.reply !== false && <button onClick={() => onReply({ mode: prefs.default_reply === 'reply_all' ? 'reply_all' : 'reply', id: m.id })} className="ml-1 rounded-full p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800" title="Reply"><CornerUpLeft size={15} /></button>}
              {(rights.reply !== false || rights.forward !== false) && (
                <Popover align="right" width="w-48" button={({ toggle }) => <button onClick={toggle} className="rounded-full p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800" title="More"><MoreVertical size={15} /></button>}>
                  {({ close }) => (
                    <>
                      {rights.reply !== false && <MenuItem icon={CornerUpLeft} onClick={() => { close(); onReply({ mode: 'reply', id: m.id }) }}>Reply</MenuItem>}
                      {rights.reply !== false && <MenuItem icon={ReplyAll} onClick={() => { close(); onReply({ mode: 'reply_all', id: m.id }) }}>Reply all</MenuItem>}
                      {rights.forward !== false && <MenuItem icon={Forward} onClick={() => { close(); onReply({ mode: 'forward', id: m.id }) }}>Forward</MenuItem>}
                    </>
                  )}
                </Popover>
              )}
            </span>
          </div>
          <button onClick={() => setShowDetails((v) => !v)} className="mt-0.5 inline-flex max-w-full items-center gap-1 text-[12px] text-slate-500 hover:text-slate-700">
            <span className="truncate">to {(m.to_addrs || []).map((a) => a.name || a.addr).join(', ') || '—'}{m.cc_addrs?.length ? `, cc ${m.cc_addrs.map((a) => a.name || a.addr).join(', ')}` : ''}</span>
            <ChevronDown size={12} className={clsx('shrink-0 transition', showDetails && 'rotate-180')} />
          </button>
          {showDetails && (
            <div className="mt-1.5 grid grid-cols-[60px_1fr] gap-x-2 gap-y-0.5 rounded-md bg-slate-50 px-3 py-2 text-[12px] text-slate-600">
              <span className="text-slate-400">From</span><span className="break-all">{m.from_name ? `${m.from_name} <${m.from_addr}>` : m.from_addr}</span>
              <span className="text-slate-400">To</span><span className="break-all">{(m.to_addrs || []).map((a) => a.addr).join(', ')}</span>
              {m.cc_addrs?.length > 0 && <><span className="text-slate-400">Cc</span><span className="break-all">{m.cc_addrs.map((a) => a.addr).join(', ')}</span></>}
              <span className="text-slate-400">Date</span><span>{mailFullTime(m.sent_at)}</span>
              <span className="text-slate-400">Folder</span><span>{m.folder === '__sent__' ? 'Sent from the app' : m.folder}</span>
            </div>
          )}
        </div>
      </div>
      <div className="mt-4 sm:pl-12">
        {m.category === 'billing' && m.direction !== 'out' && /<table/i.test(m.body_html || '') && <BillDispatchPanel m={m} canDispatch={!!rights.processing} />}
        {m.body_html ? <HtmlBody html={m.body_html} images={prefs.external_images || 'always'} /> : <TextBody text={m.body_text} />}
        {m.attachments?.length > 0 && (
          <div className="mt-5">
            <div className="mb-2 flex items-center gap-1.5 text-[12px] font-semibold text-slate-600"><Paperclip size={13} /> {m.attachments.length} attachment{m.attachments.length > 1 ? 's' : ''}</div>
            <div className="grid max-w-3xl gap-2">
              {m.attachments.map((a) => <Attachment key={a.id} a={a} m={m} local={m.folder === '__sent__'} canDownload={rights.download !== false} canProcess={!!rights.processing} />)}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

const iconBtn = 'rounded-full p-2 text-slate-600 hover:bg-slate-100 hover:text-slate-900 disabled:opacity-40 disabled:hover:bg-transparent'

/**
 * Gmail-style conversation reader.
 * onAct(action, ids, extra) — when given, the mailbox page performs the action (and moves on); otherwise the reader does it.
 */
export default function MailReader({ id, customers, onReply, onChanged, onSelect, onBack, onAct, onSearch, prefs = {}, rights = {}, labels = [], position, conversations = true }) {
  const toast = useToast()
  const [m, setM] = useState(null)
  const [err, setErr] = useState(null)
  const [why, setWhy] = useState(false)
  const [edit, setEdit] = useState(false)
  const [open, setOpen] = useState({}) // id -> loaded message (expanded)
  const markMode = prefs.mark_read || 'immediately'

  useEffect(() => {
    let off = false
    let timer = null
    setM(null); setErr(null); setWhy(false); setEdit(false); setOpen({})
    mailApi.get(id, markMode === 'immediately').then((x) => {
      if (off) return
      setM(x)
      setOpen({ [x.id]: x })
      if (markMode === 'immediately' && !x.seen) { onChanged?.(id, { seen: true }); notifyMailChanged() }
      if (markMode === 'after_3s' && !x.seen) {
        timer = setTimeout(() => {
          mailApi.act([id], 'read').then(() => { setM((y) => (y ? { ...y, seen: true } : y)); onChanged?.(id, { seen: true }); notifyMailChanged() }).catch(() => {})
        }, 3000)
      }
    }).catch((e) => { if (!off) setErr(e.message) })
    return () => { off = true; if (timer) clearTimeout(timer) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  // keep the star / labels in step when the mailbox page changes them (keyboard shortcuts, list actions)
  const act = useCallback(async (action, extra = {}) => {
    if (!m) return
    const ids = [m.id]
    const patch = { read: { seen: true }, unread: { seen: false }, star: { flagged: true }, unstar: { flagged: false }, important: { important: true }, not_important: { important: false } }[action]
    let labs = null
    if (action === 'label_add' || action === 'label_remove') labs = action === 'label_add' ? Array.from(new Set([...(m.labels || []), extra.label])) : (m.labels || []).filter((l) => l !== extra.label)
    if (patch) setM((x) => ({ ...x, ...patch }))
    if (labs) setM((x) => ({ ...x, labels: labs }))
    if (onAct) { onAct(action, ids, { threads: conversations, ...extra }); return }
    try {
      await mailApi.act(ids, action === 'delete' && prefs.delete_action === 'forever' ? 'delete_forever' : action, { threads: conversations, label: extra.label })
      if (patch) onChanged?.(m.id, patch)
      if (labs) onChanged?.(m.id, { labels: labs })
      notifyMailChanged()
      if (MOVES[action]) { toast.info(MOVE_TEXT[action]); onChanged?.(m.id, { box: action }); onBack?.() }
    } catch (e) { toast.error('Could not update the email', e.message) }
  }, [m, onAct, onChanged, onBack, toast, conversations])

  const tabOn = useTabActiveRef()      // hidden app tab: ignore keys
  useEffect(() => {
    if (!m || !prefs.keyboard_shortcuts) return undefined
    const k = (e) => { if (!tabOn.current) return;
      const t = e.target
      if (e.ctrlKey || e.metaKey || e.altKey || t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || document.querySelector('[data-testid=mail-compose], [aria-modal="true"]')) return
      if (e.key === 'r' && rights.reply !== false) { e.preventDefault(); onReply({ mode: 'reply', id: m.id }) }
      else if (e.key === 'a' && rights.reply !== false) { e.preventDefault(); onReply({ mode: 'reply_all', id: m.id }) }
      else if (e.key === 'f' && rights.forward !== false) { e.preventDefault(); onReply({ mode: 'forward', id: m.id }) }
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [m, prefs.keyboard_shortcuts, rights, onReply])

  if (err) return <div className="p-8 text-sm text-red-600">{err}</div>
  if (!m) return <div className="flex h-full items-center justify-center gap-2 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Opening…</div>

  const thread = m.thread && m.thread.length > 1 ? m.thread : [m]
  const expand = async (t) => {
    if (open[t.id]) { if (t.id !== m.id) setOpen((o) => { const n = { ...o }; delete n[t.id]; return n }); return }
    setOpen((o) => ({ ...o, [t.id]: { ...t, loading: true } }))
    try {
      const full = await mailApi.get(t.id, markMode !== 'manual')
      setOpen((o) => ({ ...o, [t.id]: full }))
    } catch (e) {
      toast.error('Could not open the email', e.message)
      setOpen((o) => { const n = { ...o }; delete n[t.id]; return n })
    }
  }
  const box = m.box
  const foreverBox = box === 'trash' || box === 'spam'
  const del = () => {
    const forever = foreverBox || prefs.delete_action === 'forever'
    if (forever && !window.confirm('Delete this conversation forever? This cannot be undone.')) return
    if (!forever && prefs.confirm_delete && !window.confirm('Delete this conversation?')) return
    act(forever ? 'delete_forever' : 'delete', { confirmed: true })
  }
  const canDelete = (foreverBox || prefs.delete_action === 'forever') ? rights.delete_forever !== false : rights.delete !== false
  const replyMode = prefs.default_reply === 'reply_all' ? 'reply_all' : 'reply'
  const altMode = replyMode === 'reply_all' ? 'reply' : 'reply_all'

  return (
    <div className="flex h-full flex-col" data-testid="mail-reader">
      {/* toolbar */}
      <div className="flex shrink-0 items-center gap-0.5 border-b border-slate-200 px-2 py-1.5">
        {onBack && <button onClick={onBack} className={iconBtn} title="Back to list (u)" data-testid="reader-back"><ArrowLeft size={17} /></button>}
        {box === 'inbox' && rights.archive !== false && <button onClick={() => act('archive')} className={iconBtn} title="Archive (e)" data-testid="reader-archive"><Archive size={17} /></button>}
        {(box === 'archive' || box === 'sent') && rights.archive !== false && <button onClick={() => act('inbox')} className={iconBtn} title="Move to Inbox" data-testid="reader-inbox"><Inbox size={17} /></button>}
        {box === 'trash' && rights.archive !== false && <button onClick={() => act('untrash')} className={iconBtn} title="Restore to Inbox" data-testid="reader-restore"><ArchiveRestore size={17} /></button>}
        {box === 'spam' && rights.archive !== false && <button onClick={() => act('not_spam')} className={iconBtn} title="Not spam"><ShieldCheck size={17} /></button>}
        {!foreverBox && rights.delete !== false && <button onClick={() => act('spam')} className={iconBtn} title="Report spam (!)"><AlertOctagon size={17} /></button>}
        {canDelete && <button onClick={del} className={iconBtn} title={foreverBox ? 'Delete forever' : 'Delete (#)'} data-testid="reader-delete"><Trash2 size={17} /></button>}
        <span className="mx-1 h-5 w-px bg-slate-200" />
        {rights.label !== false && <button onClick={() => act('unread')} className={iconBtn} title="Mark as unread (Shift+U)"><MailOpen size={17} /></button>}
        {rights.label !== false && (
          <LabelMenu labels={labels} current={Object.fromEntries((m.labels || []).map((l) => [l, 'all']))} onApply={(a, label) => act(a, { label })}
            button={({ toggle }) => <button onClick={toggle} className={iconBtn} title="Labels" data-testid="reader-labels"><Tag size={17} /></button>} />
        )}
        <div className="ml-auto flex items-center gap-0.5">
          {position && (
            <>
              <span className="mr-1 text-[12px] text-slate-500 max-sm:hidden">{position.index + 1} of {position.total}</span>
              <button onClick={position.onNewer} disabled={!position.onNewer} className={iconBtn} title="Newer (k)"><ChevronLeft size={17} /></button>
              <button onClick={position.onOlder} disabled={!position.onOlder} className={iconBtn} title="Older (j)"><ChevronRight size={17} /></button>
            </>
          )}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="px-4 pt-4 pb-8 lg:px-7">
          <div className="flex items-start gap-2">
            <h2 className="min-w-0 flex-1 text-[19px] leading-snug font-normal text-slate-900">
              {m.subject || '(no subject)'}
              {(m.labels || []).map((l) => <span key={l} className="ml-2 inline-flex -translate-y-0.5 items-center rounded bg-slate-200/70 px-1.5 py-px align-middle text-[11px] font-medium text-slate-700">{l}</span>)}
              {box && !['inbox', 'archive'].includes(box) && <span className="ml-2 inline-flex -translate-y-0.5 items-center rounded bg-slate-200/70 px-1.5 py-px align-middle text-[11px] font-medium text-slate-700 capitalize">{box}</span>}
            </h2>
            {rights.label !== false && (
              <button onClick={() => act(m.important ? 'not_important' : 'important')} className={clsx(iconBtn, 'p-1.5')} title={m.important ? 'Not important' : 'Mark as important'}>
                <ImportantMark on={m.important} />
              </button>
            )}
            {rights.label !== false && <button onClick={() => act(m.flagged ? 'unstar' : 'star')} className={clsx(iconBtn, 'p-1.5')} title={m.flagged ? 'Remove star' : 'Star (s)'} data-testid="reader-star"><Star size={18} className={m.flagged ? 'fill-amber-400 text-amber-400' : ''} /></button>}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {STOCK[m.stock] && <span className={clsx('inline-flex items-center rounded px-1.5 py-0.5 text-[11.5px] font-semibold ring-1 ring-inset', STOCK[m.stock].tone)} data-testid="reader-stock">{STOCK[m.stock].label}</span>}
            {m.customer_code ? <CustomerChip code={m.customer_code} /> : <span className="text-[11.5px] text-slate-400">No customer matched</span>}
            <CategoryChip category={m.category} />
            {m.customer_name && m.customer_name !== m.customer_code && <span className="text-[12px] text-slate-500">{m.customer_name}</span>}
            {(m.reasons?.length > 0 || m.stock_why?.length > 0) && (
              <button onClick={() => setWhy((v) => !v)} data-testid="reader-why" className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] text-slate-500 hover:bg-slate-100 hover:text-slate-700">
                <HelpCircle size={12} /> Why?
              </button>
            )}
            {rights.label !== false && (
              <button onClick={() => setEdit((v) => !v)} className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] font-medium text-brand-600 hover:bg-brand-50">
                <Pencil size={11} /> Change
              </button>
            )}
          </div>
          {why && (
            <ul className="mt-2 space-y-0.5 rounded-lg bg-slate-50 px-3 py-2 text-[12px] text-slate-600 ring-1 ring-slate-200">
              {(m.reasons || []).map((r, i) => <li key={i} className="flex gap-1.5"><span className="text-slate-400">•</span>{r}</li>)}
              {m.manual && <li className="text-slate-400">Filed by hand — automatic sorting will not change it.</li>}
              {m.stock_why?.length > 0 && <li className="pt-1 font-semibold text-slate-700">{STOCK[m.stock]?.label || 'Stock'}</li>}
              {(m.stock_why || []).map((r, i) => <li key={`s${i}`} className="flex gap-1.5"><span className="text-slate-400">•</span>{r}</li>)}
              {m.stock_manual && <li className="text-slate-400">Stock set by hand — automatic sorting will not change it.</li>}
            </ul>
          )}
          {edit && <TagEditor m={m} customers={customers} onCancel={() => setEdit(false)} onSaved={(x) => {
            setM((y) => ({ ...y, ...x })); onChanged?.(m.id, x); setEdit(false)
            if ('stock' in x) { mailApi.get(m.id, false).then((y) => setM((z) => (z && z.id === y.id ? { ...z, ...y } : z))).catch(() => {}); notifyMailChanged() }
          }} />}

          <BrainPanel key={m.id} m={m} prefs={prefs} onSearch={onSearch} />

          <div className="mt-5">
            {thread.length > 1 && <div className="mb-1 text-[11.5px] font-medium text-slate-400">{thread.length} emails in this conversation</div>}
            {thread.map((t, i) => (
              <ThreadMessage key={t.id} m={open[t.id] || t} open={!!open[t.id]} onToggle={() => expand(t)} prefs={prefs} rights={rights} onReply={onReply} last={i === thread.length - 1} />
            ))}
          </div>

          {(rights.reply !== false || rights.forward !== false) && (
            <div className="mt-6 flex flex-wrap gap-2 sm:pl-12">
              {rights.reply !== false && <Button variant="secondary" className="rounded-full px-4" onClick={() => onReply({ mode: replyMode, id: m.id })} data-testid="reader-reply">{replyMode === 'reply_all' ? <ReplyAll size={15} /> : <CornerUpLeft size={15} />} {replyMode === 'reply_all' ? 'Reply all' : 'Reply'}</Button>}
              {rights.reply !== false && <Button variant="secondary" className="rounded-full px-4" onClick={() => onReply({ mode: altMode, id: m.id })}>{altMode === 'reply_all' ? <ReplyAll size={15} /> : <CornerUpLeft size={15} />} {altMode === 'reply_all' ? 'Reply all' : 'Reply'}</Button>}
              {rights.forward !== false && <Button variant="secondary" className="rounded-full px-4" onClick={() => onReply({ mode: 'forward', id: m.id })} data-testid="reader-forward"><Forward size={15} /> Forward</Button>}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

/** Gmail's yellow "important" marker. */
export function ImportantMark({ on, size = 'md' }) {
  return <span className={clsx('block [clip-path:polygon(0_0,72%_0,100%_50%,72%_100%,0_100%,26%_50%)]', size === 'sm' ? 'h-3 w-3.5' : 'h-3.5 w-4', on ? 'bg-amber-400' : 'bg-slate-300')} />
}
