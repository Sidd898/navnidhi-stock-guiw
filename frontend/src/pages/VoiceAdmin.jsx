import clsx from 'clsx'
import {
  AudioLines, CheckCircle2, Ear, Languages, Mic, MicOff, Music2, Play, Plus, RotateCcw, Save, Shield, Speech, UserRound, Volume2, X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useToast } from '../components/Toast'
import { Badge, Button, Card, CardHeader, PageHeader, Segmented, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { play, SOUND_LABELS } from '../lib/sound'
import { Listener, canListen, canSpeak, loadVoices, pickVoice, speak, stopSpeaking, wakeMatcher } from '../lib/speech'
import { useVoice } from '../lib/voice'

const LANG_LABEL = { 'en-IN': 'English (India)', 'en-US': 'English (US)', 'en-GB': 'English (UK)', 'hi-IN': 'Hindi (India)' }
const inputCls = 'h-9 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-100'

function Toggle({ checked, onChange, label }) {
  return (
    <button type="button" onClick={() => onChange(!checked)} aria-pressed={checked} aria-label={label}
      className={clsx('relative h-5 w-9 shrink-0 rounded-full transition', checked ? 'bg-emerald-500' : 'bg-slate-300')}>
      <span className={clsx('absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all', checked ? 'left-4.5' : 'left-0.5')} />
    </button>
  )
}

function Row({ title, hint, children }) {
  return (
    <div className="flex items-start justify-between gap-4 py-3">
      <div className="min-w-0">
        <div className="text-sm font-medium text-slate-800">{title}</div>
        {hint && <div className="mt-0.5 text-xs leading-relaxed text-slate-500">{hint}</div>}
      </div>
      <div className="shrink-0 pt-0.5">{children}</div>
    </div>
  )
}

function Field({ label, hint, children }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-slate-600">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-slate-400">{hint}</span>}
    </label>
  )
}

function Slider({ label, value, min, max, step, onChange, fmt = (v) => v }) {
  return (
    <label className="block">
      <span className="mb-1 flex items-center justify-between text-xs font-medium text-slate-600">{label}<span className="tabular-nums text-slate-400">{fmt(value)}</span></span>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))}
        className="w-full accent-brand-700" />
    </label>
  )
}

/** Editable list of short phrases shown as chips. */
function Chips({ items, onChange, placeholder, tone = 'open' }) {
  const [v, setV] = useState('')
  const add = () => {
    const t = v.trim().replace(/\s+/g, ' ')
    if (t && !items.some((x) => x.toLowerCase() === t.toLowerCase())) onChange([...items, t])
    setV('')
  }
  return (
    <div>
      <div className="flex flex-wrap gap-1.5">
        {items.map((x) => (
          <span key={x} className={clsx('inline-flex items-center gap-1 rounded-md py-0.5 pr-1 pl-2 text-xs font-medium ring-1 ring-inset',
            tone === 'open' ? 'bg-brand-50 text-brand-800 ring-brand-600/15' : 'bg-slate-100 text-slate-600 ring-slate-500/10')}>
            {x}
            <button type="button" onClick={() => onChange(items.filter((y) => y !== x))} className="rounded p-0.5 text-current opacity-60 hover:bg-black/5 hover:opacity-100" aria-label={`Remove ${x}`}><X size={11} /></button>
          </span>
        ))}
        {items.length === 0 && <span className="text-xs text-slate-400">None</span>}
      </div>
      <div className="mt-2 flex gap-2">
        <input value={v} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add() } }}
          placeholder={placeholder} className={inputCls} />
        <Button variant="secondary" type="button" onClick={add} disabled={!v.trim()}><Plus size={15} /> Add</Button>
      </div>
    </div>
  )
}

function PlayBtn({ onClick, busy, title = 'Test' }) {
  return (
    <button type="button" onClick={onClick} title={title} aria-label={title}
      className={clsx('flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ring-1 ring-inset transition',
        busy ? 'bg-violet-600 text-white ring-violet-600' : 'bg-white text-violet-700 ring-slate-200 hover:bg-violet-50')}>
      {busy ? <AudioLines size={15} className="animate-pulse" /> : <Play size={14} fill="currentColor" />}
    </button>
  )
}

