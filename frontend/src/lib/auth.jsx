import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { AUTH_EXPIRED, getToken, installFetchAuth, setToken } from './session'
import { play } from './sound'
import { stopSpeaking } from './speech'

installFetchAuth()

async function call(path, { method = 'GET', body } = {}) {
  const res = await fetch(`/api${path}`, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  let data = null
  try { data = await res.json() } catch { /* empty body */ }
  if (!res.ok) {
    const d = data?.detail
    const err = new Error(typeof d === 'string' ? d : res.statusText || 'Request failed')
    err.status = res.status
    throw err
  }
  return data
}

export const authApi = {
  status: () => call('/auth/status'),
  login: (username, password) => call('/auth/login', { method: 'POST', body: { username, password } }),
  logout: () => call('/auth/logout', { method: 'POST' }),
  auto: () => call('/auth/auto', { method: 'POST' }),
  me: () => call('/auth/me'),
  changePassword: (current, next) => call('/auth/change-password', { method: 'POST', body: { current, new: next } }),
  users: () => call('/users'),
  createUser: (u) => call('/users', { method: 'POST', body: u }),
  updateUser: (id, u) => call(`/users/${id}`, { method: 'PATCH', body: u }),
  deleteUser: (id) => call(`/users/${id}`, { method: 'DELETE' }),
  customers: () => call('/customers'),
  createCustomer: (c) => call('/customers', { method: 'POST', body: c }),
  updateCustomer: (code, c) => call(`/customers/${encodeURIComponent(code)}`, { method: 'PATCH', body: c }),
  deleteCustomer: (code, reason) => call(`/customers/${encodeURIComponent(code)}?reason=${encodeURIComponent(reason || '')}`, { method: 'DELETE' }),
  restoreCustomer: (code) => call(`/customers/${encodeURIComponent(code)}/restore`, { method: 'POST' }),
}

// Safe sessionStorage wrapper — embedded previews may block or partition Web Storage.
const ss = {
  get(k) { try { return window.sessionStorage.getItem(k) } catch { return null } },
  set(k, v) { try { window.sessionStorage.setItem(k, v) } catch { /* storage blocked */ } },
  del(k) { try { window.sessionStorage.removeItem(k) } catch { /* storage blocked */ } },
}

const Ctx = createContext(null)
const NO_AUTO = 'nv.noauto'

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [ready, setReady] = useState(false)
  const [expired, setExpired] = useState(false)
  const [welcome, setWelcome] = useState(null)   // set right after a successful sign-in → name splash

  // AUTO_LOGIN in the server's .env (preview / demo machines): open the app without the sign-in screen.
  // After an explicit sign-out the sign-in screen stays for this browser tab.
  const tryAuto = useCallback(async () => {
    if (ss.get(NO_AUTO)) return null
    try {
      const st = await authApi.status()
      if (!st.auto_login) return null
      const r = await authApi.auto()
      setToken(r.token)
      return r.user
    } catch { return null }
  }, [])

  // greet once per browser tab — also when the app opens already signed in (saved sign-in / AUTO_LOGIN)
  const greetOnce = useCallback((u) => {
    if (!u) return
    const key = `nv.greeted.${u.username}`
    if (ss.get(key)) return
    ss.set(key, '1')
    setWelcome({ name: u.full_name || u.username, username: u.username, role: u.role, at: Date.now() })
  }, [])

  const reload = useCallback(async () => {
    if (!getToken()) {
      const u = await tryAuto()
      setUser(u)
      setReady(true)
      greetOnce(u)
      return u
    }
    try {
      const u = await authApi.me()
      setUser(u)
      greetOnce(u)
      return u
    } catch (e) {
      if (e.status === 401) { setToken(null); setUser(null) }
      return null
    } finally { setReady(true) }
  }, [tryAuto, greetOnce])

  useEffect(() => { reload() }, [reload])

  // any request answered with 401 (session expired, password changed, account disabled) → back to sign-in
  useEffect(() => {
    const onExpired = async () => {
      if (!getToken()) return
      setToken(null)
      const u = await tryAuto()                     // preview machines sign in again quietly
      setUser(u)
      setExpired(!u)
    }
    window.addEventListener(AUTH_EXPIRED, onExpired)
    return () => window.removeEventListener(AUTH_EXPIRED, onExpired)
  }, [tryAuto])

  const login = useCallback(async (username, password) => {
    const r = await authApi.login(username, password)
    ss.del(NO_AUTO)
    setToken(r.token)
    setExpired(false)
    setUser(r.user)
    ss.set(`nv.greeted.${r.user.username}`, '1')
    setWelcome({ name: r.user.full_name || r.user.username, username: r.user.username, role: r.user.role, at: Date.now() })
    return r.user
  }, [])
  const clearWelcome = useCallback(() => setWelcome(null), [])

  const logout = useCallback(async () => {
    ss.set(NO_AUTO, '1')
    (() => { try { Object.keys(window.sessionStorage).filter((k) => k.startsWith('nv.greeted.')).forEach((k) => ss.del(k)) } catch {} })()
    stopSpeaking()
    play('logout')
    try { await authApi.logout() } catch { /* already signed out */ }
    setToken(null)
    setExpired(false)
    setUser(null)
  }, [])

  const changePassword = useCallback(async (current, next) => {
    const r = await authApi.changePassword(current, next)
    setToken(r.token)
    setUser(r.user)
    return r.user
  }, [])

  const value = useMemo(() => ({
    user, ready, expired, login, logout, reload, changePassword, welcome, clearWelcome,
    isAdmin: user?.role === 'admin',
    can: (perm) => !!user?.permissions?.includes(perm),
  }), [user, ready, expired, login, logout, reload, changePassword, welcome, clearWelcome])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const useAuth = () => useContext(Ctx)
