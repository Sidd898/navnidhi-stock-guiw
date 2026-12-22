import clsx from 'clsx'
import {
  AlertTriangle, ArrowUp, Bell, Brain, Building2, ChevronDown, CornerDownLeft, Ear, FileText, Loader2, MessageSquareText, Mic, PackageCheck,
  PackageOpen, RotateCcw, ScanSearch, Sparkles, Square, Store, Sun, Truck, X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useLocation } from 'react-router-dom'
import { api, coilHref } from '../../lib/api'
import { authUrl } from '../../lib/session'
import { mt } from '../../lib/format'
import { useSnapshot } from '../../lib/snapshot'
import { play } from '../../lib/sound'
import { useVoice } from '../../lib/voice'
import { useVoiceAssistant } from './useVoiceAssistant'
import { Blocks, Chip } from './Blocks'
import { Reveal, StreamText, useTypewriter } from './Streaming'
import { AiOrb, VoiceStage } from './VoiceOrbStage'

const STARTERS = [
  'I want to enter a coil in RM',
  'total stock',
  'fg pending dispatch',
  'show me dispatch of coil L-478',
  'आरएम एंट्री उघडा',
  'what can you do?',
]

const SUG_ICON = { fg: PackageCheck, rm: PackageOpen, truck: Truck, alert: AlertTriangle, bell: Bell, file: FileText, sun: Sun }
const SUG_TONE = { warn: 'text-amber-600', danger: 'text-red-600', info: 'text-brand-600', ok: 'text-emerald-600' }

/** "For you" — tasks the assistant suggests (reminders, FG waiting, usual work at this hour …). Refreshed every 2 minutes. */
function useBrainSuggestions(date, enabled) {
  const [items, setItems] = useState([])
  const at = useRef(0)
  useEffect(() => {
    if (!date || !enabled || Date.now() - at.current < 120000) return
    at.current = Date.now()
    api.brainSuggestions(date).then((r) => setItems(r.items || [])).catch(() => { at.current = 0 })
  }, [date, enabled])
  const refresh = useCallback(() => { at.current = 0 }, [])
  return { items, refresh }
}

/** Start a file download the assistant prepared (statement PDF / Excel). */
function startDownload(path) {
  const a = document.createElement('a')
  a.href = authUrl(path)
  a.download = ''
  document.body.appendChild(a)
  a.click()
  a.remove()
}

function AiAvatar({ size = 28, spin }) {
  return (
    <span
      className="relative flex shrink-0 items-center justify-center rounded-full text-white shadow-sm"
      style={{ width: size, height: size, background: 'linear-gradient(135deg,#4285f4 0%,#9b72cb 55%,#d96570 100%)' }}
    >
      <Sparkles size={size * 0.52} className={spin ? 'animate-spin [animation-duration:2.4s]' : ''} />
    </span>
  )
}

function Typing() {
  return (
    <span className="inline-flex items-center gap-1 py-1">
      {[0, 1, 2].map((i) => <span key={i} className="typing-dot h-1.5 w-1.5 rounded-full bg-violet-400" style={{ animationDelay: `${i * 0.16}s` }} />)}
    </span>
  )
}

