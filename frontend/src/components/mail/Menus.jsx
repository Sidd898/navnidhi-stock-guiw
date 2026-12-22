import clsx from 'clsx'
import { Check, Minus, Plus, Tag } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useTabActiveRef } from '../../lib/tabs'

/** Small click-to-open menu that closes on outside click / Escape. */
export function Popover({ button, children, align = 'left', className, width = 'w-60' }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const tabOn = useTabActiveRef()      // hidden app tab: ignore keys
  useEffect(() => {
    if (!open) return undefined
    const off = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    const esc = (e) => { if (!tabOn.current) return; if (e.key === 'Escape') { e.stopPropagation(); setOpen(false) } }
    document.addEventListener('mousedown', off)
    window.addEventListener('keydown', esc, true)
    return () => { document.removeEventListener('mousedown', off); window.removeEventListener('keydown', esc, true) }
  }, [open])
  return (
    <div ref={ref} className={clsx('relative', className)}>
      {button({ open, toggle: () => setOpen((v) => !v) })}
      {open && (
        <div className={clsx('absolute top-full z-[60] mt-1 rounded-lg bg-white py-1.5 shadow-xl ring-1 ring-slate-200', width, align === 'right' ? 'right-0' : 'left-0')}>
          {children({ close: () => setOpen(false) })}
        </div>
      )}
    </div>
  )
}

export function MenuItem({ icon: Icon, children, onClick, danger, disabled, hint }) {
  return (
    <button disabled={disabled} onClick={onClick}
      className={clsx('flex w-full items-center gap-2.5 px-3 py-1.5 text-left text-[13px] disabled:opacity-40', danger ? 'text-red-600 hover:bg-red-50' : 'text-slate-700 hover:bg-slate-50')}>
      {Icon && <Icon size={14} className="shrink-0 opacity-70" />}
      <span className="min-w-0 flex-1 truncate">{children}</span>
      {hint && <span className="text-[11px] text-slate-400">{hint}</span>}
    </button>
  )
}

/**
 * Label picker for one or more emails. `current` = labels on the selected emails ({name: 'all'|'some'}).
 * Calls onApply(action, label) with label_add / label_remove.
 */
export function LabelMenu({ labels = [], current = {}, onApply, button }) {
  const [q, setQ] = useState('')
  const names = Array.from(new Set([...labels.map((l) => l.name), ...Object.keys(current)])).sort((a, b) => a.localeCompare(b))
  const shown = names.filter((n) => n.toLowerCase().includes(q.trim().toLowerCase()))
  const exact = names.some((n) => n.toLowerCase() === q.trim().toLowerCase())
  return (
    <Popover width="w-64" button={button}>
      {({ close }) => (
        <div data-testid="mail-label-menu">
          <div className="px-3 pt-1 pb-2 text-[11px] font-semibold tracking-wide text-slate-400 uppercase">Label as</div>
          <div className="px-3 pb-1.5">
            <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search or create a label"
              onKeyDown={(e) => {
                if (e.key !== 'Enter' || !q.trim()) return
                // Enter: the exact label (or the only match) is ticked/unticked like a click; otherwise a new label is made
                const hit = names.find((n) => n.toLowerCase() === q.trim().toLowerCase()) || (shown.length === 1 ? shown[0] : null)
                if (hit) onApply(current[hit] === 'all' ? 'label_remove' : 'label_add', hit)
                else onApply('label_add', q.trim())
                close()
              }}
              className="h-8 w-full rounded-md bg-slate-100 px-2.5 text-[12.5px] outline-none focus:bg-white focus:ring-2 focus:ring-brand-500" />
          </div>
          <div className="max-h-60 overflow-y-auto">
            {shown.map((n) => {
              const st = current[n]
              return (
                <button key={n} onClick={() => { onApply(st === 'all' ? 'label_remove' : 'label_add', n); close() }}
                  className="flex w-full items-center gap-2.5 px-3 py-1.5 text-left text-[13px] text-slate-700 hover:bg-slate-50">
                  <span className={clsx('flex h-4 w-4 shrink-0 items-center justify-center rounded border', st ? 'border-brand-600 bg-brand-600 text-white' : 'border-slate-300')}>
                    {st === 'all' && <Check size={11} strokeWidth={3} />}{st === 'some' && <Minus size={11} strokeWidth={3} />}
                  </span>
                  <Tag size={13} className="shrink-0 text-slate-400" />
                  <span className="truncate">{n}</span>
                </button>
              )
            })}
            {!shown.length && !q && <div className="px-3 py-2 text-[12px] text-slate-400">No labels yet — type a name to create one.</div>}
          </div>
          {q.trim() && !exact && (
            <button onClick={() => { onApply('label_add', q.trim()); close() }} className="mt-1 flex w-full items-center gap-2 border-t border-slate-100 px-3 pt-2 pb-1 text-left text-[13px] font-medium text-brand-700 hover:bg-slate-50">
              <Plus size={14} /> Create “{q.trim()}”
            </button>
          )}
        </div>
      )}
    </Popover>
  )
}

/** {label: 'all'|'some'} for the given emails. */
export function labelState(items) {
  const n = {}
  items.forEach((m) => (m.labels || []).forEach((l) => { n[l] = (n[l] || 0) + 1 }))
  return Object.fromEntries(Object.entries(n).map(([k, v]) => [k, v === items.length ? 'all' : 'some']))
}
