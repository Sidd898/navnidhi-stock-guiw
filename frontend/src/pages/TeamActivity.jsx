import clsx from 'clsx'
import { Activity, CalendarDays, ChevronLeft, ChevronRight, Clock3, Download, Eye, LogIn, LogOut, MousePointerClick, RefreshCcw, Timer, Users } from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Avatar, RoleBadge } from '../components/auth/Account'
import { AnimatedNumber, Badge, Button, Card, EmptyState, PageHeader, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { CAT, Row } from './History'
import { PRESENCE, PresenceBadge, presenceLine } from '../components/auth/Presence'
import { PRESENCE_EVENT } from '../lib/accessFeed'

const RANK = { online: 0, idle: 1, signed_out: 2, offline: 3 }

const TZ = 'Asia/Kolkata'
const todayKey = () => new Date().toLocaleDateString('en-CA', { timeZone: TZ })
const shiftDay = (key, n) => new Date(new Date(`${key}T12:00:00+05:30`).getTime() + n * 864e5).toLocaleDateString('en-CA', { timeZone: TZ })
const hm = (iso) => (iso ? new Date(iso).toLocaleTimeString('en-IN', { timeZone: TZ, hour: '2-digit', minute: '2-digit', hour12: true }).toUpperCase() : '—')
const dur = (m) => (!m ? '0 m' : m < 60 ? `${m} m` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} m`)
const niceDay = (key) => new Date(`${key}T12:00:00+05:30`).toLocaleDateString('en-IN', { timeZone: TZ, weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
const ago = (iso) => {
  if (!iso) return 'never'
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 90) return 'just now'
  if (s < 3600) return `${Math.round(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  const d = Math.floor(s / 86400)
  return d === 1 ? 'yesterday' : `${d} days ago`
}
const minutesOfDay = (iso) => {
  const t = new Date(iso).toLocaleTimeString('en-GB', { timeZone: TZ, hour12: false }).split(':')
  return Number(t[0]) * 60 + Number(t[1])
}

function Stat({ label, value, icon: Icon, tone, sub, format }) {
  return (
    <Card className="flex items-center gap-3.5 p-4">
      <span className={clsx('flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ring-1 ring-inset', tone)}><Icon size={18} /></span>
      <div className="min-w-0">
        <div className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">{label}</div>
        <div className="text-xl font-semibold text-slate-900 tabular-nums">{format ? format(value) : <AnimatedNumber value={value || 0} decimals={0} />}</div>
        {sub && <div className="truncate text-[11px] text-slate-400">{sub}</div>}
      </div>
    </Card>
  )
}

/** 24 cells, one per hour: colour = share of the hour with keyboard / mouse use. */
function HourStrip({ hours, compact }) {
  return (
    <div className={clsx('grid grid-cols-24 gap-[2px]', compact ? 'h-2.5' : 'h-4')} style={{ gridTemplateColumns: 'repeat(24, minmax(0, 1fr))' }}>
      {hours.map((h, i) => {
        const a = h.active / 60
        const bg = h.active ? `rgba(29,79,136,${0.25 + a * 0.75})` : h.online ? 'rgba(148,163,184,.35)' : 'rgba(241,245,249,1)'
        return <span key={i} className="rounded-[2px]" style={{ background: bg }} title={`${String(i).padStart(2, '0')}:00 – ${String(i + 1).padStart(2, '0')}:00 · active ${h.active} m · open ${h.online} m`} />
      })}
    </div>
  )
}

function WeekBars({ week, selectedDay }) {
  const max = Math.max(60, ...week.map((d) => d.online))
  return (
    <div className="flex h-8 items-end gap-[3px]">
      {week.map((d) => (
        <div key={d.day} className="relative flex h-full w-2.5 items-end" title={`${new Date(`${d.day}T12:00:00+05:30`).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' })} · active ${dur(d.active)} · open ${dur(d.online)}`}>
          <span className="absolute bottom-0 w-full rounded-sm bg-slate-200" style={{ height: `${Math.max(d.online ? 8 : 4, (d.online / max) * 100)}%` }} />
          <span className={clsx('absolute bottom-0 w-full rounded-sm', d.day === selectedDay ? 'bg-brand-700' : 'bg-brand-400')} style={{ height: `${(d.active / max) * 100}%` }} />
        </div>
      ))}
    </div>
  )
}

function UserCard({ u, selected, onClick, day }) {
  return (
    <button type="button" onClick={onClick}
      className={clsx('w-full rounded-xl p-3.5 text-left transition', selected ? 'bg-white shadow-sm ring-2 ring-brand-600' : 'bg-white ring-1 ring-slate-200 hover:ring-slate-300')}>
      <div className="flex items-center gap-3">
        <span className="relative">
          <Avatar user={u} size="h-9 w-9 text-xs" />
          <span className={clsx('absolute -right-0.5 -bottom-0.5 h-3 w-3 rounded-full ring-2 ring-white', (PRESENCE[u.status] || PRESENCE.offline).dot)} title={presenceLine(u)} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-sm font-semibold text-slate-900">{u.full_name || u.username}</span>
            <RoleBadge role={u.role} />
          </div>
          <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-[11.5px] text-slate-500"><PresenceBadge u={u} />{u.status === 'offline' && <span className="truncate">seen {ago(u.last_seen)}</span>}{!u.enabled && <span>· disabled</span>}</div>
        </div>
        <div className="text-right">
          <div className="text-[15px] font-semibold text-slate-900 tabular-nums">{dur(u.active_min)}</div>
          <div className="text-[10.5px] text-slate-400">active</div>
        </div>
      </div>
      <div className="mt-3"><HourStrip hours={u.hours} compact /></div>
      <div className="mt-2.5 flex items-end justify-between gap-3">
        <div className="space-y-0.5 text-[11.5px] text-slate-500">
          <div><span className="text-slate-400">In</span> {hm(u.first_at)} <span className="text-slate-300">·</span> <span className="text-slate-400">Out</span> {hm(u.last_at)}</div>
          <div>{u.events.actions} actions · open {dur(u.online_min)}</div>
        </div>
        <WeekBars week={u.week} selectedDay={day} />
      </div>
    </button>
  )
}

/** Day line 00:00–24:00 with the work spans; the darker part of a span is its active share. */
function DayLine({ u }) {
  const ticks = [0, 3, 6, 9, 12, 15, 18, 21, 24]
  return (
    <div>
      <div className="relative h-9 rounded-lg bg-slate-50 ring-1 ring-slate-200">
        {ticks.slice(1, -1).map((h) => <span key={h} className="absolute inset-y-0 w-px bg-slate-200" style={{ left: `${(h / 24) * 100}%` }} />)}
        {u.spans.map((s) => {
          const a = minutesOfDay(s.start)
          const b = Math.max(a + 1, minutesOfDay(s.end) || 1440)
          return (
            <span key={s.start} className="absolute inset-y-1.5 overflow-hidden rounded-md bg-brand-200 ring-1 ring-brand-400/40"
              style={{ left: `${(a / 1440) * 100}%`, width: `max(3px, ${((b - a) / 1440) * 100}%)` }}
              title={`${hm(s.start)} – ${hm(s.end)} · active ${dur(s.active)} of ${dur(s.online)}`}>
              <span className="absolute inset-y-0 left-0 bg-brand-700" style={{ width: `${(s.active / Math.max(1, s.online)) * 100}%` }} />
            </span>
          )
        })}
        {u.logins.map((l) => (
          <span key={l.at + l.action} className={clsx('absolute -top-1 h-11 w-[2px] rounded', l.action === 'login' ? 'bg-emerald-500' : 'bg-rose-400')}
            style={{ left: `${(minutesOfDay(l.at) / 1440) * 100}%` }} title={`${l.action === 'login' ? 'Signed in' : 'Signed out'} ${hm(l.at)}`} />
        ))}
      </div>
      <div className="relative mt-1 h-4 text-[10px] text-slate-400">
        {ticks.map((h) => <span key={h} className="absolute -translate-x-1/2" style={{ left: `${(h / 24) * 100}%` }}>{h === 24 ? '24' : String(h).padStart(2, '0')}</span>)}
      </div>
    </div>
  )
}

function Detail({ u, day }) {
  const [views, setViews] = useState(false)
  const [log, setLog] = useState(null)
  const [openId, setOpenId] = useState(null)
  const [limit, setLimit] = useState(150)
  useEffect(() => {
    const ctl = new AbortController()
    setLog(null)
    api.activity({ day, user: u.username, views, limit }, ctl.signal).then(setLog).catch(() => {})
    return () => ctl.abort()
  }, [u.username, day, views, limit, u.events.total])
  const cats = Object.entries(u.events.categories).filter(([c]) => c !== 'view').sort((a, b) => b[1] - a[1])
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-5 py-4">
        <Avatar user={u} size="h-11 w-11 text-sm" />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2"><span className="text-[17px] font-semibold text-slate-900">{u.full_name || u.username}</span><RoleBadge role={u.role} /></div>
          <div className="text-xs text-slate-500">@{u.username} · last sign-in {u.last_login ? `${new Date(u.last_login).toLocaleDateString('en-IN', { timeZone: TZ, day: 'numeric', month: 'short' })} ${hm(u.last_login)}` : 'never'}</div>
        </div>
        <Button as="a" size="sm" variant="secondary" href={api.activityExportUrl({ day, user: u.username, views: true, range: 'all' })}><Download size={14} /> Day log (CSV)</Button>
      </div>
      <div className="grid grid-cols-2 gap-px bg-slate-100 sm:grid-cols-4">
        {[['Active time', dur(u.active_min), 'keyboard / mouse use'], ['App open', dur(u.online_min), `${u.spans.length} work span${u.spans.length === 1 ? '' : 's'}`],
          ['First / last', `${hm(u.first_at)} – ${hm(u.last_at)}`, 'seen in the app'], ['Actions', String(u.events.actions), `${u.events.views} pages opened`]].map(([l, v, s]) => (
          <div key={l} className="bg-white px-5 py-3">
            <div className="text-[10.5px] font-semibold tracking-wider text-slate-400 uppercase">{l}</div>
            <div className="mt-0.5 text-[14px] leading-snug font-semibold text-slate-900 tabular-nums">{v}</div>
            <div className="text-[11px] text-slate-400">{s}</div>
          </div>
        ))}
      </div>
      <div className="space-y-4 px-5 py-4">
        <div>
          <div className="mb-2 flex items-center justify-between text-[11px] text-slate-500">
            <span className="font-semibold tracking-wider text-slate-400 uppercase">Day line</span>
            <span className="flex items-center gap-3">
              <span className="flex items-center gap-1"><span className="h-2 w-3 rounded-sm bg-brand-700" /> active</span>
              <span className="flex items-center gap-1"><span className="h-2 w-3 rounded-sm bg-brand-200" /> open, idle</span>
              <span className="flex items-center gap-1"><span className="h-3 w-[2px] bg-emerald-500" /> sign-in</span>
              <span className="flex items-center gap-1"><span className="h-3 w-[2px] bg-rose-400" /> sign-out</span>
            </span>
          </div>
          <DayLine u={u} />
        </div>
        {u.spans.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {u.spans.map((s) => (
              <span key={s.start} className="inline-flex items-center gap-1.5 rounded-lg bg-slate-50 px-2 py-1 text-[11.5px] text-slate-600 ring-1 ring-slate-200">
                <Clock3 size={12} className="text-slate-400" />{hm(s.start)} – {hm(s.end)} <span className="text-slate-400">· {dur(s.active)} active</span>
              </span>
            ))}
          </div>
        )}
        {cats.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {cats.map(([c, n]) => {
              const k = CAT[c] || CAT.system
              const Icon = k.icon
              return <span key={c} className={clsx('inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11.5px] font-medium ring-1 ring-inset', k.tone)}><Icon size={12} />{k.label}<span className="opacity-70">{n}</span></span>
            })}
          </div>
        )}
      </div>
      <div className="border-t border-slate-100 bg-slate-50/60 px-3 py-3">
        <div className="mb-2 flex items-center justify-between px-2">
          <div className="text-[11px] font-semibold tracking-wider text-slate-400 uppercase">What {u.full_name?.split(' ')[0] || u.username} did · {log ? log.total : '…'} events</div>
          <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-600 select-none">
            <input type="checkbox" checked={views} onChange={(e) => setViews(e.target.checked)} className="accent-brand-700" /> <Eye size={13} /> Include pages opened
          </label>
        </div>
        {!log ? <div className="py-8"><Spinner label="Loading the day log…" /></div>
          : !log.items.length ? <div className="px-2 py-8 text-center text-sm text-slate-500">No activity recorded on this day.</div>
            : (
              <ul className="space-y-0.5">
                {log.items.map((it) => <Row key={it.id} item={it} open={openId === it.id} onToggle={() => setOpenId((x) => (x === it.id ? null : it.id))} />)}
              </ul>
            )}
        {log?.more && <div className="pt-2 text-center"><Button size="sm" variant="secondary" onClick={() => setLimit((l) => Math.min(500, l + 200))} disabled={limit >= 500}>Show more</Button>{limit >= 500 && <div className="mt-1 text-[11px] text-slate-400">Use “Day log (CSV)” for the complete list.</div>}</div>}
      </div>
    </Card>
  )
}

