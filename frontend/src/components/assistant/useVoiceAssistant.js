import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { play } from '../../lib/sound'
import { Listener, canListen, speak, stopSpeaking, wakeMatcher } from '../../lib/speech'
import { useVoice } from '../../lib/voice'
import { useToast } from '../Toast'

/**
 * Voice conversation for the AI bar.
 *
 *   idle ──(ear on)──▶ wake ──"Hey Navnidhi"──▶ heard ──▶ greet ("Hello Ravi, how can I help you?") ──▶ listen
 *                       ▲                          └─(question in the same breath)──────────────────────────┤
 *                       │                                                                                    ▼
 *                       └──── (silence) ◀── follow-up listen ◀── speak (answer; "Hey Navnidhi" interrupts) ◀── think
 *
 * One recognition session stays open while the ear is on (it heals itself if Chrome drops it). It is PAUSED whenever
 * the assistant speaks (greeting, answer, "didn't catch that") — the speakers would otherwise feed its own voice back
 * into the microphone and it would answer itself in a loop. To interrupt an answer: tap the orb, the mic button or Esc.
 * On top of that an echo filter drops anything heard just after speaking that repeats what the assistant just said.
 */
const ECHO_TAIL_MS = 900          // room echo / speaker tail after the assistant stops talking
const ECHO_WINDOW_MS = 4000       // for this long, a transcript that repeats a run of the assistant's words is ignored
const words = (t) => String(t || '').toLowerCase().normalize('NFKD').replace(/[^\p{L}\p{N} ]+/gu, ' ').split(/\s+/).filter(Boolean)
const LANG_TAG = { en: 'en-IN', hi: 'hi-IN', mr: 'mr-IN' }
const aiNameOf = (p) => (p || '').replace(/^(hey|hi|hello|ok|okay)\s+/i, '').trim() || 'The assistant'
const speakOpts = (lang) => (lang && lang !== 'en' && LANG_TAG[lang] ? { owner: 'assistant', voice: { lang: LANG_TAG[lang], name: '' } } : { owner: 'assistant' })

