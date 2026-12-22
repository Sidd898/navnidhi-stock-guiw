import clsx from 'clsx'
import {
  Check, Copy, Eye, EyeOff, KeyRound, Loader2, MoreHorizontal, Pencil, Power, RefreshCcw, Search, ShieldCheck, Trash2, UserPlus, Users,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AdminOnly, Avatar, PasswordStrength, RoleBadge, passwordProblem } from '../components/auth/Account'
import { FieldShell, Modal, TextInput } from '../components/rm/fields'
import { useToast } from '../components/Toast'
import { Badge, Button, Card, CardHeader, EmptyState, PageHeader, Spinner } from '../components/ui'
import { authApi, useAuth } from '../lib/auth'
import { api } from '../lib/api'
import { PRESENCE_EVENT } from '../lib/accessFeed'
import { PresenceBadge, presenceLine, when } from '../components/auth/Presence'

const ROLE_INFO = {
  user: { title: 'User', text: 'Dashboards & stock files, uploads, RM entry, Processing, FG Entry and Dispatch.' },
  admin: { title: 'Admin', text: 'Everything a user can do, plus users, customers, AI intents, history, email, corrections and reversals.' },
}

const fmt = (iso) => (iso ? new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' }) : null)

function suggestPassword() {
  const a = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz'
  const d = '23456789'
  const r = (s, n) => Array.from(crypto.getRandomValues(new Uint32Array(n)), (x) => s[x % s.length]).join('')
  return `${r(a, 4)}-${r(a + d, 4)}-${r(d, 3)}`
}

function RolePicker({ value, onChange }) {
  return (
    <div className="grid grid-cols-2 gap-2">
      {['user', 'admin'].map((r) => (
        <button key={r} type="button" onClick={() => onChange(r)}
          className={clsx('rounded-lg p-3 text-left ring-1 transition', value === r ? 'bg-brand-50/60 ring-2 ring-brand-500' : 'ring-slate-200 hover:bg-slate-50')}>
          <div className="flex items-center justify-between">
            <span className="text-sm font-semibold text-slate-900">{ROLE_INFO[r].title}</span>
            <span className={clsx('flex h-4 w-4 items-center justify-center rounded-full ring-1', value === r ? 'bg-brand-600 ring-brand-600' : 'ring-slate-300')}>
              {value === r && <Check size={11} className="text-white" />}
            </span>
          </div>
          <p className="mt-1 text-[11.5px] leading-snug text-slate-500">{ROLE_INFO[r].text}</p>
        </button>
      ))}
    </div>
  )
}

function PasswordInput({ value, onChange, username, autoFocus }) {
  const [show, setShow] = useState(false)
  return (
    <>
      <div className="flex gap-2">
        <div className="relative flex-1">
          <TextInput type={show ? 'text' : 'password'} autoComplete="new-password" value={value} onChange={onChange} autoFocus={autoFocus} className="pr-9 font-mono" />
          <button type="button" tabIndex={-1} onClick={() => setShow((s) => !s)} className="absolute top-1/2 right-2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-slate-600">
            {show ? <EyeOff size={14} /> : <Eye size={14} />}
          </button>
        </div>
        <Button type="button" variant="secondary" onClick={() => { onChange(suggestPassword()); setShow(true) }} title="Suggest a strong password"><RefreshCcw size={14} /> Suggest</Button>
      </div>
      <PasswordStrength value={value} />
      {value && passwordProblem(value, username) && <p className="mt-1 text-[11.5px] font-medium text-red-600">{passwordProblem(value, username)}</p>}
    </>
  )
}

function CopyLine({ label, value }) {
  const [done, setDone] = useState(false)
  const copy = async () => { try { await navigator.clipboard.writeText(value); setDone(true); setTimeout(() => setDone(false), 1500) } catch { /* clipboard blocked */ } }
  return (
    <div className="flex items-center justify-between gap-3 rounded-lg bg-slate-50 px-3 py-2 ring-1 ring-slate-200">
      <div className="min-w-0"><div className="text-[10.5px] font-semibold tracking-wide text-slate-400 uppercase">{label}</div><div className="truncate font-mono text-sm text-slate-900">{value}</div></div>
      <button onClick={copy} className="rounded-md p-1.5 text-slate-400 hover:bg-white hover:text-slate-700" title="Copy">{done ? <Check size={15} className="text-emerald-600" /> : <Copy size={15} />}</button>
    </div>
  )
}

function UserForm({ open, onClose, onSaved, editing, self }) {
  const toast = useToast()
  const blank = { full_name: '', username: '', role: 'user', password: '', must_change: true }
  const [f, setF] = useState(blank)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const [created, setCreated] = useState(null)
  useEffect(() => {
    if (!open) return
    setErr(null)
    setCreated(null)
    setF(editing ? { full_name: editing.full_name, username: editing.username, role: editing.role } : { ...blank, password: suggestPassword() })
  }, [open, editing]) // eslint-disable-line
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }))
  const save = async () => {
    setBusy(true)
    setErr(null)
    try {
      if (editing) {
        const patch = {}
        for (const k of ['full_name', 'username', 'role']) if (f[k] !== editing[k]) patch[k] = f[k]
        const u = await authApi.updateUser(editing.id, patch)
        toast.success('User updated', u.username)
        onSaved()
        onClose()
      } else {
        const u = await authApi.createUser(f)
        setCreated({ ...u, password: f.password })
        onSaved()
      }
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  if (created) {
    return (
      <Modal open={open} onClose={onClose} title="User created" icon={Check} width="max-w-md" subtitle="Share these sign-in details with the person privately."
        footer={<Button onClick={onClose}>Done</Button>}>
        <div className="space-y-2">
          <CopyLine label="Username" value={created.username} />
          <CopyLine label={created.must_change ? 'Temporary password' : 'Password'} value={created.password} />
          <p className="pt-1 text-xs text-slate-500">
            {created.must_change ? 'They will be asked to choose their own password at first sign-in. ' : ''}
            The password is not shown again — use “Reset password” if it is lost.
          </p>
        </div>
      </Modal>
    )
  }
  const pwBad = !editing && passwordProblem(f.password, f.username)
  return (
    <Modal open={open} onClose={onClose} icon={editing ? Pencil : UserPlus} width="max-w-lg"
      title={editing ? `Edit ${editing.username}` : 'Add user'} subtitle={editing ? undefined : 'Only people you add here can sign in.'}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button onClick={save} disabled={busy || !f.username || (!editing && (!f.password || !!pwBad))}>{busy && <Loader2 size={14} className="animate-spin" />}{editing ? 'Save changes' : 'Create user'}</Button></>}>
      <div className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <FieldShell label="Full name"><TextInput value={f.full_name} onChange={set('full_name')} autoFocus placeholder="e.g. Ravi Patil" /></FieldShell>
          <FieldShell label="Username" required hint={self ? 'Your own username cannot be changed here' : 'Letters, digits, . _ -'}><TextInput disabled={self} className="disabled:bg-slate-50 disabled:text-slate-500" value={f.username} onChange={(v) => set('username')(v.replace(/\s/g, '').toLowerCase())} placeholder="e.g. ravi" autoCapitalize="none" /></FieldShell>
        </div>
        {!self && <FieldShell label="Role" required><RolePicker value={f.role} onChange={set('role')} /></FieldShell>}
        {!editing && (
          <>
            <FieldShell label="Password" required><PasswordInput value={f.password} onChange={set('password')} username={f.username} /></FieldShell>
            <label className="flex cursor-pointer items-start gap-2.5 text-sm text-slate-700">
              <input type="checkbox" checked={f.must_change} onChange={(e) => set('must_change')(e.target.checked)} className="mt-0.5 h-4 w-4 rounded border-slate-300 text-brand-600" />
              <span>Ask them to choose their own password at first sign-in <span className="block text-xs text-slate-500">Recommended — you will not know their final password.</span></span>
            </label>
          </>
        )}
        {err && <div className="rounded-lg bg-red-50 px-3 py-2 text-[13px] font-medium text-red-700 ring-1 ring-red-600/15">{err}</div>}
      </div>
    </Modal>
  )
}

