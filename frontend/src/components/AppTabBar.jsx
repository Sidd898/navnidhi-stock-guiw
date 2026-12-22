/**
 * The tab strip under the header, the Alt+Q tab switcher (works like Windows Alt+Tab) and the new-tab page.
 *
 * Keys (anywhere in the app, also while typing in a form):
 *   Alt+Q            switch to the previous tab. Keep Alt held and press Q again to walk through the tabs
 *                    (Shift+Q goes back); release Alt to switch. Esc cancels.
 *   Alt+T            new tab               Alt+W  close this tab          Alt+Shift+T  reopen the last closed tab
 *   Ctrl+click or middle-click a link / sidebar entry → opens it in a new tab.  Middle-click a tab → close it.
 * (Ctrl+T / Ctrl+W / Ctrl+Tab are kept by the browser itself, so the app uses Alt.)
 */
import clsx from 'clsx'
import { Copy, Layers, Plus, X, XCircle } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import { ADMIN_NAV, MAIL_NAV, NAV, PROD_NAV, RM_NAV, TOOLS_NAV, tabInfo } from '../lib/pages'
import { pathOf, useTabs } from '../lib/tabs'
import { useToast } from './Toast'

const Kbd = ({ children, dark }) => (
  <kbd className={clsx('rounded px-1.5 py-px font-sans text-[10.5px] font-semibold ring-1', dark ? 'bg-white/10 text-white ring-white/20' : 'bg-white text-slate-600 ring-slate-300')}>{children}</kbd>
)

