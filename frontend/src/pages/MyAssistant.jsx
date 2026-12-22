import clsx from 'clsx'
import {
  AlertTriangle, Bell, Brain, Clock3, Eraser, FileText, Languages, Lightbulb, Mic, PackageCheck, PackageOpen, Plus, Sparkles, Sun, Trash2, Truck, UserRound,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useToast } from '../components/Toast'
import { Button, Card, CardHeader, PageHeader, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useSnapshot } from '../lib/snapshot'

const LANG_NATIVE = { en: 'English', hi: 'हिंदी · Hindi', mr: 'मराठी · Marathi' }
const SUG_ICON = { fg: PackageCheck, rm: PackageOpen, truck: Truck, alert: AlertTriangle, bell: Bell, file: FileText, sun: Sun }
const SUG_TONE = { warn: 'text-amber-600 bg-amber-50', danger: 'text-red-600 bg-red-50', info: 'text-brand-600 bg-brand-50', ok: 'text-emerald-600 bg-emerald-50' }
const KIND = { fact: { label: 'About you', cls: 'bg-violet-50 text-violet-700' }, pref: { label: 'Preference', cls: 'bg-sky-50 text-sky-700' }, task: { label: 'Reminder', cls: 'bg-amber-50 text-amber-800' } }

/** Ask the floating AI bar something (used by the "Do it" buttons). */
export const askAssistant = (q) => window.dispatchEvent(new CustomEvent('nv:assistant-ask', { detail: { q } }))

function Switch({ checked, onChange }) {
  return (
    <button type="button" onClick={() => onChange(!checked)} aria-pressed={checked}
      className={clsx('relative h-5 w-9 shrink-0 rounded-full transition', checked ? 'bg-emerald-500' : 'bg-slate-300')}>
      <span className={clsx('absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all', checked ? 'left-4.5' : 'left-0.5')} />
    </button>
  )
}

