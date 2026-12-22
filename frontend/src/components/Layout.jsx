import clsx from 'clsx'
import {
  History, FileSpreadsheet, X,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { TabKeys, TabStrip } from './AppTabBar'
import { api } from '../lib/api'
import { mailApi } from '../lib/mail'
import { MAIL_EVENT } from '../lib/useMail'
import { longDate } from '../lib/format'
import { useSnapshot } from '../lib/snapshot'
import AssistantBar from './assistant/AssistantBar'
import { useAuth } from '../lib/auth'
import { useAccessToasts } from '../lib/accessFeed'
import { DayStartPrompt, EndDayModal } from './session/SessionWidgets'
import TopBar from './TopBar'

import { NAV, TOOLS_NAV, RM_NAV, PROD_NAV, MAIL_NAV, ADMIN_NAV, pageTitle } from '../lib/pages'

/** Once a minute: tells the server the app is open and whether the keyboard / mouse was used (admin → Team activity). */
function useHeartbeat(path) {
  const pathRef = useRef(path)
  pathRef.current = path
  useEffect(() => {
    let used = true
    const mark = () => { used = true }
    const evs = ['keydown', 'mousedown', 'mousemove', 'wheel', 'touchstart']
    evs.forEach((e) => window.addEventListener(e, mark, { passive: true, capture: true }))
    const beat = () => {
      const visible = document.visibilityState === 'visible'
      api.heartbeat(used && visible, pageTitle(pathRef.current))
      used = false
    }
    const first = setTimeout(beat, 3000)
    const t = setInterval(beat, 60000)
    return () => { clearTimeout(first); clearInterval(t); evs.forEach((e) => window.removeEventListener(e, mark, { capture: true })) }
  }, [])
}

function SideLink({ n, onClick }) {
  return (
    <NavLink
      to={n.to}
      end={n.end}
      onClick={onClick}
      className={({ isActive }) =>
        clsx(
          'group flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition',
          isActive ? 'bg-white/10 text-white' : 'text-brand-100/70 hover:bg-white/5 hover:text-white',
        )
      }
    >
      {({ isActive }) => (
        <>
          <n.icon size={17} className={isActive ? 'text-sky-300' : 'text-brand-200/60 group-hover:text-brand-100'} />
          {n.label}
          {n.countValue > 0 && <span className="ml-auto min-w-[20px] rounded-full bg-sky-400 px-1.5 py-px text-center text-[10.5px] font-semibold text-brand-950">{n.countValue > 99 ? '99+' : n.countValue}</span>}
          {n.badge && <span className="ml-auto rounded bg-sky-400/15 px-1.5 py-px text-[9.5px] font-semibold tracking-wide text-sky-200 uppercase">{n.badge}</span>}
        </>
      )}
    </NavLink>
  )
}

function Logo() {
  return (
    <div className="flex items-center gap-3">
      <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-white/10 ring-1 ring-white/15">
        <svg viewBox="0 0 64 64" className="h-6 w-6"><path d="M16 48V16h7l18 20V16h7v32h-7L23 28v20z" fill="#fff" /></svg>
      </div>
      <div className="leading-tight">
        <div className="text-[15px] font-semibold tracking-wide text-white">NAVNIDHI</div>
        <div className="text-[11px] text-brand-200/80">Stock Management</div>
      </div>
    </div>
  )
}

/** Padding of a page inside its tab (the editor and email use the full width). */
export const paneClass = (path) => clsx('page-enter', /^\/sheets\/./.test(path) ? 'px-2 pt-2 pb-24 lg:px-4 lg:pt-3' : path === '/mail' ? 'px-2 pt-2 pb-2 lg:px-4 lg:pt-3 lg:pb-3' : 'mx-auto max-w-[1440px] px-4 pt-6 pb-32 lg:px-8 lg:pt-8')

/** The app shell around the tabs: `panes` = every open tab's page (only the active one is visible). */
export default function Layout({ panes }) {
  const [open, setOpen] = useState(false)
  const { date, snapshots } = useSnapshot()
  const loc = useLocation()
  const cur = snapshots.find((s) => s.date === date)
  const [mailCounts, setMailCounts] = useState(null)
  const { isAdmin, user } = useAuth()

  // unread email badges (refreshed every minute and whenever a mail page changes something).
  // Email is admin-only unless the admin shared it (Email settings -> Who can do what).
  const [mailOk, setMailOk] = useState(false)
  useEffect(() => {
    const load = () => mailApi.status().then((s) => { setMailOk(true); setMailCounts(s.settings?.configured ? s.counts : null) }).catch(() => { setMailOk(false); setMailCounts(null) })
    load()
    const t = setInterval(load, 60000)
    window.addEventListener(MAIL_EVENT, load)
    return () => { clearInterval(t); window.removeEventListener(MAIL_EVENT, load) }
  }, [isAdmin])

  useHeartbeat(loc.pathname)
  useAccessToasts(isAdmin, user?.id)          // admin: toast when another user signs in or out

  // page views feed the History page (once per route change)
  useEffect(() => {
    const t = setTimeout(() => api.pageView(loc.pathname, pageTitle(loc.pathname)), 400)
    return () => clearTimeout(t)
  }, [loc.pathname])

  return (
    <div className="flex h-full">
      {/* Sidebar */}
      <aside
        className={clsx(
          'nv-sidebar fixed inset-y-0 left-0 z-50 flex w-64 shrink-0 flex-col bg-brand-950 transition-transform lg:static lg:z-auto lg:translate-x-0',
          open ? 'translate-x-0' : '-translate-x-full',
        )}
      >
        <div className="flex h-16 items-center justify-between border-b border-white/10 px-5">
          <Logo />
          <button className="text-white/70 lg:hidden" onClick={() => setOpen(false)}><X size={18} /></button>
        </div>
        <nav className="sidebar-scroll min-h-0 flex-1 space-y-0.5 overflow-y-auto px-3 py-4">
          <div className="px-3 pb-2 text-[10px] font-semibold tracking-widest text-brand-200/50 uppercase">Workspace</div>
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              onClick={() => setOpen(false)}
              className={({ isActive }) =>
                clsx(
                  'group flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition',
                  isActive ? 'bg-white/10 text-white' : 'text-brand-100/70 hover:bg-white/5 hover:text-white',
                )
              }
            >
              {({ isActive }) => (
                <>
                  <n.icon size={17} className={isActive ? 'text-sky-300' : 'text-brand-200/60 group-hover:text-brand-100'} />
                  {n.label}
                </>
              )}
            </NavLink>
          ))}
          <div className="px-3 pt-5 pb-2 text-[10px] font-semibold tracking-widest text-brand-200/50 uppercase">Tools</div>
          {TOOLS_NAV.map((n) => <SideLink key={n.to} n={n} onClick={() => setOpen(false)} />)}
          <div className="px-3 pt-5 pb-2 text-[10px] font-semibold tracking-widest text-brand-200/50 uppercase">Raw Material</div>
          {RM_NAV.filter((n) => isAdmin || !n.admin).map((n) => <SideLink key={n.to} n={n} onClick={() => setOpen(false)} />)}
          <div className="px-3 pt-5 pb-2 text-[10px] font-semibold tracking-widest text-brand-200/50 uppercase">Production</div>
          {PROD_NAV.map((n) => <SideLink key={n.to} n={n} onClick={() => setOpen(false)} />)}
          {(isAdmin || mailOk) && (
            <>
              <div className="px-3 pt-5 pb-2 text-[10px] font-semibold tracking-widest text-brand-200/50 uppercase">Communication</div>
              {MAIL_NAV.map((n) => <SideLink key={n.to} n={{ ...n, countValue: mailCounts?.[n.count] }} onClick={() => setOpen(false)} />)}
            </>
          )}
          {isAdmin && (
            <>
              <div className="px-3 pt-5 pb-2 text-[10px] font-semibold tracking-widest text-brand-200/50 uppercase">Administration</div>
              {ADMIN_NAV.map((n) => <SideLink key={n.to} n={n} onClick={() => setOpen(false)} />)}
            </>
          )}
        </nav>
        <div className="m-3 rounded-xl bg-white/5 p-4 ring-1 ring-white/10">
          <div className="text-[10px] font-semibold tracking-widest text-brand-200/50 uppercase">Active snapshot</div>
          <div className="mt-1 text-sm font-semibold text-white">{date ? longDate(date) : 'No data yet'}</div>
          {cur && (
            <div className="mt-2 space-y-1 text-xs text-brand-100/70">
              <div className="flex items-center gap-2">
                <FileSpreadsheet size={13} /> {cur.files} files · {cur.customers.length} customers
              </div>
              <div className="flex items-center gap-2">
                <span className={clsx('h-1.5 w-1.5 rounded-full', cur.has_processing ? 'bg-emerald-400' : 'bg-red-400')} />
                {cur.has_processing ? 'Processing file loaded' : 'Processing file missing'}
              </div>
            </div>
          )}
        </div>
      </aside>
      {open && <div className="fixed inset-0 z-40 bg-slate-900/40 lg:hidden" onClick={() => setOpen(false)} />}

      {/* Main */}
      <div className="flex min-w-0 flex-1 flex-col overflow-x-clip">
        <TopBar onMenu={() => setOpen(true)} />
        <TabStrip />
        <main className="relative min-w-0 flex-1 overflow-hidden" id="app-main">
          {panes}
        </main>
        <TabKeys />
        <AssistantBar />
      </div>
      <DayStartPrompt />
      <EndDayModal />
    </div>
  )
}
