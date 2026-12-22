import clsx from 'clsx'
import {
  BadgeCheck, Brain, Cpu, Eye, EyeOff, FlaskConical, Globe2, KeyRound, Lightbulb, Loader2, PackageCheck, PackageOpen, RotateCcw, Save,
  ServerCog, ShieldCheck, Sparkles, Truck, UserPlus, FileText, Compass, MoonStar, XCircle, Zap, ScanSearch, Gauge, Wallet, Boxes, Network,
  Check, ScrollText, Wrench, Star, RefreshCw, Languages,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useToast } from '../components/Toast'
import { Button, Card, CardHeader, PageHeader, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { useSnapshot } from '../lib/snapshot'
import { useVoice } from '../lib/voice'
import TestConsole from '../components/assistant/TestConsole'
import KeysCard, { ago } from '../components/assistant/KeysCard'

const inputCls = 'h-9 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-100'

function Toggle({ checked, onChange, disabled }) {
  return (
    <button type="button" disabled={disabled} onClick={() => onChange(!checked)} aria-pressed={checked}
      className={clsx('relative h-5 w-9 shrink-0 rounded-full transition disabled:opacity-40', checked ? 'bg-emerald-500' : 'bg-slate-300')}>
      <span className={clsx('absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all', checked ? 'left-4.5' : 'left-0.5')} />
    </button>
  )
}

const PROVIDER_ICON = { none: ShieldCheck, gemini: Sparkles, openai: Brain, groq: Zap, ollama: Cpu, more: Network }
const PROVIDER_NOTE = {
  none: 'Works offline with the built-in engine: stock questions, voice operations (RM / FG / dispatch), memory and suggestions. Free Hindi / Marathi sentences need an AI provider.',
  gemini: 'Google’s Gemini. A free API key from Google AI Studio is enough for a small team. Best value; very good at Hindi and Marathi.',
  openai: 'OpenAI’s ChatGPT models (pay per use).',
  groq: 'Groq — free key with no card, very fast answers. Free plan: about 30 requests a minute and 1,000 a day per model, enough for a small office. Recommended default model: openai/gpt-oss-120b (good at Hindi and Marathi).',
  more: 'Other AI services: OpenRouter (many free models), Cerebras, Mistral, DeepSeek, xAI Grok, Together, NVIDIA, Hugging Face, Fireworks, Anthropic Claude — or any OpenAI-compatible server. Pick the service in the list, then paste its key.',
  ollama: 'Runs an open model on this computer or one on your network — nothing leaves your premises. Needs a PC with 8 GB+ RAM (a GPU makes it much faster).',
}

const OPS = [
  { id: 'rm_entry', label: 'RM entry (inward coils)', icon: PackageOpen },
  { id: 'fg_entry', label: 'FG entry (finished goods)', icon: PackageCheck },
  { id: 'dispatch', label: 'Dispatch / invoices', icon: Truck },
  { id: 'reverse', label: 'Reverse an entry (admins)', icon: RotateCcw },
  { id: 'statement', label: 'Customer statements', icon: FileText },
  { id: 'navigate', label: 'Open pages by voice', icon: Compass },
  { id: 'users', label: 'Create users (admins)', icon: UserPlus },
  { id: 'end_day', label: 'End the day', icon: MoonStar },
]

const BEHAVIOUR = [
  { id: 'learn', label: 'Learn about each person', hint: 'Remembers what people tell it (and notices their habits) so answers become personal. Everyone can see and delete what it knows on “My assistant”.', icon: Lightbulb },
  { id: 'suggestions', label: 'Suggest tasks', hint: 'Shows “Suggested for you” in the AI bar — reminders, coils waiting for FG, FG ready to dispatch, usual work for this hour.', icon: Sparkles },
  { id: 'share_figures', label: 'Send key stock figures to the AI', hint: 'Lets the AI answer from today’s totals. Turn off if no business figures may leave this computer.', icon: ShieldCheck, ai: true },
]

const KEY_FIELDS = ['has_key', 'key_hint', 'keys_saved', 'key_id', 'key_from_env', 'model_effective', 'provider_effective', 'switched', 'recommended', 'recommended_why', 'keys_count', 'base_url_effective']
// unsaved edits of this page, kept while another page is open (memory only — gone on reload, never stored)
let draft = null
const LANGS = [
  { id: 'en', label: 'English', sub: 'All answers in English' },
  { id: 'hi', label: 'हिंदी', sub: 'Hindi — Devanagari' },
  { id: 'mr', label: 'मराठी', sub: 'Marathi — Devanagari' },
]

const n = (v) => (v == null || v === '' ? '—' : Number.isFinite(Number(v)) ? Number(v).toLocaleString('en-IN') : v)

/** Models · rate limits · credit · today's use — shown after "Detect" and after "Test connection". */
function AccountPanel({ r, model, onPickModel }) {
  const [all, setAll] = useState(false)
  if (!r) return null
  const models = r.models_detail || (r.models || []).map((id) => ({ id }))
  const shown = all ? models : models.slice(0, 12)
  return (
    <div className="grid gap-4 border-t border-slate-100 p-5 lg:grid-cols-3" data-testid="account-panel">
      <div className="lg:col-span-3">
        <div className="mb-2 flex items-center gap-2 text-xs font-semibold tracking-wide text-slate-500 uppercase"><Boxes size={13} /> Models this key can use {models.length > 0 && <span className="font-normal normal-case text-slate-400">· {models.length} · click one to use it</span>}</div>
        {models.length ? (
          <div className="flex flex-wrap gap-1.5">
            {shown.map((m) => (
              <button key={m.id} type="button" onClick={() => onPickModel?.(m.id)} title={m.context ? `${n(m.context)} tokens of context` : m.id}
                className={clsx('inline-flex items-center gap-1 rounded-md px-2 py-1 font-mono text-[11.5px] ring-1 ring-inset transition',
                  m.id === model ? 'bg-brand-700 text-white ring-brand-700' : 'bg-white text-slate-700 ring-slate-200 hover:ring-brand-300')}>
                {m.id === model && <Check size={11} />}{m.id}
                {m.free === true && <span className={clsx('rounded px-1 font-sans text-[10px]', m.id === model ? 'bg-white/20' : 'bg-emerald-50 text-emerald-700')}>free</span>}
                {m.context ? <span className={clsx('font-sans text-[10px]', m.id === model ? 'text-white/70' : 'text-slate-400')}>{Math.round(m.context / 1000)}k</span> : null}
              </button>
            ))}
            {models.length > 12 && <button type="button" onClick={() => setAll((v) => !v)} className="px-2 text-[12px] font-medium text-brand-700 hover:underline">{all ? 'Show fewer' : `Show all ${models.length}`}</button>}
          </div>
        ) : <div className="text-[13px] text-slate-400">{r.models_error || 'The service did not return a model list.'}</div>}
      </div>

      <div className="lg:col-span-2">
        <div className="mb-2 flex items-center gap-2 text-xs font-semibold tracking-wide text-slate-500 uppercase"><Gauge size={13} /> API limits</div>
        {r.limits?.length ? (
          <div className="space-y-2">
            {r.limits.map((l) => {
              const pct = l.limit && l.remaining != null ? Math.max(0, Math.min(100, (Number(l.remaining) / Number(l.limit)) * 100)) : null
              return (
                <div key={l.label}>
                  <div className="flex items-baseline justify-between text-[13px]">
                    <span className="text-slate-700">{l.label}</span>
                    <span className="tabular-nums text-slate-600"><b className="text-slate-900">{n(l.remaining)}</b> left of {n(l.limit)}{l.reset && <span className="text-slate-400"> · resets in {l.reset}</span>}</span>
                  </div>
                  {pct != null && <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100"><div className={clsx('h-full rounded-full', pct < 10 ? 'bg-red-500' : pct < 30 ? 'bg-amber-500' : 'bg-emerald-500')} style={{ width: `${pct}%` }} /></div>}
                </div>
              )
            })}
          </div>
        ) : <div className="text-[13px] text-slate-500">Live limits are not available for this provider.</div>}
        {r.free && <div className="mt-2 text-[12px] text-slate-500">{r.free}</div>}
        {r.limit_error && <div className="mt-2 text-[12px] text-amber-700">{r.limit_error}</div>}
        {r.usage?.requests > 0 && <div className="mt-2 text-[12px] text-slate-500">Used by Navnidhi today: <b>{n(r.usage.requests)}</b> requests · {n(r.usage.tokens)} tokens</div>}
      </div>

      <div>
        <div className="mb-2 flex items-center gap-2 text-xs font-semibold tracking-wide text-slate-500 uppercase"><Wallet size={13} /> Credit</div>
        {r.credits?.items?.length ? (
          <dl className="space-y-1 text-[13px]">
            {r.credits.items.map((c) => <div key={c.label} className="flex justify-between gap-3"><dt className="text-slate-500">{c.label}</dt><dd className="text-right font-medium text-slate-900">{c.value}</dd></div>)}
          </dl>
        ) : null}
        <div className="text-[13px] text-slate-500">{r.credits?.text || (!r.credits?.items?.length ? 'Credit is not available for this provider.' : '')}</div>
      </div>
    </div>
  )
}

export default function BrainAdmin() {
  const toast = useToast()
  const [data, setData] = useState(null)
  const [form, setForm] = useState(null)
  const [key, setKey] = useState('')
  const [showKey, setShowKey] = useState(false)
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [test, setTest] = useState(null)
  const [editKey, setEditKey] = useState(false)     // the saved key is shown; "Change key" opens the field
  const [armed, setArmed] = useState(false)         // field is read-only until clicked — stops the browser filling in a saved password
  const voiceCtx = useVoice()
  const { date } = useSnapshot()
  const [prompt, setPrompt] = useState(null)
  const [showPrompt, setShowPrompt] = useState(false)
  const loadPrompt = () => date && api.adminBrainPrompt(date).then(setPrompt).catch(() => setPrompt(null))
  useEffect(() => { if (showPrompt) loadPrompt() }, [showPrompt, date, data]) // eslint-disable-line react-hooks/exhaustive-deps

  const [pool, setPool] = useState(null)
  const [mods, setMods] = useState({ list: [], detail: [], rec: '', why: '', loading: false, error: '' })
  const [refreshing, setRefreshing] = useState(false)
  const load = () => api.adminBrain().then((d) => {
    setData(d); setPool(d.pool)
    // back on this page with unsaved edits (e.g. a key typed, then another page opened): put them back
    if (draft) {
      const keep = Object.fromEntries(KEY_FIELDS.map((k) => [k, d.settings[k]]))
      setForm({ ...draft.form, ...keep }); setKey(draft.key || ''); setEditKey(!!draft.key); draft = null
    } else { setForm(d.settings); setKey('') }
  }).catch((e) => toast.error('Could not load', e.message))
  useEffect(() => { load() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // key list changed (added, removed, switched, resting …): keep the page's settings in step without losing unsaved edits
  const onKeys = (d) => {
    if (d?.pool) setPool(d.pool)
    if (!d?.settings) return
    setData((old) => {
      if (old && old.settings.provider !== d.settings.provider) { setForm(d.settings); return { ...old, settings: d.settings } }
      setForm((f) => ({ ...f, ...Object.fromEntries(KEY_FIELDS.map((k) => [k, d.settings[k]])) }))
      return old ? { ...old, settings: { ...old.settings, ...Object.fromEntries(KEY_FIELDS.map((k) => [k, d.settings[k]])) } } : old
    })
  }
  const reloadKeys = () => api.adminKeys().then(onKeys).catch(() => {})
  useEffect(() => {
    const t = setInterval(() => { if (!document.hidden) reloadKeys() }, 30000)
    const on = () => reloadKeys()
    window.addEventListener('nv:ai-keys-changed', on)
    return () => { clearInterval(t); window.removeEventListener('nv:ai-keys-changed', on) }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const providers = data?.providers || {}
  const prov = form?.provider || 'none'
  const pinfo = providers[prov] || {}
  const dirty = useMemo(() => form && data && (key || JSON.stringify({ ...form }) !== JSON.stringify({ ...data.settings })), [form, data, key])
  const latest = useRef({})
  latest.current = { form, key, dirty }
  useEffect(() => () => { const l = latest.current; draft = l.dirty && l.form ? { form: l.form, key: l.key } : null }, [])
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))
  const keySaved = (form?.keys_saved || []).includes(prov)
  const cards = Object.entries(providers).filter(([, p]) => p.card)
  const others = Object.entries(providers).filter(([, p]) => !p.card)
  const isOther = !!prov && !providers[prov]?.card
  const pick = (id) => { set('provider', id); set('model', id === data.settings.provider ? data.settings.model : ''); setTest(null); setKey(''); setEditKey(false); setArmed(false) }
  const noKeyNeeded = prov === 'ollama' || prov === 'custom'
  const canPickModel = prov !== 'none' && (noKeyNeeded || !!key.trim() || keySaved || !!form?.key_from_env)
  // the models of the key: read live as soon as a key is typed (or from the saved key) — the field stays disabled until then
  useEffect(() => {
    if (!form || prov === 'none') return undefined
    if (!canPickModel) { setMods({ list: [], detail: [], rec: '', why: '', loading: false, error: '' }); return undefined }
    let live = true
    setMods((m) => ({ ...m, loading: true, error: '' }))
    const t = setTimeout(() => {
      api.keyModels({ provider: prov, api_key: key.trim(), base_url: form.base_url || '' }).then((r) => {
        if (!live) return
        setMods({ list: r.models || [], detail: r.models_detail || [], rec: r.recommended || '', why: r.recommended_why || '', loading: false, error: r.ok ? '' : r.error })
        if (key.trim() && r.ok && r.recommended && (!form.model || !(r.models || []).includes(form.model))) set('model', r.recommended)
      }).catch((e) => live && setMods((m) => ({ ...m, loading: false, error: e.message })))
    }, key.trim() ? 700 : 0)
    return () => { live = false; clearTimeout(t) }
  }, [prov, key, canPickModel, form?.base_url]) // eslint-disable-line react-hooks/exhaustive-deps

  // what was last read about the key in use — shown after a save or a refresh
  const savedKey = pool?.keys?.find((k) => k.id === data?.settings?.key_id && k.provider === prov) || pool?.keys?.find((k) => k.provider === prov)
  const savedPanel = savedKey && (savedKey.limits?.length || savedKey.models_detail?.length || savedKey.credits)
    ? { ok: true, saved: true, models_detail: savedKey.models_detail, limits: savedKey.limits, credits: savedKey.credits, usage: savedKey.used, free: pinfo.free, at: savedKey.limits_at || savedKey.checked_at }
    : null
  const panel = test || savedPanel
  const refreshSaved = async () => {
    if (!savedKey) return
    setRefreshing(true)
    try {
      const d = await api.checkKey(savedKey.id)
      onKeys(d); setTest(null)
      if (!d.ok) toast.warning('The key answered with a problem', d.error)
    } catch (e) { toast.error('Could not refresh', e.message) } finally { setRefreshing(false) }
  }

  const save = async () => {
    setSaving(true)
    try {
      const body = { provider: form.provider, model: form.model, base_url: form.base_url, temperature: form.temperature, timeout: form.timeout,
        general: form.general, learn: form.learn, suggestions: form.suggestions, share_figures: form.share_figures, operations: form.operations,
        custom_prompt: form.custom_prompt || '', language: form.language || 'en' }
      if (key.trim()) Object.assign(body, { api_key: key.trim(), models_detail: mods.detail, recommended: mods.rec })
      const d = await api.saveAdminBrain(body)
      setData(d); setForm(d.settings); setPool(d.pool); setKey(''); setEditKey(false); setArmed(false); draft = null
      voiceCtx.reload?.()                  // the voice follows the assistant language
      toast.success('AI brain saved', d.settings.provider === 'none' ? 'Using the built-in engine only.' : `${providers[d.settings.provider]?.label} · ${d.settings.model_effective}`)
    } catch (e) { toast.error('Not saved', e.message) } finally { setSaving(false) }
  }

  const clearKey = async () => {
    try {
      if (!window.confirm(`Remove the ${pinfo.label} key ${form.key_hint}?`)) return
      const d = await api.saveAdminBrain({ provider: prov, clear_key: true, key_id: savedKey?.id })
      setData(d); setForm(d.settings); setPool(d.pool); setTest(null); toast.success('Key removed')
    } catch (e) { toast.error('Could not remove the key', e.message) }
  }

  const runTest = async () => {
    setTesting(true); setTest(null)
    try {
      const r = await api.testAdminBrain({ provider: prov, model: form.model, base_url: form.base_url, temperature: form.temperature, ...(key.trim() ? { api_key: key.trim() } : {}) })
      setTest(r)
      reloadKeys()                       // the test's limits / models are saved with the key
    } catch (e) { setTest({ ok: false, error: e.message, models: [] }) } finally { setTesting(false) }
  }

  if (!form) return <div className="flex h-64 items-center justify-center"><Spinner /></div>

  return (
    <div className="mx-auto max-w-5xl pb-28">
      <PageHeader eyebrow="Assistant" title="AI brain"
        subtitle="Choose the AI that powers Navnidhi Assist — Navnidhi questions in plain words, Hindi and Marathi conversation, and smarter understanding of voice operations."
        actions={<>
          <Link to="/assistant/me" className="text-sm font-medium text-brand-700 hover:underline">My assistant →</Link>
          <Button onClick={save} disabled={!dirty || saving}>{saving ? <Loader2 size={15} className="animate-spin" /> : <Save size={15} />} Save</Button>
        </>} />

      {/* provider */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {[...cards, ['more', { label: 'Other AI service' }]].map(([id, p]) => {
          const I = PROVIDER_ICON[id] || Brain
          const on = id === 'more' ? isOther : prov === id
          return (
            <button key={id} onClick={() => (id === 'more' ? (!isOther && pick(others[0]?.[0])) : pick(id))}
              className={clsx('rounded-xl border p-4 text-left transition', on ? 'border-brand-500 bg-brand-50/60 ring-2 ring-brand-100' : 'border-slate-200 bg-white hover:border-brand-200')}>
              <div className="flex items-center gap-2">
                <span className={clsx('flex h-8 w-8 items-center justify-center rounded-lg', on ? 'bg-brand-700 text-white' : 'bg-slate-100 text-slate-500')}><I size={16} /></span>
                <span className="text-sm font-semibold text-slate-900">{p.label}</span>
                {p.badge && <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">{p.badge}</span>}
              </div>
              {id === 'more' && isOther && <div className="mt-1 text-[12px] font-medium text-brand-700">{providers[prov]?.label}</div>}
              {(data.settings.keys_saved || []).includes(id) && <div className="mt-2 inline-flex items-center gap-1 text-[11px] font-medium text-emerald-700"><KeyRound size={11} /> key saved</div>}
              {(data.settings.provider === id || (id === 'more' && !providers[data.settings.provider]?.card)) && <div className="mt-2 ml-2 inline-flex items-center gap-1 text-[11px] font-medium text-brand-700"><BadgeCheck size={11} /> in use</div>}
            </button>
          )
        })}
      </div>
      {isOther && (
        <label className="mt-3 flex items-center gap-2 text-[13px] text-slate-600">Service
          <select value={prov} onChange={(e) => pick(e.target.value)} className={clsx(inputCls, 'w-auto')} aria-label="Other AI service">
            {others.map(([id, p]) => <option key={id} value={id}>{p.label}{p.badge ? ` — ${p.badge}` : ''}{(data.settings.keys_saved || []).includes(id) ? ' · key saved' : ''}</option>)}
          </select>
        </label>
      )}
      <p className="mt-3 text-[13px] text-slate-500">{isOther ? PROVIDER_NOTE.more : PROVIDER_NOTE[prov]}</p>

      {prov !== 'none' && (
        <Card className="mt-5">
          <CardHeader icon={ServerCog} title="Connection" subtitle={pinfo.help} />
          <div className="grid gap-4 p-5 sm:grid-cols-2">
            {prov !== 'ollama' && (
              <div className="block sm:col-span-2">
                <span className="mb-1 block text-xs font-medium text-slate-600">API key</span>
                {keySaved && !editKey ? (
                  <div className="flex flex-wrap gap-2">
                    <div className={clsx(inputCls, 'flex flex-1 items-center gap-2 bg-slate-50 font-mono')} data-testid="saved-key">
                      <KeyRound size={14} className="shrink-0 text-emerald-600" />
                      <span className="truncate">{savedKey?.hint || form.key_hint}</span>
                      <span className="ml-auto shrink-0 font-sans text-[11px] font-medium text-emerald-700">Saved{savedKey?.label ? ` · ${savedKey.label}` : ''}</span>
                    </div>
                    <Button variant="secondary" onClick={() => { setEditKey(true); setArmed(true) }}>Change key</Button>
                    <Button variant="danger" onClick={clearKey}>Remove key</Button>
                  </div>
                ) : (
                  <div className="flex gap-2">
                    <div className="relative flex-1">
                      {/* type="text" + CSS masking: browsers only fill saved passwords into type="password" fields */}
                      <input type="text" name="nv-ai-service-key" value={key} onChange={(e) => setKey(e.target.value)}
                        readOnly={!armed} onFocus={() => setArmed(true)} autoFocus={editKey && keySaved}
                        autoComplete="off" autoCorrect="off" autoCapitalize="off" spellCheck={false}
                        data-lpignore="true" data-1p-ignore="true" data-bwignore="true" data-form-type="other" aria-label="API key"
                        placeholder={form.key_from_env ? `From .env (${form.key_hint}) — paste a key to use instead` : 'Paste the key here'}
                        style={showKey || !key ? undefined : { WebkitTextSecurity: 'disc' }}
                        className={clsx(inputCls, 'pr-9 font-mono')} />
                      <button type="button" onClick={() => setShowKey((v) => !v)} className="absolute top-2 right-2 text-slate-400 hover:text-slate-600" aria-label={showKey ? 'Hide key' : 'Show key'}>{showKey ? <EyeOff size={16} /> : <Eye size={16} />}</button>
                    </div>
                    {keySaved && <Button variant="ghost" onClick={() => { setEditKey(false); setKey('') }}>Cancel</Button>}
                  </div>
                )}
                <span className="mt-1 block text-[11px] text-slate-400">Kept on this server only (backend/data/ai_keys.json) and never shown again in full. A new key here goes first in the API keys list below. {pinfo.key_env && <>You can also put {pinfo.key_env} in the .env file.</>}</span>
              </div>
            )}
            <label className="block" data-testid="model-field">
              <span className="mb-1 flex items-center gap-1.5 text-xs font-medium text-slate-600">Model {mods.loading && <Loader2 size={11} className="animate-spin text-slate-400" />}</span>
              <select value={form.model || ''} onChange={(e) => set('model', e.target.value)} disabled={!canPickModel || mods.loading} aria-label="Model"
                className={clsx(inputCls, 'disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-400')}>
                {!canPickModel ? <option value="">Enter the API key first</option> : mods.loading && !mods.list.length ? <option value={form.model || ''}>Reading the models of this key…</option> : (
                  <>
                    <option value="">Automatic — {mods.rec || pinfo.models?.[0] || 'service default'}</option>
                    {mods.rec && <option value={mods.rec}>★ {mods.rec} (recommended)</option>}
                    {mods.detail.filter((m) => m.id !== mods.rec).map((m) => (
                      <option key={m.id} value={m.id}>{m.id}{m.free === true ? ' · free' : ''}{m.context ? ` · ${Math.round(m.context / 1000)}k` : ''}</option>
                    ))}
                    {form.model && form.model !== mods.rec && !mods.list.includes(form.model) && <option value={form.model}>{form.model}</option>}
                  </>
                )}
              </select>
              {!canPickModel ? (
                <span className="mt-1 block text-[11px] text-slate-400">Paste the API key above — the models it can use appear here automatically.</span>
              ) : mods.error ? (
                <span className="mt-1 block text-[11px] text-red-600">{mods.error}</span>
              ) : mods.rec ? (
                <span className="mt-1 block text-[11px] text-slate-500" data-testid="model-recommended">
                  <Star size={10} className="mr-0.5 inline -translate-y-px fill-amber-400 text-amber-500" /> Recommended: <b className="font-mono text-slate-700">{mods.rec}</b> — {mods.why}.
                  {(form.model || '') !== mods.rec && <button type="button" onClick={() => set('model', mods.rec)} className="ml-1 font-medium text-brand-700 hover:underline">Use it</button>}
                  {mods.list.length > 0 && <span className="text-slate-400"> · {mods.list.length} models on this key</span>}
                </span>
              ) : <span className="mt-1 block text-[11px] text-slate-400">{mods.list.length} models on this key.</span>}
            </label>
            {prov !== 'gemini' && (
              <label className="block">
                <span className="mb-1 block text-xs font-medium text-slate-600">{prov === 'ollama' ? 'Ollama address' : prov === 'custom' ? 'Server address' : 'Server address (optional)'}</span>
                <input value={form.base_url || ''} onChange={(e) => set('base_url', e.target.value)} placeholder={prov === 'ollama' ? 'http://localhost:11434' : pinfo.base || 'http://localhost:1234/v1'} className={inputCls} spellCheck={false} />
              </label>
            )}
            <label className="block">
              <span className="mb-1 block text-xs font-medium text-slate-600">Creativity · {Number(form.temperature ?? 0.3).toFixed(1)}</span>
              <input type="range" min="0" max="1.2" step="0.1" value={form.temperature ?? 0.3} onChange={(e) => set('temperature', Number(e.target.value))} className="w-full accent-brand-700" />
              <span className="block text-[11px] text-slate-400">Low = exact and predictable (recommended for operations).</span>
            </label>
            <label className="block">
              <span className="mb-1 block text-xs font-medium text-slate-600">Wait for an answer up to (seconds)</span>
              <input type="number" min="10" max="120" value={form.timeout ?? 40} onChange={(e) => set('timeout', Number(e.target.value))} className={inputCls} />
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-3 border-t border-slate-100 px-5 py-3">
            <Button variant="secondary" onClick={runTest} disabled={testing}>{testing ? <Loader2 size={15} className="animate-spin" /> : <FlaskConical size={15} />} Test connection</Button>
            {test && (test.ok ? (
              <div className="flex min-w-0 items-center gap-2 text-[13px] text-emerald-700">
                <BadgeCheck size={16} className="shrink-0" />
                <span className="truncate">Works · {test.model} · {test.ms} ms — “{test.reply}”</span>
              </div>
            ) : (
              <div className="flex min-w-0 items-center gap-2 text-[13px] text-red-600"><XCircle size={16} className="shrink-0" /><span className="truncate" title={test.error}>{test.error}</span></div>
            ))}
            {test?.models?.length > 0 && <span className="text-[12px] text-slate-400">{test.models.length} models available — details below</span>}
          </div>
          {panel && !test && (
            <div className="flex items-center gap-2 border-t border-slate-100 px-5 pt-3 text-[12px] text-slate-500" data-testid="saved-details">
              <BadgeCheck size={14} className="text-emerald-600" /> Saved details of the key in use ({savedKey.hint}) · limits read {panel.at ? ago(panel.at) : '—'}
              <button type="button" onClick={refreshSaved} disabled={refreshing} className="inline-flex items-center gap-1 font-medium text-brand-700 hover:underline disabled:opacity-50">
                {refreshing ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />} Refresh
              </button>
            </div>
          )}
          {panel && (panel.ok || panel.models?.length || panel.limits?.length || panel.credits) && <AccountPanel r={panel} model={form.model || form.model_effective} onPickModel={(m) => set('model', m)} />}
        </Card>
      )}

      <KeysCard pool={pool} settings={data.settings} onData={onKeys} />

      {/* how answers are made */}
      <div className={clsx('mt-5 flex items-start gap-3 rounded-xl border px-4 py-3 text-[13px]', data.settings.has_key || ['ollama', 'custom'].includes(data.settings.provider) && data.settings.provider !== 'none'
        ? 'border-emerald-200 bg-emerald-50/60 text-emerald-900' : 'border-slate-200 bg-white text-slate-600')} data-testid="brain-mode">
        <Brain size={18} className="mt-0.5 shrink-0" />
        {data.settings.provider !== 'none' && (data.settings.has_key || ['ollama', 'custom'].includes(data.settings.provider)) ? (
          <div><b>AI answers every message</b> ({providers[data.settings.provider]?.label} · {data.settings.model_effective}). It reads the real stock data through tools
            (coils, aging, reconciliation issues, FG pending, the built-in reports) and starts entries for people. The built-in engine answers only
            when the AI cannot be reached or a free limit is used up — the answer then says so.</div>
        ) : (
          <div><b>Built-in engine</b> answers (fixed phrases and reports). Paste an API key above — Groq is free — and the AI will answer every message instead.</div>
        )}
      </div>

      <Card className="mt-5">
        <CardHeader icon={Languages} title="Assistant language" subtitle="The assistant answers only in this language — typed and spoken answers, questions and confirmations — whatever language people write or speak in. It never switches by itself; only an admin can change it here." />
        <div className="grid gap-2 px-5 pb-5 sm:grid-cols-3" role="radiogroup" aria-label="Assistant language">
          {LANGS.map((l) => (
            <button key={l.id} type="button" role="radio" aria-checked={(form.language || 'en') === l.id} onClick={() => set('language', l.id)}
              className={clsx('rounded-lg border px-3 py-2.5 text-left transition', (form.language || 'en') === l.id ? 'border-brand-500 bg-brand-50/70 ring-2 ring-brand-100' : 'border-slate-200 bg-white hover:border-brand-200')}>
              <div className="flex items-center gap-1.5 text-sm font-semibold text-slate-800">{l.label}{(data.settings.language || 'en') === l.id && <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">in use</span>}</div>
              <div className="text-[11px] text-slate-400">{l.sub}</div>
            </button>
          ))}
        </div>
        <p className="-mt-2 px-5 pb-4 text-[11.5px] text-slate-400">With an API key the AI writes every answer in this language. The built-in engine (no key) shows its stock reports in English.</p>
      </Card>

      <TestConsole />

      <Card className="mt-5">
        <CardHeader icon={ScrollText} title="Master prompt" subtitle="What the AI is told about Navnidhi, this app, the person and their data before every question. Add your own rules below." />
        <div className="space-y-3 px-5 pb-5">
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-slate-600">Your extra instructions (optional)</span>
            <textarea value={form.custom_prompt || ''} onChange={(e) => set('custom_prompt', e.target.value)} rows={4} maxLength={4000} aria-label="Extra instructions"
              placeholder={'e.g. Always show weights in MT and kg. Call customers by their full name. Mention FG older than 60 days as urgent.'}
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 outline-none placeholder:text-slate-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-100" />
            <span className="mt-1 block text-[11px] text-slate-400">Added at the end of the master prompt. {(form.custom_prompt || '').length}/4000</span>
          </label>
          <button type="button" onClick={() => setShowPrompt((v) => !v)} className="inline-flex items-center gap-1.5 text-[13px] font-medium text-brand-700 hover:underline">
            <ScrollText size={14} /> {showPrompt ? 'Hide' : 'Show'} the full master prompt
          </button>
          {showPrompt && (
            prompt ? (
              <div>
                <div className="mb-1.5 flex flex-wrap items-center gap-1.5 text-[11.5px] text-slate-500">
                  <Wrench size={12} /> Tools the AI can use:
                  {prompt.tools.map((t) => <code key={t} className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-700">{t}</code>)}
                  <span className="ml-auto">≈ {prompt.approx_tokens.toLocaleString('en-IN')} tokens{dirty ? ' · save to see your changes' : ''}</span>
                </div>
                <pre data-testid="master-prompt" className="max-h-96 overflow-auto rounded-lg border border-slate-200 bg-slate-50 p-3 text-[11.5px] leading-relaxed whitespace-pre-wrap text-slate-700">{prompt.prompt}</pre>
              </div>
            ) : <div className="flex items-center gap-2 text-[13px] text-slate-400"><Loader2 size={14} className="animate-spin" /> Loading…</div>
          )}
        </div>
      </Card>

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader icon={Brain} title="Behaviour" />
          <div className="divide-y divide-slate-100">
            <div className="flex items-start gap-3 px-5 py-3.5" data-testid="scope-row">
              <ShieldCheck size={16} className="mt-0.5 shrink-0 text-emerald-600" />
              <div className="min-w-0 flex-1">
                <div className="text-sm font-medium text-slate-800">Only Navnidhi work <span className="ml-1 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">always on</span></div>
                <div className="text-[12px] text-slate-500">Questions outside the system — program code, general knowledge (“currency of the UK”), news, maths homework, jokes … — are politely refused in the assistant language. Written into the master prompt and checked again by the app, so no AI model can answer them.</div>
              </div>
            </div>
            {BEHAVIOUR.map((b) => (
              <div key={b.id} className="flex items-start gap-3 px-5 py-3.5">
                <b.icon size={16} className="mt-0.5 shrink-0 text-violet-500" />
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium text-slate-800">{b.label}{b.ai && prov === 'none' && <span className="ml-2 text-[11px] font-normal text-slate-400">needs an AI provider</span>}</div>
                  <div className="text-[12px] text-slate-500">{b.hint}</div>
                </div>
                <Toggle checked={form[b.id] !== false} onChange={(v) => set(b.id, v)} />
              </div>
            ))}
          </div>
        </Card>
        <Card>
          <CardHeader icon={PackageOpen} title="Voice operations" subtitle="What the assistant may do for people. It always shows a preview and saves only after they say yes — and only what their role allows." />
          <div className="divide-y divide-slate-100">
            {OPS.map((o) => (
              <div key={o.id} className="flex items-center gap-3 px-5 py-3">
                <o.icon size={16} className="shrink-0 text-brand-600" />
                <span className="flex-1 text-sm text-slate-700">{o.label}</span>
                <Toggle checked={form.operations?.[o.id] !== false} onChange={(v) => set('operations', { ...form.operations, [o.id]: v })} />
              </div>
            ))}
          </div>
        </Card>
      </div>

      {dirty && (
        <div className="fixed inset-x-0 bottom-24 z-20 flex justify-center px-4 lg:left-64">
          <div className="animate-pop flex items-center gap-3 rounded-full border border-slate-200 bg-white px-4 py-2 shadow-xl">
            <span className="text-[13px] text-slate-600">Unsaved changes</span>
            <Button size="sm" variant="ghost" onClick={() => { setForm(data.settings); setKey(''); setTest(null); setEditKey(false); setArmed(false) }}>Undo</Button>
            <Button size="sm" onClick={save} disabled={saving}>{saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} Save</Button>
          </div>
        </div>
      )}
    </div>
  )
}
