/**
 * Admin only: live sign-in / sign-out notifications.
 *
 * Polls /api/activity/live every few seconds while the tab is visible and shows a toast for every other user who signs
 * in or out. It also fires PRESENCE_EVENT so open admin pages (Team activity, Users) refresh their status at once.
 */
import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from './api'
import { useToast } from '../components/Toast'

export const PRESENCE_EVENT = 'nv:presence-changed'
const POLL_MS = 8000

const clock = (iso) => new Date(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: 'Asia/Kolkata' })
const roleLabel = (r) => (r === 'admin' ? 'Admin' : 'User')

export function useAccessToasts(enabled, selfId) {
  const toast = useToast()
  const navigate = useNavigate()
  const last = useRef(-1)
  const toastRef = useRef(toast)
  toastRef.current = toast

  useEffect(() => {
    if (!enabled) return undefined
    let stop = false
    let busy = false
    const open = { label: 'Open Team activity', onClick: () => navigate('/admin/activity') }
    const tick = async () => {
      if (busy || stop || document.hidden) return
      busy = true
      try {
        const r = await api.activityLive(last.current)
        if (stop) return
        const first = last.current < 0
        last.current = r.latest_id ?? last.current
        if (first) return
        // AI key alerts: nearly used up · switched to the next key · resting · removed · back
        ;(r.ai || []).slice(-3).forEach((a) => {
          const kind = { warning: 'warning', switch: 'warning', error: 'error', removed: 'error' }[a.level] || 'info'
          const t = toastRef.current[kind] || toastRef.current.info
          t(a.title, a.text, { duration: kind === 'info' ? 7000 : 15000, action: { label: 'Open AI brain', onClick: () => navigate('/assistant/brain') } })
          window.dispatchEvent(new CustomEvent('nv:ai-keys-changed', { detail: a }))
        })
        if (!r.events?.length) return
        const events = r.events.filter((e) => e.user_id !== selfId)
        if (!events.length) return
        window.dispatchEvent(new CustomEvent(PRESENCE_EVENT, { detail: events }))
        const show = events.slice(-3)
        if (events.length > show.length) {
          toastRef.current.info(`${events.length - show.length} more sign-in changes`, 'See Team activity for the full list.', { action: open })
        }
        show.forEach((e) => {
          const who = e.full_name || e.username
          const meta = `${roleLabel(e.role)} · ${clock(e.at)}${e.automatic ? ' · automatic sign-in' : ''}`
          if (e.action === 'login') toastRef.current.success(`${who} signed in`, meta, { duration: 6000, action: open })
          else toastRef.current.info(`${who} signed out`, meta, { duration: 6000, action: open })
        })
      } catch { /* offline for a moment — try again on the next tick */ } finally { busy = false }
    }
    tick()
    const t = setInterval(tick, POLL_MS)
    const onVis = () => { if (!document.hidden) tick() }
    document.addEventListener('visibilitychange', onVis)
    return () => { stop = true; clearInterval(t); document.removeEventListener('visibilitychange', onVis) }
  }, [enabled, selfId, navigate])
}
