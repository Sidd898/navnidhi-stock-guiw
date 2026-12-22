import clsx from 'clsx'
import { CalendarDays, ChevronDown, Layers, Loader2, Search, Upload, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { longDate, mt } from '../../lib/format'
import { lodhaApi } from '../../lib/lodha'
import { useLodha } from '../../lib/lodhaCtx'
import { Badge, Button, EmptyState, Meter } from '../ui'

export const BOOK_OPTIONS = [
  { id: 'all', label: 'All stock books' },
  { id: 'LODHA', label: 'Lodha main stock' },
  { id: 'LLP', label: 'Auto stock — LLP' },
  { id: 'PVT', label: 'Auto stock — PVT' },
]

export function BookPicker() {
  const { books, setBooks, hasData } = useLodha()
  if (!hasData) return null
  const cur = BOOK_OPTIONS.find((b) => b.id === books) || BOOK_OPTIONS[0]
  return (
    <label className="relative inline-flex h-9 items-center gap-2 rounded-lg bg-white pr-8 pl-3 text-sm shadow-sm ring-1 ring-slate-200 ring-inset hover:bg-slate-50" title="Which stock books to show">
      <Layers size={15} className="text-brand-600" />
      <span className="font-semibold text-slate-900 max-lg:hidden">{cur.label}</span>
      <span className="font-semibold text-slate-900 lg:hidden">{cur.id === 'all' ? 'All' : cur.id}</span>
      <ChevronDown size={14} className="pointer-events-none absolute right-2.5 text-slate-400" />
      <select data-testid="book-picker" value={books} onChange={(e) => setBooks(e.target.value)} className="absolute inset-0 cursor-pointer opacity-0">
        {BOOK_OPTIONS.map((b) => <option key={b.id} value={b.id}>{b.label}</option>)}
      </select>
    </label>
  )
}

export function DatePicker() {
  const { status, date, setDate } = useLodha()
  const dates = status?.dates || []
  if (!dates.length) return null
  return (
    <label className="relative inline-flex h-9 items-center gap-2 rounded-lg bg-white pr-8 pl-3 text-sm shadow-sm ring-1 ring-slate-200 ring-inset hover:bg-slate-50" title="Stock date">
      <CalendarDays size={15} className="text-brand-600" />
      <span className="text-slate-500 max-2xl:hidden">Stock of</span>
      <span className="font-semibold text-slate-900">{longDate(date)}</span>
      <ChevronDown size={14} className="pointer-events-none absolute right-2.5 text-slate-400" />
      <select value={date || ''} onChange={(e) => setDate(e.target.value)} className="absolute inset-0 cursor-pointer opacity-0">
        {dates.map((d) => <option key={d} value={d}>{longDate(d)}</option>)}
      </select>
    </label>
  )
}

/** Top-bar coil search for the Lodha stock. */
export function LodhaSearchBox() {
  const { date, hasData } = useLodha()
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [res, setRes] = useState(null)
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [hi, setHi] = useState(0)
  const ref = useRef(null)
  useEffect(() => {
    if (q.trim().length < 2) { setRes(null); return undefined }
    const ctl = new AbortController()
    setBusy(true)
    const t = setTimeout(() => lodhaApi.search(date, q.trim(), { signal: ctl.signal })
      .then((r) => { setRes(r.results); setHi(0) }).catch(() => {}).finally(() => setBusy(false)), 180)
    return () => { clearTimeout(t); ctl.abort() }
  }, [q, date])
  useEffect(() => {
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', h)
    const k = (e) => { if (e.key === '/' && !e.target.closest('input,textarea,select')) { e.preventDefault(); ref.current?.querySelector('input')?.focus() } }
    window.addEventListener('keydown', k)
    return () => { document.removeEventListener('mousedown', h); window.removeEventListener('keydown', k) }
  }, [])
  const go = (coil) => { setOpen(false); setQ(''); nav(`/lodha/coils/${encodeURIComponent(coil)}`) }
  if (!hasData) return <div />
  return (
    <div ref={ref} className="relative w-full max-w-md">
      <Search size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
      <input
        value={q} onChange={(e) => { setQ(e.target.value); setOpen(true) }} onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') { e.preventDefault(); setHi((h) => Math.min((res?.length || 1) - 1, h + 1)) }
          if (e.key === 'ArrowUp') { e.preventDefault(); setHi((h) => Math.max(0, h - 1)) }
          if (e.key === 'Enter') { if (res?.[hi]) go(res[hi].coil); else if (q.trim()) go(q.trim()) }
          if (e.key === 'Escape') setOpen(false)
        }}
        placeholder="Search Lodha coil — N-7523, 30-382449, batch no…" aria-label="Search Lodha coil"
        className="h-9 w-full rounded-lg bg-slate-50 pr-8 pl-9 text-sm ring-1 ring-slate-200 outline-none placeholder:text-slate-400 focus:bg-white focus:ring-brand-400"
      />
      {busy ? <Loader2 size={14} className="absolute top-1/2 right-3 -translate-y-1/2 animate-spin text-slate-400" />
        : q && <button onClick={() => setQ('')} className="absolute top-1/2 right-2.5 -translate-y-1/2 text-slate-400 hover:text-slate-600"><X size={14} /></button>}
      {open && res && (
        <div className="animate-pop absolute top-11 left-0 z-50 w-full min-w-[22rem] overflow-hidden rounded-xl bg-white shadow-xl ring-1 ring-black/5">
          {res.length === 0 ? <div className="px-4 py-3 text-sm text-slate-500">No coil matches “{q}”</div> : res.map((r, i) => (
            <button key={`${r.book}:${r.coil}`} onMouseEnter={() => setHi(i)} onClick={() => go(r.coil)}
              className={clsx('flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm', i === hi ? 'bg-brand-50' : 'hover:bg-slate-50')}>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium text-slate-900">{r.coil}</span>
                <span className="block truncate text-xs text-slate-500">{r.book_label} · {r.grade || '—'} · {r.thick ?? '—'} × {r.width ?? '—'}</span>
              </span>
              {r.open ? <Badge tone="open">{mt(r.open_qty)} MT</Badge> : <Badge tone="closed">closed</Badge>}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/** Horizontal bars: [{name, qty, count}] */
export function BarList({ items, color = '#1d4f88', onPick, unit = 'MT', max }) {
  const top = max ?? Math.max(...(items || []).map((i) => i.qty), 0.001)
  return (
    <div className="space-y-2.5">
      {(items || []).map((i) => (
        <button key={i.name} disabled={!onPick || i.other} onClick={() => onPick?.(i)}
          className={clsx('block w-full text-left', onPick && !i.other && 'group cursor-pointer')}>
          <div className="mb-1 flex items-baseline justify-between gap-3 text-[13px]">
            <span className={clsx('truncate font-medium text-slate-700', onPick && !i.other && 'group-hover:text-brand-700 group-hover:underline')}>{i.name}</span>
            <span className="tabular shrink-0 text-slate-500"><span className="font-semibold text-slate-800">{mt(i.qty)}</span> {unit}{i.count != null && <span className="ml-1.5 text-xs text-slate-400">· {i.count}</span>}</span>
          </div>
          <Meter value={(i.qty / top) * 100} color={i.other ? '#cbd5e1' : color} height={6} />
        </button>
      ))}
    </div>
  )
}

export function NoLodhaData() {
  return (
    <div className="pt-8">
      <EmptyState icon={Upload} title="No Lodha stock files yet"
        message="Upload the LODHA STOCK, AUTO STOCK LLP, Auto Stocks PVT and LLP PROCESSING workbooks to see the company stock."
        action={<Link to="/lodha/uploads"><Button><Upload size={15} /> Upload files</Button></Link>} />
    </div>
  )
}

export function Select({ value, onChange, options, placeholder, className, testid }) {
  return (
    <select data-testid={testid} value={value} onChange={(e) => onChange(e.target.value)}
      className={clsx('h-9 rounded-lg bg-white px-2.5 text-sm text-slate-700 ring-1 ring-slate-200 outline-none ring-inset focus:ring-brand-400', !value && 'text-slate-400', className)}>
      <option value="">{placeholder}</option>
      {options.map((o) => (typeof o === 'string' ? <option key={o} value={o}>{o}</option> : <option key={o.value} value={o.value}>{o.label}</option>))}
    </select>
  )
}

export function SearchInput({ value, onChange, placeholder = 'Search…', className }) {
  const [v, setV] = useState(value)
  useEffect(() => setV(value), [value])
  useEffect(() => {
    const t = setTimeout(() => { if (v !== value) onChange(v) }, 250)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [v])
  return (
    <div className={clsx('relative', className)}>
      <Search size={14} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
      <input value={v} onChange={(e) => setV(e.target.value)} placeholder={placeholder}
        className="h-9 w-full rounded-lg bg-white pr-3 pl-8 text-sm ring-1 ring-slate-200 outline-none ring-inset placeholder:text-slate-400 focus:ring-brand-400" />
    </div>
  )
}

export function Stat({ label, value, unit = 'MT', tone }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2 ring-1 ring-slate-100">
      <div className="text-[10.5px] font-medium tracking-wide text-slate-400 uppercase">{label}</div>
      <div className={clsx('tabular mt-0.5 text-[15px] font-semibold', tone || 'text-slate-800')}>{value}{unit && <span className="ml-1 text-xs font-medium text-slate-400">{unit}</span>}</div>
    </div>
  )
}

export function ageTone(age) {
  if (age == null) return 'text-slate-400'
  if (age > 365) return 'text-red-600 font-semibold'
  if (age > 180) return 'text-amber-600 font-semibold'
  if (age > 90) return 'text-amber-600'
  return 'text-slate-600'
}