function ResetPassword({ user, onClose, onSaved }) {
  const toast = useToast()
  const [pw, setPw] = useState('')
  const [must, setMust] = useState(true)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const [done, setDone] = useState(null)
  useEffect(() => { if (user) { setPw(suggestPassword()); setMust(true); setErr(null); setDone(null) } }, [user])
  const save = async () => {
    setBusy(true)
    setErr(null)
    try { await authApi.updateUser(user.id, { password: pw, must_change: must }); setDone(pw); onSaved(); toast.success('Password reset', `${user.username} has been signed out everywhere.`) } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  return (
    <Modal open={!!user} onClose={onClose} icon={KeyRound} width="max-w-md" title={done ? 'New password set' : `Reset password — ${user?.username}`}
      subtitle={done ? 'Share it with the person privately.' : 'Their current sessions end immediately.'}
      footer={done ? <Button onClick={onClose}>Done</Button> : <><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy || !!passwordProblem(pw, user?.username) || !pw}>{busy && <Loader2 size={14} className="animate-spin" />}Reset password</Button></>}>
      {done ? (
        <div className="space-y-2"><CopyLine label="Username" value={user.username} /><CopyLine label={must ? 'Temporary password' : 'Password'} value={done} /></div>
      ) : (
        <div className="space-y-4">
          <FieldShell label="New password"><PasswordInput value={pw} onChange={setPw} username={user?.username} autoFocus /></FieldShell>
          <label className="flex cursor-pointer items-center gap-2.5 text-sm text-slate-700">
            <input type="checkbox" checked={must} onChange={(e) => setMust(e.target.checked)} className="h-4 w-4 rounded border-slate-300 text-brand-600" />
            Ask them to choose a new password at next sign-in
          </label>
          {err && <div className="rounded-lg bg-red-50 px-3 py-2 text-[13px] font-medium text-red-700 ring-1 ring-red-600/15">{err}</div>}
        </div>
      )}
    </Modal>
  )
}

