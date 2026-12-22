/**
 * The signed-in user's day work session (private files, entries and edits for one day).
 *
 * Everything the app shows comes from the active session, so the data context is re-created
 * (keyed by session id) whenever the user starts a fresh session or copies an earlier one.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { authUrl } from './session'

async function call(path, { method = 'GET', body } = {}) {
  const res = await fetch(`/api${path}`, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  let data = null
  try { data = await res.json() } catch { /* empty */ }
  if (!res.ok) {
    const d = data?.detail
    const err = new Error(typeof d === 'string' ? d : d?.message || res.statusText || 'Request failed')
    err.status = res.status
    err.data = data
    throw err
  }
  return data
}

export const sessionApi = {
  current: () => call('/session'),
  startFresh: () => call('/session/new', { method: 'POST' }),
  copy: (sourceId) => call('/session/copy', { method: 'POST', body: sourceId ? { source_id: sourceId } : {} }),
  list: (everyone) => call(`/sessions${everyone ? '?everyone=true' : ''}`),
  remove: (sid) => call(`/sessions/${encodeURIComponent(sid)}`, { method: 'DELETE' }),
  zipUrl: () => authUrl('/api/session/download'),
  fileUrl: (code) => authUrl(`/api/session/files/${encodeURIComponent(code)}/download`),
  sessionZipUrl: (sid) => authUrl(`/api/sessions/${encodeURIComponent(sid)}/download`),
}

export const SESSION_EVENT = 'nv:session-changed'
/** Ask the session banner to re-read the session (after uploads, entries, edits …). */
export const pingSession = () => window.dispatchEvent(new CustomEvent(SESSION_EVENT))

const Ctx = createContext(null)

export function WorkSessionProvider({ children }) {
  const [session, setSession] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [endDay, setEndDay] = useState(false)

  const reload = useCallback(async () => {
    // a 401 here means the sign-in is being renewed (expired / stale token) — give it a moment and retry
    for (let attempt = 0; ; attempt += 1) {
      try {
        const s = await sessionApi.current()
        setSession(s)
        setError(null)
        return s
      } catch (e) {
        if (e.status === 401 && attempt < 3) {
          await new Promise((r) => setTimeout(r, 700 * (attempt + 1)))
          continue
        }
        setError(e.message)
        return null
      }
    }
  }, [])

  useEffect(() => { reload() }, [reload])
  useEffect(() => {
    const h = () => reload()
    window.addEventListener(SESSION_EVENT, h)
    const t = setInterval(h, 120000)
    return () => { window.removeEventListener(SESSION_EVENT, h); clearInterval(t) }
  }, [reload])

  const run = useCallback(async (fn) => {
    setBusy(true)
    try {
      const s = await fn()
      setSession(s)
      return s
    } finally { setBusy(false) }
  }, [])

  const value = useMemo(() => ({
    session, error, busy, reload,
    startFresh: () => run(sessionApi.startFresh),
    copyFrom: (sid) => run(() => sessionApi.copy(sid)),
    endDay, openEndDay: () => setEndDay(true), closeEndDay: () => setEndDay(false),
  }), [session, error, busy, reload, run, endDay])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const useWorkSession = () => useContext(Ctx)

export const sessionDay = (iso) => {
  if (!iso) return ''
  const d = new Date(`${iso}T00:00:00`)
  return d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
}
export const sessionWeekday = (iso) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString('en-GB', { weekday: 'long' }) : '')

/** "3 RM entries · 2 work orders …" */
export function statsLine(st) {
  if (!st) return ''
  const parts = []
  const add = (n, one, many) => { if (n) parts.push(`${n} ${n === 1 ? one : many}`) }
  add(st.files, 'file', 'files')
  add(st.rm_entries, 'RM entry', 'RM entries')
  add(st.work_orders, 'work order', 'work orders')
  add(st.fg_entries, 'FG entry', 'FG entries')
  add(st.dispatches, 'dispatch', 'dispatches')
  add(st.sheet_edits, 'cell edit', 'cell edits')
  return parts.join(' · ') || 'empty'
}