/* ------------------------------------------------------------------ tab strip */
export function TabStrip() {
  const t = useTabs()
  const [menu, setMenu] = useState(null)       // {id, x, y}
  const [drag, setDrag] = useState(null)
  const stripRef = useRef(null)
  useEffect(() => {
    if (!menu) return undefined
    const off = () => setMenu(null)
    window.addEventListener('mousedown', off)
    window.addEventListener('blur', off)
    return () => { window.removeEventListener('mousedown', off); window.removeEventListener('blur', off) }
  }, [menu])
  // keep the active tab in view when there are many
  useEffect(() => { stripRef.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' }) }, [t?.active])
  if (!t) return null
  const one = t.tabs.length === 1
  const closeTab = (id) => window.dispatchEvent(new CustomEvent('navnidhi:close-tab', { detail: id }))
  return (
    <div className="flex h-10 shrink-0 items-end gap-2 nv-tabstrip border-b border-slate-200 pr-2 pl-2 lg:pr-4 lg:pl-4" data-testid="tab-strip">
      <div ref={stripRef} role="tablist" aria-label="Open tabs" className="no-scrollbar flex min-w-0 items-end gap-1 overflow-x-auto">
        {t.tabs.map((tab, i) => {
          const loc = tab.entries[tab.index]
          const info = tabInfo(loc)
          const on = tab.id === t.active
          const Icon = info.icon
          return (
            <div key={tab.id} role="tab" aria-selected={on} tabIndex={on ? 0 : -1} data-tab={tab.id}
              title={`${info.sub ? `${info.sub} — ` : ''}${info.title}${i < 9 ? '' : ''}\nAlt+Q switch tabs · middle-click to close`}
              draggable onDragStart={(e) => { setDrag(tab.id); e.dataTransfer.effectAllowed = 'move' }} onDragEnd={() => setDrag(null)}
              onDragOver={(e) => { if (drag) e.preventDefault() }} onDrop={(e) => { e.preventDefault(); if (drag) t.move(drag, i); setDrag(null) }}
              onClick={() => t.activate(tab.id)}
              onMouseDown={(e) => { if (e.button === 1) e.preventDefault() }}
              onAuxClick={(e) => { if (e.button === 1 && !one) { e.preventDefault(); closeTab(tab.id) } }}
              onContextMenu={(e) => { e.preventDefault(); setMenu({ id: tab.id, x: e.clientX, y: e.clientY }) }}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); t.activate(tab.id) } }}
              className={clsx('group relative flex h-8 max-w-[210px] min-w-[110px] shrink-0 cursor-default items-center gap-2 rounded-t-lg pr-1.5 pl-3 text-[12.5px] transition select-none',
                on ? 'z-10 -mb-px h-[33px] bg-white font-semibold text-slate-900 shadow-[0_-1px_0_0_rgb(226_232_240),1px_0_0_0_rgb(226_232_240),-1px_0_0_0_rgb(226_232_240)]'
                  : 'text-slate-600 hover:bg-white/60 hover:text-slate-900',
                drag === tab.id && 'opacity-50')}>
              {on && <span className="absolute inset-x-2 top-0 h-[2px] rounded-full bg-brand-600" />}
              <Icon size={14} className={clsx('shrink-0', on ? 'text-brand-600' : 'text-slate-400')} />
              <span className="min-w-0 flex-1 truncate">{info.title}</span>
              {!one && (
                <button type="button" aria-label={`Close ${info.title}`} title="Close tab (Alt+W)"
                  onClick={(e) => { e.stopPropagation(); closeTab(tab.id) }}
                  className={clsx('flex h-5 w-5 shrink-0 items-center justify-center rounded-md text-slate-400 hover:bg-slate-200 hover:text-slate-700', on ? 'opacity-100' : 'opacity-0 group-hover:opacity-100')}>
                  <X size={13} />
                </button>
              )}
            </div>
          )
        })}
      </div>
      <button type="button" onClick={() => t.open()} disabled={t.tabs.length >= t.max} aria-label="New tab"
        title={t.tabs.length >= t.max ? `Up to ${t.max} tabs` : 'New tab (Alt+T)'}
        className="mb-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-slate-500 hover:bg-white hover:text-slate-800 disabled:opacity-40">
        <Plus size={16} />
      </button>
      <div className="mb-2 ml-auto hidden shrink-0 items-center gap-1 text-[11px] text-slate-400 xl:flex">
        <Kbd>Alt</Kbd>+<Kbd>Q</Kbd> switch tabs <span className="mx-1 text-slate-300">·</span> <Kbd>Alt</Kbd>+<Kbd>T</Kbd> new
      </div>
      {menu && (
        <div className="animate-pop fixed z-[80] w-52 rounded-xl bg-white p-1 text-sm shadow-xl ring-1 ring-black/10" style={{ left: Math.min(menu.x, window.innerWidth - 220), top: menu.y + 4 }}
          onMouseDown={(e) => e.stopPropagation()}>
          <MenuBtn icon={Plus} onClick={() => { setMenu(null); t.open() }} kbd="Alt+T">New tab</MenuBtn>
          <MenuBtn icon={Copy} onClick={() => { setMenu(null); t.duplicate(menu.id) }}>Duplicate tab</MenuBtn>
          {!one && <MenuBtn icon={X} onClick={() => { setMenu(null); closeTab(menu.id) }} kbd="Alt+W">Close tab</MenuBtn>}
          {!one && <MenuBtn icon={XCircle} onClick={() => { setMenu(null); t.closeOthers(menu.id) }}>Close other tabs</MenuBtn>}
        </div>
      )}
    </div>
  )
}

function MenuBtn({ icon: Icon, children, onClick, kbd }) {
  return (
    <button type="button" onClick={onClick} className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-slate-700 hover:bg-slate-50">
      <Icon size={14} className="text-slate-400" /> <span className="flex-1">{children}</span>
      {kbd && <span className="text-[10.5px] text-slate-400">{kbd}</span>}
    </button>
  )
}

