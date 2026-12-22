import clsx from 'clsx'
import { CornerUpLeft, FileSpreadsheet, Paperclip, Star } from 'lucide-react'
import { avatarTone, CATEGORY, initials, mailTime } from '../../lib/mail'

export function CategoryChip({ category, className }) {
  const c = CATEGORY[category] || CATEGORY.other
  return <span className={clsx('inline-flex items-center gap-1 rounded px-1.5 py-px text-[10.5px] font-medium whitespace-nowrap ring-1 ring-inset', c.tone, className)}>{c.short}</span>
}

export function CustomerChip({ code, className }) {
  if (!code) return null
  return <span className={clsx('inline-flex items-center rounded bg-brand-900 px-1.5 py-px text-[10.5px] font-semibold tracking-wide whitespace-nowrap text-white', className)}>{code}</span>
}

export function Avatar({ name, addr, size = 'md' }) {
  return (
    <div className={clsx('flex shrink-0 items-center justify-center rounded-full font-semibold', avatarTone(addr || name), size === 'sm' ? 'h-7 w-7 text-[10.5px]' : 'h-9 w-9 text-xs')}>
      {initials(name, addr)}
    </div>
  )
}

function who(m) {
  if (m.direction === 'out') {
    const t = (m.to_addrs || [])[0]
    return `To: ${t ? t.name || t.addr : '—'}`
  }
  return m.from_name || m.from_addr || '(unknown sender)'
}

export default function MailList({ items, selectedId, onSelect, showCustomer = true, showCategory = true }) {
  return (
    <ul className="divide-y divide-slate-100">
      {items.map((m) => {
        const active = m.id === selectedId
        const wo = (m.attachments || []).some((a) => a.kind === 'work_order' || a.kind === 'billing' || a.kind === 'stock')
        return (
          <li key={m.id}>
            <button
              onClick={() => onSelect(m.id)}
              className={clsx(
                'group relative flex w-full gap-3 px-4 py-3 text-left transition',
                active ? 'bg-brand-50/70' : 'hover:bg-slate-50',
              )}
            >
              {active && <span className="absolute inset-y-0 left-0 w-[3px] bg-brand-600" />}
              <Avatar name={m.direction === 'out' ? 'Me' : m.from_name} addr={m.direction === 'out' ? 'me' : m.from_addr} />
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline gap-2">
                  <span className={clsx('truncate text-[13px]', m.seen ? 'text-slate-600' : 'font-semibold text-slate-900')}>{who(m)}</span>
                  <span className={clsx('ml-auto shrink-0 text-[11px]', m.seen ? 'text-slate-400' : 'font-semibold text-brand-700')}>{mailTime(m.sent_at)}</span>
                </div>
                <div className="mt-0.5 flex items-center gap-1.5">
                  {!m.seen && <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-brand-600" />}
                  {m.answered && <CornerUpLeft size={12} className="shrink-0 text-slate-400" />}
                  <span className={clsx('truncate text-[13px]', m.seen ? 'text-slate-700' : 'font-semibold text-slate-900')}>{m.subject || '(no subject)'}</span>
                </div>
                <div className="mt-0.5 truncate text-[12px] text-slate-500">{m.snippet}</div>
                <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                  {showCustomer && <CustomerChip code={m.customer_code} />}
                  {showCategory && (m.customer_code || m.category !== 'other') && <CategoryChip category={m.category} />}
                  {m.has_attachments && (
                    <span className="inline-flex min-w-0 items-center gap-1 text-[11px] text-slate-500">
                      {wo ? <FileSpreadsheet size={12} className="shrink-0 text-emerald-600" /> : <Paperclip size={12} className="shrink-0" />}
                      <span className="truncate">{(m.attachments || []).map((a) => a.filename).join(', ')}</span>
                    </span>
                  )}
                  {m.flagged && <Star size={12} className="ml-auto shrink-0 fill-amber-400 text-amber-400" />}
                </div>
              </div>
            </button>
          </li>
        )
      })}
    </ul>
  )
}
