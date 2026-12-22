import { createContext, useCallback, useContext, useMemo, useState } from 'react'
import { getToken } from './session'

/**
 * Which stock the user works on in this sign-in: the company's own Lodha stock or the job-work stock.
 *
 * Asked once after every sign-in (the choice is kept for the browser tab and tied to the sign-in token,
 * so signing out and in again asks again) and can be switched at any time from the top bar.
 */
const Ctx = createContext(null)
export const STOCKS = {
  lodha: { id: 'lodha', label: 'Lodha stock', short: 'Lodha', home: '/lodha' },
  jobwork: { id: 'jobwork', label: 'Job work stock', short: 'Job work', home: '/' },
}

const keyFor = (user) => `nv.stock.${user?.id}.${(getToken() || 'auto').slice(-16)}`
const read = (k) => { try { return sessionStorage.getItem(k) } catch { return null } }
const write = (k, v) => { try { if (v) sessionStorage.setItem(k, v); else sessionStorage.removeItem(k) } catch { /* blocked */ } }

export function StockModeProvider({ user, children }) {
  const key = keyFor(user)
  const [mode, setModeState] = useState(() => {
    const saved = read(key)
    if (saved && STOCKS[saved]) return saved
    if (window.location.pathname.startsWith('/lodha')) return 'lodha'   // a shared Lodha link opens Lodha directly
    return null
  })

  const choose = useCallback((m, path) => {
    if (m && !STOCKS[m]) return
    write(key, m)
    if (m && path) window.history.replaceState(null, '', path)
    else if (m) {
      const p = window.location.pathname
      const inLodha = p.startsWith('/lodha')
      if (m === 'lodha' && !inLodha) window.history.replaceState(null, '', '/lodha')
      if (m === 'jobwork' && inLodha) window.history.replaceState(null, '', '/')
    }
    setModeState(m)
    window.scrollTo?.(0, 0)
  }, [key])

  const value = useMemo(() => ({ mode, stock: mode ? STOCKS[mode] : null, choose, openChooser: () => choose(null) }), [mode, choose])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const useStockMode = () => useContext(Ctx) || { mode: null, stock: null, choose: () => {}, openChooser: () => {} }
