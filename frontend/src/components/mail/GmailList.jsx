import clsx from 'clsx'
import { AlertOctagon, Archive, ArchiveRestore, FileSpreadsheet, Inbox, Mail, MailOpen, Paperclip, Star, Trash2 } from 'lucide-react'
import { CATEGORY, mailTime, STOCK } from '../../lib/mail'
import { CustomerChip } from './MailList'
import { ImportantMark } from './MailReader'
import { useWorkOrderActions, WoButtons } from './WorkOrderActions'

const CAT_TEXT = { plan: 'text-blue-700 bg-blue-50 ring-blue-600/15', billing: 'text-orange-700 bg-orange-50 ring-orange-600/15', dispatch: 'text-violet-700 bg-violet-50 ring-violet-600/15', stock: 'text-emerald-700 bg-emerald-50 ring-emerald-600/15' }

function who(m) {
  if (m.people?.length > 1) return m.people.join(', ')
  if (m.direction === 'out') {
    const t = (m.to_addrs || [])[0]
    return `To: ${t ? t.name || t.addr : '—'}`
  }
  return m.from_name || m.from_addr || '(unknown sender)'
}

export function Check({ on, some, onClick, label }) {
  return (
    <button role="checkbox" aria-checked={on ? 'true' : some ? 'mixed' : 'false'} aria-label={label} onClick={onClick}
      className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full hover:bg-slate-200/70">
      <span className={clsx('flex h-[15px] w-[15px] items-center justify-center rounded-[3px] border-[1.5px]', on || some ? 'border-slate-700 bg-slate-700' : 'border-slate-400')}>
        {on && <svg viewBox="0 0 12 12" className="h-2.5 w-2.5 text-white"><path d="M2.5 6.2 5 8.6 9.6 3.6" fill="none" stroke="currentColor" strokeWidth="2" /></svg>}
        {!on && some && <span className="h-[1.5px] w-2 bg-white" />}
      </span>
    </button>
  )
}

/** Hover actions on the right of a row (like Gmail). */
function HoverActions({ m, box, rights, onQuick, wo }) {
  const b = (title, Icon, action, test) => (
    <button key={action} title={title} data-testid={test} onClick={(e) => { e.stopPropagation(); onQuick(action, m) }} className="rounded-full p-1.5 text-slate-600 hover:bg-slate-200 hover:text-slate-900"><Icon size={16} /></button>
  )
  const out = []
  if (box === 'trash') { if (rights.archive) out.push(b('Restore', ArchiveRestore, 'untrash')); if (rights.delete_forever) out.push(b('Delete forever', Trash2, 'delete_forever')) }
  else if (box === 'spam') { if (rights.archive) out.push(b('Not spam', Inbox, 'not_spam')); if (rights.delete_forever) out.push(b('Delete forever', Trash2, 'delete_forever')) }
  else {
    if (rights.archive) out.push(m.box === 'inbox' ? b('Archive', Archive, 'archive', 'row-archive') : b('Move to Inbox', Inbox, 'inbox'))
    if (rights.delete) out.push(b('Delete', Trash2, 'delete', 'row-delete'))
  }
  if (rights.label) out.push(m.seen ? b('Mark as unread', Mail, 'unread') : b('Mark as read', MailOpen, 'read'))
  if (box !== 'spam' && box !== 'trash' && rights.delete && box === 'inbox') out.push(b('Report spam', AlertOctagon, 'spam'))
  return (
    <div className="absolute inset-y-0 right-0 hidden items-center gap-0.5 bg-gradient-to-l from-[#f2f6fc] from-85% pr-2 pl-8 group-hover:flex" data-testid="row-hover">
      {m.wo && box !== 'trash' && box !== 'spam' && <span className="mr-1.5 flex items-center gap-1.5"><WoButtons w={m.wo} actions={wo} canProcess={rights.processing} /></span>}
      {out}
    </div>
  )
}

