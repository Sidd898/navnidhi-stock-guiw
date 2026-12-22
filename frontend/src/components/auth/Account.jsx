import { useWorkSession } from '../../lib/worksession'
import clsx from 'clsx'
import { ArrowLeftRight, ChevronDown, KeyRound, Loader2, LogOut, Compass, ShieldCheck, UserRound } from 'lucide-react'
import { useStockMode } from '../../lib/stockMode'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../lib/auth'
import { FieldShell, Modal, TextInput } from '../rm/fields'
import { useToast } from '../Toast'
import { Button, EmptyState } from '../ui'

export function RoleBadge({ role, className }) {
  return (
    <span className={clsx('rounded-md px-1.5 py-px text-[10.5px] font-semibold tracking-wide uppercase ring-1 ring-inset',
      role === 'admin' ? 'bg-violet-50 text-violet-700 ring-violet-600/15' : 'bg-slate-100 text-slate-600 ring-slate-500/15', className)}>
      {role === 'admin' ? 'Admin' : 'User'}
    </span>
  )
}

export const initials = (u) => ((u?.full_name || u?.username || '?').split(/[\s._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('') || '?').toUpperCase()

export function Avatar({ user, size = 'h-8 w-8 text-xs' }) {
  return (
    <span className={clsx('inline-flex shrink-0 items-center justify-center rounded-full font-semibold', size,
      user?.role === 'admin' ? 'bg-violet-100 text-violet-700' : 'bg-brand-100 text-brand-700')}>
      {initials(user)}
    </span>
  )
}

export const passwordProblem = (pw, username = '') => {
  if (!pw) return null
  if (pw.length < 8) return 'At least 8 characters'
  if (!/[A-Za-z]/.test(pw) || !/\d/.test(pw)) return 'Use letters and numbers'
  if (username && pw.toLowerCase() === username.toLowerCase()) return 'Cannot be the same as the username'
  return null
}

export function PasswordStrength({ value }) {
  if (!value) return null
  let s = 0
  if (value.length >= 8) s++
  if (value.length >= 12) s++
  if (/[a-z]/.test(value) && /[A-Z]/.test(value)) s++
  if (/\d/.test(value)) s++
  if (/[^A-Za-z0-9]/.test(value)) s++
  const level = s <= 2 ? 0 : s <= 3 ? 1 : 2
  const tone = ['bg-red-500', 'bg-amber-500', 'bg-emerald-500'][level]
  return (
    <div className="mt-1.5 flex items-center gap-2">
      <div className="flex flex-1 gap-1">{[0, 1, 2].map((i) => <span key={i} className={clsx('h-1 flex-1 rounded-full', i <= level ? tone : 'bg-slate-200')} />)}</div>
      <span className="text-[11px] text-slate-500">{['Weak', 'Fair', 'Strong'][level]}</span>
    </div>
  )
}

/** Change own password. `forced` = first sign-in with a password set by the admin. */
export function ChangePasswordModal({ open, onClose, forced }) {
  const { user, changePassword, logout } = useAuth()
  const toast = useToast()
  const [cur, setCur] = useState('')
  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) { setCur(''); setPw(''); setPw2(''); setErr(null) } }, [open])
  const problem = passwordProblem(pw, user?.username)
  const save = async () => {
    if (problem) { setErr(problem); return }
    if (pw !== pw2) { setErr('The two new passwords do not match'); return }
    setBusy(true)
    setErr(null)
    try {
      await changePassword(cur, pw)
      toast.success('Password changed', 'Other devices signed in with your old password have been signed out.')
      onClose?.()
    } catch (ex) { setErr(ex.message) } finally { setBusy(false) }
  }
  return (
    <Modal open={open} onClose={forced ? undefined : onClose} icon={ShieldCheck} width="max-w-sm"
      title={forced ? 'Choose your own password' : 'Change password'}
      subtitle={forced ? 'A temporary password was set for your account. Choose a new one to continue.' : 'At least 8 characters with letters and numbers.'}
      footer={<>
        {forced ? <Button variant="ghost" onClick={logout}>Sign out</Button> : <Button variant="secondary" onClick={onClose}>Cancel</Button>}
        <Button onClick={save} disabled={busy || !cur || !pw || !pw2}>{busy && <Loader2 size={14} className="animate-spin" />}Save password</Button>
      </>}>
      <div className="space-y-3">
        <FieldShell label={forced ? 'Temporary password' : 'Current password'}><TextInput type="password" autoComplete="current-password" value={cur} onChange={setCur} autoFocus /></FieldShell>
        <FieldShell label="New password" error={pw && problem ? problem : null}>
          <TextInput type="password" autoComplete="new-password" value={pw} onChange={setPw} />
          <PasswordStrength value={pw} />
        </FieldShell>
        <FieldShell label="Repeat new password" error={err}><TextInput type="password" autoComplete="new-password" value={pw2} onChange={setPw2} onKeyDown={(e) => e.key === 'Enter' && save()} /></FieldShell>
      </div>
    </Modal>
  )
}

