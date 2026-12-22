import clsx from 'clsx'
import {
  AlertTriangle, ArrowDown, ArrowUp, BadgeCheck, Bell, Clock, KeyRound, Loader2, Mail, MoonStar, Plus, RefreshCw, Send, Trash2, XCircle, Zap,
} from 'lucide-react'
import { useState } from 'react'
import { api } from '../../lib/api'
import { useToast } from '../Toast'
import { Button, Card, CardHeader } from '../ui'

const inputCls = 'h-9 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-100'
const n = (v) => (v == null || v === '' ? '—' : Number.isFinite(Number(v)) ? Number(v).toLocaleString('en-IN') : v)

export function ago(iso) {
  if (!iso) return ''
  const s = (Date.now() - new Date(iso).getTime()) / 1000
  if (s < 50) return 'just now'
  if (s < 3600) return `${Math.round(s / 60)} min ago`
  if (s < 86400) return `${Math.round(s / 3600)} h ago`
  return new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })
}

/** Rate-limit rows as small bars (requests per day, tokens per minute …). */
export function LimitBars({ limits, compact }) {
  if (!limits?.length) return null
  return (
    <div className={clsx('grid gap-x-5 gap-y-1.5', compact ? 'sm:grid-cols-2' : '')}>
      {limits.map((l) => {
        const pct = l.limit && l.remaining != null ? Math.max(0, Math.min(100, (Number(l.remaining) / Number(l.limit)) * 100)) : null
        const full = l.refilled
        return (
          <div key={l.label} data-testid="limit-row">
            <div className="flex items-baseline justify-between gap-2 text-[12px]">
              <span className="text-slate-600">{l.label}</span>
              <span className="tabular-nums text-slate-500">
                {full ? <span className="text-emerald-700">refilled</span> : <><b className="text-slate-900">{n(l.remaining)}</b> / {n(l.limit)}</>}
                {l.reset && !full && <span className="text-slate-400"> · refills in {l.reset}</span>}
              </span>
            </div>
            {pct != null && (
              <div className="mt-0.5 h-1.5 overflow-hidden rounded-full bg-slate-100">
                <div className={clsx('h-full rounded-full', full ? 'bg-emerald-500' : pct < 10 ? 'bg-red-500' : pct < 30 ? 'bg-amber-500' : 'bg-emerald-500')} style={{ width: `${full ? 100 : pct}%` }} />
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}

function StatusChip({ k, active }) {
  if (k.status === 'resting') {
    return <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800 ring-1 ring-amber-200"><MoonStar size={11} /> Resting · back in {k.rest_left}</span>
  }
  if (active) return <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 ring-1 ring-emerald-200"><Zap size={11} /> In use</span>
  return <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600"><BadgeCheck size={11} /> Ready</span>
}

export default function KeysCard({ pool, settings, onData }) {
  const toast = useToast()
  const [key, setKey] = useState('')
  const [label, setLabel] = useState('')
  const [adding, setAdding] = useState(false)
  const [busy, setBusy] = useState('')
  const [to, setTo] = useState(null)
  const [savingAlerts, setSavingAlerts] = useState(false)
  if (!pool) return null
  const keys = pool.keys || []
  const activeId = settings?.key_id
  const full = keys.length >= (pool.max || 10)

  const run = async (id, fn, ok) => {
    setBusy(id)
    try {
      const d = await fn()
      onData(d)
      if (ok) toast.success(ok)
      return d
    } catch (e) {
      toast.error('Could not do that', e.message)
      return null
    } finally {
      setBusy('')
    }
  }
  const add = async () => {
    if (!key.trim()) return
    setAdding(true)
    try {
      const d = await api.addKey({ api_key: key.trim(), label: label.trim() })
      onData(d)
      setKey(''); setLabel('')
      toast.success(`${d.label} key added`, d.limit_error ? `Saved, but the live limits could not be read: ${d.limit_error}` : 'Models and limits are saved with the key.')
    } catch (e) {
      toast.error('Key not added', e.message)
    } finally {
      setAdding(false)
    }
  }
  const move = (i, dir) => {
    const ids = keys.map((k) => k.id)
    const j = i + dir
    if (j < 0 || j >= ids.length) return
    ;[ids[i], ids[j]] = [ids[j], ids[i]]
    run('order', () => api.orderKeys(ids))
  }
  const remove = (k) => {
    if (!window.confirm(`Remove the ${k.provider_label} key ${k.hint}?`)) return
    run(k.id, () => api.removeKey(k.id), 'Key removed')
  }
  const check = async (k) => {
    const d = await run(k.id, () => api.checkKey(k.id))
    if (d) (d.ok ? toast.success('Limits updated', `${k.provider_label} ${k.hint}`) : toast.warning('The key answered with a problem', d.error))
  }
  const saveAlerts = async (patch) => {
    setSavingAlerts(true)
    try {
      const d = await api.saveKeyAlerts(patch)
      onData(d)
      setTo(null)
      toast.success('Alert settings saved')
    } catch (e) {
      toast.error('Not saved', e.message)
    } finally {
      setSavingAlerts(false)
    }
  }
  const testMail = async () => {
    setSavingAlerts(true)
    try {
      const r = await api.testKeyAlerts()
      r.ok ? toast.success('Test email sent', `to ${r.to}`) : toast.warning('Test email not sent', r.error)
    } catch (e) {
      toast.error('Test email not sent', e.message)
    } finally {
      setSavingAlerts(false)
    }
  }
  const resting = keys.filter((k) => k.status === 'resting').length
  const allResting = keys.length > 0 && resting === keys.length

  return (
    <Card className="mt-5" data-testid="keys-card">
      <CardHeader icon={KeyRound} title={`API keys · ${keys.length} of ${pool.max || 10}`}
        subtitle="Keys are used one after another (top first; keys of the chosen service before others). When a key's limit is used up the next key answers at once — the used-up key rests until its limit refills and then joins in again. A key is deleted only if the service refuses it or its paid credit is gone." />

      {settings?.switched && (
        <div className="mx-5 mb-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[12.5px] text-amber-900">
          <AlertTriangle size={15} className="mt-0.5 shrink-0" /> All keys of the chosen service are resting — answering with a {keys.find((k) => k.id === activeId)?.provider_label} key until they are back.
        </div>
      )}
      {allResting && (
        <div className="mx-5 mb-3 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-800" data-testid="all-resting">
          <XCircle size={15} className="mt-0.5 shrink-0" /> Every key is used up — the built-in engine answers until the first one is back. Add another key to keep the AI answering.
        </div>
      )}

      {keys.length > 0 ? (
        <ul className="divide-y divide-slate-100 border-y border-slate-100" data-testid="keys-list">
          {keys.map((k, i) => (
            <li key={k.id} className={clsx('px-5 py-3', k.id === activeId && 'bg-emerald-50/30')} data-testid="key-row">
              <div className="flex flex-wrap items-center gap-2">
                <span className="flex h-6 w-6 items-center justify-center rounded-full bg-slate-100 text-[11px] font-bold text-slate-600">{i + 1}</span>
                <span className="text-[13px] font-semibold text-slate-900">{k.label || k.provider_label}</span>
                <code className="rounded bg-slate-100 px-1.5 py-0.5 text-[11.5px] text-slate-600">{k.hint}</code>
                <StatusChip k={k} active={k.id === activeId} />
                <span className="text-[11.5px] text-slate-400">model <span className="font-mono text-slate-600">{k.model || k.recommended || 'default'}</span></span>
                <div className="ml-auto flex items-center gap-0.5">
                  <button type="button" onClick={() => move(i, -1)} disabled={i === 0 || !!busy} aria-label="Move up" className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-30"><ArrowUp size={14} /></button>
                  <button type="button" onClick={() => move(i, 1)} disabled={i === keys.length - 1 || !!busy} aria-label="Move down" className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-30"><ArrowDown size={14} /></button>
                  {k.status === 'resting' && (
                    <Button size="sm" variant="ghost" onClick={() => run(k.id, () => api.editKey(k.id, { wake: true }), 'The key will be tried again')} disabled={!!busy}>Try again now</Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => check(k)} disabled={!!busy} aria-label={`Check limits of ${k.hint}`}>
                    {busy === k.id ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />} Check limits
                  </Button>
                  <button type="button" onClick={() => remove(k)} disabled={!!busy} aria-label={`Remove ${k.hint}`} className="rounded p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600"><Trash2 size={14} /></button>
                </div>
              </div>
              <div className="mt-2 grid gap-3 pl-8 lg:grid-cols-[1fr_220px]">
                <div>
                  {k.limits?.length ? <LimitBars limits={k.limits} compact /> : <div className="text-[12px] text-slate-400">No live limits yet — press “Check limits” (uses 1 request).</div>}
                  {k.reason && k.status === 'resting' && <div className="mt-1 text-[11.5px] text-amber-700">Resting: {k.reason}.</div>}
                  {k.last_error && k.status !== 'resting' && <div className="mt-1 truncate text-[11.5px] text-red-600" title={k.last_error}>Last problem: {k.last_error}</div>}
                </div>
                <div className="space-y-0.5 text-[11.5px] text-slate-500">
                  <div>Used today by Navnidhi: <b className="text-slate-800">{n(k.used?.requests)}</b> requests · {n(k.used?.tokens)} tokens</div>
                  {k.credits?.items?.map((c) => <div key={c.label}>{c.label}: <b className="text-slate-800">{c.value}</b></div>)}
                  <div className="flex items-center gap-1 text-slate-400"><Clock size={11} /> limits {k.limits_at ? `read ${ago(k.limits_at)}` : 'not read yet'}{k.last_used ? ` · last answer ${ago(k.last_used)}` : ''}</div>
                </div>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <div className="border-y border-slate-100 px-5 py-4 text-[13px] text-slate-500">No key yet. Add one below — a free Groq key is enough to start; add more keys (from other Groq accounts or other services) so the AI keeps answering when one is used up.</div>
      )}

      <div className="flex flex-col gap-2 px-5 py-3 sm:flex-row" data-testid="add-key">
        <input value={key} onChange={(e) => setKey(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && add()} disabled={full || adding}
          placeholder={full ? 'You have 10 keys — remove one to add another' : 'Paste another API key (any service) …'} name="nv-ai-new-key" autoComplete="off" spellCheck={false}
          data-lpignore="true" data-1p-ignore="true" data-bwignore="true" data-form-type="other" aria-label="New API key" className={clsx(inputCls, 'flex-1 font-mono')} />
        <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Name (optional), e.g. Groq – Ravi" aria-label="Key name" name="nv-ai-key-label" autoComplete="off" data-lpignore="true" data-1p-ignore="true" data-form-type="other"
          disabled={full || adding} className={clsx(inputCls, 'sm:w-52')} />
        <Button onClick={add} disabled={!key.trim() || full || adding}>{adding ? <Loader2 size={15} className="animate-spin" /> : <Plus size={15} />} {adding ? 'Checking…' : 'Add key'}</Button>
      </div>

      {/* alerts */}
      <div className="grid gap-4 border-t border-slate-100 px-5 py-4 lg:grid-cols-2" data-testid="key-alerts">
        <div>
          <div className="flex items-center gap-2 text-[13px] font-semibold text-slate-800"><Bell size={14} className="text-slate-400" /> Alerts to admins</div>
          <p className="mt-1 text-[12px] text-slate-500">Admins see a notification in the app when a key has ≤10% of its daily limit left, when the assistant switches to the next key, when every key is used up and when a key is removed.</p>
          <label className="mt-2 flex items-center gap-2 text-[12.5px] text-slate-700">
            <input type="checkbox" checked={!!pool.alerts?.email} onChange={(e) => saveAlerts({ email: e.target.checked })} disabled={savingAlerts} className="accent-brand-700" />
            <Mail size={13} className="text-slate-400" /> Also send an email
          </label>
          {pool.alerts?.email && (
            <div className="mt-2 flex gap-2">
              <input value={to ?? pool.alerts?.to ?? ''} onChange={(e) => setTo(e.target.value)} placeholder={pool.mail?.own ? `${pool.mail.own} (the app's mailbox)` : 'admin@company.com, owner@company.com'}
                aria-label="Alert email addresses" className={clsx(inputCls, 'flex-1')} />
              <Button size="sm" variant="secondary" className="h-9" onClick={() => saveAlerts({ to: to ?? '' })} disabled={to == null || savingAlerts}>Save</Button>
              <Button size="sm" variant="secondary" className="h-9" onClick={testMail} disabled={savingAlerts || !pool.mail?.configured}><Send size={13} /> Test</Button>
            </div>
          )}
          {pool.alerts?.email && !pool.mail?.configured && <div className="mt-1 text-[11.5px] text-amber-700">Email is not set up in this app yet (.env), so only in-app notifications are shown.</div>}
        </div>
        <div>
          <div className="text-[13px] font-semibold text-slate-800">Recent key alerts</div>
          {pool.events?.length ? (
            <ul className="mt-1.5 max-h-40 space-y-1.5 overflow-y-auto" data-testid="key-events">
              {pool.events.slice(0, 8).map((e, i) => (
                <li key={i} className="text-[12px]">
                  <span className={clsx('font-medium', { warning: 'text-amber-700', switch: 'text-amber-700', error: 'text-red-700', removed: 'text-red-700' }[e.level] || 'text-slate-700')}>{e.title}</span>
                  <span className="text-slate-400"> · {ago(e.at)}</span>
                  <div className="text-slate-500">{e.text}</div>
                </li>
              ))}
            </ul>
          ) : <div className="mt-1 text-[12px] text-slate-400">Nothing yet.</div>}
        </div>
      </div>
    </Card>
  )
}
