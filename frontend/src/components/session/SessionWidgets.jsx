import clsx from 'clsx'
import {
  ArrowRight, CalendarCheck2, CalendarClock, Check, ChevronDown, Copy, Download, FileSpreadsheet, FolderClock, History as HistoryIcon,
  LogOut, PenLine, RotateCcw, Sparkles, Sunrise,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../lib/auth'
import { sessionApi, sessionDay, sessionWeekday, statsLine, useWorkSession } from '../../lib/worksession'
import { Modal } from '../rm/fields'
import { useToast } from '../Toast'
import { Button } from '../ui'

const isYesterday = (day, today) => !!day && !!today && (new Date(`${today}T00:00:00`) - new Date(`${day}T00:00:00`)) === 86400000
const kb = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`)
const hhmm = (iso) => (iso ? new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) : '')

function triggerDownload(url) {
  const a = document.createElement('a')
  a.href = url
  a.rel = 'noopener'
  document.body.appendChild(a)
  a.click()
  a.remove()
}

/** Header chip: which day session is active, plus the session menu. */
export function SessionChip() {
  const { session, openEndDay } = useWorkSession()
  const [open, setOpen] = useState(false)
  const [newOpen, setNewOpen] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [open])
  if (!session) return null
  const old = !session.is_today
  const changed = session.files_today?.filter((f) => f.writes > 0).length || 0
  return (
    <div ref={ref} className="relative">
      <button onClick={() => setOpen((o) => !o)} title="Today's work session"
        className={clsx('flex h-9 items-center gap-2 rounded-lg px-2.5 text-sm whitespace-nowrap ring-1 transition ring-inset',
          old ? 'bg-amber-50 text-amber-800 ring-amber-200 hover:bg-amber-100' : 'bg-white text-slate-700 shadow-sm ring-slate-200 hover:bg-slate-50')}>
        {old ? <CalendarClock size={15} className="text-amber-600" /> : <CalendarCheck2 size={15} className="text-emerald-600" />}
        <span className="hdr-label text-slate-500">Session</span>
        <span className="font-semibold">{sessionDay(session.day)}</span>
        {changed > 0 && <span className="rounded-full bg-sky-100 px-1.5 text-[10.5px] font-semibold text-sky-700 max-sm:hidden" title="Workbooks changed today">{changed}</span>}
        <ChevronDown size={14} className="text-slate-400" />
      </button>
      {open && (
        <div className="animate-pop absolute right-0 z-50 mt-2 w-80 overflow-hidden rounded-xl bg-white shadow-xl ring-1 ring-black/5" style={{ animationDuration: '.18s' }}>
          <div className={clsx('border-b px-4 py-3', old ? 'border-amber-100 bg-amber-50/60' : 'border-slate-100')}>
            <div className="flex items-center gap-2 text-[10.5px] font-semibold tracking-wider text-slate-400 uppercase">
              Work session {old ? <span className="rounded bg-amber-200/70 px-1 text-amber-800">earlier day</span> : <span className="rounded bg-emerald-100 px-1 text-emerald-700">today</span>}
            </div>
            <div className="mt-0.5 text-sm font-semibold text-slate-900">{sessionWeekday(session.day)}, {sessionDay(session.day)}</div>
            <div className="mt-0.5 text-xs text-slate-500">
              {session.origin === 'copy' ? <>Continued from {session.note?.replace(/^Copied from the session of /, '')}</> : session.origin === 'import' ? 'Data from before sessions' : 'Started fresh'}
              {' · since '}{hhmm(session.created_at)}
            </div>
            <div className="mt-1.5 text-xs text-slate-600">{statsLine(session.stats)}</div>
          </div>
          <div className="p-1.5 text-sm">
            <a href={sessionApi.zipUrl()} onClick={() => setOpen(false)} className={clsx('flex items-center gap-2.5 rounded-lg px-3 py-2 text-slate-700 hover:bg-slate-50', !session.files_today?.length && 'pointer-events-none opacity-40')}>
              <Download size={15} className="text-slate-400" /> Download all updated files
            </a>
            <button onClick={() => { setOpen(false); setNewOpen(true) }} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-slate-700 hover:bg-slate-50">
              <Sunrise size={15} className="text-slate-400" /> {old ? "Start today's session" : 'New session…'}
            </button>
            <Link to="/sessions" onClick={() => setOpen(false)} className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-slate-700 hover:bg-slate-50">
              <FolderClock size={15} className="text-slate-400" /> My sessions
            </Link>
            <Link to="/sheets" onClick={() => setOpen(false)} className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-slate-700 hover:bg-slate-50">
              <PenLine size={15} className="text-slate-400" /> Edit workbooks
            </Link>
            <div className="my-1 h-px bg-slate-100" />
            <button onClick={() => { setOpen(false); openEndDay() }} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left font-medium text-brand-700 hover:bg-brand-50">
              <LogOut size={15} /> End day — download &amp; sign out
            </button>
          </div>
        </div>
      )}
      <NewSessionModal open={newOpen} onClose={() => setNewOpen(false)} />
    </div>
  )
}

function SourceCard({ s, selected, onClick, label }) {
  return (
    <button type="button" onClick={onClick}
      className={clsx('flex w-full items-start gap-3 rounded-xl border p-3 text-left transition',
        selected ? 'border-brand-400 bg-brand-50/60 ring-2 ring-brand-200' : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50')}>
      <div className={clsx('mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border', selected ? 'border-brand-600 bg-brand-600 text-white' : 'border-slate-300')}>
        {selected && <Check size={12} />}
      </div>
      <div className="min-w-0">
        <div className="text-sm font-semibold text-slate-900">{label || `${sessionWeekday(s.day)}, ${sessionDay(s.day)}`}{s.username && label === undefined ? '' : ''}</div>
        <div className="mt-0.5 text-xs text-slate-500">{statsLine(s.stats)}{s.stats?.snapshot ? ` · stock files of ${sessionDay(s.stats.snapshot)}` : ''}</div>
      </div>
    </button>
  )
}

/** Choose how the day starts: continue from an earlier session or start empty. */
function StartChoice({ session, onDone, allowStay }) {
  const { copyFrom, startFresh, busy } = useWorkSession()
  const { user } = useAuth()
  const toast = useToast()
  const srcs = session.copy_sources || []
  const own = srcs.filter((s) => s.user_id === user.id)
  const others = srcs.filter((s) => s.user_id !== user.id)
  const [pick, setPick] = useState(own[0]?.id || 'fresh')
  const go = async () => {
    try {
      if (pick === 'stay') { onDone(); return }
      if (pick === 'fresh') {
        await startFresh()
        toast.success('Fresh session started', 'Upload today’s stock files to begin.')
      } else {
        const s = await copyFrom(pick)
        toast.success('Previous session copied', `${statsLine(s.stats)} — you can continue where you left off.`)
      }
      onDone(true)
    } catch (e) { toast.error('Could not start the session', e.message) }
  }
  return (
    <div className="space-y-4">
      {own.length > 0 && (
        <div>
          <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold tracking-wider text-slate-400 uppercase"><Copy size={12} /> Copy a previous session</div>
          <div className="space-y-2">
            {own.slice(0, 3).map((s, i) => (
              <SourceCard key={s.id} s={s} selected={pick === s.id} onClick={() => setPick(s.id)}
                label={`${i === 0 ? (isYesterday(s.day, session.today) ? 'Yesterday’s work · ' : 'Last session · ') : ''}${sessionWeekday(s.day)}, ${sessionDay(s.day)}`} />
            ))}
          </div>
          <p className="mt-1.5 text-[11.5px] text-slate-500">All uploaded files, RM / processing / FG / dispatch entries and sheet edits are copied into today’s session.</p>
        </div>
      )}
      {others.length > 0 && (
        <details className="group">
          <summary className="cursor-pointer text-xs font-medium text-brand-700">Copy another user’s session ({others.length})</summary>
          <div className="mt-2 space-y-2">
            {others.slice(0, 8).map((s) => (
              <SourceCard key={s.id} s={s} selected={pick === s.id} onClick={() => setPick(s.id)} label={`${s.full_name || s.username} · ${sessionDay(s.day)}`} />
            ))}
          </div>
        </details>
      )}
      <div>
        <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold tracking-wider text-slate-400 uppercase"><Sparkles size={12} /> Or</div>
        <button type="button" onClick={() => setPick('fresh')}
          className={clsx('flex w-full items-start gap-3 rounded-xl border p-3 text-left transition', pick === 'fresh' ? 'border-brand-400 bg-brand-50/60 ring-2 ring-brand-200' : 'border-slate-200 hover:bg-slate-50')}>
          <div className={clsx('mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border', pick === 'fresh' ? 'border-brand-600 bg-brand-600 text-white' : 'border-slate-300')}>{pick === 'fresh' && <Check size={12} />}</div>
          <div><div className="text-sm font-semibold text-slate-900">Start completely fresh</div><div className="mt-0.5 text-xs text-slate-500">An empty session — upload today’s stock files and processing file.</div></div>
        </button>
        {allowStay && (
          <button type="button" onClick={() => setPick('stay')}
            className={clsx('mt-2 flex w-full items-start gap-3 rounded-xl border p-3 text-left transition', pick === 'stay' ? 'border-brand-400 bg-brand-50/60 ring-2 ring-brand-200' : 'border-slate-200 hover:bg-slate-50')}>
            <div className={clsx('mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border', pick === 'stay' ? 'border-brand-600 bg-brand-600 text-white' : 'border-slate-300')}>{pick === 'stay' && <Check size={12} />}</div>
            <div><div className="text-sm font-semibold text-slate-900">Keep working in the {sessionDay(session.day)} session</div><div className="mt-0.5 text-xs text-slate-500">Nothing changes; you can start today’s session later from the session menu.</div></div>
          </button>
        )}
      </div>
      <div className="flex justify-end gap-2 border-t border-slate-100 pt-3">
        <Button onClick={go} disabled={busy}>{busy ? 'Preparing…' : pick === 'fresh' ? 'Start fresh session' : pick === 'stay' ? 'Continue' : 'Copy & start'} <ArrowRight size={15} /></Button>
      </div>
    </div>
  )
}

function NewSessionModal({ open, onClose }) {
  const { session } = useWorkSession()
  if (!session) return null
  return (
    <Modal open={open} onClose={onClose} title={session.is_today ? 'New session' : 'Start today’s session'} icon={Sunrise} width="max-w-lg"
      subtitle={session.is_today ? 'This replaces today’s session. Download its files first if you need them.' : `The ${sessionDay(session.day)} session is still open.`}>
      <StartChoice session={session} onDone={onClose} />
    </Modal>
  )
}

/** Shown once at the start of a day: copy yesterday's session or begin fresh. */
export function DayStartPrompt() {
  const { session } = useWorkSession()
  const [dismissed, setDismissed] = useState(() => { try { return new Set(JSON.parse(sessionStorage.getItem('nv.daystart') || '[]')) } catch { return new Set() } })
  if (!session) return null
  const key = `${session.id}|${session.today}`
  const emptyToday = session.is_today && session.origin === 'fresh' && !session.stats?.files && !session.stats?.changes
  const stale = !session.is_today
  const show = !dismissed.has(key) && ((emptyToday && session.copy_sources?.length > 0) || stale)
  const close = () => {
    const n = new Set(dismissed)
    n.add(key)
    try { sessionStorage.setItem('nv.daystart', JSON.stringify([...n])) } catch { /* storage blocked */ }
    setDismissed(n)
  }
  return (
    <Modal open={show} onClose={close} icon={Sunrise} width="max-w-lg"
      title={stale ? `It’s a new day — ${sessionDay(session.today)}` : `Good ${new Date().getHours() < 12 ? 'morning' : new Date().getHours() < 17 ? 'afternoon' : 'evening'} — new session for ${sessionDay(session.day)}`}
      subtitle={stale ? `You are still in the session of ${sessionDay(session.day)}. Start today’s session?` : 'Today starts with an empty workspace. Continue from your previous session, or start fresh.'}>
      <StartChoice session={session} onDone={close} allowStay={stale} />
    </Modal>
  )
}

/** End of the day: download every updated workbook, then sign out. */
export function EndDayModal() {
  const { session, endDay, closeEndDay, reload } = useWorkSession()
  const { logout } = useAuth()
  const [downloaded, setDownloaded] = useState(false)
  useEffect(() => { if (endDay) { setDownloaded(false); reload() } }, [endDay, reload])
  if (!session) return null
  const files = session.files_today || []
  const changed = files.filter((f) => f.writes > 0)
  const signOut = async () => { closeEndDay(); await logout() }
  return (
    <Modal open={endDay} onClose={closeEndDay} icon={LogOut} width="max-w-xl" title="End of day"
      subtitle={`Session of ${sessionWeekday(session.day)}, ${sessionDay(session.day)} · ${statsLine(session.stats)}`}
      footer={<>
        <Button variant="ghost" onClick={closeEndDay}>Keep working</Button>
        <Button variant={downloaded || !files.length ? 'primary' : 'secondary'} onClick={signOut}><LogOut size={15} /> Sign out</Button>
      </>}>
      {files.length ? (
        <>
          <div className="rounded-xl border border-brand-100 bg-brand-50/50 p-4">
            <div className="flex items-start gap-3">
              <div className="rounded-lg bg-white p-2 text-brand-600 ring-1 ring-brand-100"><FileSpreadsheet size={18} /></div>
              <div className="min-w-0 flex-1">
                <div className="text-sm font-semibold text-slate-900">Download all updated stock files</div>
                <div className="mt-0.5 text-xs text-slate-600">{files.length} workbooks in one zip, named with today’s date{changed.length ? ` · ${changed.length} changed in this session` : ''}.</div>
              </div>
              <Button onClick={() => { triggerDownload(sessionApi.zipUrl()); setDownloaded(true) }}><Download size={15} /> Download zip</Button>
            </div>
          </div>
          <div className="mt-4 divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200">
            {files.map((f) => (
              <div key={f.code} className="flex items-center gap-3 px-3 py-2 text-sm">
                <FileSpreadsheet size={15} className={f.writes ? 'text-emerald-600' : 'text-slate-300'} />
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium text-slate-800">{f.name}</div>
                  <div className="text-[11px] text-slate-500">{kb(f.size)}{f.writes ? ` · ${f.writes} update${f.writes === 1 ? '' : 's'}${f.last_write ? `, last ${hhmm(f.last_write)}` : ''}` : ' · unchanged'}</div>
                </div>
                <a href={sessionApi.fileUrl(f.code)} className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-brand-700" title="Download this file"><Download size={15} /></a>
              </div>
            ))}
          </div>
          {downloaded && <p className="mt-3 flex items-center gap-1.5 text-xs text-emerald-700"><Check size={14} /> Download started — check your Downloads folder, then sign out.</p>}
          <p className="mt-3 flex items-start gap-1.5 text-[11.5px] text-slate-500"><HistoryIcon size={13} className="mt-px shrink-0" /> The session stays saved for {session.keep_days} days. Tomorrow you can copy it into a new session.</p>
        </>
      ) : (
        <div className="flex items-start gap-3 rounded-xl bg-slate-50 p-4 text-sm text-slate-600"><RotateCcw size={16} className="mt-0.5 text-slate-400" /> No stock files were uploaded in this session, so there is nothing to download.</div>
      )}
    </Modal>
  )
}

export { triggerDownload }