export function useVoiceAssistant({ onQuestion }) {
  const { settings, texts, wakeOn, setWakeOn, wakeAllowed, aiLang } = useVoice()
  const toast = useToast()
  const [phase, setPhaseState] = useState('idle')
  const [interim, setInterim] = useState('')
  const [caption, setCaption] = useState('')
  const [live, setLive] = useState(false)          // microphone session running
  const [talking, setTalking] = useState(false)    // someone is speaking into it
  const [followUp, setFollowUp] = useState(false)
  const phaseRef = useRef('idle')
  const listener = useRef(null)
  const timers = useRef({})
  const pendingRest = useRef('')
  const heardText = useRef('')
  const convLang = useRef('en')                   // language of the last answer
  const spoken = useRef({ text: '', until: 0 })    // what the assistant said last, and when it stopped (Infinity = talking)
  const askRef = useRef(onQuestion)
  askRef.current = onQuestion
  const cfg = useRef({})
  cfg.current = { settings, texts, wakeOn, wakeAllowed, aiLang }

  const matcher = useMemo(() => wakeMatcher(settings?.wake?.phrases || [], settings?.wake?.also_accept || []), [settings])
  const matchRef = useRef(matcher)
  matchRef.current = matcher

  const epoch = useRef(0)
  const setPhase = (p) => { phaseRef.current = p; epoch.current += 1; setPhaseState(p) }
  const clear = (k) => { clearTimeout(timers.current[k]); delete timers.current[k] }
  const clearAll = () => Object.keys(timers.current).forEach(clear)
  const wakeWanted = () => cfg.current.wakeOn && cfg.current.wakeAllowed && document.visibilityState === 'visible'

  const handlers = useRef({})
  const mic = useCallback(() => {
    const base = cfg.current.settings?.wake?.lang || 'en-IN'
    const ai = cfg.current.aiLang || 'en'
    // waiting for the wake phrase uses the wake language; questions use the admin's assistant language (never guessed)
    const lang = ['wake', 'heard', 'speak', 'say', 'idle'].includes(phaseRef.current) || ai === 'en' ? base : LANG_TAG[ai] || base
    if (listener.current) listener.current.setLang(lang)          // one Listener for the whole time; clean restarts
    else {
      listener.current = new Listener({
        lang,
        onText: (...a) => handlers.current.text?.(...a),
        onError: (e) => handlers.current.error?.(e),
        onLive: setLive,
        onSpeech: setTalking,
      })
    }
    return listener.current
  }, [])
  const micOn = () => mic().start()
  const micOff = () => listener.current?.stop()

  /** Is this transcript the assistant's own voice coming back through the microphone? */
  const isEcho = (t) => {
    const s = spoken.current
    if (!s.text) return false
    const now = Date.now()
    if (now - s.until > ECHO_WINDOW_MS) return false
    const heard = words(t)
    if (!heard.length) return true
    const saidWords = words(s.text)
    if (now < s.until + ECHO_TAIL_MS) {
      // still talking / its last syllable ringing: drop what sounds like its own words, keep the person's (quick replies)
      const set = new Set(saidWords)
      return heard.filter((w) => set.has(w)).length / heard.length >= 0.5
    }
    // later only a real repeat counts — 3+ words in a row from what it said ("total stock" is never dropped)
    if (heard.length < 3) return false
    const said = ` ${saidWords.join(' ')} `
    let run = 0; let best = 0
    for (let i = 0; i < heard.length; i += 1) {
      for (let j = heard.length; j > i + best; j -= 1) {
        if (said.includes(` ${heard.slice(i, j).join(' ')} `)) { run = j - i; break }
      }
      best = Math.max(best, run); run = 0
    }
    return best >= 3
  }

  /** Speak with the microphone paused, so the assistant never hears (and answers) itself. */
  const sayIt = async (text, opts) => {
    micOff()
    const mine = { text, until: Infinity }
    spoken.current = mine
    try { return await speak(text, opts) } finally { if (spoken.current === mine) spoken.current = { text, until: Date.now() } }
  }

  // ------------------------------------------------------------------ transitions
  const backToRest = useCallback(() => {
    clearAll()
    setInterim('')
    setCaption('')
    setFollowUp(false)
    if (wakeWanted()) { setPhase('wake'); micOn() } else { micOff(); setPhase('idle') }
  }, [mic]) // eslint-disable-line react-hooks/exhaustive-deps

  const startListen = useCallback(({ follow = false, long = false } = {}) => {
    clearAll()
    if (!follow) stopSpeaking('assistant')
    setInterim('')
    setCaption('')
    heardText.current = ''
    setFollowUp(follow)
    setPhase('listen')
    if (!follow) play('listen')
    micOn()
    const w = cfg.current.settings?.wake || {}
    // the assistant asked a question (an operation is collecting details): give the full listening time
    const secs = (follow && !long ? (w.follow_up_seconds || 6) : (w.listen_seconds || 8) + (long ? 2 : 0)) * 1000
    const expire = () => {
      if (phaseRef.current !== 'listen') return
      const said = heardText.current.trim()
      if (said) { handlers.current.submit?.(said); return }
      if (follow && !long) { backToRest(); return }      // no follow-up question: quietly wait for the wake phrase again
      play('done')
      const msg = cfg.current.texts?.not_heard
      if (!msg) { backToRest(); return }
      setPhase('say')
      setCaption(msg)
      sayIt(msg, speakOpts(convLang.current)).then(() => {
        if (phaseRef.current === 'say') backToRest()
      })
    }
    timers.current.listen = setTimeout(expire, secs)
    handlers.current.expire = expire
  }, [backToRest, mic]) // eslint-disable-line react-hooks/exhaustive-deps

  const submit = useCallback(async (q) => {
    clearAll()
    play('done')
    setInterim(q)
    setFollowUp(false)
    setPhase('think')
    let r = null
    try { r = await askRef.current?.(q) } catch { r = null }
    if (phaseRef.current !== 'think') return
    if (r?.lang) convLang.current = r.lang
    const w = cfg.current.settings?.wake || {}
    const say = cfg.current.settings?.greet?.speak_answers !== false ? r?.speech : ''
    if (say) {
      // microphone paused while it talks (no self-listening); tap the orb / mic / Esc to interrupt
      setPhase('speak')
      setCaption(say)
      await sayIt(say, speakOpts(r?.lang))
      if (phaseRef.current !== 'speak') return
    }
    if (r?.expect_reply) startListen({ follow: true, long: true })      // e.g. "What is the grade?" — always wait for the answer
    else if (r && w.follow_up !== false) startListen({ follow: true })
    else backToRest()
  }, [backToRest, startListen, mic]) // eslint-disable-line react-hooks/exhaustive-deps
  handlers.current.submit = submit

  const unclear = useCallback(async () => {
    clearAll()
    const msg = "Sorry, I didn't catch that clearly. Please say it again."
    setPhase('say')
    setCaption(msg)
    await sayIt(msg, speakOpts(convLang.current))
    if (phaseRef.current === 'say') startListen({ follow: true, long: true })
  }, [startListen]) // eslint-disable-line react-hooks/exhaustive-deps

  const greet = useCallback(async () => {
    clearAll()
    const msg = cfg.current.texts?.wake_reply || 'How can I help you?'
    setPhase('greet')
    setCaption(msg)
    await sayIt(msg, { owner: 'assistant' })            // never listen to our own greeting
    if (phaseRef.current === 'greet') startListen()
  }, [startListen]) // eslint-disable-line react-hooks/exhaustive-deps

  const afterWake = useCallback((rest) => {
    clear('heard')
    const q = (rest || '').trim()
    if (q.split(' ').filter(Boolean).length >= 2) submit(q)
    else greet()
  }, [submit, greet])

  // ------------------------------------------------------------------ recognition events
  handlers.current.text = (text, final, alts, conf = 0) => {
    const p = phaseRef.current
    if (p === 'speak' || p === 'say' || p === 'greet') return         // its own voice — the mic should be paused anyway
    if (isEcho(text)) return                                          // the tail of what it just said
    if (p === 'think') {
      // "Hey Navnidhi" while an answer is still on its way (the AI can take a few seconds): start over and listen
      let hit = null
      for (const t of alts || [text]) { hit = matchRef.current(t); if (hit) break }
      if (!hit) return
      setPhase('heard')
      setCaption('')
      setInterim(hit.rest || '')
      play('wake')
      pendingRest.current = hit.rest
      if (final) afterWake(hit.rest)
      else timers.current.heard = setTimeout(() => afterWake(pendingRest.current), 1300)
      return
    }
    if (p === 'wake' || p === 'heard' || p === 'speak' || p === 'say') {
      let hit = null
      for (const t of alts || [text]) { hit = matchRef.current(t); if (hit) break }
      if (!hit) return
      if (p === 'speak' || p === 'say') stopSpeaking('assistant')     // interrupted the answer / message
      pendingRest.current = hit.rest
      if (p !== 'heard') {
        setPhase('heard')
        setCaption('')
        setInterim('')
        play('wake')
        timers.current.heard = setTimeout(() => afterWake(pendingRest.current), 1300)
      }
      if (hit.rest) setInterim(hit.rest)
      if (final) afterWake(hit.rest)
    } else if (p === 'listen') {
      const t = text.trim()
      if (!t) return
      // a fresh "Hey Navnidhi" inside a follow-up just starts over
      const again = matchRef.current(t)
      const q = again ? again.rest : t
      heardText.current = q
      setInterim(q || t)
      clear('listen')
      if (final) {
        // the admin's minimum recognition confidence: an unclear question is asked again instead of guessed
        const minC = Number(cfg.current.settings?.wake?.min_confidence) || 0
        if (q && minC && conf > 0 && conf * 100 < minC) { unclear(); return }
        if (q) submit(q); else greet()
        return
      }
      timers.current.listen = setTimeout(() => handlers.current.expire?.(), 1800)   // stop after a short pause
    }
  }
  handlers.current.error = (e) => {
    if (e === 'not-allowed' || e === 'service-not-allowed' || e === 'audio-capture') {
      toast.error('Microphone not available', e === 'audio-capture' ? 'No microphone was found on this computer.' : 'Allow the microphone for this site (lock icon in the address bar), then try again.')
      setWakeOn(false)
    } else if (e === 'unsupported') {
      toast.warning('Voice not supported in this browser', 'Use Google Chrome or Microsoft Edge to talk to the assistant.')
    }
    clearAll()
    stopSpeaking('assistant')
    micOff()
    setInterim('')
    setCaption('')
    setPhase('idle')
  }

  // ------------------------------------------------------------------ safety net: a phase that never finishes returns to rest
  useEffect(() => {
    const limit = { heard: 6000, greet: 25000, say: 25000, listen: 40000, think: 90000, speak: 180000 }[phase]
    if (!limit) return undefined
    const mine = epoch.current
    const id = setTimeout(() => {
      if (epoch.current !== mine) return
      stopSpeaking('assistant')
      listener.current?.restart()
      backToRest()
    }, limit)
    return () => clearTimeout(id)
  }, [phase, backToRest])

  // ------------------------------------------------------------------ ear on / off, tab visibility
  useEffect(() => {
    const p = phaseRef.current
    if (wakeOn && wakeAllowed) { if (p === 'idle') backToRest() } else if (p === 'wake' || p === 'heard') backToRest()
  }, [wakeOn, wakeAllowed, backToRest])

  useEffect(() => {
    const onVis = () => {
      const p = phaseRef.current
      if (document.visibilityState === 'hidden') {
        if (p === 'wake' || p === 'heard') { micOff(); setPhase('idle') }
      } else if (p === 'idle') backToRest()
    }
    document.addEventListener('visibilitychange', onVis)
    return () => document.removeEventListener('visibilitychange', onVis)
  }, [backToRest]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => { clearAll(); listener.current?.stop(); stopSpeaking('assistant') }, [])

  // ------------------------------------------------------------------ actions for the UI
  const talk = useCallback(() => {
    if (!canListen()) { handlers.current.error('unsupported'); return }
    const p = phaseRef.current
    if ((p === 'listen' && !followUp) || p === 'heard') { stopSpeaking('assistant'); backToRest(); return }
    if (p === 'speak' || p === 'say' || p === 'greet') spoken.current = { text: '', until: 0 }   // the person chose to talk now
    startListen()                                                      // also: interrupt an answer and ask something new
  }, [startListen, backToRest, followUp])

  const phrase = () => cfg.current.settings?.wake?.phrases?.[0] || 'Hey Navnidhi'

  // The X button stops voice completely — the conversation, the speech and the "Hey Navnidhi" listening. People then
  // click the ear button to start again; if the ear stayed on, that click would switch it OFF and the wake phrase
  // would seem broken.
  const cancel = useCallback(() => {
    stopSpeaking('assistant')
    const wasOn = cfg.current.wakeOn && cfg.current.wakeAllowed
    if (wasOn) { cfg.current.wakeOn = false; setWakeOn(false) }      // cfg first: backToRest must already see it off
    backToRest()
    if (wasOn) toast.info('Voice stopped', `Click the ear button to listen for “${phrase()}” again, or the microphone to ask one question.`)
  }, [backToRest, setWakeOn, toast]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggleWake = useCallback(() => {
    if (!canListen()) { handlers.current.error('unsupported'); return }
    const next = !cfg.current.wakeOn
    cfg.current.wakeOn = next                                         // a quick second click must see the new state
    setWakeOn(next)
    if (next) toast.success('Voice wake-up is on', `Say “${phrase()}” any time — it keeps listening until you switch it off.`)
    else toast.info('Voice wake-up is off', `${aiNameOf(phrase())} is not listening now. Click the ear button again to turn it back on.`)
  }, [setWakeOn, toast]) // eslint-disable-line react-hooks/exhaustive-deps

  return {
    supported: canListen(), phase, interim, caption, talk, cancel, toggleWake, followUp,
    wakeOn: wakeOn && wakeAllowed, wakeAllowed, live, talking,
    level: phase === 'listen' ? (talking || interim ? 1 : 0.12) : 0,
    active: ['heard', 'greet', 'listen', 'think', 'speak', 'say'].includes(phase),
  }
}
