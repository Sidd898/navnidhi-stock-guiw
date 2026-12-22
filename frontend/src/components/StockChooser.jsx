import clsx from 'clsx'
import { ArrowRight, Boxes, Building2, CalendarDays, Factory, Loader2, LogOut, Users } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useAuth } from '../lib/auth'
import { longDate, mt } from '../lib/format'
import { lodhaApi } from '../lib/lodha'
import { useStockMode } from '../lib/stockMode'

function greeting() {
  const h = new Date().getHours()
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'
}

/** First screen after signing in: which stock do you want to work on? */
export default function StockChooser() {
  const { user, logout } = useAuth()
  const { choose } = useStockMode()
  const [lodha, setLodha] = useState(null)
  const [jobwork, setJobwork] = useState(null)
  const [busy, setBusy] = useState(null)

  useEffect(() => {
    lodhaApi.status().then(setLodha).catch(() => setLodha({ files: [] }))
    fetch('/api/snapshots').then((r) => (r.ok ? r.json() : [])).then((s) => setJobwork(Array.isArray(s) ? s : s?.snapshots || []))
      .catch(() => setJobwork([]))
  }, [])

  // keyboard: 1 / L = Lodha, 2 / J = job work
  useEffect(() => {
    const k = (e) => {
      if (e.target.closest?.('input,textarea')) return
      const key = e.key.toLowerCase()
      if (key === '1' || key === 'l') pick('lodha')
      if (key === '2' || key === 'j') pick('jobwork')
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  })

  const pick = (m) => {
    if (busy) return
    setBusy(m)
    setTimeout(() => choose(m), 220)
  }

  const first = (user?.full_name || user?.username || '').split(' ')[0]
  const lt = lodha?.latest
  const jLatest = jobwork?.[0]

  return (
    <div className="relative flex min-h-full items-center justify-center overflow-y-auto bg-gradient-to-br from-slate-50 via-white to-sky-50 px-4 py-10">
      <div className="pointer-events-none absolute inset-0 overflow-hidden">
        <div className="absolute -top-32 -left-24 h-96 w-96 rounded-full bg-brand-100/40 blur-3xl" />
        <div className="absolute -right-24 -bottom-32 h-96 w-96 rounded-full bg-sky-100/60 blur-3xl" />
      </div>
      <div className="relative w-full max-w-4xl">
        <div className="mb-8 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-950 shadow-lg shadow-brand-900/20">
              <svg viewBox="0 0 64 64" className="h-7 w-7"><path d="M16 48V16h7l18 20V16h7v32h-7L23 28v20z" fill="#fff" /></svg>
            </div>
            <div className="leading-tight">
              <div className="text-[15px] font-semibold tracking-wide text-slate-900">NAVNIDHI</div>
              <div className="text-xs text-slate-500">Stock Management</div>
            </div>
          </div>
          <button onClick={logout} className="flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm text-slate-500 transition hover:bg-white hover:text-slate-800">
            <LogOut size={15} /> Sign out
          </button>
        </div>

        <h1 className="text-3xl font-semibold tracking-tight text-slate-900">{greeting()}{first ? `, ${first}` : ''}</h1>
        <p className="mt-1.5 text-[15px] text-slate-500">Which stock do you want to work on? You can switch at any time from the top bar.</p>

        <div className="mt-8 grid gap-5 md:grid-cols-2">
          <ChoiceCard
            testid="choose-lodha" accent="#1d4f88" icon={Building2} hotkey="1" busy={busy === 'lodha'} dim={busy && busy !== 'lodha'}
            title="Lodha stock" tag="Company stock"
            text="Navnidhi's own material — the Lodha main stock book with the LLP and PVT auto stock: RM coils, WIP, finished goods, processing and aging."
            onClick={() => pick('lodha')}
            stats={lodha === null ? null : lt ? [
              { label: 'In hand', value: `${mt(lt.totals.total, 1)} MT` },
              { label: 'Open coils', value: lt.totals.coils.toLocaleString('en-IN') },
              { label: 'FG ready', value: `${mt(lt.totals.fg, 1)} MT` },
            ] : []}
            foot={lodha === null ? null : lt ? <><CalendarDays size={13} /> Stock of {longDate(lt.date)}</> : <>No Lodha files uploaded yet — upload them inside</>}
          />
          <ChoiceCard
            testid="choose-jobwork" accent="#0ea5e9" icon={Users} hotkey="2" busy={busy === 'jobwork'} dim={busy && busy !== 'jobwork'}
            title="Job work stock" tag="Customer coils"
            text="Customers' material processed on job work — customer stock files, reconciliation, RM / FG entries, dispatch, statements and the day session."
            onClick={() => pick('jobwork')}
            stats={jobwork === null ? null : jLatest ? [
              { label: 'Snapshot', value: longDate(jLatest.date) },
              { label: 'Customers', value: String(jLatest.customers?.length ?? '—') },
              { label: 'Files', value: String(jLatest.files ?? '—') },
            ] : []}
            foot={jobwork === null ? null : jLatest ? <><Factory size={13} /> Your work session opens next</> : <>Today's session starts empty — copy yesterday's work inside</>}
          />
        </div>
        <p className="mt-6 text-center text-xs text-slate-400">Tip: press <kbd className="rounded bg-white px-1.5 py-0.5 font-mono ring-1 ring-slate-200">1</kbd> for Lodha or <kbd className="rounded bg-white px-1.5 py-0.5 font-mono ring-1 ring-slate-200">2</kbd> for job work</p>
      </div>
    </div>
  )
}

function ChoiceCard({ title, tag, text, icon: Icon, accent, stats, foot, onClick, busy, dim, hotkey, testid }) {
  return (
    <button
      data-testid={testid} onClick={onClick}
      className={clsx('group relative flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white p-6 text-left shadow-sm transition duration-200',
        'hover:-translate-y-0.5 hover:border-transparent hover:shadow-xl focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500',
        busy && 'scale-[1.01] ring-2 ring-brand-500', dim && 'opacity-50')}
    >
      <div className="absolute inset-x-0 top-0 h-1" style={{ background: accent }} />
      <div className="flex items-start justify-between">
        <div className="flex h-12 w-12 items-center justify-center rounded-xl" style={{ background: `${accent}14`, color: accent }}>
          <Icon size={24} />
        </div>
        <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-500">{tag}</span>
      </div>
      <div className="mt-4 flex items-center gap-2">
        <h2 className="text-xl font-semibold text-slate-900">{title}</h2>
        <kbd className="rounded bg-slate-50 px-1.5 py-px font-mono text-[10px] text-slate-400 ring-1 ring-slate-200">{hotkey}</kbd>
      </div>
      <p className="mt-1.5 text-sm leading-relaxed text-slate-500">{text}</p>
      <div className="mt-5 grid min-h-[58px] grid-cols-3 gap-2">
        {stats === null ? (
          <div className="col-span-3 flex items-center gap-2 text-xs text-slate-400"><Loader2 size={14} className="animate-spin" /> Loading…</div>
        ) : stats.map((s) => (
          <div key={s.label} className="rounded-lg bg-slate-50 px-3 py-2">
            <div className="text-[10.5px] font-medium tracking-wide text-slate-400 uppercase">{s.label}</div>
            <div className="tabular mt-0.5 truncate text-sm font-semibold text-slate-800">{s.value}</div>
          </div>
        ))}
      </div>
      <div className="mt-5 flex items-center justify-between border-t border-slate-100 pt-4">
        <span className="flex items-center gap-1.5 text-xs text-slate-500">{foot}</span>
        <span className="flex items-center gap-1 text-sm font-semibold transition group-hover:gap-2" style={{ color: accent }}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : <>Open <ArrowRight size={16} /></>}
        </span>
      </div>
      <Boxes size={120} className="pointer-events-none absolute -right-6 -bottom-8 text-slate-100 opacity-0 transition group-hover:opacity-100" />
    </button>
  )
}
