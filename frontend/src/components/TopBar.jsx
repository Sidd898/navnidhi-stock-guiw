import clsx from 'clsx'
import { CalendarDays, ChevronDown, Clock3, Download, Ellipsis, Menu, Moon, Search, Sun, Upload, Volume2, VolumeX, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { api } from '../lib/api'
import { longDate } from '../lib/format'
import { useSnapshot } from '../lib/snapshot'
import { toggleTheme, useTheme } from '../lib/theme'
import { useVoice } from '../lib/voice'
import CoilSearchBox from './CoilSearchBox'
import LiveClock from './LiveClock'
import StockSwitch from './StockSwitch'
import { Button } from './ui'
import { AccountMenu } from './auth/Account'
import { SessionChip } from './session/SessionWidgets'
import { ThemeToggle } from './ThemeToggle'

/**
 * The top bar fits itself to the width it has (phone, tablet, laptop, big screen).
 * It starts with everything shown and steps down one level at a time until nothing overflows:
 *   1 hide the words next to icons · 2 clock → "More" · 3 export + sound → "More" · 4 stock switch icon only
 *   5 session → "More" · 6 snapshot → "More" · 7 search becomes a button · 8 theme → "More" · 9 upload → "More"
 * The levels are worked out before the browser paints, so there is no flicker and the page never scrolls sideways.
 */
const MAX_LEVEL = 9
const MIN_SEARCH = 210 // px — below this the search box is too small to use, so step down

function SoundToggle({ row }) {
  const { muted, setMuted } = useVoice()
  const Icon = muted ? VolumeX : Volume2
  if (row) {
    return (
      <button onClick={() => setMuted(!muted)} aria-pressed={!muted} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-50">
        <Icon size={15} className="text-slate-400" /> Sounds and voice
        <span className={clsx('ml-auto rounded-full px-2 py-px text-[11px] font-semibold', muted ? 'bg-slate-100 text-slate-500' : 'bg-emerald-50 text-emerald-700')}>{muted ? 'Off' : 'On'}</span>
      </button>
    )
  }
  return (
    <button onClick={() => setMuted(!muted)} aria-pressed={muted}
      title={muted ? 'Sounds and voice are muted — click to turn on' : 'Mute sounds and voice'}
      className={clsx('flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ring-1 transition',
        muted ? 'bg-slate-100 text-slate-400 ring-slate-200 hover:text-slate-600' : 'bg-white text-brand-700 ring-slate-200 hover:bg-slate-50')}>
      <Icon size={16} />
    </button>
  )
}

function ThemeRow() {
  const dark = useTheme() === 'dark'
  return (
    <button onClick={toggleTheme} data-testid="theme-toggle-row" aria-pressed={dark} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-50">
      {dark ? <Moon size={15} className="text-sky-300" /> : <Sun size={15} className="text-slate-400" />} Dark theme
      <span className={clsx('ml-auto rounded-full px-2 py-px text-[11px] font-semibold', dark ? 'bg-sky-100 text-sky-700' : 'bg-slate-100 text-slate-500')}>{dark ? 'On' : 'Off'}</span>
    </button>
  )
}

function SnapshotPicker() {
  const { snapshots, date, setDate } = useSnapshot()
  if (!snapshots.length) return null
  const cur = snapshots.find((s) => s.date === date)
  return (
    <label className="relative inline-flex h-9 shrink-0 items-center gap-2 rounded-lg bg-white pr-8 pl-3 text-sm whitespace-nowrap shadow-sm ring-1 ring-slate-200 ring-inset hover:bg-slate-50">
      <CalendarDays size={15} className="text-brand-600" />
      <span className="hdr-label text-slate-500">Snapshot</span>
      <span className="font-semibold text-slate-900">{longDate(date)}</span>
      {cur && !cur.has_processing && <span className="h-2 w-2 rounded-full bg-red-500" title="No processing file" />}
      <ChevronDown size={14} className="pointer-events-none absolute right-2.5 text-slate-400" />
      <select value={date || ''} onChange={(e) => setDate(e.target.value)} className="absolute inset-0 cursor-pointer opacity-0">
        {snapshots.map((s) => (
          <option key={s.date} value={s.date}>
            {longDate(s.date)} · {s.files} files{s.has_processing ? '' : ' (no processing file)'}
          </option>
        ))}
      </select>
    </label>
  )
}

/** One line of the "More" menu: a caption and the real control (hidden when the control has nothing to show). */
function MoreRow({ label, children }) {
  return (
    <div className="more-row flex items-center justify-between gap-3 rounded-lg px-3 py-1.5">
      <span className="text-xs font-medium text-slate-500">{label}</span>
      {children}
    </div>
  )
}

function MoreMenu({ lv, date, showUpload, onUpload }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const loc = useLocation()
  useEffect(() => { setOpen(false) }, [loc.pathname])
  useEffect(() => {
    if (!open) return undefined
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    const k = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', h)
    window.addEventListener('keydown', k)
    return () => { document.removeEventListener('mousedown', h); window.removeEventListener('keydown', k) }
  }, [open])
  return (
    <div ref={ref} className="relative shrink-0">
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-label="More" title="More" data-testid="topbar-more"
        className={clsx('flex h-9 w-9 items-center justify-center rounded-lg bg-white text-slate-600 ring-1 ring-slate-200 transition hover:bg-slate-50', open && 'bg-slate-50')}>
        <Ellipsis size={17} />
      </button>
      {open && (
        <div data-testid="topbar-more-menu" className="animate-pop absolute right-0 z-50 mt-2 w-72 max-w-[calc(100vw-1rem)] rounded-xl bg-white p-1.5 shadow-xl ring-1 ring-black/5" style={{ animationDuration: '.18s' }}>
          {lv >= 2 && (
            <div className="flex items-center gap-2 px-3 py-2 text-sm font-semibold text-slate-700">
              <Clock3 size={15} className="text-brand-600" /> <LiveClock showDate />
            </div>
          )}
          {lv >= 5 && <MoreRow label="Work session"><SessionChip /></MoreRow>}
          {lv >= 6 && <MoreRow label="Snapshot"><SnapshotPicker /></MoreRow>}
          {(lv >= 3 || lv >= 8 || (lv >= 9 && showUpload)) && <div className="my-1 border-t border-slate-100" />}
          {lv >= 9 && showUpload && (
            <button onClick={() => { setOpen(false); onUpload() }} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-50">
              <Upload size={15} className="text-slate-400" /> Upload files
            </button>
          )}
          {lv >= 3 && date && (
            <a href={api.reportUrl(date)} onClick={() => setOpen(false)} className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-slate-700 hover:bg-slate-50">
              <Download size={15} className="text-slate-400" /> Export report (Excel)
            </a>
          )}
          {lv >= 8 && <ThemeRow />}
          {lv >= 3 && <SoundToggle row />}
        </div>
      )}
    </div>
  )
}

export default function TopBar({ onMenu }) {
  const { date } = useSnapshot()
  const nav = useNavigate()
  const loc = useLocation()
  const [lv, setLv] = useState(0)
  const [searchOpen, setSearchOpen] = useState(false)
  const hdrRef = useRef(null)
  const searchRef = useRef(null)
  const groupRef = useRef(null)
  const withSearch = loc.pathname !== '/coils'
  const showUpload = loc.pathname !== '/uploads'

  const fits = () => {
    const h = hdrRef.current
    if (!h) return true
    if (h.scrollWidth > h.clientWidth + 1) return false
    const s = searchRef.current
    return !(s && s.offsetParent !== null && s.clientWidth < MIN_SEARCH)
  }
  // after every render: step down until it fits (runs before paint)
  useLayoutEffect(() => {
    if (lv < MAX_LEVEL && !fits()) setLv((l) => Math.min(MAX_LEVEL, l + 1))
  })
  // the bar got wider / narrower → start again from the full layout; content inside grew → step down
  useEffect(() => {
    const h = hdrRef.current
    const g = groupRef.current
    if (!h || !g) return undefined
    let w = h.clientWidth
    const ro = new ResizeObserver(() => {
      if (h.clientWidth !== w) { w = h.clientWidth; setLv(0) } else if (!fits()) setLv((l) => Math.min(MAX_LEVEL, l + 1))
    })
    ro.observe(h)
    ro.observe(g)
    return () => ro.disconnect()
  }, [])

  // the search popover (small screens)
  const collapsed = lv >= 7
  useEffect(() => { setSearchOpen(false) }, [loc.pathname, collapsed])
  useEffect(() => {
    const open = () => { if (collapsed) setSearchOpen(true) }
    window.addEventListener('nv:open-search', open)
    return () => window.removeEventListener('nv:open-search', open)
  }, [collapsed])
  useEffect(() => {
    if (!searchOpen) return undefined
    const t = setTimeout(() => hdrRef.current?.querySelector('[data-coil-search] input')?.focus(), 30)
    const k = (e) => { if (e.key === 'Escape') setSearchOpen(false) }
    window.addEventListener('keydown', k)
    return () => { clearTimeout(t); window.removeEventListener('keydown', k) }
  }, [searchOpen])

  return (
    <header ref={hdrRef} data-testid="topbar" data-lv={lv} data-labels={lv === 0 ? '1' : '0'}
      className="nv-topbar sticky top-0 z-20 flex h-16 shrink-0 items-center gap-1.5 border-b border-slate-200 px-3 sm:gap-2 sm:px-4 lg:px-8">
      <button className="shrink-0 rounded-md p-1.5 text-slate-500 hover:bg-slate-100 lg:hidden" onClick={onMenu} aria-label="Open menu">
        <Menu size={18} />
      </button>

      {withSearch && !collapsed && (
        <div ref={searchRef} className="min-w-0 flex-1"><div data-coil-search=""><CoilSearchBox /></div></div>
      )}
      {(!withSearch || collapsed) && <div className="min-w-0 flex-1" />}
      {withSearch && collapsed && (
        <>
          <button onClick={() => setSearchOpen(true)} aria-label="Search coils" title="Search coils" data-testid="topbar-search-btn"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-white text-slate-600 ring-1 ring-slate-200 transition hover:bg-slate-50">
            <Search size={16} />
          </button>
          <div className={clsx('absolute inset-0 z-30 items-center gap-2 bg-white px-3 sm:px-4', searchOpen ? 'flex' : 'hidden')}>
            <div className="min-w-0 flex-1" data-coil-search=""><CoilSearchBox /></div>
            <button onClick={() => setSearchOpen(false)} aria-label="Close search" className="shrink-0 rounded-md p-1.5 text-slate-500 hover:bg-slate-100"><X size={18} /></button>
          </div>
        </>
      )}

      <div ref={groupRef} className="flex shrink-0 items-center gap-1.5 sm:gap-2">
        {lv < 2 && (
          <div className="flex h-9 shrink-0 items-center gap-1.5 rounded-lg bg-slate-50 px-2.5 text-xs font-semibold whitespace-nowrap text-slate-700 ring-1 ring-slate-200" aria-label="Current time">
            <Clock3 size={14} className="text-brand-600" />
            <LiveClock showDate />
          </div>
        )}
        <div className={clsx('shrink-0', lv >= 4 && 'hdr-stock-compact')}><StockSwitch /></div>
        {lv < 5 && <div className="shrink-0"><SessionChip /></div>}
        {lv < 6 && <SnapshotPicker />}
        {lv < 3 && date && (
          <Button variant="secondary" as="a" href={api.reportUrl(date)} className="shrink-0" title="Export report (Excel)">
            <Download size={15} /> <span className="hdr-label">Export report</span>
          </Button>
        )}
        {lv < 9 && showUpload && (
          <Button onClick={() => nav('/uploads')} title="Upload files" className="shrink-0">
            <Upload size={15} /> <span className="hdr-label">Upload files</span>
          </Button>
        )}
        {lv < 8 && <ThemeToggle />}
        {lv < 3 && <SoundToggle />}
        {lv >= 2 && <MoreMenu lv={lv} date={date} showUpload={showUpload} onUpload={() => nav('/uploads')} />}
        <div className="mx-1 h-6 w-px shrink-0 bg-slate-200 max-sm:hidden" />
        <div className="shrink-0"><AccountMenu /></div>
      </div>
    </header>
  )
}