export default function TeamActivity() {
  const [day, setDay] = useState(todayKey())
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [sel, setSel] = useState(null)
  const [busy, setBusy] = useState(false)
  const isToday = day === todayKey()

  const load = useCallback(() => {
    setBusy(true)
    return api.presence(day, 7).then((r) => { setData(r); setError(null) }).catch((e) => setError(e.message)).finally(() => setBusy(false))
  }, [day])
  useEffect(() => { setData(null); load() }, [load])
  useEffect(() => {
    if (!isToday) return undefined
    const t = setInterval(() => { if (!document.hidden) load() }, 20000)
    return () => clearInterval(t)
  }, [isToday, load])
  useEffect(() => {                     // someone signed in / out (admin live feed) → status at once
    const h = () => load()
    window.addEventListener(PRESENCE_EVENT, h)
    return () => window.removeEventListener(PRESENCE_EVENT, h)
  }, [load])

  const users = useMemo(() => {
    const list = data?.users || []
    return [...list].sort((a, b) => ((RANK[a.status] ?? 3) - (RANK[b.status] ?? 3)) || (b.active_min - a.active_min) || (b.events.actions - a.events.actions) || a.username.localeCompare(b.username))
  }, [data])
  useEffect(() => {
    if (users.length && !users.some((u) => u.username === sel)) setSel((users.find((u) => u.online_min || u.events.total) || users[0]).username)
  }, [users, sel])
  const cur = users.find((u) => u.username === sel)

  return (
    <div>
      <PageHeader eyebrow="Administration" title="Team activity"
        subtitle="Active time and a full day log for every account. Active time counts the minutes with keyboard or mouse use while the app is open."
        actions={(
          <>
            <div className="flex items-center rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
              <button onClick={() => setDay((d) => shiftDay(d, -1))} className="rounded-l-lg px-2 py-2 text-slate-500 hover:bg-slate-50 hover:text-slate-800" aria-label="Previous day"><ChevronLeft size={16} /></button>
              <label className="flex items-center gap-1.5 border-x border-slate-200 px-2.5 text-sm text-slate-700">
                <CalendarDays size={14} className="text-slate-400" />
                <input type="date" value={day} max={todayKey()} onChange={(e) => e.target.value && setDay(e.target.value)} className="h-9 bg-transparent text-sm outline-none" />
              </label>
              <button onClick={() => setDay((d) => shiftDay(d, 1))} disabled={isToday} className="rounded-r-lg px-2 py-2 text-slate-500 hover:bg-slate-50 hover:text-slate-800 disabled:opacity-30 disabled:hover:bg-transparent" aria-label="Next day"><ChevronRight size={16} /></button>
            </div>
            {!isToday && <Button variant="secondary" onClick={() => setDay(todayKey())}>Today</Button>}
            <Button variant="secondary" onClick={load} disabled={busy}><RefreshCcw size={15} className={busy ? 'animate-spin' : ''} /> Refresh</Button>
            <Link to="/history"><Button variant="ghost"><Activity size={15} /> Full history</Button></Link>
          </>
        )} />

      {error && <Card className="mb-4 border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</Card>}
      {!data ? <Spinner label="Reading activity…" /> : (
        <>
          <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Online now" value={data.summary.online_now} icon={Users} tone="bg-emerald-50 text-emerald-700 ring-emerald-200" sub={data.summary.idle_now ? `${data.summary.idle_now} of them idle` : 'signed in, app open'} />
            <Stat label={isToday ? 'Worked today' : 'Worked that day'} value={data.summary.worked} icon={LogIn} tone="bg-sky-50 text-sky-700 ring-sky-200" sub={`of ${users.length} accounts`} />
            <Stat label="Active time" value={data.summary.active_min} format={dur} icon={Timer} tone="bg-brand-50 text-brand-700 ring-brand-200" sub="all accounts together" />
            <Stat label="Actions" value={data.summary.actions} icon={MousePointerClick} tone="bg-violet-50 text-violet-700 ring-violet-200" sub="entries, uploads, edits, downloads …" />
          </div>
          <div className="mb-3 flex items-center gap-2 text-sm text-slate-600"><CalendarDays size={15} className="text-slate-400" />{niceDay(day)}{isToday && <Badge tone="ok" dot>Live</Badge>}</div>
          {!users.length ? <EmptyState icon={Users} title="No accounts" message="Create users on the Users page." /> : (
            <div className="grid items-start gap-5 xl:grid-cols-[360px_minmax(0,1fr)]">
              <div className="space-y-2.5 xl:sticky xl:top-20">
                {users.map((u) => <UserCard key={u.id} u={u} day={day} selected={u.username === sel} onClick={() => setSel(u.username)} />)}
                <div className="flex items-center gap-3 px-1 pt-1 text-[10.5px] text-slate-400">
                  <span className="flex items-center gap-1"><span className="h-2 w-3 rounded-sm" style={{ background: 'rgba(29,79,136,.9)' }} /> active hour</span>
                  <span className="flex items-center gap-1"><span className="h-2 w-3 rounded-sm" style={{ background: 'rgba(148,163,184,.35)' }} /> open, idle</span>
                  <span className="flex items-center gap-1"><span className="h-2 w-2.5 rounded-sm bg-brand-400" /> last 7 days</span>
                </div>
              </div>
              {cur && <Detail key={cur.username + day} u={cur} day={day} />}
            </div>
          )}
          <p className="mt-6 flex items-center gap-1.5 text-[11.5px] text-slate-400"><LogOut size={12} /> A break longer than {data.gap_min} minutes ends a work span. Presence data is kept for about 13 months.</p>
        </>
      )}
    </div>
  )
}
