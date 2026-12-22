import clsx from 'clsx'
import {
  ArrowUp, AudioLines, BookPlus, Brain, Cpu, Ear, FlaskConical, Gauge, Loader2, Mic, MicOff, RotateCcw, Save, Trash2, Volume2,
  VolumeX, Wand2,
} from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api'
import { useSnapshot } from '../../lib/snapshot'
import { Recognition, speak, stopSpeaking } from '../../lib/speech'
import { useVoice } from '../../lib/voice'
import { useToast } from '../Toast'
import { Button, Card, CardHeader } from '../ui'
import { Blocks, Md } from './Blocks'

const MIC_LANGS = [
  { id: 'en-IN', label: 'English (India)' },
  { id: 'hi-IN', label: 'हिंदी' },
  { id: 'mr-IN', label: 'मराठी' },
]
const SPEAK_TAG = { hi: 'hi-IN', mr: 'mr-IN' }
const KIND = {
  customer: 'Customer name', party: 'Market party', number: 'Number', grade: 'Grade', coil: 'Coil number', spelling: 'Spelling',
  term: 'Term', taught: 'Your correction',
}
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** Text with some phrases marked (what was changed, or what it was changed into). */
function Marked({ text, marks, tone }) {
  const list = [...new Set((marks || []).filter(Boolean))].sort((a, b) => b.length - a.length)
  if (!text || !list.length) return text || null
  const parts = String(text).split(new RegExp(`(${list.map(esc).join('|')})`, 'gi'))
  return parts.map((p, i) => (list.some((m) => m.toLowerCase() === p.toLowerCase())
    ? <mark key={i} className={clsx('rounded px-0.5', tone === 'from' ? 'bg-amber-100 text-amber-900 line-through decoration-amber-500/60' : 'bg-emerald-100 font-semibold text-emerald-800')}>{p}</mark>
    : <span key={i}>{p}</span>))
}

/** Microphone loudness 0-100 from the sound card (independent of speech recognition). */
function useMicLevel(active) {
  const [level, setLevel] = useState(0)
  const [err, setErr] = useState('')
  useEffect(() => {
    if (!active) { setLevel(0); return undefined }
    let stream; let ctx; let raf; let alive = true
    setErr('')
    if (!navigator.mediaDevices?.getUserMedia) { setErr('This browser cannot measure the microphone level'); return undefined }
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: false, autoGainControl: false } }).then((s) => {
      if (!alive) { s.getTracks().forEach((t) => t.stop()); return }
      stream = s
      ctx = new (window.AudioContext || window.webkitAudioContext)()
      const an = ctx.createAnalyser()
      an.fftSize = 1024
      ctx.createMediaStreamSource(s).connect(an)
      const buf = new Float32Array(an.fftSize)
      let last = 0
      const tick = (t) => {
        an.getFloatTimeDomainData(buf)
        let sum = 0
        for (let i = 0; i < buf.length; i += 1) sum += buf[i] * buf[i]
        const db = 20 * Math.log10(Math.sqrt(sum / buf.length) || 1e-8)
        if (t - last > 60) { setLevel(Math.max(0, Math.min(100, Math.round((db + 60) * 2)))); last = t }   // -60 dB → 0 · -10 dB → 100
        raf = requestAnimationFrame(tick)
      }
      raf = requestAnimationFrame(tick)
    }).catch((e) => setErr(e?.name === 'NotAllowedError' ? 'Microphone blocked — allow it in the address bar' : 'No microphone found'))
    return () => { alive = false; cancelAnimationFrame(raf); stream?.getTracks().forEach((t) => t.stop()); ctx?.close?.() }
  }, [active])
  return { level, err }
}