/** Header account button: who is signed in, role, change password, sign out. */
export function AccountMenu() {
  const { user, isAdmin, logout } = useAuth()
  const ws = useWorkSession()                 // null on the Lodha stock (no job-work day session there)
  const openEndDay = ws?.openEndDay
  const { mode, openChooser } = useStockMode()
  const [open, setOpen] = useState(false)
  const [pwOpen, setPwOpen] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    const k = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', h)
    window.addEventListener('keydown', k)
    return () => { document.removeEventListener('mousedown', h); window.removeEventListener('keydown', k) }
  }, [open])
  if (!user) return null
  return (
    <div ref={ref} className="relative">
      <button onClick={() => setOpen((o) => !o)} aria-label="Account" aria-expanded={open}
        className={clsx('flex h-9 items-center gap-2 rounded-lg pr-2 pl-1 transition hover:bg-slate-100', open && 'bg-slate-100')}>
        <Avatar user={user} size="h-7 w-7 text-[11px]" />
        <span className="hdr-label max-w-[120px] truncate text-sm font-medium text-slate-700">{user.full_name || user.username}</span>
        <ChevronDown size={14} className="text-slate-400" />
      </button>
      {open && (
        <div className="animate-pop absolute right-0 z-50 mt-2 w-64 overflow-hidden rounded-xl bg-white shadow-xl ring-1 ring-black/5" style={{ animationDuration: '.18s' }}>
          <div className="flex items-center gap-3 border-b border-slate-100 px-4 py-3.5">
            <Avatar user={user} size="h-10 w-10 text-sm" />
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold text-slate-900">{user.full_name || user.username}</div>
              <div className="flex items-center gap-1.5 text-xs text-slate-500"><span className="truncate">{user.username}</span><RoleBadge role={user.role} /></div>
            </div>
          </div>
          <div className="p-1.5 text-sm">
            <button onClick={() => { setOpen(false); openChooser() }} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-slate-700 hover:bg-slate-50">
              <ArrowLeftRight size={15} className="text-slate-400" /> Switch stock <span className="ml-auto text-[11px] text-slate-400">{mode === 'lodha' ? 'Lodha' : 'Job work'}</span>
            </button>
            {isAdmin && ws && (
              <Link to="/admin/users" onClick={() => setOpen(false)} className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-slate-700 hover:bg-slate-50">
                <UserRound size={15} className="text-slate-400" /> Manage users
              </Link>
            )}
            {user.from_env ? (
              <div className="flex items-start gap-2.5 rounded-lg px-3 py-2 text-xs text-slate-500" title="This admin is defined in the .env file">
                <KeyRound size={15} className="mt-px shrink-0 text-slate-300" /> Password is set in the .env file (ADMIN_PASSWORD)
              </div>
            ) : (
              <button onClick={() => { setOpen(false); setPwOpen(true) }} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-slate-700 hover:bg-slate-50">
                <KeyRound size={15} className="text-slate-400" /> Change password
              </button>
            )}
            {openEndDay ? (
              <button onClick={() => { setOpen(false); openEndDay() }} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-red-600 hover:bg-red-50">
                <LogOut size={15} /> End day &amp; sign out
              </button>
            ) : (
              <button onClick={() => { setOpen(false); logout() }} className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-red-600 hover:bg-red-50">
                <LogOut size={15} /> Sign out
              </button>
            )}
          </div>
        </div>
      )}
      <ChangePasswordModal open={pwOpen} onClose={() => setPwOpen(false)} />
    </div>
  )
}

/** Wraps admin-only pages. The server enforces the same rule. Other accounts get a plain "page not found" — the UI
 *  never tells a user that an admin area exists. */
export function AdminOnly({ children }) {
  const { isAdmin } = useAuth()
  if (isAdmin) return children
  return (
    <div className="pt-10">
      <EmptyState icon={Compass} title="Page not found" message="This page does not exist or is not available."
        action={<Link to="/"><Button variant="secondary">Back to overview</Button></Link>} />
    </div>
  )
}
