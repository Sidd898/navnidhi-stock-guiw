/**
 * App tabs — like browser tabs, inside the app. Every tab has its own page and its own history (back / forward), and
 * every open tab stays alive in the background: switching away and back keeps the page exactly as it was — the
 * Workbook Editor's sheet, selection, search and scroll, a half-filled FG entry, the open coil… (nothing reloads).
 *
 * How: each tab renders its own React Router (memory history), all panes are mounted at once and only the active one
 * is visible. The app shell (sidebar, header, AI bar) is driven by the active tab's router, so clicking the sidebar
 * opens the page in the current tab; Ctrl+click / middle-click opens it in a new tab. The browser address bar always
 * shows the active tab's page (reload restores all tabs), and the browser / mouse Back button goes back in that tab.
 */
import { createContext, memo, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Router, Routes, UNSAFE_LocationContext, createPath, parsePath } from 'react-router-dom'

export const MAX_TABS = 8
const HISTORY_CAP = 60

const TabsCtx = createContext(null)
const PaneCtx = createContext({ id: '', active: true, activeRef: { current: true }, host: null })

let seq = 0
const newId = () => `t${Date.now().toString(36)}${(seq += 1).toString(36)}`
const rndKey = () => Math.random().toString(36).slice(2, 10)
export const pathOf = (loc) => (loc ? `${loc.pathname}${loc.search || ''}${loc.hash || ''}` : '/')
function toLoc(to, state = null) {
  const p = typeof to === 'string' ? parsePath(to) : (to || {})
  return { pathname: p.pathname || '/', search: p.search || '', hash: p.hash || '', state, key: rndKey() }
}
const mkTab = (path, id = newId()) => ({ id, entries: [toLoc(path)], index: 0 })
const here = () => `${window.location.pathname}${window.location.search}${window.location.hash}`

function initial(storeKey) {
  let saved = null
  try { saved = JSON.parse(localStorage.getItem(storeKey) || 'null') } catch { /* broken — start fresh */ }
  const url = here()
  if (saved?.tabs?.length) {
    const tabs = saved.tabs.slice(0, MAX_TABS).map((t) => mkTab(t.path || '/', t.id || newId()))
    let active = tabs.find((t) => t.id === saved.active)?.id || tabs[0].id
    // the address bar wins for the active tab (reload, or a link opened straight into the app)
    const cur = tabs.find((t) => t.id === active)
    if (url !== '/' && pathOf(cur.entries[0]) !== url) {
      const same = tabs.find((t) => pathOf(t.entries[0]) === url)
      if (same) active = same.id
      else cur.entries = [toLoc(url)]
    }
    const mru = [active, ...(saved.mru || []).filter((id) => id !== active && tabs.some((t) => t.id === id))]
    tabs.forEach((t) => { if (!mru.includes(t.id)) mru.push(t.id) })
    return { tabs, active, mru }
  }
  const t = mkTab(url)
  return { tabs: [t], active: t.id, mru: [t.id] }
}

/**
 * The tab system for one signed-in user. `routes` = the <Route> elements of a page; `shell(panes)` = the app layout,
 * rendered once around the visible tab; `paneClass(pathname)` = padding of a page.
 */
