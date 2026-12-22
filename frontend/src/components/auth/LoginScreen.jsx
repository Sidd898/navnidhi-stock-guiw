import { AlertTriangle, ArrowRight, Eye, EyeOff, KeyRound, Loader2, LockKeyhole, ShieldCheck, UserRound } from 'lucide-react'
import { useEffect, useState } from 'react'
import { authApi, useAuth } from '../../lib/auth'

function Mark({ className = 'h-7 w-7' }) {
  return <svg viewBox="0 0 64 64" className={className}><path d="M16 48V16h7l18 20V16h7v32h-7L23 28v20z" fill="#fff" /></svg>
}

function Field({ id, label, icon: Icon, children, aside }) {
  return (
    <div>
      <div className="mb-1.5 flex items-baseline justify-between">
        <label htmlFor={id} className="text-[12.5px] font-medium text-slate-700">{label}</label>
        {aside}
      </div>
      <div className="relative">
        <Icon size={16} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
        {children}
      </div>
    </div>
  )
}

const inputCls = 'h-11 w-full rounded-lg border border-slate-200 bg-white pr-3 pl-9 text-sm text-slate-900 shadow-[inset_0_1px_1px_rgba(16,24,40,0.03)] outline-none transition placeholder:text-slate-300 hover:border-slate-300 focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10'

/** Full-page sign-in. There is no sign-up: accounts are created by an admin. */
export default function LoginScreen() {
  const { login, expired } = useAuth()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const [status, setStatus] = useState(null)
  const [caps, setCaps] = useState(false)

  useEffect(() => { authApi.status().then(setStatus).catch(() => setStatus({ db: false })) }, [])

  const submit = async (e) => {
    e.preventDefault()
    if (!username.trim() || !password) return
    setBusy(true)
    setErr(null)
    try { await login(username.trim(), password) } catch (ex) { setErr(ex.message); setPassword('') } finally { setBusy(false) }
  }

  const setupIssue = status && (!status.db
    ? { title: 'Database is not running', text: 'Start PostgreSQL (start_windows.bat does this) and reload this page.' }
    : !status.admin_configured
      ? { title: 'Sign-in is not available yet', text: 'This server has not been set up for sign-in. Please contact your system administrator.' }
      : null)

  return (
    <div className="flex min-h-full bg-slate-50">
      {/* brand panel */}
      <div className="relative hidden w-[46%] max-w-[640px] flex-col justify-between overflow-hidden bg-brand-950 p-12 text-white lg:flex">
        <div className="steel-sheen absolute inset-0 opacity-50" />
        <div className="pointer-events-none absolute -right-24 -bottom-24 h-96 w-96 rounded-full border-[40px] border-white/[0.03]" />
        <div className="pointer-events-none absolute -right-8 -bottom-8 h-64 w-64 rounded-full border-[28px] border-white/[0.04]" />
        <div className="relative flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-white/10 ring-1 ring-white/15"><Mark /></div>
          <div className="leading-tight">
            <div className="text-lg font-semibold tracking-wide">NAVNIDHI</div>
            <div className="text-xs text-brand-200/80">Stock Management</div>
          </div>
        </div>
        <div className="relative">
          <h1 className="text-[34px] leading-tight font-semibold tracking-tight">Coil stock, production<br />and dispatch — in one place.</h1>
          <p className="mt-4 max-w-md text-[15px] leading-relaxed text-brand-100/70">Customer stock files, RM entry, processing, FG and dispatch for Navnidhi Steels LLP, kept in step with your Excel sheets.</p>
          <div className="mt-10 grid max-w-md grid-cols-2 gap-3 text-sm">
            {[['Private accounts', 'Created by your company'], ['Full audit trail', 'Every change has a name']].map(([t, s]) => (
              <div key={t} className="rounded-xl bg-white/[0.04] p-4 ring-1 ring-white/10">
                <ShieldCheck size={17} className="text-sky-300" />
                <div className="mt-2 font-medium">{t}</div>
                <div className="text-xs text-brand-100/60">{s}</div>
              </div>
            ))}
          </div>
        </div>
        <div className="relative text-xs text-brand-200/50">© {new Date().getFullYear()} Navnidhi Steels LLP</div>
      </div>

      {/* form */}
      <div className="flex flex-1 items-center justify-center p-6">
        <div className="animate-pop w-full max-w-[400px]">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-950"><Mark className="h-6 w-6" /></div>
            <div className="leading-tight"><div className="font-semibold tracking-wide text-slate-900">NAVNIDHI</div><div className="text-xs text-slate-500">Stock Management</div></div>
          </div>
          <div className="mb-1 inline-flex items-center gap-1.5 rounded-full bg-brand-50 px-2.5 py-1 text-[11px] font-semibold tracking-wide text-brand-700 uppercase ring-1 ring-brand-600/10"><LockKeyhole size={12} /> Secure sign-in</div>
          <h2 className="mt-3 text-2xl font-semibold tracking-tight text-slate-900">Welcome back</h2>
          <p className="mt-1 text-sm text-slate-500">Sign in with your Navnidhi account.</p>

          {expired && !err && (
            <div className="mt-5 rounded-lg bg-sky-50 px-3.5 py-2.5 text-[13px] text-sky-800 ring-1 ring-sky-600/15">Your session ended. Please sign in again.</div>
          )}
          {setupIssue && (
            <div className="mt-5 flex gap-2.5 rounded-lg bg-amber-50 px-3.5 py-3 text-[13px] text-amber-900 ring-1 ring-amber-600/20">
              <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-600" />
              <div><div className="font-semibold">{setupIssue.title}</div><div className="mt-0.5 text-amber-800/90">{setupIssue.text}</div></div>
            </div>
          )}

          <form onSubmit={submit} className="mt-6 space-y-4">
            <Field id="nv-user" label="Username" icon={UserRound}>
              <input id="nv-user" className={inputCls} value={username} onChange={(e) => setUsername(e.target.value)} autoFocus
                autoComplete="username" autoCapitalize="none" spellCheck={false} placeholder="Your username" />
            </Field>
            <Field id="nv-pass" label="Password" icon={KeyRound}
              aside={caps && <span className="text-[11px] font-medium text-amber-600">Caps Lock is on</span>}>
              <input id="nv-pass" type={show ? 'text' : 'password'} className={`${inputCls} pr-10`} value={password}
                onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" placeholder="••••••••"
                onKeyUp={(e) => setCaps(e.getModifierState?.('CapsLock'))} />
              <button type="button" onClick={() => setShow((s) => !s)} tabIndex={-1} title={show ? 'Hide password' : 'Show password'}
                className="absolute top-1/2 right-2 -translate-y-1/2 rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600">
                {show ? <EyeOff size={15} /> : <Eye size={15} />}
              </button>
            </Field>
            {err && <div className="field-msg rounded-lg bg-red-50 px-3.5 py-2.5 text-[13px] font-medium text-red-700 ring-1 ring-red-600/15" role="alert">{err}</div>}
            <button type="submit" disabled={busy || !username.trim() || !password}
              className="flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-brand-900 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-800 disabled:cursor-not-allowed disabled:opacity-50">
              {busy ? <Loader2 size={16} className="animate-spin" /> : <>Sign in <ArrowRight size={16} /></>}
            </button>
          </form>
          <p className="mt-6 text-center text-xs leading-relaxed text-slate-400">No account or forgot your password?<br />Please contact your supervisor.</p>
        </div>
      </div>
    </div>
  )
}