function RowMenu({ items }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [open])
  return (
    <div ref={ref} className="relative inline-block text-left">
      <button onClick={() => setOpen((o) => !o)} className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700" aria-label="Actions"><MoreHorizontal size={16} /></button>
      {open && (
        <div className="animate-pop absolute right-0 z-30 mt-1 w-48 overflow-hidden rounded-lg bg-white p-1 shadow-lg ring-1 ring-black/5" style={{ animationDuration: '.15s' }}>
          {items.filter(Boolean).map((it) => (
            <button key={it.label} onClick={() => { setOpen(false); it.onClick() }}
              className={clsx('flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-[13px]', it.danger ? 'text-red-600 hover:bg-red-50' : 'text-slate-700 hover:bg-slate-50')}>
              <it.icon size={14} className={it.danger ? '' : 'text-slate-400'} /> {it.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function Users_() {
  const toast = useToast()
  const { user: me } = useAuth()
  const [data, setData] = useState(null)
  const [q, setQ] = useState('')
  const [form, setForm] = useState({ open: false, editing: null })
  const [resetFor, setResetFor] = useState(null)
  const [delFor, setDelFor] = useState(null)
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => authApi.users().then(setData).catch((e) => toast.error('Users', e.message)), []) // eslint-disable-line
  useEffect(() => { load() }, [load])
  // sign-in presence (online / idle / signed out / offline) — refreshed every 20 s and on every sign-in / sign-out
  const [presence, setPresence] = useState({})
  const loadPresence = useCallback(() => api.presence(undefined, 1)
    .then((r) => setPresence(Object.fromEntries(r.users.map((x) => [x.id, x])))).catch(() => {}), [])
  useEffect(() => {
    loadPresence()
    const t = setInterval(() => { if (!document.hidden) loadPresence() }, 20000)
    window.addEventListener(PRESENCE_EVENT, loadPresence)
    return () => { clearInterval(t); window.removeEventListener(PRESENCE_EVENT, loadPresence) }
  }, [loadPresence])

  const rows = useMemo(() => {
    const s = q.trim().toLowerCase()
    return (data?.users || []).filter((u) => !s || u.username.toLowerCase().includes(s) || (u.full_name || '').toLowerCase().includes(s))
  }, [data, q])
  const counts = useMemo(() => {
    const u = data?.users || []
    return { total: u.length, admins: u.filter((x) => x.role === 'admin' && x.active).length, users: u.filter((x) => x.role === 'user' && x.active).length, disabled: u.filter((x) => !x.active).length }
  }, [data])

  const patch = async (u, p, msg) => {
    try { await authApi.updateUser(u.id, p); toast.success(msg); load() } catch (e) { toast.error('Not updated', e.message) }
  }
  const remove = async () => {
    setBusy(true)
    try { await authApi.deleteUser(delFor.id); toast.success('User deleted', `${delFor.username} can no longer sign in.`); setDelFor(null); load() } catch (e) { toast.error('Not deleted', e.message) } finally { setBusy(false) }
  }

  if (!data) return <Spinner />
  return (
    <>
      <PageHeader eyebrow="Admin" title="Users" subtitle="Only the people you add here can sign in. There is no self sign-up."
        actions={<Button onClick={() => setForm({ open: true, editing: null })}><UserPlus size={15} /> Add user</Button>} />

      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[['Accounts', counts.total, 'text-slate-900'], ['Active admins', counts.admins, 'text-violet-700'], ['Active users', counts.users, 'text-brand-700'], ['Disabled', counts.disabled, 'text-slate-500']].map(([l, v, c]) => (
          <Card key={l} className="px-4 py-3"><div className="text-xs font-medium text-slate-500">{l}</div><div className={clsx('mt-0.5 text-2xl font-semibold tabular-nums', c)}>{v}</div></Card>
        ))}
      </div>

      <div className="grid gap-5 xl:grid-cols-[1fr_300px]">
        <Card className="overflow-hidden">
          <CardHeader icon={Users} title="Accounts" subtitle={`${rows.length} of ${data.users.length}`}
            action={<div className="relative"><Search size={14} className="absolute top-1/2 left-2.5 -translate-y-1/2 text-slate-400" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search users" className="h-8 w-44 rounded-md border border-slate-200 pr-2 pl-8 text-xs outline-none focus:border-brand-500" /></div>} />
          {rows.length === 0 ? <EmptyState icon={Users} title="No users found" message={q ? 'Try a different search.' : 'Add the first user to give them access.'} /> : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="border-b border-slate-200 bg-slate-50/70 text-left text-[10.5px] tracking-wide text-slate-500 uppercase">
                  <th className="px-5 py-2.5">User</th><th className="px-3">Role</th><th className="px-3">Presence</th><th className="px-3">Account</th><th className="px-3">Last sign-in</th><th className="px-5 text-right"> </th></tr></thead>
                <tbody className="divide-y divide-slate-100">
                  {rows.map((u) => {
                    const self = u.id === me.id
                    const locked = u.from_env
                    return (
                      <tr key={u.id} className={clsx('transition hover:bg-slate-50/60', !u.active && 'opacity-60')}>
                        <td className="px-5 py-3">
                          <div className="flex items-center gap-3">
                            <Avatar user={u} />
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5 font-medium text-slate-900">
                                <span className="truncate">{u.full_name || u.username}</span>
                                {self && <span className="rounded bg-sky-50 px-1.5 py-px text-[10px] font-semibold text-sky-700 ring-1 ring-sky-600/15">You</span>}
                                {locked && <span className="rounded bg-amber-50 px-1.5 py-px text-[10px] font-semibold text-amber-700 ring-1 ring-amber-600/15" title="Defined in the .env file (ADMIN_USERNAME / ADMIN_PASSWORD)">.env</span>}
                              </div>
                              <div className="text-xs text-slate-500">{u.username}{u.must_change && <span className="text-amber-600"> · temporary password</span>}</div>
                            </div>
                          </div>
                        </td>
                        <td className="px-3"><RoleBadge role={u.role} /></td>
                        <td className="px-3" title={presence[u.id] ? presenceLine(presence[u.id]) : undefined}>{presence[u.id] ? (
                          <div className="flex flex-col items-start gap-0.5">
                            <PresenceBadge u={presence[u.id]} withTime={false} />
                            {['signed_out', 'idle'].includes(presence[u.id].status) && <span className="text-[10.5px] whitespace-nowrap text-slate-400">{presence[u.id].status === 'idle' ? 'since' : 'at'} {when(presence[u.id].status_since)}</span>}
                          </div>
                        ) : <span className="text-xs text-slate-400">—</span>}</td>
                        <td className="px-3">{u.active ? <Badge tone="neutral">Enabled</Badge> : <Badge tone="closed">Disabled</Badge>}</td>
                        <td className="px-3 text-xs whitespace-nowrap text-slate-500">{fmt(u.last_login) || 'Never'}</td>
                        <td className="px-5 text-right">
                          {locked ? <span className="text-[11px] text-slate-400">Managed in .env</span> : (
                            <RowMenu items={[
                              { label: 'Edit details', icon: Pencil, onClick: () => setForm({ open: true, editing: u }) },
                              !self && { label: 'Reset password', icon: KeyRound, onClick: () => setResetFor(u) },
                              !self && u.role === 'user' && { label: 'Make admin', icon: ShieldCheck, onClick: () => patch(u, { role: 'admin' }, `${u.username} is now an admin`) },
                              !self && u.role === 'admin' && { label: 'Make user', icon: Users, onClick: () => patch(u, { role: 'user' }, `${u.username} is now a user`) },
                              !self && { label: u.active ? 'Disable' : 'Enable', icon: Power, onClick: () => patch(u, { active: !u.active }, `${u.username} ${u.active ? 'disabled — signed out everywhere' : 'enabled'}`) },
                              !self && { label: 'Delete', icon: Trash2, danger: true, onClick: () => setDelFor(u) },
                            ]} />
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <div className="space-y-4">
          {['admin', 'user'].map((r) => (
            <Card key={r} className="p-4">
              <div className="flex items-center gap-2"><RoleBadge role={r} /><span className="text-sm font-semibold text-slate-900">can</span></div>
              <ul className="mt-2.5 space-y-1.5 text-[12.5px] text-slate-600">
                {(r === 'admin'
                  ? ['Everything a user can do', 'Add, edit, disable and delete users', 'Add, edit and delete customers', 'AI assistant intents', 'Edit and reverse entries', 'History, email, RM re-sync', 'Delete uploaded files']
                  : ['Overview, customers, coils, analysis', 'Upload stock files and download them', 'RM entry and RM register', 'Processing Entry from work orders', 'FG Entry and Dispatch', 'Ask Navnidhi Assist']
                ).map((t) => <li key={t} className="flex gap-2"><Check size={14} className="mt-px shrink-0 text-emerald-600" />{t}</li>)}
              </ul>
            </Card>
          ))}
        </div>
      </div>

      <UserForm open={form.open} editing={form.editing} self={form.editing?.id === me.id} onClose={() => setForm({ open: false, editing: null })} onSaved={load} />
      <ResetPassword user={resetFor} onClose={() => setResetFor(null)} onSaved={load} />
      <Modal open={!!delFor} onClose={() => setDelFor(null)} tone="red" icon={Trash2} width="max-w-md" title={`Delete ${delFor?.username}?`}
        subtitle="They can no longer sign in. Their name stays on the entries they made, and the username can be used again."
        footer={<><Button variant="secondary" onClick={() => setDelFor(null)}>Cancel</Button><Button onClick={remove} disabled={busy} variant="destructive">{busy && <Loader2 size={14} className="animate-spin" />}Delete user</Button></>}>
        <p className="text-sm text-slate-600">To block access only for a while, use <b>Disable</b> instead.</p>
      </Modal>
    </>
  )
}

export default function AdminUsers() {
  return <AdminOnly><Users_ /></AdminOnly>
}