export default function GmailList({ items, box, selected, onToggle, onOpen, activeId, cursorId, wide, prefs = {}, rights = {}, onQuick, showCustomer = true, showStock = true, onChanged }) {
  const wo = useWorkOrderActions({ onChanged, canProcess: rights.processing, onOpenMail: (w) => { const m = items.find((x) => x.wo?.att_id === w.att_id); if (m) onOpen(m) } })
  const compact = prefs.density === 'compact'
  const snippets = prefs.show_snippets !== false
  return (
    <ul data-testid="mail-list">
      {wo.element}
      {items.map((m) => {
        const sel = selected.has(m.id)
        const active = m.id === activeId
        const unread = !m.seen
        const docFile = (m.attachments || []).find((a) => ['work_order', 'billing', 'stock', 'processing'].includes(a.kind))
        const cat = CATEGORY[m.category]
        const brainChip = prefs.extract_data !== false && m.headline
        const count = m.thread_count > 1 ? m.thread_count : null
        const star = rights.label && (
          <button onClick={(e) => { e.stopPropagation(); onQuick(m.flagged ? 'unstar' : 'star', m) }} title={m.flagged ? 'Starred' : 'Not starred'} className="flex h-8 w-7 shrink-0 items-center justify-center rounded-full hover:bg-slate-200/70" data-testid="row-star">
            <Star size={16} className={m.flagged ? 'fill-amber-400 text-amber-400' : 'text-slate-400'} />
          </button>
        )
        const imp = rights.label && (
          <button onClick={(e) => { e.stopPropagation(); onQuick(m.important ? 'not_important' : 'important', m) }} title={m.important ? 'Important' : 'Not important'} className="flex h-8 w-6 shrink-0 items-center justify-center rounded-full hover:bg-slate-200/70 max-md:hidden">
            <ImportantMark on={m.important} size="sm" />
          </button>
        )
        const labels = (m.labels || []).slice(0, 3).map((l) => <span key={l} className="shrink-0 rounded bg-slate-200/80 px-1.5 py-px text-[11px] text-slate-700">{l}</span>)
        const chips = (
          <>
            {showStock && STOCK[m.stock] && <span className={clsx('shrink-0 rounded px-1.5 py-px text-[11px] font-semibold ring-1 ring-inset', STOCK[m.stock].tone)} title={STOCK[m.stock].label} data-testid="row-stock">{STOCK[m.stock].short}</span>}
            {showCustomer && m.customer_code && <CustomerChip code={m.customer_code} className="shrink-0" />}
            {brainChip && <span className={clsx('max-w-[260px] shrink-0 truncate rounded px-1.5 py-px text-[11px] font-medium ring-1 ring-inset', CAT_TEXT[m.category] || 'bg-slate-100 text-slate-700 ring-slate-500/10')} title={`Brain: ${m.headline}${m.next_step ? ` — ${m.next_step}` : ''}`}>{m.headline}</span>}
            {!brainChip && m.category !== 'other' && cat && (m.customer_code || m.category) && prefs.smart_labels !== false && <span className={clsx('shrink-0 rounded px-1.5 py-px text-[11px] font-medium ring-1 ring-inset', cat.tone)}>{cat.short}</span>}
            {m.wo?.posted && <span className="shrink-0 rounded bg-emerald-50 px-1.5 py-px text-[11px] font-semibold text-emerald-700 ring-1 ring-emerald-600/20 ring-inset" title="This work order is in the processing file" data-testid="row-in-processing">✓ In processing</span>}
            {labels}
          </>
        )
        return (
          <li key={m.id}
            onClick={() => onOpen(m)}
            className={clsx('group relative flex cursor-pointer items-center border-b border-slate-100 pr-3 pl-1 transition-colors',
              sel ? 'bg-sky-100/70' : active ? 'bg-sky-50' : unread ? 'bg-white' : 'bg-slate-50/60',
              'hover:z-[1] hover:shadow-[inset_1px_0_0_#dadce0,inset_-1px_0_0_#dadce0,0_1px_2px_0_rgba(60,64,67,.3),0_1px_3px_1px_rgba(60,64,67,.15)]',
              cursorId === m.id && 'before:absolute before:inset-y-0 before:left-0 before:w-[3px] before:bg-sky-600')}
            data-testid="mail-row" data-id={m.id}>
            <div onClick={(e) => e.stopPropagation()} className="flex items-center">
              <Check on={sel} onClick={(e) => onToggle(m.id, e.shiftKey)} label="Select" />
            </div>
            {star}{wide && imp}
            {wide ? (
              <div className={clsx('flex min-w-0 flex-1 items-center gap-3 pl-1', compact ? 'h-9' : 'h-11')}>
                <div className={clsx('w-44 shrink-0 truncate text-[13.5px] xl:w-52', unread ? 'font-bold text-slate-900' : 'text-slate-700')}>
                  {who(m)}{count && <span className="ml-1 text-[12px] font-normal text-slate-500">{count}</span>}
                </div>
                <div className="flex min-w-0 flex-1 items-center gap-1.5 text-[13.5px]">
                  {chips}
                  <span className={clsx('shrink-0 truncate', unread ? 'font-bold text-slate-900' : 'text-slate-800', 'max-w-[55%]')}>{m.subject || '(no subject)'}</span>
                  {snippets && m.snippet && <span className="min-w-0 truncate text-slate-500">&nbsp;– {m.snippet}</span>}
                </div>
                {m.has_attachments && (docFile ? <FileSpreadsheet size={15} className="shrink-0 text-emerald-600" title={docFile.filename} /> : <Paperclip size={14} className="shrink-0 text-slate-400" />)}
                <div className={clsx('w-16 shrink-0 text-right text-[12px] group-hover:invisible', unread ? 'font-bold text-slate-900' : 'text-slate-500')}>{mailTime(m.sent_at)}</div>
              </div>
            ) : (
              <div className={clsx('min-w-0 flex-1 pl-1', compact ? 'py-1.5' : 'py-2.5')}>
                <div className="flex items-baseline gap-2">
                  <span className={clsx('min-w-0 truncate text-[13.5px]', unread ? 'font-bold text-slate-900' : 'text-slate-700')}>{who(m)}</span>
                  {count && <span className="text-[12px] text-slate-500">{count}</span>}
                  <span className={clsx('ml-auto shrink-0 text-[11.5px] group-hover:invisible', unread ? 'font-bold text-slate-900' : 'text-slate-500')}>{mailTime(m.sent_at)}</span>
                </div>
                <div className="mt-0.5 flex min-w-0 items-center gap-1.5">
                  <span className={clsx('min-w-0 truncate text-[13px]', unread ? 'font-bold text-slate-900' : 'text-slate-800')}>{m.subject || '(no subject)'}</span>
                  {m.has_attachments && (docFile ? <FileSpreadsheet size={13} className="shrink-0 text-emerald-600" /> : <Paperclip size={12} className="shrink-0 text-slate-400" />)}
                </div>
                {snippets && !compact && m.snippet && <div className="mt-0.5 truncate text-[12.5px] text-slate-500">{m.snippet}</div>}
                {(showCustomer && m.customer_code) || brainChip || (m.labels || []).length ? <div className="mt-1 flex min-w-0 items-center gap-1.5 overflow-hidden">{chips}</div> : null}
              </div>
            )}
            <HoverActions m={m} box={box} rights={rights} onQuick={onQuick} wo={wo} />
          </li>
        )
      })}
    </ul>
  )
}
