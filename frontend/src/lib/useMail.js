/** Mailbox status shared by the Email pages and the sidebar badge. */
import { useCallback, useEffect, useRef, useState } from 'react'
import { mailApi } from './mail'

export const MAIL_EVENT = 'nv-mail-changed'
export const notifyMailChanged = () => window.dispatchEvent(new Event(MAIL_EVENT))

export function useMailStatus(pollMs = 30000) {
  const [status, setStatus] = useState(null)
  const [error, setError] = useState(null)
  const [syncing, setSyncing] = useState(false)
  const [tick, setTick] = useState(0) // bumps when new mail arrived (list should reload)
  const lastOk = useRef(null)
  const refresh = useCallback(() => mailApi.status().then((s) => {
    setStatus(s); setError(null)
    const ok = s.sync?.last_ok
    if (ok && lastOk.current && ok !== lastOk.current && s.sync?.last_new) setTick((t) => t + 1)
    lastOk.current = ok
    return s
  }).catch((e) => setError(e.message)), [])
  useEffect(() => {
    refresh()
    const t = setInterval(refresh, pollMs)
    window.addEventListener(MAIL_EVENT, refresh)
    return () => { clearInterval(t); window.removeEventListener(MAIL_EVENT, refresh) }
  }, [refresh, pollMs])
  const sync = useCallback(async () => {
    setSyncing(true)
    try {
      const r = await mailApi.sync()
      await refresh()
      setTick((t) => t + 1)
      notifyMailChanged()
      return r
    } finally { setSyncing(false) }
  }, [refresh])
  return { status, error, refresh, sync, syncing: syncing || !!status?.sync?.running, tick }
}

export function ago(iso) {
  if (!iso) return 'never'
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return `${Math.floor(s / 86400)} d ago`
}
