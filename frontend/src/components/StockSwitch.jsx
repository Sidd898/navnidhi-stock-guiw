import clsx from 'clsx'
import { ArrowLeftRight, Building2, Check, LayoutGrid, Users } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useStockMode } from '../lib/stockMode'

const ITEMS = [
  { id: 'lodha', label: 'Lodha stock', sub: 'Company stock — Lodha, LLP & PVT books', icon: Building2, color: '#1d4f88' },
  { id: 'jobwork', label: 'Job work stock', sub: "Customers' coils on job work", icon: Users, color: '#0ea5e9' },
]

/** Top-bar control: shows which stock is open and switches to the other one. */
export default function StockSwitch() {
  const { mode, choose, openChooser } = useStockMode()
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    const k = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', h)
    window.addEventListener('keydown', k)
    return () => { document.removeEventListener('mousedown', h); window.removeEventListener('keydown', k) }
  }, [open])
  const cur = ITEMS.find((i) => i.id === mode) || ITEMS[1]
  return (
    <div ref={ref} className="relative">
      <button
        data-testid="stock-switch" onClick={() => setOpen((o) => !o)} aria-expanded={open} title="Switch stock"
        className={clsx('flex h-9 items-center gap-2 rounded-lg bg-white pr-2 pl-2.5 text-sm shadow-sm ring-1 ring-slate-200 transition ring-inset hover:bg-slate-50', open && 'bg-slate-50')}
      >
        <span className="flex h-5 w-5 items-center justify-center rounded" style={{ background: `${cur.color}18`, color: cur.color }}><cur.icon size={13} /></span>
        <span className="hdr-stock-label font-semibold whitespace-nowrap text-slate-800">{cur.label}</span>
        <ArrowLeftRight size={13} className="text-slate-400" />
      </button>
      {open && (
        <div className="animate-pop absolute right-0 z-50 mt-2 w-72 overflow-hidden rounded-xl bg-white p-1.5 shadow-xl ring-1 ring-black/5" style={{ animationDuration: '.18s' }}>
          <div className="px-3 pt-1.5 pb-2 text-[10.5px] font-semibold tracking-wider text-slate-400 uppercase">Work on</div>
          {ITEMS.map((i) => (
            <button key={i.id} data-testid={`switch-${i.id}`} onClick={() => { setOpen(false); if (i.id !== mode) choose(i.id) }}
              className={clsx('flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left transition hover:bg-slate-50', i.id === mode && 'bg-slate-50')}>
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg" style={{ background: `${i.color}14`, color: i.color }}><i.icon size={16} /></span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium text-slate-800">{i.label}</span>
                <span className="block truncate text-xs text-slate-500">{i.sub}</span>
              </span>
              {i.id === mode && <Check size={16} className="text-brand-600" />}
            </button>
          ))}
          <div className="my-1 border-t border-slate-100" />
          <button onClick={() => { setOpen(false); openChooser() }} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm text-slate-600 hover:bg-slate-50">
            <LayoutGrid size={15} className="text-slate-400" /> Show the stock chooser
          </button>
        </div>
      )}
    </div>
  )
}