/** One assistant answer. Fresh answers stream in word by word, then their cards and follow-up chips fade in. */
function Answer({ m, isLast, onAsk, onNavigate, onProgress, onStreaming, onSettled }) {
  const animate = !!m.fresh
  const tw = useTypewriter(m.text, animate, onProgress)
  const [extras, setExtras] = useState(() => tw.done)
  const progressed = useRef(false)
  if (tw.n > 0) progressed.current = true
  const settle = useRef(onSettled)
  settle.current = onSettled

  const twSkip = tw.skip
  const skip = useCallback(() => { twSkip(); setExtras(true) }, [twSkip])
  useEffect(() => {
    if (!tw.done) { onStreaming?.(skip); return undefined }
    onStreaming?.(null)
    if (extras) return undefined
    const id = setTimeout(() => setExtras(true), 140)
    return () => clearTimeout(id)
  }, [tw.done, extras, skip, onStreaming])
  useEffect(() => { if (extras) onProgress?.() }, [extras, onProgress])
  useEffect(() => {
    if (!animate || !tw.done || !extras) return undefined
    const id = setTimeout(() => settle.current?.(), 1200)
    return () => clearTimeout(id)
  }, [animate, tw.done, extras])
  // if the panel is closed mid-stream, don't replay the animation when it reopens
  useEffect(() => () => { if (animate && progressed.current) { onStreaming?.(null); settle.current?.() } }, [animate, onStreaming])

  return (
    <>
      <div
        className={clsx('text-[13.5px] leading-relaxed whitespace-pre-line', m.error ? 'text-red-600' : 'text-slate-700', !tw.done && 'cursor-pointer')}
        onClick={tw.done ? undefined : skip}
        title={tw.done ? undefined : 'Click to show the full answer'}
        aria-live="polite"
        aria-busy={!tw.done}
      >
        <StreamText text={m.text} tokens={tw.tokens} n={tw.n} done={tw.done} />
      </div>
      <Reveal show={extras} animate={animate}>
        <Blocks blocks={m.blocks} onAsk={onAsk} onNavigate={onNavigate} live={isLast} />
        {(m.suggestions?.length > 0 || m.intent) && (
          <div className="mt-3 flex flex-wrap items-center gap-1.5">
            {isLast && m.suggestions?.map((s) => <Chip key={s} onClick={() => onAsk(s)}>{s}</Chip>)}
            {m.intent && (
              <span className="ml-auto text-[10.5px] text-slate-400" title="What the assistant understood · how it answered">
                {m.intent.name}{m.confidence ? ` · ${Math.round(m.confidence * 100)}%` : ''}{m.source?.startsWith('ai') && !m.intent.name?.startsWith('AI') ? ' · AI' : ''}
              </span>
            )}
          </div>
        )}
      </Reveal>
    </>
  )
}

const PHASE_LABEL = { heard: 'I’m here', greet: 'Speaking', listen: 'Listening', think: 'Thinking', speak: 'Speaking', say: 'Speaking' }

/** Small orb in the bar (the same canvas orb as the full voice view). */
function VoiceOrb({ phase, level, size }) {
  return <AiOrb phase={phase} fallback={level} size={size + 10} className="-m-1" />
}

/** Waveform: follows the microphone while listening, a speaking rhythm while the AI talks. */
function VoiceWave({ phase, level }) {
  const bars = [0.45, 0.75, 1, 0.8, 0.55, 0.9, 0.6]
  if (phase === 'think') return <span className="mr-1 flex items-center gap-1">{[0, 1, 2].map((i) => <span key={i} className="typing-dot h-1.5 w-1.5 rounded-full bg-violet-400" style={{ animationDelay: `${i * 0.16}s` }} />)}</span>
  return (
    <span className="flex h-7 items-center gap-[3px]" aria-hidden="true">
      {bars.map((b, i) => (
        <span key={i}
          className={clsx('w-[3px] rounded-full transition-[height] duration-200', (phase !== 'listen' || level > 0.5) && 'voice-bar')}
          style={{ height: phase !== 'listen' || level > 0.5 ? `${Math.round(14 + b * 12)}px` : `${Math.round(4 + b * 3)}px`,
            animationDelay: `${i * 0.11}s`, animationDuration: phase === 'listen' ? '.55s' : undefined, background: 'linear-gradient(180deg,#4285f4,#9b72cb,#d96570)' }} />
      ))}
    </span>
  )
}

/** "Say Hey Navnidhi" — green while the microphone session is live, amber for the moment it reconnects. */
function WakeChip({ live, label, small }) {
  return (
    <span title={live ? `Listening for “${label}”` : 'Reconnecting the microphone…'}
      className={clsx('animate-pop inline-flex items-center gap-1.5 rounded-full border bg-white/95 font-medium backdrop-blur',
        small ? 'px-2 py-0.5 text-[10.5px]' : 'px-3 py-1 text-[11.5px] shadow-sm',
        live ? 'border-emerald-200 text-emerald-700' : 'border-amber-200 text-amber-700')}>
      <span className="relative flex h-2 w-2">
        {live && <span className="absolute inline-flex h-full w-full rounded-full bg-emerald-400" style={{ animation: 'live-ping 1.6s cubic-bezier(0,0,.2,1) infinite' }} />}
        <span className={clsx('relative inline-flex h-2 w-2 rounded-full', live ? 'bg-emerald-500' : 'bg-amber-400')} />
      </span>
      {small ? (live ? 'Listening' : 'Reconnecting…') : live ? `Say “${label}”` : 'Reconnecting microphone…'}
    </span>
  )
}

