import clsx from 'clsx'

/** Sign-in presence of an account, as computed by the server (/api/activity/presence). */
export const PRESENCE = {
  online: { label: 'Online', dot: 'bg-emerald-500', text: 'text-emerald-700', ring: 'bg-emerald-50 ring-emerald-600/20' },
  idle: { label: 'Idle', dot: 'bg-amber-400', text: 'text-amber-700', ring: 'bg-amber-50 ring-amber-600/20' },
  signed_out: { label: 'Signed out', dot: 'bg-rose-400', text: 'text-rose-700', ring: 'bg-rose-50 ring-rose-600/15' },
  offline: { label: 'Offline', dot: 'bg-slate-300', text: 'text-slate-600', ring: 'bg-slate-50 ring-slate-500/15' },
}

const TZ = 'Asia/Kolkata'                 // the whole app shows Indian time, whatever the computer's clock zone
const clock = (iso) => new Date(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: TZ })
const dayKey = (d) => d.toLocaleDateString('en-CA', { timeZone: TZ })
const sameDay = (iso) => dayKey(new Date(iso)) === dayKey(new Date())
export const when = (iso) => {
  if (!iso) return ''
  const d = new Date(iso)
  return sameDay(iso) ? clock(iso) : `${d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', timeZone: TZ })}, ${clock(iso)}`
}
export const ago = (iso) => {
  if (!iso) return 'never'
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return when(iso)
}

/** One line describing the status, e.g. "Signed out at 4:12 pm" / "Idle for 12 min". */
export function presenceLine(u) {
  const st = u?.status || (u?.online ? 'online' : 'offline')
  if (st === 'online') return 'Online now'
  if (st === 'idle') return `Idle since ${when(u.status_since)}`
  if (st === 'signed_out') return `Signed out ${sameDay(u.status_since) ? 'at ' : ''}${when(u.status_since)}`
  return u?.last_seen ? `Offline · last seen ${ago(u.last_seen)}` : 'Never signed in'
}

export function PresenceDot({ status, className }) {
  const p = PRESENCE[status] || PRESENCE.offline
  return (
    <span className={clsx('relative inline-flex h-2 w-2', className)}>
      {status === 'online' && <span className={clsx('absolute inset-0 animate-ping rounded-full opacity-60', p.dot)} />}
      <span className={clsx('relative h-2 w-2 rounded-full', p.dot)} />
    </span>
  )
}

export function PresenceBadge({ u, withTime = true }) {
  const st = u?.status || 'offline'
  const p = PRESENCE[st] || PRESENCE.offline
  const time = withTime && u?.status_since && (st === 'signed_out' || st === 'idle') ? when(u.status_since) : null
  return (
    <span title={presenceLine(u)} className={clsx('inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ring-1 ring-inset', p.ring, p.text)}>
      <PresenceDot status={st} />
      {p.label}
      {time && <span className="font-normal opacity-75">· {time}</span>}
    </span>
  )
}
