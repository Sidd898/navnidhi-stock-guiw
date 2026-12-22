/**
 * Browser side of the sign-in session.
 *
 * The token is kept in localStorage and sent as `Authorization: Bearer …` with every /api request.
 * `installFetchAuth()` wraps window.fetch once, so every API client (and any plain fetch('/api/…'))
 * is authenticated the same way, and an expired session anywhere signs the user out cleanly.
 * Links that the browser opens by itself (file downloads, inline mail images) use `authUrl()`.
 */
export const TOKEN_KEY = 'nv.session'
export const AUTH_EXPIRED = 'nv:auth-expired'

// Embedded previews can block or partition localStorage; the in-memory copy keeps the tab signed in regardless.
let memToken = null
const store = {
  get(k) { try { return window.localStorage.getItem(k) } catch { return null } },
  set(k, v) { try { window.localStorage.setItem(k, v) } catch { /* storage blocked */ } },
  del(k) { try { window.localStorage.removeItem(k) } catch { /* storage blocked */ } },
}

const LEGACY_KEYS = ['nv.rm.token']
LEGACY_KEYS.forEach((k) => store.del(k))

export const getToken = () => memToken ?? store.get(TOKEN_KEY)
export const setToken = (t) => {
  memToken = t || null
  if (t) store.set(TOKEN_KEY, t)
  else store.del(TOKEN_KEY)
}

const isApi = (url) => {
  if (typeof url === 'string' && url.startsWith('/api/')) return true
  try {
    const u = new URL(url, window.location.href)
    if (!u.pathname.startsWith('/api/')) return false
    return u.origin === window.location.origin || window.location.origin === 'null'
  } catch { return false }
}
const isAuthCall = (url) => /\/api\/auth\/(login|logout|status)\b/.test(url)

let installed = false
export function installFetchAuth() {
  if (installed) return
  installed = true
  const native = window.fetch.bind(window)
  window.fetch = async (input, init = {}) => {
    const url = typeof input === 'string' ? input : input?.url || ''
    if (!isApi(url)) return native(input, init)
    const headers = new Headers(init.headers || (typeof input !== 'string' ? input.headers : undefined) || {})
    const t = getToken()
    if (t) {
      if (!headers.has('Authorization')) headers.set('Authorization', `Bearer ${t}`)
      if (!headers.has('X-Auth-Token')) headers.set('X-Auth-Token', t)
    }
    const isCrossOrigin = (() => {
      try { return new URL(url, window.location.href).origin !== window.location.origin } catch { return false }
    })()
    const res = await native(input, { ...init, headers, credentials: isCrossOrigin ? 'omit' : 'same-origin' })
    if (res.status === 401 && !isAuthCall(url)) window.dispatchEvent(new CustomEvent(AUTH_EXPIRED))
    return res
  }
}

/** URL for a GET the browser performs itself (download link, <img>, <iframe>). */
export function authUrl(url) {
  const t = getToken()
  if (!t || !url) return url
  return `${url}${url.includes('?') ? '&' : '?'}access_token=${encodeURIComponent(t)}`
}