export function AppTabs({ storeKey, routes, shell, paneClass, onLimit }) {
  const [st, setSt] = useState(() => initial(storeKey))
  const stRef = useRef(st)
  stRef.current = st
  const navs = useRef(new Map())
  const browserN = useRef(0)                   // our position in the browser's own history (Back / Forward buttons)

  // remember the open tabs (this browser; per user)
  useEffect(() => {
    const t = setTimeout(() => {
      try { localStorage.setItem(storeKey, JSON.stringify({ tabs: st.tabs.map((x) => ({ id: x.id, path: pathOf(x.entries[x.index]) })), active: st.active, mru: st.mru })) } catch { /* full / private mode */ }
    }, 250)
    return () => clearTimeout(t)
  }, [st, storeKey])

  const navigate = useCallback((id, kind, arg, state) => {
    let pushed = null
    setSt((s) => {
      const i = s.tabs.findIndex((t) => t.id === id)
      if (i < 0) return s
      const t = s.tabs[i]
      let next
      if (kind === 'go') {
        const index = Math.max(0, Math.min(t.entries.length - 1, t.index + arg))
        if (index === t.index) return s
        next = { ...t, index }
      } else {
        const loc = toLoc(arg, state)
        const curLoc = t.entries[t.index]
        if (kind === 'replace' || (pathOf(curLoc) === pathOf(loc) && !state)) {
          next = { ...t, entries: t.entries.map((e, n) => (n === t.index ? loc : e)) }
        } else {
          const entries = [...t.entries.slice(0, t.index + 1), loc].slice(-HISTORY_CAP)
          next = { ...t, entries, index: entries.length - 1 }
          if (s.active === id) pushed = pathOf(loc)
        }
      }
      const tabs = [...s.tabs]
      tabs[i] = next
      return { ...s, tabs }
    })
    // a new page in the visible tab is also a step in the browser's history, so the mouse Back button works
    queueMicrotask(() => { if (pushed) { browserN.current += 1; window.history.pushState({ nvTab: browserN.current }, '', pushed) } })
  }, [])

  const navFor = useCallback((id) => {
    let n = navs.current.get(id)
    if (!n) {
      n = {
        createHref: (to) => (typeof to === 'string' ? to : createPath(to)),
        encodeLocation: (to) => { const p = typeof to === 'string' ? parsePath(to) : to; return { pathname: p.pathname || '', search: p.search || '', hash: p.hash || '' } },
        push: (to, state) => navigate(id, 'push', to, state),
        replace: (to, state) => navigate(id, 'replace', to, state),
        go: (d) => navigate(id, 'go', d),
      }
      navs.current.set(id, n)
    }
    return n
  }, [navigate])

  const activate = useCallback((id) => {
    setSt((s) => (s.active === id || !s.tabs.some((t) => t.id === id) ? s : { ...s, active: id, mru: [id, ...s.mru.filter((x) => x !== id)] }))
  }, [])

  /** Open a page in a new tab (next to the current one). Returns false when the tab limit is reached. */
  const open = useCallback((path = '/new-tab', { background = false } = {}) => {
    const s = stRef.current
    if (s.tabs.length >= MAX_TABS) { onLimit?.(); return false }
    const t = mkTab(path)
    setSt((p) => {
      const at = p.tabs.findIndex((x) => x.id === p.active) + 1
      const tabs = [...p.tabs.slice(0, at), t, ...p.tabs.slice(at)]
      return background ? { ...p, tabs, mru: [...p.mru, t.id] } : { tabs, active: t.id, mru: [t.id, ...p.mru] }
    })
    return true
  }, [onLimit])

  const close = useCallback((id) => {
    setSt((s) => {
      if (s.tabs.length < 2) return s
      const tabs = s.tabs.filter((t) => t.id !== id)
      const mru = s.mru.filter((x) => x !== id)
      return { tabs, mru, active: s.active === id ? (mru[0] || tabs[0].id) : s.active }
    })
    navs.current.delete(id)
  }, [])

  const closeOthers = useCallback((id) => {
    setSt((s) => ({ tabs: s.tabs.filter((t) => t.id === id), active: id, mru: [id] }))
  }, [])

  const duplicate = useCallback((id) => {
    const t = stRef.current.tabs.find((x) => x.id === id)
    if (t) open(pathOf(t.entries[t.index]))
  }, [open])

  const move = useCallback((id, toIndex) => {
    setSt((s) => {
      const from = s.tabs.findIndex((t) => t.id === id)
      if (from < 0 || from === toIndex) return s
      const tabs = [...s.tabs]
      const [t] = tabs.splice(from, 1)
      tabs.splice(Math.max(0, Math.min(tabs.length, toIndex)), 0, t)
      return { ...s, tabs }
    })
  }, [])

  const activeTab = st.tabs.find((t) => t.id === st.active) || st.tabs[0]
  const activeLoc = activeTab.entries[activeTab.index]

  // address bar = the visible tab's page
  useEffect(() => {
    const p = pathOf(activeLoc)
    if (p !== here()) window.history.replaceState({ nvTab: browserN.current }, '', p)
  }, [activeLoc])

  // browser / mouse Back and Forward → back / forward inside the visible tab;
  // a page that changed the address itself (history.pushState + popstate) opens that page in the visible tab
  useEffect(() => {
    const onPop = (e) => {
      const s = stRef.current
      const id = s.active
      const n = e.state?.nvTab
      if (typeof n === 'number') {
        const d = n < browserN.current ? -1 : 1
        browserN.current = n
        navigate(id, 'go', d)
        // nothing to go back to in this tab: keep the address bar on its page
        setTimeout(() => {
          const t = stRef.current.tabs.find((x) => x.id === id)
          if (t) { const p = pathOf(t.entries[t.index]); if (p !== here()) window.history.replaceState({ nvTab: browserN.current }, '', p) }
        }, 0)
        return
      }
      const t = s.tabs.find((x) => x.id === id)
      if (t && pathOf(t.entries[t.index]) !== here()) navigate(id, 'push', here())
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [navigate])

  const value = useMemo(() => ({
    tabs: st.tabs, active: st.active, mru: st.mru, activeTab, open, close, closeOthers, duplicate, activate, move,
    canGoBack: activeTab.index > 0, canGoForward: activeTab.index < activeTab.entries.length - 1, navFor, max: MAX_TABS,
  }), [st, activeTab, open, close, closeOthers, duplicate, activate, move, navFor])

  const panes = st.tabs.map((t) => (
    <TabPane key={t.id} tab={t} active={t.id === st.active} routes={routes} nav={navFor(t.id)} paneClass={paneClass} />
  ))

  return (
    <TabsCtx.Provider value={value}>
      <Router location={activeLoc} navigator={navFor(activeTab.id)}>
        {shell(panes)}
      </Router>
    </TabsCtx.Provider>
  )
}

/** One tab's page: its own router, kept mounted while hidden (visibility only — scroll positions survive). */
const TabPane = memo(function TabPane({ tab, active, routes, nav, paneClass }) {
  const loc = tab.entries[tab.index]
  const ref = useRef(null)
  const hostRef = useRef(null)
  const [host, setHost] = useState(null)
  const activeRef = useRef(active)
  activeRef.current = active
  const scroll = useRef(0)
  const focus = useRef(null)

  // hidden tabs can't be clicked or focused (and their window key handlers check activeRef)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    el.inert = !active
    if (active) {
      if (scroll.current && Math.abs(el.scrollTop - scroll.current) > 2) el.scrollTop = scroll.current
      const f = focus.current
      if (f && f.isConnected && el.contains(f)) requestAnimationFrame(() => { try { f.focus({ preventScroll: true }) } catch { /* gone */ } })
    }
  }, [active])
  useEffect(() => {
    const el = ref.current
    if (!el || !active) return undefined
    const keep = () => { scroll.current = el.scrollTop }
    const keepFocus = (e) => { if (el.contains(e.target)) focus.current = e.target }
    el.addEventListener('scroll', keep, { passive: true })
    el.addEventListener('focusin', keepFocus)
    return () => { keep(); el.removeEventListener('scroll', keep); el.removeEventListener('focusin', keepFocus) }
  }, [active])
  useLayoutEffect(() => { setHost(hostRef.current) }, [])

  const ctx = useMemo(() => ({ id: tab.id, active, activeRef, host }), [tab.id, active, host])
  return (
    <div ref={ref} data-tab-pane={tab.id} data-active={active ? '1' : '0'} aria-hidden={!active}
      className={active ? 'absolute inset-0 overflow-y-auto' : 'pointer-events-none invisible absolute inset-0 overflow-y-auto'}>
      <UNSAFE_LocationContext.Provider value={null}>
        <Router location={loc} navigator={nav}>
          <PaneCtx.Provider value={ctx}>
            <div key={loc.pathname} className={paneClass(loc.pathname)}>
              <Routes>{routes}</Routes>
            </div>
          </PaneCtx.Provider>
        </Router>
      </UNSAFE_LocationContext.Provider>
      <div ref={hostRef} data-tab-portal="" />
    </div>
  )
})

/** The tab system (open / close / switch …) — null outside the job-work app. */
export const useTabs = () => useContext(TabsCtx)
/** This page's tab: { id, active, activeRef } — window key handlers should ignore keys while activeRef.current is false. */
export const useTabPane = () => useContext(PaneCtx)
export const useTabActiveRef = () => useContext(PaneCtx).activeRef
/** Where pop-ups / full screen of this page should be portalled: inside its tab, so they hide with it. */
export const usePortalHost = () => useContext(PaneCtx).host || document.body