/* ------------------------------------------------------------------ wake word test */
function WakeTest({ wake }) {
  const [on, setOn] = useState(false)
  const [heard, setHeard] = useState('')
  const [hit, setHit] = useState(null)
  const [err, setErr] = useState('')
  const lis = useRef(null)
  const match = useMemo(() => wakeMatcher(wake.phrases, wake.also_accept), [wake.phrases, wake.also_accept])
  const matchRef = useRef(match)
  matchRef.current = match

  const stop = useCallback(() => { lis.current?.stop(); lis.current = null; setOn(false) }, [])
  useEffect(() => () => lis.current?.stop(), [])

  const start = () => {
    setHeard(''); setHit(null); setErr('')
    stopSpeaking()
    const l = new Listener({
      lang: wake.lang,
      onText: (t, final, alts) => {
        setHeard(t)
        for (const a of alts) {
          const m = matchRef.current(a)
          if (m) { setHit({ ...m, said: a }); play('wake', { force: true }); l.stop(); setOn(false); return }
        }
        if (final) setHeard(t)
      },
      onError: (e) => { setErr(e === 'not-allowed' ? 'Microphone blocked — allow it in the address bar and try again.' : e === 'unsupported' ? 'This browser cannot listen — use Chrome or Edge.' : `Microphone error: ${e}`); setOn(false) },
    })
    lis.current = l
    l.start()
    setOn(true)
    setTimeout(() => { if (lis.current === l) stop() }, 15000)
  }

  return (
    <div className="rounded-xl bg-slate-50 p-3.5 ring-1 ring-inset ring-slate-200/70">
      <div className="flex items-center gap-3">
        <Button type="button" variant={on ? 'destructive' : 'primary'} onClick={on ? stop : start} disabled={!canListen()}>
          {on ? <><MicOff size={15} /> Stop</> : <><Mic size={15} /> Test wake word</>}
        </Button>
        <div className="min-w-0 flex-1 text-xs text-slate-500">
          {on ? <span className="inline-flex items-center gap-1.5 font-medium text-violet-700"><span className="h-2 w-2 animate-pulse rounded-full bg-violet-500" /> Listening — say “{wake.phrases[0] || 'Hey Navnidhi'}”</span>
            : canListen() ? 'Uses the phrases and language above, before saving.' : 'This browser cannot listen — use Chrome or Edge.'}
        </div>
      </div>
      {(heard || hit || err) && (
        <div className="mt-3 space-y-1.5 text-sm">
          {heard && <div className="text-slate-600">Heard: <span className="font-medium text-slate-900">“{heard}”</span></div>}
          {hit && <div className="flex items-center gap-1.5 font-medium text-emerald-700"><CheckCircle2 size={15} /> Wake phrase recognised ({hit.phrase}){hit.rest ? <span className="font-normal text-slate-500"> · then: “{hit.rest}”</span> : null}</div>}
          {!on && heard && !hit && !err && <div className="text-amber-700">Not recognised as a wake phrase. If the name was heard differently, add that spelling under “Also accept”.</div>}
          {err && <div className="text-red-600">{err}</div>}
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ page */
export default function VoiceAdmin() {
  const toast = useToast()
  const voice = useVoice()
  const [form, setForm] = useState(null)
  const [saved, setSaved] = useState(null)
  const [meta, setMeta] = useState(null)
  const [voices, setVoices] = useState([])
  const [preview, setPreview] = useState(null)
  const [sample, setSample] = useState('Ravi Patil')
  const [sampleText, setSampleText] = useState('Total stock is 891.385 metric tons. Highest is NG with 424.880 metric tons.')
  const [speaking, setSpeaking] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)

  useEffect(() => {
    api.voiceSettings().then((d) => {
      setForm(d.settings); setSaved(d.settings)
      setMeta({ events: d.events, themes: d.themes, langs: d.langs, placeholders: d.placeholders, tones: d.tones || [] })
    }).catch(setErr)
    loadVoices().then(setVoices)
    return () => stopSpeaking()
  }, [])

  // rendered greeting texts for the unsaved form (debounced)
  useEffect(() => {
    if (!form) return undefined
    const t = setTimeout(() => api.previewVoice(form, sample).then(setPreview).catch((e) => setPreview({ error: e.message })), 300)
    return () => clearTimeout(t)
  }, [form, sample])

  const dirty = useMemo(() => form && saved && JSON.stringify(form) !== JSON.stringify(saved), [form, saved])
  useEffect(() => {
    if (!dirty) return undefined
    const h = (e) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', h)
    return () => window.removeEventListener('beforeunload', h)
  }, [dirty])

  const set = (path, value) => setForm((f) => {
    const n = structuredClone(f)
    const ks = path.split('.')
    let o = n
    ks.slice(0, -1).forEach((k) => { o = o[k] })
    o[ks[ks.length - 1]] = value
    return n
  })

  const say = async (key, text) => {
    if (!text) return
    if (speaking === key) { stopSpeaking(); setSpeaking(null); return }
    setSpeaking(key)
    await speak(text, { force: true, voice: form.voice })
    setSpeaking((k) => (k === key ? null : k))
  }

  const save = async () => {
    setBusy(true)
    try {
      const d = await api.saveVoice(form)
      setForm(d.settings); setSaved(d.settings)
      voice.apply?.(d)
      toast.success('Voice & sound settings saved', 'Everyone gets the new voice, greetings and sounds on their next page load.')
    } catch (e) { toast.error('Not saved', e.message) } finally { setBusy(false) }
  }
  const reset = async () => {
    if (!window.confirm('Reset voice, greetings, wake phrases and sounds to the defaults?')) return
    const d = await api.resetVoice()
    setForm(d.settings); setSaved(d.settings)
    voice.apply?.(d)
    toast.success('Defaults restored')
  }

  const langVoices = useMemo(() => {
    const base = (form?.voice?.lang || 'en-IN').split('-')[0]
    const mine = voices.filter((v) => v.lang?.replace('_', '-').startsWith(base))
    const rest = voices.filter((v) => !mine.includes(v))
    return { mine, rest }
  }, [voices, form?.voice?.lang])

  if (err) return <Card className="p-6 text-sm text-red-600">{err.message}</Card>
  if (!form || !meta) return <Spinner />
  const chosen = pickVoice(voices, form.voice.name, form.voice.lang)
  const pv = preview && !preview.error ? preview : null

  return (
    <div className="pb-6">
      <PageHeader eyebrow="Administration" title="Voice & sounds"
        subtitle="The assistant’s name, wake phrase, voice, spoken greetings and the app’s sound effects — for every user."
        actions={(
          <div className="flex items-center gap-2">
            {dirty && <Badge tone="warning" dot>Unsaved changes</Badge>}
            <Button variant="secondary" onClick={reset}><RotateCcw size={15} /> Defaults</Button>
            <Button onClick={save} disabled={!dirty || busy}><Save size={15} /> {busy ? 'Saving…' : 'Save changes'}</Button>
          </div>
        )} />

      {!canListen() && (
        <div className="mb-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          This browser cannot listen to the microphone. Voice wake-up and spoken questions work in Google Chrome and Microsoft Edge.
        </div>
      )}

      <div className="grid gap-6 xl:grid-cols-2">
        {/* ---------------- assistant & wake word */}
        <Card>
          <CardHeader title="Assistant & wake word" icon={Ear} subtitle="What people say to wake the assistant up" />
          <div className="space-y-5 px-5 py-5">
            <Field label="Assistant name" hint="Shown in the AI bar and used in greetings as {assistant}.">
              <input value={form.assistant_name} onChange={(e) => set('assistant_name', e.target.value)} className={inputCls} maxLength={40} />
            </Field>
            <Field label="Wake phrases" hint="A greeting word plus the name — e.g. “Hey Navnidhi”. The name alone is not used, because it is said all day in the office.">
              <Chips items={form.wake.phrases} onChange={(v) => set('wake.phrases', v)} placeholder="e.g. Hey Navnidhi" />
            </Field>
            <Field label="Also accept these spellings of the name" hint="How speech recognition sometimes writes the name. Add what the test below shows if it is missed.">
              <Chips items={form.wake.also_accept} onChange={(v) => set('wake.also_accept', v)} placeholder="e.g. nav nidhi" tone="neutral" />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Listening language" hint="Language the microphone listens in.">
                <select value={form.wake.lang} onChange={(e) => set('wake.lang', e.target.value)} className={inputCls}>
                  {meta.langs.map((l) => <option key={l} value={l}>{LANG_LABEL[l] || l}</option>)}
                </select>
              </Field>
              <Slider label="Wait for the question" value={form.wake.listen_seconds} min={4} max={20} step={1} onChange={(v) => set('wake.listen_seconds', v)} fmt={(v) => `${v} s`} />
            </div>
            <div className="divide-y divide-slate-100 border-y border-slate-100">
              <Row title="Voice wake-up for users" hint="Each person switches it on with the ear button in the AI bar; it keeps listening until they switch it off. Their browser asks for the microphone once.">
                <Toggle checked={form.wake.enabled} onChange={(v) => set('wake.enabled', v)} label="Voice wake-up" />
              </Row>
              <Row title="Follow-up questions" hint="After an answer the assistant keeps listening for a moment, so a next question needs no wake phrase. Silence ends the conversation quietly.">
                <Toggle checked={form.wake.follow_up} onChange={(v) => set('wake.follow_up', v)} label="Follow-up questions" />
              </Row>
              {form.wake.follow_up && (
                <div className="py-3">
                  <Slider label="Follow-up listening time" value={form.wake.follow_up_seconds} min={3} max={15} step={1} onChange={(v) => set('wake.follow_up_seconds', v)} fmt={(v) => `${v} s`} />
                </div>
              )}
            </div>
            <WakeTest wake={form.wake} />
          </div>
        </Card>

        {/* ---------------- AI voice */}
        <Card>
          <CardHeader title="AI voice" icon={Speech} subtitle="How the assistant sounds" />
          <div className="space-y-5 px-5 py-5">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Voice language">
                <select value={form.voice.lang} onChange={(e) => set('voice.lang', e.target.value)} className={inputCls}>
                  {meta.langs.map((l) => <option key={l} value={l}>{LANG_LABEL[l] || l}</option>)}
                </select>
              </Field>
              <Field label="Voice" hint={voices.length ? `${voices.length} voices on this computer` : canSpeak() ? 'Loading voices…' : 'This browser cannot speak'}>
                <select value={form.voice.name} onChange={(e) => set('voice.name', e.target.value)} className={inputCls}>
                  <option value="">Automatic — best for the language</option>
                  {langVoices.mine.length > 0 && <optgroup label={LANG_LABEL[form.voice.lang] || form.voice.lang}>{langVoices.mine.map((v) => <option key={v.name} value={v.name}>{v.name}</option>)}</optgroup>}
                  {langVoices.rest.length > 0 && <optgroup label="Other languages">{langVoices.rest.map((v) => <option key={v.name} value={v.name}>{v.name} ({v.lang})</option>)}</optgroup>}
                  {form.voice.name && !voices.some((v) => v.name === form.voice.name) && <option value={form.voice.name}>{form.voice.name} (not on this computer)</option>}
                </select>
              </Field>
            </div>
            <div className="grid gap-4 sm:grid-cols-3">
              <Slider label="Speed" value={form.voice.rate} min={0.5} max={1.8} step={0.05} onChange={(v) => set('voice.rate', v)} fmt={(v) => `${v.toFixed(2)}×`} />
              <Slider label="Pitch" value={form.voice.pitch} min={0.5} max={1.8} step={0.05} onChange={(v) => set('voice.pitch', v)} fmt={(v) => v.toFixed(2)} />
              <Slider label="Volume" value={form.voice.volume} min={0.1} max={1} step={0.05} onChange={(v) => set('voice.volume', v)} fmt={(v) => `${Math.round(v * 100)}%`} />
            </div>
            <Field label="Test sentence">
              <div className="flex gap-2">
                <input value={sampleText} onChange={(e) => setSampleText(e.target.value)} className={inputCls} />
                <Button type="button" onClick={() => say('sample', sampleText)} variant={speaking === 'sample' ? 'destructive' : 'primary'} disabled={!canSpeak()}>
                  {speaking === 'sample' ? <><X size={15} /> Stop</> : <><Volume2 size={15} /> Test voice</>}
                </Button>
              </div>
            </Field>
            <div className="flex items-start gap-2 rounded-lg bg-slate-50 px-3 py-2.5 text-xs leading-relaxed text-slate-500 ring-1 ring-inset ring-slate-200/70">
              <Languages size={14} className="mt-0.5 shrink-0 text-slate-400" />
              <span>Voices come from each computer’s browser. Now speaking with <b className="text-slate-700">{chosen?.name || 'the default voice'}</b>. On a computer without the chosen voice the closest voice for the language is used — Microsoft Edge has natural Indian-English voices (e.g. Neerja, Prabhat).</span>
            </div>
          </div>
        </Card>

        {/* ---------------- greetings */}
        <Card>
          <CardHeader title="Greetings & replies" icon={UserRound} subtitle="What the assistant says — placeholders are filled in for each person" />
          <div className="space-y-4 px-5 py-5">
            <div className="divide-y divide-slate-100 border-y border-slate-100">
              <Row title="Greet on sign-in" hint="Spoken right after signing in, with the sign-in chime.">
                <Toggle checked={form.greet.on_login} onChange={(v) => set('greet.on_login', v)} label="Greet on sign-in" />
              </Row>
              <Row title="Speak answers" hint="After a spoken question the answer is read aloud as well as shown.">
                <Toggle checked={form.greet.speak_answers} onChange={(v) => set('greet.speak_answers', v)} label="Speak answers" />
              </Row>
            </div>
            <div>
              <div className="mb-1.5 text-xs font-semibold text-slate-700">Greeting tone</div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3" role="radiogroup" aria-label="Greeting tone" data-testid="tone-picker">
                {meta.tones.map((t) => (
                  <button key={t.id} type="button" role="radio" aria-checked={form.greet.tone === t.id} data-tone={t.id}
                    onClick={() => set('greet.tone', t.id)}
                    className={clsx('rounded-lg border px-3 py-2 text-left transition',
                      form.greet.tone === t.id ? 'border-brand-500 bg-brand-50 ring-1 ring-brand-500' : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50')}>
                    <div className={clsx('text-sm font-semibold', form.greet.tone === t.id ? 'text-brand-700' : 'text-slate-800')}>{t.label}</div>
                    <div className="text-[11px] leading-snug text-slate-500">{t.hint}</div>
                  </button>
                ))}
              </div>
              <p className="mt-1.5 text-[11px] text-slate-500">
                {form.greet.tone === 'custom'
                  ? 'Your own words below are spoken exactly as typed.'
                  : 'Everyone is greeted only in this tone — the way people greet each other when they meet. The words change with the time of day and vary a little each time; the reply to the wake phrase uses the same tone.'}
              </p>
            </div>
            {form.greet.tone !== 'custom' && pv && (
              <div className="rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2.5" data-testid="tone-samples">
                <div className="mb-1 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">How it sounds this {pv.day_part} · sample user</div>
                <ul className="space-y-1">
                  {[...(pv.samples || []), pv.user.wake_reply].map((line, i, all) => (
                    <li key={i} className="flex items-center gap-2 text-sm text-slate-700">
                      <PlayBtn busy={speaking === `tone${i}`} onClick={() => say(`tone${i}`, line)} title={`Play: ${line}`} />
                      <span>“{line}”{i === all.length - 1 && <span className="ml-1.5 text-[11px] text-slate-400">— reply to the wake phrase</span>}</span>
                    </li>
                  ))}
                </ul>
                {!form.greet.on_login && <div className="mt-1 text-[11px] text-amber-600">Greet on sign-in is off — nothing is spoken at sign-in.</div>}
              </div>
            )}
            {[
              ['admin', 'Admin sign-in greeting', Shield, pv?.admin.login],
              ['user', 'User sign-in greeting', UserRound, pv?.user.login],
              ['wake_reply', 'Reply to the wake phrase', Ear, pv?.user.wake_reply],
              ['not_heard', 'When no question is heard', MicOff, pv?.user.not_heard],
            ].filter(([k]) => form.greet.tone === 'custom' || k === 'not_heard').map(([k, label, Icon, rendered]) => (
              <Field key={k} label={<span className="inline-flex items-center gap-1.5"><Icon size={13} className="text-slate-400" />{label}</span>}>
                <div className="flex gap-2">
                  <input value={form.greet[k]} onChange={(e) => set(`greet.${k}`, e.target.value)} className={inputCls} maxLength={200} />
                  <PlayBtn busy={speaking === k} onClick={() => say(k, rendered)} title={`Play: ${rendered || ''}`} />
                </div>
                <span className="mt-1 block text-[11px] text-slate-500">
                  {rendered ? <>Says: <span className="font-medium text-slate-700">“{rendered}”</span></> : k === 'admin' || k === 'user' ? (form.greet.on_login ? '' : 'Off') : ''}
                </span>
              </Field>
            ))}
            {preview?.error && <div className="text-xs text-red-600">{preview.error}</div>}
            <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
              {form.greet.tone === 'custom' && <span className="text-xs text-slate-500">Placeholders:</span>}
              {form.greet.tone === 'custom' && meta.placeholders.map((p) => <span key={p.key} title={p.hint} className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600">{`{${p.key}}`}</span>)}
              <span className="ml-auto flex items-center gap-2 text-xs text-slate-500">Sample user
                <input value={sample} onChange={(e) => setSample(e.target.value)} className="h-7 w-32 rounded-md border border-slate-200 px-2 text-xs text-slate-700 outline-none focus:border-brand-500" />
              </span>
            </div>
          </div>
        </Card>

        {/* ---------------- sound effects */}
        <Card>
          <CardHeader title="Sound effects" icon={Music2} subtitle="Short chimes for sign-in, saves, errors and the assistant"
            action={<Toggle checked={form.sounds.enabled} onChange={(v) => set('sounds.enabled', v)} label="Sound effects" />} />
          <div className={clsx('space-y-5 px-5 py-5 transition', !form.sounds.enabled && 'opacity-50')}>
            <div className="grid items-end gap-4 sm:grid-cols-2">
              <Slider label="Volume" value={form.sounds.volume} min={0} max={1} step={0.05} onChange={(v) => set('sounds.volume', v)} fmt={(v) => `${Math.round(v * 100)}%`} />
              <div>
                <span className="mb-1 block text-xs font-medium text-slate-600">Style</span>
                <Segmented value={form.sounds.theme} onChange={(v) => { set('sounds.theme', v); play('success', { force: true, theme: v, volume: form.sounds.volume }) }}
                  options={meta.themes.map((t) => ({ id: t, label: t[0].toUpperCase() + t.slice(1) }))} />
              </div>
            </div>
            <div className="grid gap-x-6 sm:grid-cols-2">
              {meta.events.map((e) => (
                <div key={e} className="flex items-center gap-3 border-b border-slate-100 py-2">
                  <button type="button" onClick={() => play(e, { force: true, theme: form.sounds.theme, volume: form.sounds.volume || 0.6 })}
                    className="flex h-7 w-7 items-center justify-center rounded-md bg-white text-violet-700 ring-1 ring-inset ring-slate-200 hover:bg-violet-50" aria-label={`Play ${SOUND_LABELS[e]}`} title="Play">
                    <Play size={12} fill="currentColor" />
                  </button>
                  <span className="flex-1 text-sm text-slate-700">{SOUND_LABELS[e] || e}</span>
                  <Toggle checked={form.sounds.events[e] !== false} onChange={(v) => set(`sounds.events.${e}`, v)} label={SOUND_LABELS[e]} />
                </div>
              ))}
            </div>
            <p className="text-xs text-slate-500">Everyone can mute sounds and voice for their own computer with the speaker button at the top of the page.</p>
          </div>
        </Card>
      </div>
    </div>
  )
}