/** A level bar with a draggable threshold line. */
function ThresholdBar({ label, icon: I, value, peak, threshold, onThreshold, display, status, ok, testid, max = 95 }) {
  return (
    <div data-testid={testid}>
      <div className="flex items-center justify-between text-[12px]">
        <span className="flex items-center gap-1.5 font-medium text-slate-700"><I size={13} className="text-slate-400" />{label}</span>
        <span className="tabular-nums text-slate-500" data-testid={`${testid}-value`}>{display}</span>
      </div>
      <div className="relative mt-1.5 h-3 overflow-hidden rounded-full bg-slate-100">
        <div className={clsx('absolute inset-y-0 left-0 rounded-full transition-[width] duration-75', ok ? 'bg-gradient-to-r from-emerald-400 to-emerald-500' : 'bg-gradient-to-r from-amber-300 to-amber-400')}
          style={{ width: `${Math.max(0, Math.min(100, value || 0))}%` }} />
        {peak > 0 && <div className="absolute inset-y-0 w-[3px] rounded bg-slate-600/50" style={{ left: `calc(${Math.min(100, peak)}% - 1px)` }} title={`Peak ${peak}`} />}
        <div className="absolute inset-y-0 w-[2px] bg-red-500" style={{ left: `${threshold}%` }} title={`Threshold ${threshold}`} />
      </div>
      <div className="mt-1 flex items-center gap-2">
        <input type="range" min={0} max={max} step={1} value={threshold} onChange={(e) => onThreshold(Number(e.target.value))}
          aria-label={`${label} threshold`} className="h-1 flex-1 cursor-pointer accent-red-500" />
        <span className="w-16 text-right text-[10.5px] tabular-nums text-red-600">line {threshold}{label.includes('confidence') ? '%' : ''}</span>
      </div>
      {status && <div className={clsx('mt-0.5 text-[11.5px]', ok ? 'text-emerald-700' : 'text-amber-700')}>{status}</div>}
    </div>
  )
}

function SourceLine({ r }) {
  if (!r) return null
  const ai = r.source === 'ai'
  const name = (r.intent?.name || '').replace(/^AI · /, '')
  return (
    <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400" data-testid="answer-source">
      <span className={clsx('inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-semibold', ai ? 'bg-violet-50 text-violet-700' : 'bg-slate-100 text-slate-600')}>
        {ai ? <Brain size={11} /> : <Cpu size={11} />}{ai ? `AI · ${name}` : 'Built-in engine'}
      </span>
      {!ai && name && <span>intent: {name}</span>}
      {r.ai_error && <span className="text-amber-600">AI unavailable this time</span>}
      {r.tools?.length > 0 && <span>tools: {r.tools.join(', ')}</span>}
      {r.ms != null && <span>{(r.ms / 1000).toFixed(1)} s</span>}
      {r.lang && r.lang !== 'en' && <span>{r.lang === 'hi' ? 'Hindi' : 'Marathi'}</span>}
    </div>
  )
}

