import clsx from 'clsx'
import {
  Boxes, Clock3, Factory, LayoutDashboard, Mail, Menu, PackageCheck, ScanSearch, ShieldAlert, Upload, X,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { api } from '../../lib/api'
import { longDate } from '../../lib/format'
import { useLodha } from '../../lib/lodhaCtx'
import { useAuth } from '../../lib/auth'
import { useStockMode } from '../../lib/stockMode'
import { AccountMenu } from '../auth/Account'
import LiveClock from '../LiveClock'
import StockSwitch from '../StockSwitch'
import { Button } from '../ui'
import { BookPicker, DatePicker, LodhaSearchBox } from './parts'

const NAV = [
  { to: '/lodha', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/lodha/rm', label: 'RM stock', icon: Boxes },
  { to: '/lodha/fg', label: 'FG stock', icon: PackageCheck },
  { to: '/lodha/processing', label: 'Processing', icon: Factory },
  { to: '/lodha/coils', label: 'Coil search', icon: ScanSearch },
  { to: '/lodha/checks', label: 'Data checks', icon: ShieldAlert },
  { to: '/lodha/uploads', label: 'Upload files', icon: Upload },
]
const TITLES = [[/^\/lodha\/?$/, 'Overview'], [/^\/lodha\/rm/, 'RM stock'], [/^\/lodha\/fg/, 'FG stock'], [/^\/lodha\/processing/, 'Processing'],
  [/^\/lodha\/coils\/./, 'Coil detail'], [/^\/lodha\/coils/, 'Coil search'], [/^\/lodha\/checks/, 'Data checks'], [/^\/lodha\/uploads/, 'Upload files']]
export const lodhaTitle = (p) => `Lodha · ${(TITLES.find(([rx]) => rx.test(p)) || [null, 'Stock'])[1]}`

function useHeartbeat(path) {
  const ref = useRef(path)
  ref.current = path
  useEffect(() => {
    let used = true
    const mark = () => { used = true }
    const evs = ['keydown', 'mousedown', 'mousemove', 'wheel', 'touchstart']
    evs.forEach((e) => window.addEventListener(e, mark, { passive: true, capture: true }))
    const beat = () => { api.heartbeat(used && document.visibilityState === 'visible', lodhaTitle(ref.current)); used = false }
    const first = setTimeout(beat, 3000)
    const t = setInterval(beat, 60000)
    return () => { clearTimeout(first); clearInterval(t); evs.forEach((e) => window.removeEventListener(e, mark, { capture: true })) }
  }, [])
}

export default function LodhaLayout() {
  const [open, setOpen] = useState(false)
  const { status, date, isLatest } = useLodha()
  const loc = useLocation()
  const nav = useNavigate()
  const { isAdmin } = useAuth()
  const { choose } = useStockMode()
  useHeartbeat(loc.pathname)
  useEffect(() => {
    const t = setTimeout(() => api.pageView(loc.pathname, lodhaTitle(loc.pathname)), 400)
    return () => clearTimeout(t)
  }, [loc.pathname])
  const files = (status?.files || [])
  const shown = {}
  files.slice().sort((a, b) => (a.date + a.uploaded_at).localeCompare(b.date + b.uploaded_at))
    .forEach((f) => { if (!date || f.date <= date) shown[f.kind] = f })

  return (
    <div className="flex h-full">
      <aside className={clsx('fixed inset-y-0 left-0 z-50 flex w-64 shrink-0 flex-col bg-[#0b2340] transition-transform lg:static lg:z-auto lg:translate-x-0', open ? 'translate-x-0' : '-translate-x-full')}>
        <div className="flex h-16 items-center justify-between border-b border-white/10 px-5">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-white/10 ring-1 ring-white/15">
              <svg viewBox="0 0 64 64" className="h-6 w-6"><path d="M16 48V16h7l18 20V16h7v32h-7L23 28v20z" fill="#fff" /></svg>
            </div>
            <div className="leading-tight">
              <div className="text-[15px] font-semibold tracking-wide text-white">NAVNIDHI</div>
              <div className="text-[11px] text-amber-200/90">Lodha stock</div>
            </div>
          </div>
          <button className="text-white/70 lg:hidden" onClick={() => setOpen(false)}><X size={18} /></button>
        </div>
        <nav className="sidebar-scroll min-h-0 flex-1 space-y-0.5 overflow-y-auto px-3 py-4">
          <div className="px-3 pb-2 text-[10px] font-semibold tracking-widest text-brand-200/50 uppercase">Company stock</div>
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} onClick={() => setOpen(false)}
              className={({ isActive }) => clsx('group flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition',
                isActive ? 'bg-white/10 text-white' : 'text-brand-100/70 hover:bg-white/5 hover:text-white')}>
              {({ isActive }) => (<><n.icon size={17} className={isActive ? 'text-amber-300' : 'text-brand-200/60 group-hover:text-brand-100'} />{n.label}</>)}
            </NavLink>
          ))}
          {isAdmin && (<>
            <div className="px-3 pt-5 pb-2 text-[10px] font-semibold tracking-widest text-brand-200/50 uppercase">Communication</div>
            <button onClick={() => choose('jobwork', '/mail?box=stock:lodha')} data-testid="lodha-email-link" title="Opens Email at the Lodha stock work orders and billing details"
              className="group flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm font-medium text-brand-100/70 transition hover:bg-white/5 hover:text-white">
              <Mail size={17} className="text-brand-200/60 group-hover:text-brand-100" />Email
            </button>
          </>)}
        </nav>
        <div className="m-3 rounded-xl bg-white/5 p-4 ring-1 ring-white/10">
          <div className="text-[10px] font-semibold tracking-widest text-brand-200/50 uppercase">Stock date</div>
          <div className="mt-1 flex items-center gap-2 text-sm font-semibold text-white">{date ? longDate(date) : 'No data yet'}
            {date && !isLatest && <span className="rounded bg-amber-400/20 px-1.5 py-px text-[10px] text-amber-200">older</span>}</div>
          <div className="mt-2 space-y-1 text-xs text-brand-100/70">
            {Object.entries(status?.kinds || {}).map(([k, label]) => {
              const f = shown[k]
              return (
                <div key={k} className="flex items-center gap-2" title={f ? `${f.name} — ${longDate(f.date)}` : 'Not uploaded'}>
                  <span className={clsx('h-1.5 w-1.5 shrink-0 rounded-full', !f ? 'bg-red-400' : f.date === date ? 'bg-emerald-400' : 'bg-amber-400')} />
                  <span className="truncate">{label}</span>
                  {f && f.date !== date && <span className="ml-auto shrink-0 text-[10px] text-amber-200/80">{f.date.slice(8)}.{f.date.slice(5, 7)}</span>}
                </div>
              )
            })}
          </div>
        </div>
      </aside>
      {open && <div className="fixed inset-0 z-40 bg-slate-900/40 lg:hidden" onClick={() => setOpen(false)} />}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-slate-200 bg-white/85 px-4 backdrop-blur lg:px-8">
          <button className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 lg:hidden" onClick={() => setOpen(true)}><Menu size={18} /></button>
          <div className="min-w-0 flex-1">{loc.pathname !== '/lodha/coils' && <LodhaSearchBox />}</div>
          <div className="ml-auto flex shrink-0 items-center gap-2">
            <div className="flex h-9 items-center gap-1.5 rounded-lg bg-slate-50 px-2.5 text-xs font-semibold text-slate-700 ring-1 ring-slate-200 max-xl:hidden" aria-label="Current time">
              <Clock3 size={14} className="text-brand-600" /><LiveClock showDate />
            </div>
            <StockSwitch />
            <BookPicker />
            <DatePicker />
            {loc.pathname !== '/lodha/uploads' && (
              <Button onClick={() => nav('/lodha/uploads')} title="Upload Lodha stock files"><Upload size={15} /> <span className="hidden 2xl:inline">Upload files</span></Button>
            )}
            <div className="mx-1 h-6 w-px bg-slate-200 max-sm:hidden" />
            <AccountMenu />
          </div>
        </header>
        <main className="min-w-0 flex-1 overflow-y-auto">
          <div key={loc.pathname} className="page-enter mx-auto max-w-[1440px] px-4 pt-6 pb-16 lg:px-8 lg:pt-8">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}