/* ------------------------------------------------------------------ keys + Alt+Q switcher */
export function TabKeys() {
  const t = useTabs()
  const toast = useToast()
  const [sw, setSw] = useState(null)             // {order:[ids], sel}
  const swRef = useRef(null)
  swRef.current = sw
  const tRef = useRef(t)
  tRef.current = t
  const closed = useRef([])                        // paths of closed tabs (Alt+Shift+T)

  useEffect(() => {
    if (!t) return undefined
    const closeTab = (id) => {
      const x = tRef.current
      const tab = x.tabs.find((y) => y.id === id)
      if (!tab || x.tabs.length < 2) return
      closed.current = [...closed.current, pathOf(tab.entries[tab.index])].slice(-10)
      x.close(id)
    }
    const down = (e) => {
      const x = tRef.current
      const s = swRef.current
      if (s) {
        // the switcher is open: walk with Q / arrows, Enter / release Alt switches, Esc cancels
        if (e.code === 'KeyQ' || e.key === 'Tab') { e.preventDefault(); e.stopPropagation(); setSw({ ...s, sel: (s.sel + (e.shiftKey ? -1 : 1) + s.order.length) % s.order.length }); return }
        if (e.key === 'ArrowRight' || e.key === 'ArrowDown') { e.preventDefault(); e.stopPropagation(); setSw({ ...s, sel: (s.sel + 1) % s.order.length }); return }
        if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') { e.preventDefault(); e.stopPropagation(); setSw({ ...s, sel: (s.sel - 1 + s.order.length) % s.order.length }); return }
        if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); x.activate(s.order[s.sel]); setSw(null); return }
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); setSw(null); return }
        if (e.key === 'Alt') { e.preventDefault(); return }
        e.preventDefault(); e.stopPropagation()
        return
      }
      if (!e.altKey || e.ctrlKey || e.metaKey) return
      if (e.code === 'KeyQ') {
        e.preventDefault(); e.stopPropagation()
        const order = x.mru.filter((id) => x.tabs.some((y) => y.id === id))
        setSw({ order, sel: order.length > 1 ? (e.shiftKey ? order.length - 1 : 1) : 0 })
        return
      }
      if (e.code === 'KeyT' && !e.shiftKey) { e.preventDefault(); e.stopPropagation(); x.open(); return }
      if (e.code === 'KeyT' && e.shiftKey) {
        e.preventDefault(); e.stopPropagation()
        const p = closed.current.pop()
        if (p) x.open(p); else toast.info('No closed tab to reopen')
        return
      }
      if (e.code === 'KeyW' && !e.shiftKey) {
        e.preventDefault(); e.stopPropagation()
        if (x.tabs.length < 2) toast.info('This is the only tab', 'Alt+T opens another one.')
        else closeTab(x.active)
      }
    }
    const up = (e) => {
      const s = swRef.current
      if (s && (e.key === 'Alt' || !e.altKey)) {
        e.preventDefault()
        tRef.current.activate(s.order[s.sel])
        setSw(null)
      }
    }
    const blur = () => setSw(null)
    // Ctrl / Shift / middle click on a link → open it in a new app tab (instead of a new browser window)
    const click = (e) => {
      const mod = e.ctrlKey || e.metaKey || e.shiftKey
      if (!(mod && e.button === 0) && e.button !== 1) return
      const a = e.target.closest?.('a[href]')
      if (!a || a.target === '_blank' || a.hasAttribute('download')) return
      const u = new URL(a.href, window.location.href)
      if (u.origin !== window.location.origin || u.pathname.startsWith('/api')) return
      e.preventDefault(); e.stopPropagation()
      tRef.current.open(`${u.pathname}${u.search}${u.hash}`, { background: e.button === 1 || e.ctrlKey || e.metaKey })
    }
    const midDown = (e) => { if (e.button === 1 && e.target.closest?.('a[href]')) e.preventDefault() }   // no auto-scroll icon
    window.addEventListener('keydown', down, true)
    window.addEventListener('keyup', up, true)
    window.addEventListener('blur', blur)
    document.addEventListener('click', click, true)
    document.addEventListener('auxclick', click, true)
    document.addEventListener('mousedown', midDown, true)
    // the tab strip's close button / menu also remember the tab for Alt+Shift+T
    const onClose = (ev) => closeTab(ev.detail)
    window.addEventListener('navnidhi:close-tab', onClose)
    return () => {
      window.removeEventListener('keydown', down, true)
      window.removeEventListener('keyup', up, true)
      window.removeEventListener('blur', blur)
      document.removeEventListener('click', click, true)
      document.removeEventListener('auxclick', click, true)
      document.removeEventListener('mousedown', midDown, true)
      window.removeEventListener('navnidhi:close-tab', onClose)
    }
  }, [!!t, toast]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!t || !sw) return null
  return (
    <div className="fixed inset-0 z-[90] flex items-center justify-center bg-slate-900/30 p-6 backdrop-blur-[2px]" data-testid="tab-switcher"
      onMouseDown={() => setSw(null)}>
      <div className="animate-pop max-w-[min(1000px,94vw)] rounded-2xl bg-slate-900/95 p-4 shadow-2xl ring-1 ring-white/10" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex flex-wrap justify-center gap-2.5">
          {sw.order.map((id, n) => {
            const tab = t.tabs.find((y) => y.id === id)
            if (!tab) return null
            const info = tabInfo(tab.entries[tab.index])
            const Icon = info.icon
            const on = n === sw.sel
            return (
              <button key={id} type="button" data-sw={id} aria-current={on}
                onMouseEnter={() => setSw((s) => (s ? { ...s, sel: n } : s))} onClick={() => { t.activate(id); setSw(null) }}
                className={clsx('flex w-44 flex-col items-start gap-2 rounded-xl p-3 text-left transition', on ? 'bg-white text-slate-900 ring-2 ring-sky-400' : 'bg-white/5 text-white/80 hover:bg-white/10')}>
                <span className={clsx('flex h-9 w-9 items-center justify-center rounded-lg', on ? 'bg-brand-50 text-brand-700' : 'bg-white/10 text-white/80')}><Icon size={18} /></span>
                <span className="w-full min-w-0">
                  <span className="block truncate text-sm font-semibold">{info.title}</span>
                  <span className={clsx('block truncate text-[11px]', on ? 'text-slate-500' : 'text-white/50')}>{info.sub || (id === t.active ? 'This tab' : 'Tab')}{id === t.active && info.sub ? ' · this tab' : ''}</span>
                </span>
              </button>
            )
          })}
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-center gap-x-3 gap-y-1 text-[11px] text-white/60">
          {sw.order.length > 1
            ? <><span>Release <Kbd dark>Alt</Kbd> to switch</span><span><Kbd dark>Q</Kbd> next · <Kbd dark>Shift</Kbd>+<Kbd dark>Q</Kbd> back</span><span><Kbd dark>Esc</Kbd> cancel</span></>
            : <span>Only one tab is open — <Kbd dark>Alt</Kbd>+<Kbd dark>T</Kbd> opens a new one, or Ctrl+click a page in the sidebar.</span>}
        </div>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ new tab page */
export function NewTabPage() {
  const { isAdmin } = useAuth()
  const t = useTabs()
  const groups = [
    ['Production', PROD_NAV], ['Raw material', RM_NAV.filter((n) => isAdmin || !n.admin)], ['Tools', TOOLS_NAV], ['Workspace', NAV],
    ['Communication', MAIL_NAV], ...(isAdmin ? [['Administration', ADMIN_NAV]] : []),
  ]
  return (
    <div className="mx-auto max-w-5xl" data-testid="new-tab">
      <div className="mb-6 flex items-center gap-3">
        <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-50 text-brand-700 ring-1 ring-brand-100"><Layers size={20} /></span>
        <div>
          <h1 className="text-xl font-semibold text-slate-900">New tab</h1>
          <p className="text-sm text-slate-500">Open any page here — your other tabs keep their work. {t && <>{t.tabs.length} of {t.max} tabs open.</>}</p>
        </div>
      </div>
      <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
        {groups.map(([name, items]) => (
          <div key={name}>
            <div className="mb-2 px-1 text-[10.5px] font-semibold tracking-widest text-slate-400 uppercase">{name}</div>
            <div className="space-y-1.5">
              {items.map((n) => (
                <Link key={n.to} to={n.to} className="flex items-center gap-3 rounded-xl bg-white px-3 py-2.5 text-sm font-medium text-slate-700 shadow-sm ring-1 ring-slate-200 transition hover:bg-brand-50/40 hover:text-brand-800 hover:ring-brand-200">
                  <n.icon size={16} className="text-brand-600" /> {n.label}
                </Link>
              ))}
            </div>
          </div>
        ))}
      </div>
      <div className="mt-8 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl bg-slate-50 px-4 py-3 text-xs text-slate-500 ring-1 ring-slate-200">
        <span><Kbd>Alt</Kbd>+<Kbd>Q</Kbd> switch tabs (hold Alt, tap Q)</span>
        <span><Kbd>Alt</Kbd>+<Kbd>T</Kbd> new tab</span>
        <span><Kbd>Alt</Kbd>+<Kbd>W</Kbd> close tab</span>
        <span><Kbd>Alt</Kbd>+<Kbd>Shift</Kbd>+<Kbd>T</Kbd> reopen closed tab</span>
        <span>Ctrl+click a page → new tab</span>
      </div>
    </div>
  )
}