export default function TestConsole() {
  const { date } = useSnapshot()
  const voice = useVoice()
  const toast = useToast()
  const [messages, setMessages] = useState([])
  const [context, setContext] = useState({})
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const [speakOn, setSpeakOn] = useState(true)
  const [micLang, setMicLang] = useState('en-IN')
  const [listening, setListening] = useState(false)
  const [heard, setHeard] = useState(null)          // { text, final, conf, alts }
  const [preview, setPreview] = useState(null)      // how the heard text is understood
  const [micErr, setMicErr] = useState('')
  const [peak, setPeak] = useState(0)
  const [lastConf, setLastConf] = useState(null)
  const [minLevel, setMinLevel] = useState(25)
  const [minConf, setMinConf] = useState(0)
  const [dirty, setDirty] = useState(false)
  const [savingT, setSavingT] = useState(false)
  const [corr, setCorr] = useState([])
  const [teach, setTeach] = useState({ heard: '', means: '' })
  const scrollRef = useRef(null)
  const recRef = useRef(null)
  const doneRef = useRef(false)
  const finalRef = useRef(null)
  const peakRef = useRef(0)
  const { level, err: levelErr } = useMicLevel(listening)

  const wake = voice.settings?.wake
  useEffect(() => {
    if (!wake || dirty) return
    setMinLevel(Number(wake.min_level ?? 25))
    setMinConf(Number(wake.min_confidence ?? 0))
  }, [wake, dirty])
  useEffect(() => { api.adminCorrections().then((r) => setCorr(r.items || [])).catch(() => {}) }, [])
  useEffect(() => {
    const el = scrollRef.current
    if (el) requestAnimationFrame(() => el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' }))
  }, [messages])
  useEffect(() => { if (listening && level > peakRef.current) { peakRef.current = level; setPeak(level) } }, [level, listening])

  // live "understood as" while someone speaks or types
  const previewText = heard?.text || ''
  useEffect(() => {
    if (!previewText.trim() || !date) { setPreview(null); return undefined }
    const t = setTimeout(() => api.brainUnderstand(date, previewText).then(setPreview).catch(() => {}), 220)
    return () => clearTimeout(t)
  }, [previewText, date])

  const send = useCallback(async (text, { spoken = false, conf = null } = {}) => {
    const question = String(text || '').trim()
    if (!question || !date) return
    setBusy(true)
    setQ('')
    const id = `t${Date.now()}`
    setMessages((m) => [...m, { role: 'user', text: question, spoken, conf, id: `${id}u` }, { role: 'assistant', pending: true, id }])
    try {
      const r = await api.brainAsk(date, question, context, '/assistant/brain', { test: true, voice: spoken })
      setContext(r.context || {})
      setMessages((m) => m.map((x) => (x.id === `${id}u` ? { ...x, understood: r.understood, changes: r.changes || [] }
        : x.id === id ? { role: 'assistant', id, r } : x)))
      if (speakOn && r.speech) speak(r.speech, { owner: 'test', force: true, voice: SPEAK_TAG[r.lang] ? { lang: SPEAK_TAG[r.lang], name: '' } : undefined })
    } catch (e) {
      setMessages((m) => m.map((x) => (x.id === id ? { role: 'assistant', id, error: e.message } : x)))
    } finally {
      setBusy(false)
    }
  }, [date, context, speakOn])

  // ------------------------------------------------------------------ microphone
  const finish = useCallback(() => {
    if (doneRef.current) return
    doneRef.current = true
    setListening(false)
    recRef.current = null
    voice.hold?.(false)
    const f = finalRef.current
    if (f?.text) {
      setLastConf(f.conf)
      const low = minConf > 0 && f.conf > 0 && f.conf * 100 < minConf
      if (low) {
        setMessages((m) => [...m, { role: 'user', text: f.text, spoken: true, conf: f.conf, id: `u${Date.now()}` },
          { role: 'assistant', id: `a${Date.now()}`, unclear: true }])
        if (speakOn) speak("Sorry, I didn't catch that clearly. Please say it again.", { owner: 'test', force: true })
      } else send(f.text, { spoken: true, conf: f.conf })
    }
  }, [voice, send, minConf, speakOn])

  const startMic = () => {
    if (!Recognition) { toast.warning('Voice not supported in this browser', 'Use Google Chrome or Microsoft Edge.'); return }
    stopSpeaking('test')
    stopSpeaking('assistant')
    setMicErr('')
    setHeard(null)
    setPreview(null)
    setLastConf(null)
    peakRef.current = 0
    setPeak(0)
    finalRef.current = null
    doneRef.current = false
    const wasListening = voice.wakeOn
    voice.hold?.(true)                                   // pause "Hey Navnidhi" listening while testing
    setListening(true)
    setTimeout(() => {
      if (doneRef.current) return
      const r = new Recognition()
      r.lang = micLang
      r.continuous = false
      r.interimResults = true
      r.maxAlternatives = 3
      r.onresult = (e) => {
        let interim = ''
        let fin = null
        for (let i = e.resultIndex; i < e.results.length; i += 1) {
          const res = e.results[i]
          if (res.isFinal) {
            fin = { text: res[0].transcript, conf: Number(res[0].confidence) || 0, alts: Array.from(res).map((a) => ({ text: a.transcript, conf: Number(a.confidence) || 0 })) }
          } else interim += res[0].transcript
        }
        if (fin) {
          finalRef.current = fin
          setHeard({ ...fin, final: true })
          try { r.stop() } catch { /* already stopped */ }
          setTimeout(finish, 50)
        } else setHeard({ text: interim, final: false })
      }
      r.onerror = (e) => {
        if (e.error === 'no-speech') setMicErr('Nothing was heard — speak a little louder or closer to the microphone.')
        else if (e.error === 'not-allowed' || e.error === 'service-not-allowed') setMicErr('The microphone is blocked — allow it with the lock icon in the address bar.')
        else if (e.error !== 'aborted') setMicErr(`Speech recognition error: ${e.error}`)
      }
      r.onend = () => setTimeout(finish, 50)
      recRef.current = r
      try { r.start() } catch { setMicErr('The microphone is busy — try again in a second.'); finish() }
    }, wasListening ? 400 : 0)
  }
  const stopMic = () => { try { recRef.current?.stop() } catch { /* */ } setTimeout(finish, 300) }
  useEffect(() => () => { try { recRef.current?.abort() } catch { /* */ } voice.hold?.(false); stopSpeaking('test') }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // ------------------------------------------------------------------ thresholds & corrections
  const saveThresholds = async () => {
    if (!voice.settings) return
    setSavingT(true)
    try {
      await api.saveVoice({ ...voice.settings, wake: { ...voice.settings.wake, min_level: minLevel, min_confidence: minConf } })
      await voice.reload?.()
      setDirty(false)
      toast.success('Voice thresholds saved', minConf ? `Questions heard with less than ${minConf}% confidence are asked again.` : 'Confidence check is off (0%).')
    } catch (e) {
      toast.error('Could not save', e.message)
    } finally {
      setSavingT(false)
    }
  }
  const saveCorr = async (items) => {
    try {
      const r = await api.saveCorrections(items)
      setCorr(r.items || [])
      if (heard?.text) api.brainUnderstand(date, heard.text).then(setPreview).catch(() => {})
      return true
    } catch (e) {
      toast.error('Could not save the correction', e.message)
      return false
    }
  }
  const addCorr = async () => {
    if (!teach.heard.trim() || !teach.means.trim()) return
    if (await saveCorr([...corr, { heard: teach.heard.trim(), means: teach.means.trim() }])) {
      toast.success('Correction saved', `“${teach.heard.trim()}” now means “${teach.means.trim()}”.`)
      setTeach({ heard: '', means: '' })
    }
  }

  const reset = () => { stopSpeaking('test'); setMessages([]); setContext({}); setHeard(null); setPreview(null); setLastConf(null); setPeak(0) }
  const levelOk = (listening ? level : peak) >= minLevel
  const confPct = lastConf != null ? Math.round(lastConf * 100) : null
  const confOk = confPct == null || confPct === 0 || confPct >= minConf
  const shown = preview && heard?.text ? preview : null

  return (
    <Card className="mt-5" data-testid="test-console">
      <CardHeader icon={FlaskConical} title="Test the assistant"
        subtitle="Type or speak a question and see how it is heard, how it is understood and how it is answered — exactly as people’s questions are handled."
        action={(
          <div className="flex items-center gap-1.5">
            <button type="button" onClick={() => { setSpeakOn((v) => !v); stopSpeaking('test') }} aria-pressed={speakOn}
              className={clsx('inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium ring-1 ring-inset', speakOn ? 'bg-violet-50 text-violet-700 ring-violet-200' : 'bg-white text-slate-500 ring-slate-200')}>
              {speakOn ? <Volume2 size={13} /> : <VolumeX size={13} />} Speak answers
            </button>
            <Button variant="secondary" size="sm" onClick={reset}><RotateCcw size={13} /> New test</Button>
          </div>
        )} />
      <div className="grid gap-0 lg:grid-cols-[minmax(0,1fr)_360px]">
        {/* chat */}
        <div className="flex h-[560px] min-h-0 flex-col border-slate-100 lg:border-r">
          <div ref={scrollRef} className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4" data-testid="test-chat">
            {!messages.length && (
              <div className="flex h-full flex-col items-center justify-center text-center text-[13px] text-slate-400">
                <FlaskConical size={26} className="mb-2 text-slate-300" />
                Ask about Navnidhi work — e.g. <i className="text-slate-500">“show me the summary of Llabdhi stock”</i>, a Hindi or Marathi question, or press the microphone.
              </div>
            )}
            {messages.map((m) => (m.role === 'user' ? (
              <div key={m.id} className="flex flex-col items-end">
                <div className="max-w-[85%] rounded-2xl rounded-br-md bg-brand-900 px-3.5 py-2 text-[13.5px] text-white shadow-sm">
                  {m.spoken && <Mic size={12} className="mr-1.5 inline -translate-y-px opacity-70" />}{m.text}
                </div>
                {m.understood && m.changes?.length > 0 && (
                  <div className="mt-1 max-w-[85%] text-right text-[11.5px] text-slate-500" data-testid="chat-understood">
                    understood as “<Marked text={m.understood} marks={m.changes.map((c) => c.to)} />”
                  </div>
                )}
                {m.spoken && m.conf > 0 && <div className="mt-0.5 text-[10.5px] text-slate-400">heard with {Math.round(m.conf * 100)}% confidence</div>}
              </div>
            ) : (
              <div key={m.id} className="flex gap-2.5">
                <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-violet-500 to-fuchsia-500 text-white">
                  {m.pending ? <Loader2 size={14} className="animate-spin" /> : <Wand2 size={14} />}
                </div>
                <div className="min-w-0 flex-1 text-[13.5px] text-slate-800">
                  {m.pending && <span className="text-slate-400">Thinking…</span>}
                  {m.error && <span className="text-red-600">Something went wrong: {m.error}</span>}
                  {m.unclear && <span className="text-amber-700">Recognition confidence was below your line ({minConf}%) — the assistant would ask: “Sorry, I didn’t catch that clearly. Please say it again.”</span>}
                  {m.r && (
                    <>
                      <div className="whitespace-pre-line leading-relaxed text-slate-700"><Md text={m.r.answer} /></div>
                      {m.r.blocks?.length > 0 && <div className="mt-2"><Blocks blocks={m.r.blocks} onAsk={(t) => send(t)} live={false} /></div>}
                      <SourceLine r={m.r} />
                    </>
                  )}
                </div>
              </div>
            )))}
          </div>
          <form className="flex items-center gap-2 border-t border-slate-100 px-4 py-3" onSubmit={(e) => { e.preventDefault(); send(q) }}>
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a test question…" aria-label="Test question"
              className="h-10 min-w-0 flex-1 rounded-xl border border-slate-200 bg-white px-3.5 text-sm outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-100" />
            <button type="button" onClick={listening ? stopMic : startMic} aria-label={listening ? 'Stop test microphone' : 'Speak a test question'}
              className={clsx('flex h-10 w-10 items-center justify-center rounded-xl transition', listening ? 'animate-pulse bg-red-500 text-white' : 'bg-violet-50 text-violet-700 hover:bg-violet-100')}>
              {listening ? <MicOff size={17} /> : <Mic size={17} />}
            </button>
            <button type="submit" disabled={!q.trim() || busy} aria-label="Send test question"
              className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-900 text-white disabled:opacity-40">
              {busy ? <Loader2 size={16} className="animate-spin" /> : <ArrowUp size={17} />}
            </button>
          </form>
        </div>

        {/* voice panel */}
        <div className="space-y-4 border-t border-slate-100 px-5 py-4 lg:border-t-0" data-testid="voice-panel">
          <div className="flex items-center gap-2">
            <AudioLines size={15} className="text-violet-500" />
            <span className="text-[13px] font-semibold text-slate-800">Voice check</span>
            <select value={micLang} onChange={(e) => setMicLang(e.target.value)} aria-label="Microphone language"
              className="ml-auto h-8 rounded-lg border border-slate-200 bg-white px-2 text-xs text-slate-700">
              {MIC_LANGS.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
            </select>
          </div>

          <ThresholdBar label="Voice level" icon={Gauge} testid="level-bar" value={listening ? level : peak} peak={peak}
            threshold={minLevel} onThreshold={(v) => { setMinLevel(v); setDirty(true) }} display={listening ? `${level} · peak ${peak}` : peak ? `peak ${peak}` : '—'}
            ok={levelOk}
            status={levelErr || (listening ? (level >= minLevel ? 'Good — your voice is above the line' : peak >= minLevel ? 'Listening…' : 'Too quiet — speak up or move closer to the microphone')
              : peak ? (peak >= minLevel ? 'Your voice reached the line' : 'Your voice stayed under the line — speak louder or closer') : 'Press the microphone and speak')} />

          <ThresholdBar label="Recognition confidence" icon={Ear} testid="confidence-bar" value={confPct || 0} peak={0}
            threshold={minConf} onThreshold={(v) => { setMinConf(v); setDirty(true) }}
            display={confPct == null ? '—' : confPct === 0 ? 'not reported' : `${confPct}%`} ok={confOk}
            status={confPct == null ? (minConf ? `Questions under ${minConf}% are asked again` : 'Line at 0% = never ask again')
              : confPct === 0 ? 'This browser did not report a confidence for this sentence'
                : confPct >= minConf ? 'Clear — the assistant answers it' : 'Unclear — the assistant asks to say it again'} />

          <div className="flex items-center justify-between">
            <span className="text-[11px] text-slate-400">The lines apply to everyone’s voice assistant once saved.</span>
            <Button size="sm" variant={dirty ? 'primary' : 'secondary'} disabled={!dirty || savingT} onClick={saveThresholds}>
              {savingT ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />} Save lines
            </Button>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3" data-testid="heard-box">
            <div className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-400">Heard</div>
            <div className={clsx('mt-0.5 min-h-[20px] text-[13.5px]', heard?.final ? 'text-slate-900' : 'italic text-slate-500')} data-testid="heard-text">
              {heard?.text ? <Marked text={heard.text} marks={(shown?.changes || []).map((c) => c.from)} tone="from" /> : listening ? 'Listening…' : '—'}
            </div>
            {micErr && <div className="mt-1 text-[11.5px] text-amber-700">{micErr}</div>}
            {heard?.alts?.length > 1 && (
              <div className="mt-1.5 space-y-0.5 text-[11px] text-slate-400">
                <div>Other possibilities:</div>
                {heard.alts.slice(1).map((a, i) => <div key={i}>“{a.text}”{a.conf ? ` · ${Math.round(a.conf * 100)}%` : ''}</div>)}
              </div>
            )}
            <div className="mt-2.5 text-[10.5px] font-semibold uppercase tracking-wide text-slate-400">Understood as</div>
            <div className="mt-0.5 min-h-[20px] text-[13.5px] text-slate-900" data-testid="understood-text">
              {shown ? <Marked text={shown.understood} marks={shown.changes.map((c) => c.to)} /> : '—'}
            </div>
            {shown?.changes?.length > 0 && (
              <ul className="mt-1.5 space-y-0.5" data-testid="changes">
                {shown.changes.map((c, i) => (
                  <li key={i} className="text-[11.5px] text-slate-500">
                    <span className="text-amber-800">“{c.from}”</span> → <b className="text-emerald-700">{c.to}</b>
                    <span className="ml-1 rounded bg-slate-200/70 px-1 text-[10px] text-slate-600">{KIND[c.kind] || c.kind}</span>
                  </li>
                ))}
              </ul>
            )}
            {shown && !shown.changed && heard?.final && <div className="mt-1 text-[11.5px] text-slate-400">Used exactly as heard.</div>}
            {heard?.final && (
              <button type="button" onClick={() => setTeach({ heard: heard.text, means: shown?.understood || heard.text })}
                className="mt-2 inline-flex items-center gap-1 text-[11.5px] font-medium text-brand-700 hover:underline">
                <BookPlus size={12} /> Understood wrong? Teach a correction
              </button>
            )}
          </div>

          <div data-testid="corrections">
            <div className="flex items-center gap-1.5 text-[12px] font-medium text-slate-700"><BookPlus size={13} className="text-slate-400" /> Teach a correction</div>
            <div className="mt-1 text-[11px] text-slate-400">When a word is heard wrongly every time, tell the assistant what it means. Used for typed and spoken questions.</div>
            <div className="mt-2 grid grid-cols-[1fr_1fr_auto] gap-1.5">
              <input value={teach.heard} onChange={(e) => setTeach((t) => ({ ...t, heard: e.target.value }))} placeholder="heard as…" aria-label="Heard as"
                className="h-8 min-w-0 rounded-lg border border-slate-200 px-2 text-xs outline-none focus:border-brand-500" />
              <input value={teach.means} onChange={(e) => setTeach((t) => ({ ...t, means: e.target.value }))} placeholder="means…" aria-label="Means"
                className="h-8 min-w-0 rounded-lg border border-slate-200 px-2 text-xs outline-none focus:border-brand-500" />
              <Button size="sm" onClick={addCorr} disabled={!teach.heard.trim() || !teach.means.trim()}>Add</Button>
            </div>
            {corr.length > 0 && (
              <ul className="mt-2 max-h-32 space-y-1 overflow-y-auto">
                {corr.map((c, i) => (
                  <li key={`${c.heard}-${i}`} className="flex items-center gap-2 rounded-lg bg-slate-50 px-2 py-1 text-[11.5px]">
                    <span className="truncate text-amber-800">“{c.heard}”</span><span className="text-slate-400">→</span><b className="truncate text-emerald-700">{c.means}</b>
                    <button type="button" onClick={() => saveCorr(corr.filter((_, k) => k !== i))} aria-label={`Remove ${c.heard}`}
                      className="ml-auto rounded p-0.5 text-slate-400 hover:bg-red-50 hover:text-red-600"><Trash2 size={12} /></button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
    </Card>
  )
}
