import clsx from 'clsx'
import {
  Bot, Braces, CheckCircle2, FlaskConical, GraduationCap, HelpCircle, ListChecks, MessageSquareText, Plus, RotateCcw, Save, Search,
  Sparkles, Trash2, Wand2, X, AudioLines,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Blocks } from '../components/assistant/Blocks'
import { Reveal, StreamText, useTypewriter } from '../components/assistant/Streaming'
import { Badge, Button, Card, CardHeader, EmptyState, KpiCard, Meter, PageHeader, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { useSnapshot } from '../lib/snapshot'

const PLACEHOLDERS = [
  { key: 'coil', hint: 'a coil — L478, NG 456, batch no.' },
  { key: 'customer', hint: 'a customer — NG, Llabdhi, UB…' },
  { key: 'party', hint: 'a market party — Kingston…' },
  { key: 'period', hint: 'last month, this week, 1–15 Oct…' },
  { key: 'number', hint: '“older than 90 days”, “top 5”' },
  { key: 'severity', hint: 'critical / warning / info' },
]
const SAMPLE = { coil: 'L-478', customer: 'NG', party: 'Kingston Alloys', period: 'last month', number: '90', severity: 'critical' }
const fillSample = (e) => e.replace(/\{(\w+)\}/g, (_, k) => SAMPLE[k] ?? k)

const BLANK = { id: '', name: '', description: '', action: 'metric_report', params: {}, examples: [''], keywords: [], response: '', priority: 5, enabled: true }

function Toggle({ checked, onChange, size = 'md', title }) {
  return (
    <button
      type="button"
      title={title}
      onClick={(e) => { e.stopPropagation(); onChange(!checked) }}
      className={clsx('relative shrink-0 rounded-full transition', checked ? 'bg-emerald-500' : 'bg-slate-300', size === 'sm' ? 'h-4 w-7' : 'h-5 w-9')}
      aria-pressed={checked}
    >
      <span className={clsx('absolute top-0.5 rounded-full bg-white shadow transition-all', size === 'sm' ? 'h-3 w-3' : 'h-4 w-4', checked ? (size === 'sm' ? 'left-3.5' : 'left-4.5') : 'left-0.5')} />
    </button>
  )
}

function Field({ label, hint, children, className }) {
  return (
    <label className={clsx('block', className)}>
      <span className="mb-1 block text-xs font-medium text-slate-600">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-slate-400">{hint}</span>}
    </label>
  )
}
const inputCls = 'h-9 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-100'

/* ---------------------------------------------------------------- test console */
function TestConsole({ date, intents, onOpenIntent, seed }) {
  const [q, setQ] = useState('')
  const [res, setRes] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const inputRef = useRef(null)

  const run = useCallback(async (text) => {
    const query = (text ?? q).trim()
    if (!query || !date) return
    setQ(query)
    setBusy(true)
    setErr(null)
    try { const r = await api.testIntent(date, query); setRes({ ...r, seq: Date.now() }) } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }, [q, date])

  useEffect(() => { if (seed) { run(seed.q); inputRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' }) } }, [seed]) // eslint-disable-line react-hooks/exhaustive-deps

  const winner = res?.response?.intent?.id
  const ents = res ? Object.entries(res.entities || {}).filter(([k]) => !['coil_query'].includes(k)) : []
  const entLabel = (k, v) => {
    if (k === 'coil') return v.id
    if (k === 'coil_candidates') return `${v.length} candidates`
    if (k === 'customer') return v.name
    if (k === 'party') return v.name
    if (k === 'period') return v.label
    return String(v)
  }

  return (
    <Card className="mb-6 overflow-hidden">
      <CardHeader icon={FlaskConical} title="Test console" subtitle="Type a question exactly as a user would — see how it is understood, which intent wins and the answer it produces." />
      <div className="border-b border-slate-100 bg-slate-50/60 px-5 py-3">
        <form onSubmit={(e) => { e.preventDefault(); run() }} className="flex gap-2">
          <div className="relative flex-1">
            <Sparkles size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-violet-500" />
            <input ref={inputRef} value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. show me dispatch of coil no L478" className={clsx(inputCls, 'h-10 pl-9')} spellCheck={false} />
          </div>
          <Button type="submit" disabled={busy || !q.trim()} className="h-10">{busy ? 'Testing…' : 'Test'}</Button>
        </form>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {['dispatch of coil L478', 'wip of llabdhi', 'fg older than 30 days', 'kingston dispatch last month', 'what is running on the line'].map((s) => (
            <button key={s} onClick={() => run(s)} className="rounded-full border border-slate-200 bg-white px-2.5 py-0.5 text-[11.5px] text-slate-500 hover:border-brand-200 hover:text-brand-700">{s}</button>
          ))}
        </div>
      </div>
      {err && <div className="px-5 py-4 text-sm text-red-600">{err}</div>}
      {res && (
        <div className="grid gap-0 lg:grid-cols-[minmax(0,1fr)_380px]">
          <div className="min-w-0 border-slate-100 p-5 lg:border-r">
            <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
              <MessageSquareText size={13} /> Answer preview
              {res.response.matched === false && <Badge tone="warning">Unanswered — falls back</Badge>}
            </div>
            <StreamedPreview key={res.seq} response={res.response} onAsk={run} />
          </div>
          <div className="space-y-4 bg-slate-50/40 p-5">
            <div>
              <div className="mb-1.5 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">Understood as</div>
              <code className="block rounded-lg bg-white px-2.5 py-1.5 text-[12px] text-slate-700 ring-1 ring-slate-200">{res.masked}</code>
              <div className="mt-2 flex flex-wrap gap-1">
                {res.tokens.map((t, i) => <span key={i} className={clsx('rounded px-1.5 py-px text-[11px]', t.startsWith('{') ? 'bg-violet-100 text-violet-700' : 'bg-slate-200/70 text-slate-600')}>{t}</span>)}
              </div>
            </div>
            <div>
              <div className="mb-1.5 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">Entities</div>
              {ents.length ? (
                <div className="flex flex-wrap gap-1.5">
                  {ents.map(([k, v]) => (
                    <span key={k} className="inline-flex items-center gap-1 rounded-md bg-white px-2 py-0.5 text-[11.5px] ring-1 ring-slate-200">
                      <span className="text-slate-400">{k}</span><b className="text-slate-700">{entLabel(k, v)}</b>
                    </span>
                  ))}
                </div>
              ) : <div className="text-[12px] text-slate-400">None detected</div>}
            </div>
            <div>
              <div className="mb-1.5 flex items-center justify-between text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
                Intent ranking <span className="font-normal tracking-normal normal-case">threshold {Math.round(res.threshold * 100)}%</span>
              </div>
              <div className="space-y-1.5">
                {res.ranking.slice(0, 6).map((r) => (
                  <button key={r.id} onClick={() => onOpenIntent(r.id)} className={clsx('block w-full rounded-lg px-2 py-1.5 text-left transition hover:bg-white', r.id === winner && 'bg-white ring-1 ring-emerald-200')}>
                    <div className="flex items-center justify-between gap-2 text-[12px]">
                      <span className={clsx('truncate', r.id === winner ? 'font-semibold text-slate-900' : 'text-slate-600')}>
                        {r.id === winner && <CheckCircle2 size={12} className="mr-1 inline text-emerald-600" />}{r.name}
                      </span>
                      <span className="tabular text-[11px] text-slate-500">{Math.round(r.score * 100)}%</span>
                    </div>
                    <div className="relative mt-1">
                      <Meter value={r.score * 100} height={4} color={r.id === winner ? '#10b981' : r.score >= res.threshold ? '#93c5fd' : '#cbd5e1'} />
                      <span className="absolute -top-0.5 h-2 w-px bg-red-400" style={{ left: `${res.threshold * 100}%` }} />
                    </div>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
      {!res && !err && (
        <div className="px-5 py-6 text-center text-[12.5px] text-slate-400">Results appear here. Click any intent in the ranking to open it in the editor.</div>
      )}
      {intents && null}
    </Card>
  )
}

/* ---------------------------------------------------------------- editor */
function IntentEditor({ intent, actions, isNew, onSave, onDelete, onCancel, onTest, justSaved }) {
  const [f, setF] = useState(intent)
  const [kw, setKw] = useState('')
  const [saving, setSaving] = useState(false)
  const [err, setErr] = useState(null)
  const [saved, setSaved] = useState(!!justSaved)
  const exRefs = useRef([])
  const lastEx = useRef(0)

  const spec = actions.find((a) => a.id === f.action)
  const groups = useMemo(() => {
    const g = {}
    actions.forEach((a) => { (g[a.group] ||= []).push(a) })
    return g
  }, [actions])
  const set = (patch) => { setF((x) => ({ ...x, ...patch })); setSaved(false) }
  const setEx = (i, v) => set({ examples: f.examples.map((e, j) => (j === i ? v : e)) })
  const insertPh = (ph) => {
    const i = Math.min(lastEx.current, f.examples.length - 1)
    const el = exRefs.current[i]
    const cur = f.examples[i] || ''
    const pos = el?.selectionStart ?? cur.length
    const next = `${cur.slice(0, pos)}{${ph}}${cur.slice(pos)}`
    setEx(i, next)
    requestAnimationFrame(() => { el?.focus(); el?.setSelectionRange(pos + ph.length + 2, pos + ph.length + 2) })
  }
  const addKw = () => {
    const parts = kw.split(',').map((s) => s.trim().toLowerCase()).filter(Boolean)
    if (parts.length) set({ keywords: [...new Set([...(f.keywords || []), ...parts])] })
    setKw('')
  }
  const save = async () => {
    setSaving(true)
    setErr(null)
    try {
      await onSave({ ...f, examples: f.examples.filter((e) => e.trim()) })
      setSaved(true)
    } catch (e) { setErr(e.message) } finally { setSaving(false) }
  }

  return (
    <Card className="overflow-hidden">
      <div className="flex items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h3 className="truncate text-sm font-semibold text-slate-900">{isNew ? 'New intent' : f.name || 'Untitled intent'}</h3>
            {!isNew && f.builtin && <Badge tone="neutral">Built-in</Badge>}
            {!isNew && !f.builtin && <Badge tone="info">Custom</Badge>}
          </div>
          <p className="mt-0.5 text-xs text-slate-500">{isNew ? 'Teach the assistant a new way of asking.' : <>ID <code className="text-slate-600">{f.id}</code></>}</p>
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-500">
          {f.enabled ? 'Enabled' : 'Disabled'} <Toggle checked={f.enabled} onChange={(v) => set({ enabled: v })} />
        </div>
      </div>

      <div className="space-y-5 px-5 py-5">
        <div className="grid gap-4 sm:grid-cols-[1fr_180px]">
          <Field label="Intent name"><input value={f.name} onChange={(e) => set({ name: e.target.value })} className={inputCls} placeholder="e.g. Yard stock" /></Field>
          <Field label={`Priority · ${f.priority}`} hint="Breaks ties between similar intents">
            <input type="range" min={1} max={10} value={f.priority} onChange={(e) => set({ priority: Number(e.target.value) })} className="mt-2.5 w-full accent-brand-600" />
          </Field>
        </div>
        <Field label="Description"><input value={f.description || ''} onChange={(e) => set({ description: e.target.value })} className={inputCls} placeholder="What does this intent answer?" /></Field>

        {/* action */}
        <div className="rounded-xl border border-slate-200 bg-slate-50/50 p-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Action (what data to fetch)">
              <select value={f.action} onChange={(e) => set({ action: e.target.value, params: {} })} className={inputCls}>
                {Object.entries(groups).map(([g, list]) => (
                  <optgroup key={g} label={g}>{list.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}</optgroup>
                ))}
              </select>
            </Field>
            {spec?.params?.map((p) => (
              <Field key={p.name} label={p.label} hint={p.help}>
                {p.type === 'select' ? (
                  <select value={f.params?.[p.name] ?? p.default ?? ''} onChange={(e) => set({ params: { ...f.params, [p.name]: e.target.value } })} className={inputCls}>
                    {p.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </select>
                ) : (
                  <input type={p.type === 'number' ? 'number' : 'text'} value={f.params?.[p.name] ?? p.default ?? ''} onChange={(e) => set({ params: { ...f.params, [p.name]: e.target.value } })} className={inputCls} />
                )}
              </Field>
            ))}
          </div>
          {spec && (
            <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] text-slate-500">
              <span>{spec.description}</span>
              {spec.required && <Badge tone="warning">needs a {spec.required}</Badge>}
              {spec.slots?.filter((s) => s !== spec.required).map((s) => <Badge key={s} tone="neutral">optional {s}</Badge>)}
            </div>
          )}
        </div>

        {/* training phrases */}
        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <span className="text-xs font-medium text-slate-600">Training phrases <span className="text-slate-400">· {f.examples.filter((e) => e.trim()).length}</span></span>
            <span className="text-[11px] text-slate-400">Click a placeholder to insert it</span>
          </div>
          <div className="mb-2 flex flex-wrap gap-1.5">
            {PLACEHOLDERS.map((p) => (
              <button key={p.key} type="button" onClick={() => insertPh(p.key)} title={p.hint}
                className="inline-flex items-center gap-1 rounded-md bg-violet-50 px-2 py-0.5 font-mono text-[11.5px] text-violet-700 ring-1 ring-violet-200 hover:bg-violet-100">
                <Braces size={11} />{p.key}
              </button>
            ))}
          </div>
          <div className="space-y-1.5">
            {f.examples.map((e, i) => (
              <div key={i} className="group flex items-center gap-2">
                <input ref={(el) => { exRefs.current[i] = el }} value={e} onFocus={() => { lastEx.current = i }} onChange={(ev) => setEx(i, ev.target.value)}
                  className={clsx(inputCls, 'h-8 text-[13px]')} placeholder="how a user might ask…"
                  onKeyDown={(ev) => { if (ev.key === 'Enter') { ev.preventDefault(); set({ examples: [...f.examples.slice(0, i + 1), '', ...f.examples.slice(i + 1)] }); requestAnimationFrame(() => exRefs.current[i + 1]?.focus()) } }} />
                <button type="button" title="Try this phrase" onClick={() => e.trim() && onTest(fillSample(e))} className="rounded-md p-1.5 text-slate-300 opacity-0 group-hover:opacity-100 hover:bg-slate-100 hover:text-violet-600"><FlaskConical size={14} /></button>
                <button type="button" title="Remove" onClick={() => set({ examples: f.examples.length > 1 ? f.examples.filter((_, j) => j !== i) : [''] })} className="rounded-md p-1.5 text-slate-300 hover:bg-red-50 hover:text-red-500"><X size={14} /></button>
              </div>
            ))}
          </div>
          <button type="button" onClick={() => { set({ examples: [...f.examples, ''] }); requestAnimationFrame(() => exRefs.current[f.examples.length]?.focus()) }}
            className="mt-2 inline-flex items-center gap-1 text-[12px] font-medium text-brand-600 hover:text-brand-800"><Plus size={13} /> Add phrase</button>
        </div>

        {/* keywords */}
        <Field label="Boost keywords" hint="Words that strongly signal this intent (synonyms are understood automatically — e.g. “inventory” = stock).">
          <div className="flex min-h-9 flex-wrap items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 py-1.5 focus-within:border-brand-500 focus-within:ring-2 focus-within:ring-brand-100">
            {(f.keywords || []).map((k) => (
              <span key={k} className="inline-flex items-center gap-1 rounded-md bg-brand-50 px-1.5 py-0.5 text-[12px] text-brand-700">
                {k}<button type="button" onClick={() => set({ keywords: f.keywords.filter((x) => x !== k) })} className="text-brand-400 hover:text-brand-700"><X size={11} /></button>
              </span>
            ))}
            <input value={kw} onChange={(e) => setKw(e.target.value)} onBlur={addKw}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); addKw() } else if (e.key === 'Backspace' && !kw && f.keywords?.length) set({ keywords: f.keywords.slice(0, -1) }) }}
              className="min-w-[120px] flex-1 bg-transparent text-[13px] outline-none" placeholder={f.keywords?.length ? '' : 'type and press Enter'} />
          </div>
        </Field>

        {/* response */}
        <Field label="Response template" hint="Optional. Leave empty to use the built-in answer. Data tables and charts are always attached.">
          <textarea value={f.response || ''} onChange={(e) => set({ response: e.target.value })} rows={3}
            className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-[13px] text-slate-800 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
            placeholder="e.g. Here you go — {summary_line}" />
        </Field>
        {spec?.vars?.length > 0 && (
          <div className="-mt-3 flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-slate-400">Variables:</span>
            {spec.vars.map((v) => (
              <button key={v} type="button" onClick={() => set({ response: `${f.response || ''}{${v}}` })} className="rounded bg-slate-100 px-1.5 py-px font-mono text-[11px] text-slate-600 hover:bg-slate-200">{`{${v}}`}</button>
            ))}
            <span className="text-[11px] text-slate-400">· **bold** and *italic* supported</span>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 bg-slate-50/60 px-5 py-3">
        {!isNew && <Button variant="danger" size="sm" onClick={() => onDelete(f)}><Trash2 size={14} /> Delete</Button>}
        {err && <span className="text-xs text-red-600">{err}</span>}
        {saved && !err && <span className="animate-fade inline-flex items-center gap-1 text-xs text-emerald-600"><CheckCircle2 size={13} /> Saved — live immediately</span>}
        <div className="ml-auto flex gap-2">
          {f.examples.find((e) => e.trim()) && (
            <Button variant="secondary" size="sm" onClick={() => onTest(fillSample(f.examples.find((e) => e.trim())))}><FlaskConical size={14} /> Test</Button>
          )}
          {isNew && <Button variant="ghost" size="sm" onClick={onCancel}>Cancel</Button>}
          <Button size="sm" onClick={save} disabled={saving || !f.name.trim()}><Save size={14} /> {saving ? 'Saving…' : isNew ? 'Create intent' : 'Save changes'}</Button>
        </div>
      </div>
    </Card>
  )
}

/* ---------------------------------------------------------------- page */
export default function AssistantAdmin() {
  const { date } = useSnapshot()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [sel, setSel] = useState(null)          // intent id or '__new__'
  const [filter, setFilter] = useState('')
  const [seed, setSeed] = useState(null)
  const [teach, setTeach] = useState({})        // question -> intent id
  const [flash, setFlash] = useState(null)      // id of the intent that was just saved
  const [rev, setRev] = useState(0)             // bump to remount the editor with fresh data

  const load = useCallback(async () => {
    try {
      const d = await api.intents()
      setData(d)
      setSel((s) => s || d.intents[0]?.id || null)
    } catch (e) { setError(e) }
  }, [])
  useEffect(() => { load() }, [load])

  const actionLabel = useMemo(() => Object.fromEntries((data?.actions || []).map((a) => [a.id, a])), [data])
  const list = useMemo(() => {
    const f = filter.trim().toLowerCase()
    return (data?.intents || []).filter((it) => !f || it.name.toLowerCase().includes(f) || it.examples.some((e) => e.toLowerCase().includes(f)) || it.id.includes(f))
  }, [data, filter])
  const grouped = useMemo(() => {
    const g = {}
    list.forEach((it) => { (g[actionLabel[it.action]?.group || 'Other'] ||= []).push(it) })
    return g
  }, [list, actionLabel])

  if (error) return <EmptyState icon={Bot} title="Could not load the assistant" message={error.message} />
  if (!data) return <Spinner />

  const isNew = sel === '__new__'
  const current = isNew ? BLANK : data.intents.find((i) => i.id === sel)
  const s = data.stats
  const answered = s.total ? Math.round((s.matched / s.total) * 100) : null
  const active = data.intents.filter((i) => i.enabled).length

  const save = async (it) => {
    const res = isNew ? await api.createIntent(it) : await api.updateIntent(sel, it)
    await load()
    setFlash(res.id)
    setSel(res.id)
    setRev((r) => r + 1)
  }
  const del = async (it) => {
    if (!window.confirm(`Delete intent “${it.name}”?${it.builtin ? ' It is built-in — you can bring it back with “Reset to defaults”.' : ''}`)) return
    await api.deleteIntent(it.id)
    setSel(null)
    await load()
  }
  const toggle = async (it, enabled) => {
    await api.updateIntent(it.id, { ...it, enabled })
    await load()
    if (it.id === sel) setRev((r) => r + 1)
  }
  const reset = async () => {
    if (!window.confirm('Reset all intents to the built-in defaults? Custom intents and edits will be lost.')) return
    await api.resetIntents()
    setSel(null)
    await load()
  }
  const teachPhrase = async (q) => {
    const id = teach[q]
    const it = data.intents.find((i) => i.id === id)
    if (!it) return
    await api.updateIntent(it.id, { ...it, examples: [...it.examples, q] })
    setTeach((t) => ({ ...t, [q]: '' }))
    await load()
    setSel(it.id)
    setRev((r) => r + 1)
  }
  const clearLog = async () => {
    if (!window.confirm('Clear the question log and statistics?')) return
    await api.clearAssistantLog()
    await load()
  }
  const topHits = Object.entries(s.hits || {}).sort((a, b) => b[1] - a[1]).slice(0, 6)
  const maxHit = topHits[0]?.[1] || 1

  return (
    <div>
      <PageHeader
        eyebrow="Intelligence"
        title="AI Assistant"
        subtitle="Intents decide how Navnidhi Assist understands questions. Each intent maps the ways people ask to a built-in data action — no code needed."
        actions={(
          <>
            <Button variant="secondary" as={Link} to="/assistant/voice"><AudioLines size={15} /> Voice & sounds</Button>
            <Button variant="secondary" onClick={reset}><RotateCcw size={15} /> Reset to defaults</Button>
            <Button onClick={() => setSel('__new__')}><Plus size={15} /> New intent</Button>
          </>
        )}
      />

      <div className="stagger mb-6 grid grid-cols-2 gap-4 xl:grid-cols-4">
        <KpiCard label="Questions asked" value={String(s.total)} unit="" icon={MessageSquareText} color="#6d5bd0" sub="since the log was cleared" />
        <KpiCard label="Answered" value={answered === null ? '—' : `${answered}%`} unit="" icon={CheckCircle2} color="#10b981" sub={`${s.matched} matched an intent`} />
        <KpiCard label="Active intents" value={String(active)} unit="" icon={ListChecks} color="#1d4f88" sub={`${data.intents.length} total · ${data.actions.length} actions`} />
        <KpiCard label="Unanswered" value={String(s.unanswered.length)} unit="" icon={HelpCircle} color={s.unanswered.length ? '#f59e0b' : '#94a3b8'} sub="teach these below" />
      </div>

      <TestConsole date={date} intents={data.intents} seed={seed} onOpenIntent={(id) => setSel(id)} />

      <div className="grid items-start gap-6 lg:grid-cols-[360px_minmax(0,1fr)]">
        <Card className="overflow-hidden lg:sticky lg:top-4">
          <div className="border-b border-slate-100 px-4 py-3">
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-900">Intents <span className="font-normal text-slate-400">· {data.intents.length}</span></h3>
              <button onClick={() => setSel('__new__')} className="inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:text-brand-800"><Plus size={13} /> New</button>
            </div>
            <div className="relative">
              <Search size={14} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-slate-400" />
              <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by name or phrase…" className={clsx(inputCls, 'h-8 pl-8 text-[13px]')} />
            </div>
          </div>
          <div className="max-h-[calc(100vh-220px)] overflow-y-auto py-1">
            {Object.entries(grouped).map(([g, items]) => (
              <div key={g}>
                <div className="px-4 pt-3 pb-1 text-[10px] font-semibold tracking-widest text-slate-400 uppercase">{g}</div>
                {items.map((it) => (
                  <div key={it.id} role="button" tabIndex={0} onClick={() => { setSel(it.id); setFlash(null) }} onKeyDown={(e) => e.key === 'Enter' && setSel(it.id)}
                    className={clsx('mx-2 flex cursor-pointer items-center gap-3 rounded-lg px-2.5 py-2 transition', sel === it.id ? 'bg-brand-50 ring-1 ring-brand-100' : 'hover:bg-slate-50', !it.enabled && 'opacity-55')}>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[13px] font-medium text-slate-800">{it.name}</div>
                      <div className="truncate text-[11px] text-slate-400">{actionLabel[it.action]?.label} · {it.examples.length} phrases{(s.hits?.[it.id]) ? ` · ${s.hits[it.id]} hits` : ''}</div>
                    </div>
                    {!it.builtin && <Badge tone="info" className="!px-1.5">Custom</Badge>}
                    <Toggle size="sm" checked={it.enabled} onChange={(v) => toggle(it, v)} title={it.enabled ? 'Disable' : 'Enable'} />
                  </div>
                ))}
              </div>
            ))}
            {!list.length && <div className="px-4 py-8 text-center text-xs text-slate-400">No intents match “{filter}”.</div>}
          </div>
        </Card>

        <div className="min-w-0 space-y-6">
          {current ? (
            <IntentEditor key={`${sel}-${rev}`} justSaved={flash === sel} intent={{ ...BLANK, ...current, examples: current.examples?.length ? current.examples : [''] }} actions={data.actions} isNew={isNew}
              onSave={save} onDelete={del} onCancel={() => setSel(data.intents[0]?.id || null)} onTest={(q) => setSeed({ q, t: Date.now() })} />
          ) : (
            <Card><EmptyState icon={Wand2} title="Select an intent" message="Pick an intent on the left to edit it, or create a new one." /></Card>
          )}

          <Card className="overflow-hidden">
            <CardHeader icon={GraduationCap} title="Learn from users" subtitle="Questions the assistant could not match. Attach each one to the right intent as a new training phrase."
              action={s.total > 0 && <Button variant="ghost" size="sm" onClick={clearLog}><Trash2 size={13} /> Clear log</Button>} />
            {s.unanswered.length ? (
              <div className="divide-y divide-slate-100">
                {s.unanswered.slice(0, 12).map((u) => (
                  <div key={u.q} className="flex flex-wrap items-center gap-3 px-5 py-2.5">
                    <HelpCircle size={14} className="text-amber-500" />
                    <span className="min-w-0 flex-1 truncate text-[13px] text-slate-700">“{u.q}”</span>
                    {u.count > 1 && <Badge tone="warning">asked {u.count}×</Badge>}
                    <select value={teach[u.q] || ''} onChange={(e) => setTeach((t) => ({ ...t, [u.q]: e.target.value }))} className="h-8 rounded-lg border border-slate-200 bg-white px-2 text-[12.5px]">
                      <option value="">Choose intent…</option>
                      {data.intents.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
                    </select>
                    <Button size="sm" variant="secondary" disabled={!teach[u.q]} onClick={() => teachPhrase(u.q)}><GraduationCap size={13} /> Teach</Button>
                    <button title="Test" onClick={() => setSeed({ q: u.q, t: Date.now() })} className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-violet-600"><FlaskConical size={14} /></button>
                  </div>
                ))}
              </div>
            ) : (
              <div className="flex items-center gap-2 px-5 py-6 text-[13px] text-slate-500"><CheckCircle2 size={15} className="text-emerald-500" /> Every logged question was answered.</div>
            )}
            <div className="grid gap-0 border-t border-slate-100 md:grid-cols-2">
              <div className="border-slate-100 px-5 py-4 md:border-r">
                <div className="mb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">Most used intents</div>
                {topHits.length ? topHits.map(([id, n]) => (
                  <div key={id} className="mb-2">
                    <div className="flex justify-between text-[12px]"><span className="truncate text-slate-600">{data.intents.find((i) => i.id === id)?.name || id}</span><span className="tabular text-slate-500">{n}</span></div>
                    <Meter value={(n / maxHit) * 100} height={4} color="#6d5bd0" />
                  </div>
                )) : <div className="text-[12px] text-slate-400">No questions yet.</div>}
              </div>
              <div className="px-5 py-4">
                <div className="mb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">Recent questions</div>
                <div className="space-y-1">
                  {(s.recent || []).slice(0, 8).map((r, i) => (
                    <button key={i} onClick={() => setSeed({ q: r.q, t: Date.now() })} className="flex w-full items-center gap-2 rounded-md px-1 py-0.5 text-left text-[12px] hover:bg-slate-50">
                      <span className={clsx('h-1.5 w-1.5 shrink-0 rounded-full', r.matched ? 'bg-emerald-500' : 'bg-amber-500')} />
                      <span className="min-w-0 flex-1 truncate text-slate-600">{r.q}</span>
                      <span className="shrink-0 text-[11px] text-slate-400">{r.intent ? data.intents.find((x) => x.id === r.intent)?.name || r.intent : '—'}</span>
                    </button>
                  ))}
                  {!s.recent?.length && <div className="text-[12px] text-slate-400">No questions yet.</div>}
                </div>
              </div>
            </div>
          </Card>
        </div>
      </div>
    </div>
  )
}

/** Test-console preview streams like the live assistant so authors see exactly what users see. */
function StreamedPreview({ response, onAsk }) {
  const tw = useTypewriter(response.answer, true)
  return (
    <>
      <div className="text-[13.5px] leading-relaxed text-slate-700" onClick={tw.done ? undefined : tw.skip}>
        <StreamText text={response.answer} tokens={tw.tokens} n={tw.n} done={tw.done} />
      </div>
      <Reveal show={tw.done} animate><Blocks blocks={response.blocks} onAsk={onAsk} /></Reveal>
    </>
  )
}