export default function MyAssistant() {
  const toast = useToast()
  const { user } = useAuth()
  const { date } = useSnapshot()
  const [me, setMe] = useState(null)
  const [sugs, setSugs] = useState(null)
  const [text, setText] = useState('')

  const load = () => api.brainMe().then(setMe).catch((e) => toast.error('Could not load', e.message))
  useEffect(() => { load() }, []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (date) api.brainSuggestions(date).then((r) => setSugs(r.items || [])).catch(() => setSugs([])) }, [date])

  const setPref = async (patch) => {
    try { const prefs = await api.brainPrefs(patch); setMe((m) => ({ ...m, prefs })) } catch (e) { toast.error('Not saved', e.message) }
  }
  const add = async () => {
    const t = text.trim()
    if (!t) return
    try { await api.brainRemember(t); setText(''); load(); toast.success('Remembered') } catch (e) { toast.error('Not saved', e.message) }
  }
  const forget = async (id) => { try { await api.brainForget(id); setMe((m) => ({ ...m, facts: m.facts.filter((f) => f.id !== id) })) } catch (e) { toast.error('Could not delete', e.message) } }
  const forgetAll = async () => {
    if (!window.confirm('Delete everything the assistant remembers about you?')) return
    try { await api.brainForgetAll(); load(); toast.success('Memory cleared') } catch (e) { toast.error('Could not clear', e.message) }
  }
  const clearHistory = async () => {
    try { await api.brainClearHistory(); toast.success('Conversation history cleared') } catch (e) { toast.error('Could not clear', e.message) }
  }

  if (!me) return <div className="flex h-64 items-center justify-center"><Spinner /></div>
  const p = me.profile || {}
  const st = me.status || {}
  const prefs = me.prefs || {}
  const hours = (p.busy_hours || []).map((h) => `${((h + 11) % 12) + 1} ${h < 12 ? 'am' : 'pm'}`)

  return (
    <div className="mx-auto max-w-5xl pb-28">
      <PageHeader eyebrow="Assistant" title="My assistant"
        subtitle={`Your personal Navnidhi Assist, ${user?.full_name || user?.username}. It answers in English, हिंदी or मराठी, does your entries by voice and learns how you work.`}
        actions={user?.role === 'admin' ? <Link to="/assistant/brain" className="text-sm font-medium text-brand-700 hover:underline">AI brain settings →</Link> : null} />

      <div className={clsx('mb-5 flex items-center gap-3 rounded-xl border px-4 py-3', st.ai ? 'border-violet-200 bg-violet-50/60' : 'border-slate-200 bg-slate-50')}>
        <Brain size={18} className={st.ai ? 'text-violet-600' : 'text-slate-400'} />
        <div className="text-[13px] text-slate-700">
          {st.ai ? <>AI brain is <b>on</b> — {st.provider_label} · {st.model}. Ask about Navnidhi work — stock, coils, entries, dispatch, reports. It answers in {st.language_label || 'English'}.</>
            : <>Built-in mode — stock questions, voice entries, memory and suggestions work. {user?.role === 'admin' ? <Link to="/assistant/brain" className="font-medium text-brand-700 hover:underline">Connect an AI</Link> : 'Ask your admin to connect an AI'} for free Hindi / Marathi sentences.</>}
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-5">
        <div className="space-y-5 lg:col-span-3">
          <Card>
            <CardHeader icon={Sparkles} title="Suggested for you" subtitle="Also shown at the top of the AI bar when you click into it." />
            {sugs === null ? <div className="p-5"><Spinner /></div> : sugs.length === 0 ? (
              <div className="px-5 py-6 text-sm text-slate-500">Nothing pending right now. 🎉</div>
            ) : (
              <div className="divide-y divide-slate-100">
                {sugs.map((s) => {
                  const I = SUG_ICON[s.icon] || Bell
                  return (
                    <div key={s.title} className="flex items-center gap-3 px-5 py-3">
                      <span className={clsx('flex h-8 w-8 shrink-0 items-center justify-center rounded-lg', SUG_TONE[s.tone] || SUG_TONE.info)}><I size={16} /></span>
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-sm font-medium text-slate-800">{s.title}</div>
                        <div className="truncate text-[12px] text-slate-500">{s.detail}</div>
                      </div>
                      <Button size="sm" variant="secondary" onClick={() => askAssistant(s.query)}>Do it</Button>
                    </div>
                  )
                })}
              </div>
            )}
          </Card>

          <Card>
            <CardHeader icon={Lightbulb} title="What I remember about you" subtitle="Things you told me (“remember that …”, “remind me to …”) and things I picked up while talking."
              action={me.facts.length > 0 && <Button size="sm" variant="danger" onClick={forgetAll}><Eraser size={14} /> Forget all</Button>} />
            <div className="flex gap-2 border-b border-slate-100 px-5 py-3">
              <input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && add()}
                placeholder="e.g. I handle NG and TENNECO billing · call me Ravi · reply in Marathi"
                className="h-9 min-w-0 flex-1 rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100" />
              <Button onClick={add} disabled={!text.trim()}><Plus size={15} /> Add</Button>
            </div>
            {me.facts.length === 0 ? (
              <div className="px-5 py-6 text-sm text-slate-500">Nothing yet. Tell the assistant things like <i>“remember that I look after NG”</i> or <i>“remind me to call Tenneco at 4”</i>.</div>
            ) : (
              <ul className="divide-y divide-slate-100">
                {me.facts.map((f) => (
                  <li key={f.id} className="group flex items-center gap-3 px-5 py-2.5">
                    <span className={clsx('shrink-0 rounded px-1.5 py-0.5 text-[10.5px] font-semibold', (KIND[f.kind] || KIND.fact).cls)}>{(KIND[f.kind] || KIND.fact).label}</span>
                    <span className="min-w-0 flex-1 text-sm text-slate-700">{f.text.replace(/^Reminder:\s*/, '')}</span>
                    <span className="shrink-0 text-[11px] text-slate-400">{f.source === 'learned' ? 'learned' : 'you told me'}</span>
                    <button onClick={() => forget(f.id)} title="Forget this" className="shrink-0 rounded p-1 text-slate-300 hover:bg-red-50 hover:text-red-600"><Trash2 size={14} /></button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        <div className="space-y-5 lg:col-span-2">
          <Card>
            <CardHeader icon={Languages} title="Assistant language" />
            <div className="flex items-center gap-3 p-4" data-testid="assistant-language">
              <span className="rounded-lg border border-brand-200 bg-brand-50/70 px-3 py-2 text-sm font-semibold text-slate-800">{LANG_NATIVE[st.language] || 'English'}</span>
              <span className="text-[12px] text-slate-500"><Mic size={12} className="mr-1 inline -translate-y-px" />Answers, voice and the microphone all use this language. Only the admin can change it (Administration → AI brain).</span>
            </div>
          </Card>
          <Card>
            <CardHeader icon={UserRound} title="Learned from your work" subtitle="From your activity in the last 30 days." />
            <div className="space-y-3 p-5 text-[13px] text-slate-700">
              <div className="flex justify-between"><span className="text-slate-500">Actions</span><b>{p.actions || 0}</b></div>
              {p.top_work?.length > 0 && <div><div className="mb-1 text-slate-500">Mostly does</div><div className="flex flex-wrap gap-1.5">{p.top_work.map((w) => <span key={w} className="rounded-full bg-slate-100 px-2 py-0.5 text-[12px]">{w}</span>)}</div></div>}
              {p.top_customers?.length > 0 && <div><div className="mb-1 text-slate-500">Works most with</div><div className="flex flex-wrap gap-1.5">{p.top_customers.map((w) => <span key={w} className="rounded-full bg-brand-50 px-2 py-0.5 text-[12px] text-brand-700">{w}</span>)}</div></div>}
              {hours.length > 0 && <div className="flex items-center gap-1.5 text-slate-500"><Clock3 size={13} /> Busiest around {hours.join(', ')}</div>}
            </div>
            <div className="space-y-3 border-t border-slate-100 px-5 py-3">
              <div className="flex items-center gap-3"><span className="flex-1 text-[13px] text-slate-700">Let the assistant learn about me</span><Switch checked={prefs.learn !== false} onChange={(v) => setPref({ learn: v })} /></div>
              <div className="flex items-center gap-3"><span className="flex-1 text-[13px] text-slate-700">Show me task suggestions</span><Switch checked={prefs.suggest !== false} onChange={(v) => setPref({ suggest: v })} /></div>
              <Button size="sm" variant="ghost" onClick={clearHistory}><Eraser size={14} /> Clear conversation history</Button>
            </div>
          </Card>
        </div>
      </div>
    </div>
  )
}