/** Debounced universal suggestions (coils, customers, parties, prompts). */
function useSuggest(q, date) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  useEffect(() => {
    const query = q.trim()
    if (!date || !query) { setData(null); setLoading(false); return undefined }
    const ctrl = new AbortController()
    setLoading(true)
    const t = setTimeout(() => {
      api.suggest(date, query, { signal: ctrl.signal })
        .then((d) => { setData(d); setLoading(false) })
        .catch((e) => { if (e.name !== 'AbortError') { setData(null); setLoading(false) } })
    }, 120)
    return () => { clearTimeout(t); ctrl.abort() }
  }, [q, date])
  return { data, loading }
}

export default function AssistantBar() {
  const { pathname } = useLocation()
  const onSheets = pathname.startsWith('/sheets')
  const { date } = useSnapshot()
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [focused, setFocused] = useState(false)
  const [open, setOpen] = useState(false)          // conversation panel
  const [messages, setMessages] = useState([])
  const [context, setContext] = useState({})
  const [skipStream, setSkipStream] = useState(null)   // set while an answer is streaming
  const onStreaming = useCallback((fn) => setSkipStream(() => fn), [])
  const followStream = useCallback(() => {
    const el = scrollRef.current
    if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 160) el.scrollTop = el.scrollHeight
  }, [])
  const [busy, setBusy] = useState(false)
  const [active, setActive] = useState(-1)
  const inputRef = useRef(null)
  const rootRef = useRef(null)
  const scrollRef = useRef(null)
  const { data: sug, loading: sugLoading } = useSuggest(q, date)
  const { settings: voiceSettings } = useVoice()
  const aiName = voiceSettings?.assistant_name || 'Navnidhi Assist'
  const wakeLabel = voiceSettings?.wake?.phrases?.[0] || 'Hey Navnidhi'
  const askRef = useRef(null)
  const va = useVoiceAssistant({ onQuestion: (t) => askRef.current?.(t, { voice: true }) })
  const [brain, setBrain] = useState(null)        // { ai, provider_label, model }
  useEffect(() => { api.brainStatus().then(setBrain).catch(() => {}) }, [])
  const forYou = useBrainSuggestions(date, focused && !q.trim())

  // flat list of suggestion items for keyboard navigation
  const items = useMemo(() => {
    if (!q.trim()) {
      return [
        ...forYou.items.slice(0, 5).map((it) => ({ type: 'task', text: it.query, ...it })),
        ...STARTERS.map((t) => ({ type: 'prompt', text: t })),
      ]
    }
    if (!sug) return []
    const prompts = sug.prompts.map((t) => ({ type: 'prompt', text: t }))
    const jumps = [
      ...sug.coils.map((c) => ({ type: 'coil', ...c })),
      ...sug.customers.map((c) => ({ type: 'customer', ...c })),
      ...sug.parties.map((p) => ({ type: 'party', ...p })),
    ]
    // a bare coil / name ("l478", "kingston") → jump targets first; a question → prompts first
    const looksLikeName = q.trim().split(/\s+/).length <= 2
    return looksLikeName ? [...jumps, ...prompts] : [...prompts, ...jumps]
  }, [q, sug, forYou.items])
  useEffect(() => setActive(-1), [items])

  // global shortcuts
  useEffect(() => {
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        inputRef.current?.focus()
      }
    }
    const onDown = (e) => { if (!rootRef.current?.contains(e.target)) setFocused(false) }
    window.addEventListener('keydown', onKey)
    window.addEventListener('mousedown', onDown)
    return () => { window.removeEventListener('keydown', onKey); window.removeEventListener('mousedown', onDown) }
  }, [])

  useEffect(() => {
    const el = scrollRef.current
    if (el) requestAnimationFrame(() => { el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' }) })
  }, [messages, open])

  const askSeq = useRef(0)
  const inFlight = useRef(0)
  const ask = useCallback(async (text, { voice = false } = {}) => {
    const question = (text ?? q).trim()
    // typed questions wait for the answer; a spoken one may follow an interrupted answer that is still on its way
    if (!question || !date || (busy && !voice)) return null
    skipStream?.()
    setQ('')
    setFocused(false)
    setOpen(true)
    setBusy(true)
    const seq = ++askSeq.current
    const id = `a${seq}-${Date.now()}`
    inFlight.current += 1
    setMessages((m) => [...m, { role: 'user', text: question }, { role: 'assistant', pending: true, id }])
    const put = (msg) => setMessages((m) => m.map((x) => (x.id === id ? { ...msg, id } : x)))
    play('send')
    try {
      const r = await api.brainAsk(date, question, context, pathname, voice ? { voice: true } : {})
      if (r.changes?.length) setMessages((m) => m.map((x, k) => (m[k + 1]?.id === id && x.role === 'user' ? { ...x, understood: r.understood, changes: r.changes } : x)))
      const latest = seq === askSeq.current
      play(r.blocks?.some((b) => b.type === 'op' && b.stage === 'saved') ? 'success' : 'answer')
      put({ role: 'assistant', fresh: true, text: r.answer, blocks: r.blocks, suggestions: r.suggestions, intent: r.intent, confidence: r.confidence, matched: r.matched !== false, source: r.source, lang: r.lang })
      if (r.blocks?.some((b) => b.type === 'op' && b.stage === 'saved')) forYou.refresh()
      if (!latest) return null                       // a newer question was asked meanwhile: it decides what happens next
      setContext(r.context || {})
      for (const a of r.actions || []) {
        if (a.type === 'navigate' && a.to) setTimeout(() => { nav(a.to); setOpen(false) }, 650)
        if (a.type === 'download' && a.path) startDownload(a.path)
      }
      return r
    } catch (e) {
      play('error')
      put({ role: 'assistant', fresh: true, text: `Something went wrong: *${e.message}*`, error: true })
      return null
    } finally {
      inFlight.current -= 1
      if (inFlight.current <= 0) { inFlight.current = 0; setBusy(false) }
    }
  }, [q, date, busy, context, skipStream, pathname, nav, forYou])
  askRef.current = ask

  // "Do it" buttons elsewhere in the app (My assistant page) hand a request to the bar
  useEffect(() => {
    const onAsk = (e) => { if (e.detail?.q) askRef.current?.(e.detail.q) }
    window.addEventListener('nv:assistant-ask', onAsk)
    return () => window.removeEventListener('nv:assistant-ask', onAsk)
  }, [])

  const pick = (it) => {
    if (it.type === 'prompt' || it.type === 'task') return ask(it.text)
    setQ('')
    setFocused(false)
    inputRef.current?.blur()
    if (it.type === 'coil') nav(coilHref(it.key))
    if (it.type === 'customer') nav(`/customers/${encodeURIComponent(it.code)}`)
    if (it.type === 'party') nav(`/market/${encodeURIComponent(it.name)}`)
    return undefined
  }

  const onKeyDown = (e) => {
    if (e.key === 'ArrowDown' && items.length) { e.preventDefault(); setFocused(true); setActive((a) => (a + 1) % items.length) }
    else if (e.key === 'ArrowUp' && items.length) { e.preventDefault(); setActive((a) => (a <= 0 ? items.length - 1 : a - 1)) }
    else if (e.key === 'Enter') {
      e.preventDefault()
      if (active >= 0 && items[active]) pick(items[active])
      else ask()
    } else if (e.key === 'Escape') {
      if (focused && (q || items.length)) setFocused(false)
      else if (open) setOpen(false)
      else inputRef.current?.blur()
    }
  }

  const reset = () => { skipStream?.(); setSkipStream(null); setMessages([]); setContext({}); setOpen(false); inputRef.current?.focus() }
  const collapse = () => setOpen(false)
  const showSug = focused && items.length > 0 && !busy
  const lastAssistant = [...messages].reverse().find((m) => m.role === 'assistant' && !m.pending)
  const ctxCoil = context?.coil?.id
  const ctxOp = context?.op

  const expanded = focused || open || busy || !!q || va.active
  if (!date) return null

  return (
    <>
    <VoiceStage va={va} aiName={aiName} />
    <div className="pointer-events-none fixed inset-x-0 bottom-0 z-30 flex justify-center px-3 pb-4 lg:left-64 lg:pb-5">
      <div ref={rootRef} className={clsx('pointer-events-auto relative w-full transition-[max-width] duration-300 ease-out', expanded ? 'max-w-[760px]' : 'max-w-[400px]')}>
        {/* Conversation panel */}
        {open && messages.length > 0 && (
          <div className="animate-pop mb-3 flex max-h-[min(68vh,760px)] flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white/95 shadow-2xl shadow-slate-900/15 backdrop-blur-xl">
            <div className="flex items-center gap-2.5 border-b border-slate-100 px-4 py-2.5">
              <AiAvatar size={24} />
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-semibold text-slate-900"><span className="ai-text">{aiName}</span></div>
                <div className="truncate text-[11px] text-slate-400">
                  {ctxOp ? <>Working on <b className="text-slate-600">{ctxOp.title || ctxOp.id}</b> · say “cancel” to stop</>
                    : <>Answers from the {date.split('-').reverse().join('.')} snapshot{ctxCoil ? <> · talking about <b className="text-slate-600">{ctxCoil}</b></> : null}</>}
                  {brain?.ai && <span className="ml-1.5 inline-flex items-center gap-0.5 rounded bg-violet-50 px-1 text-[10px] font-semibold text-violet-600" title={`${brain.provider_label} · ${brain.model}`}><Brain size={10} /> AI</span>}
                </div>
              </div>
              {va.wakeOn && <WakeChip live={va.live} label={wakeLabel} small />}
              <button onClick={reset} title="New conversation" className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"><RotateCcw size={15} /></button>
              <button onClick={collapse} title="Minimise (Esc)" className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"><ChevronDown size={17} /></button>
            </div>
            <div ref={scrollRef} className="flex-1 space-y-5 overflow-y-auto px-4 py-4">
              {messages.map((m, i) => (m.role === 'user' ? (
                <div key={i} className="animate-pop flex justify-end">
                  <div className="max-w-[80%]">
                    <div className="rounded-2xl rounded-br-md bg-brand-900 px-3.5 py-2 text-[13.5px] text-white shadow-sm">{m.text}</div>
                    {m.understood && (
                      <div className="mt-1 text-right text-[11px] text-slate-400" data-testid="understood" title={m.changes.map((c) => `“${c.from}” → ${c.to}`).join('\n')}>
                        understood as <span className="font-medium text-slate-600">“{m.understood}”</span>
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                <div key={i} className="animate-pop flex gap-3">
                  <AiAvatar size={28} spin={m.pending} />
                  <div className="min-w-0 flex-1 pt-0.5">
                    {m.pending ? <Typing /> : (
                      <Answer m={m} isLast={m === lastAssistant} onAsk={ask} onNavigate={collapse} onProgress={followStream} onStreaming={onStreaming}
                        onSettled={() => setMessages((ms) => ms.map((x) => (x === m ? { ...x, fresh: false } : x)))} />
                    )}
                  </div>
                </div>
              )))}
            </div>
          </div>
        )}

        {/* Suggestions popover */}
        {showSug && (
          <div className="animate-pop absolute inset-x-2 bottom-full z-10 mb-3 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl shadow-slate-900/15">
            <div className="flex items-center gap-2 border-b border-slate-100 px-3.5 py-2 text-[11px] text-slate-400">
              <Sparkles size={12} className="text-violet-500" />
              {q.trim() ? <>Ask, or jump straight to a coil, customer or party</> : forYou.items.length ? <>Suggested for you · or try asking</> : <>Try asking — English, हिंदी or मराठी</>}
              {sugLoading && <Loader2 size={12} className="ml-auto animate-spin" />}
            </div>
            <ul className="max-h-[50vh] overflow-y-auto py-1">
              {items.map((it, i) => (
                <li key={`${it.type}-${it.key || it.code || it.name || it.title || it.text}`}>
                  <button
                    onMouseEnter={() => setActive(i)}
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => pick(it)}
                    className={clsx('flex w-full items-center gap-3 px-3.5 py-2 text-left text-[13px]', active === i ? 'bg-brand-50/70' : 'hover:bg-slate-50')}
                  >
                    {it.type === 'prompt' && <><Sparkles size={14} className="shrink-0 text-violet-500" /><span className="truncate text-slate-700">{it.text}</span></>}
                    {it.type === 'task' && (() => {
                      const I = SUG_ICON[it.icon] || Bell
                      return (
                        <>
                          <I size={14} className={clsx('shrink-0', SUG_TONE[it.tone] || 'text-brand-600')} />
                          <span className="truncate font-medium text-slate-800">{it.title}</span>
                          <span className="ml-auto max-w-[45%] shrink-0 truncate text-[11.5px] text-slate-400">{it.detail}</span>
                        </>
                      )
                    })()}
                    {it.type === 'coil' && (
                      <>
                        <ScanSearch size={14} className="shrink-0 text-brand-600" />
                        <span className="font-semibold text-slate-900">{it.id || it.display}</span>
                        <span className="truncate text-[12px] text-slate-400">{it.display !== it.id ? it.display : ''}</span>
                        <span className="ml-auto shrink-0 text-[11.5px] text-slate-500">{it.customer}{it.stock > 0.0005 ? ` · ${mt(it.stock)} MT` : ''}</span>
                      </>
                    )}
                    {it.type === 'customer' && <><Building2 size={14} className="shrink-0 text-emerald-600" /><span className="font-medium text-slate-800">{it.name}</span><span className="ml-auto text-[11.5px] text-slate-400">Customer</span></>}
                    {it.type === 'party' && (
                      <><Store size={14} className="shrink-0 text-amber-600" /><span className="font-medium text-slate-800">{it.name}</span>
                        <span className="ml-auto text-[11.5px] text-slate-400">Market party{it.stock > 0.0005 ? ` · ${mt(it.stock)} MT` : ''}</span></>
                    )}
                    {active === i && <CornerDownLeft size={13} className="shrink-0 text-slate-300" />}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Collapsed-conversation pill + "Hey Navnidhi" listening status (stays visible after every conversation) */}
        {!showSug && ((!open && messages.length > 0) || (va.wakeOn && va.phase === 'wake' && !open)) && (
          <div className="mb-2 flex justify-center gap-2">
            {!open && messages.length > 0 && (
              <button onClick={() => setOpen(true)} className="animate-pop inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white/95 px-3 py-1 text-[12px] font-medium text-slate-600 shadow-md backdrop-blur hover:text-brand-700">
                <MessageSquareText size={13} className="text-violet-500" /> Show conversation · {messages.filter((m) => m.role === 'user').length}
              </button>
            )}
            {va.wakeOn && va.phase === 'wake' && <WakeChip live={va.live} label={wakeLabel} />}
          </div>
        )}

        {/* The floating bar */}

        <div className={clsx('ai-glow rounded-full', (focused || open || va.active) && 'is-active', (busy || va.active) && 'is-busy', va.active && 'is-voice')}
          style={va.active ? { '--voice-lvl': va.phase === 'listen' ? va.level : 0.3 } : undefined}>
          {va.active ? (
            <div className="flex h-14 items-center gap-3 rounded-full bg-white pr-1.5 pl-2" role="status" aria-live="polite">
              <VoiceOrb phase={va.phase} level={va.level} size={38} />
              <div className="min-w-0 flex-1">
                <div className="text-[10.5px] font-semibold tracking-wider uppercase"><span className="ai-text">{va.followUp ? 'Listening for a follow-up' : PHASE_LABEL[va.phase]}{va.phase === 'listen' || va.phase === 'think' ? '…' : ''}</span></div>
                <div className={clsx('truncate text-[14.5px]', va.interim && !['greet', 'speak', 'say'].includes(va.phase) ? 'font-medium text-slate-900' : 'text-slate-500')}>
                  {va.phase === 'greet' || va.phase === 'speak' || va.phase === 'say' ? va.caption
                    : va.interim || (va.phase === 'listen' ? (va.followUp ? 'Ask another question, or stay quiet to finish' : 'Ask your question…') : va.phase === 'heard' ? `${aiName} is ready` : '')}
                </div>
              </div>
              <VoiceWave phase={va.phase} level={va.level} />
              <button onClick={va.cancel} title="Stop" aria-label="Stop voice"
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-slate-100 text-slate-500 transition hover:bg-slate-200 hover:text-slate-800">
                <X size={17} />
              </button>
            </div>
          ) : (
          <div className={clsx('flex items-center gap-2 rounded-full bg-white pr-1.5 pl-2 transition-[height] duration-300', expanded ? 'h-14' : 'h-11')}>
            <AiAvatar size={expanded ? 36 : 28} spin={busy} />
            <input
              ref={inputRef}
              value={q}
              onChange={(e) => { setQ(e.target.value); setFocused(true) }}
              onFocus={() => setFocused(true)}
              onKeyDown={onKeyDown}
              placeholder={ctxOp ? 'Type your answer, or “cancel”…' : ctxCoil ? `Ask more about ${ctxCoil}, or another stock question…` : expanded ? `Ask ${aiName} — “dispatch of coil L478”, “old stock”, or say “${wakeLabel}”…` : `Ask ${aiName}…`}
              className={clsx('h-full min-w-0 flex-1 bg-transparent px-1 text-slate-800 outline-none placeholder:text-slate-400', expanded ? 'text-[14.5px]' : 'text-[13.5px]')}
              spellCheck={false}
              autoComplete="off"
              aria-label={`Ask ${aiName}`}
            />
            {q && <button onClick={() => { setQ(''); inputRef.current?.focus() }} className="rounded-full p-1 text-slate-300 hover:text-slate-500"><X size={15} /></button>}
            {!q && !focused && !onSheets && <kbd className="hidden rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10.5px] font-medium text-slate-400 sm:block">Ctrl K</kbd>}
            {va.supported && va.wakeAllowed && (
              <button onClick={va.toggleWake} aria-pressed={va.wakeOn}
                title={va.wakeOn ? `Voice wake-up is on — say “${wakeLabel}”. Click to turn off.` : `Turn on voice wake-up (“${wakeLabel}”)`}
                className={clsx('relative flex shrink-0 items-center justify-center rounded-full transition', expanded ? 'h-10 w-10' : 'h-8 w-8',
                  va.wakeOn ? 'bg-emerald-50 text-emerald-600 hover:bg-emerald-100' : 'text-slate-400 hover:bg-slate-100 hover:text-slate-600')}>
                <Ear size={expanded ? 18 : 16} />
                {va.wakeOn && <span className="absolute top-1 right-1 h-2 w-2 rounded-full bg-emerald-500 ring-2 ring-white" />}
              </button>
            )}
            {va.supported && (
              <button onClick={va.talk} title="Speak your question" aria-label="Speak your question"
                className={clsx('flex shrink-0 items-center justify-center rounded-full text-slate-500 transition hover:bg-violet-50 hover:text-violet-600', expanded ? 'h-10 w-10' : 'h-8 w-8')}>
                <Mic size={expanded ? 19 : 17} />
              </button>
            )}
            <button
              onClick={() => (skipStream && !q.trim() ? skipStream() : ask())}
              disabled={!(skipStream && !q.trim()) && (!q.trim() || busy)}
              className={clsx('flex shrink-0 items-center justify-center rounded-full text-white shadow-sm transition enabled:hover:scale-105 disabled:opacity-35', expanded ? 'h-10 w-10' : 'h-8 w-8')}
              style={{ background: 'linear-gradient(135deg,#1d4f88,#6d5bd0)' }}
              aria-label={skipStream && !q.trim() ? 'Show full answer' : 'Ask'}
              title={skipStream && !q.trim() ? 'Show full answer' : undefined}
            >
              {busy ? <Loader2 size={17} className="animate-spin" /> : skipStream && !q.trim() ? <Square size={13} fill="currentColor" /> : <ArrowUp size={18} />}
            </button>
          </div>
          )}
        </div>
      </div>
    </div>
    </>
  )
}
