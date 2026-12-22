/**
 * Speaking (speech synthesis) and listening (speech recognition) helpers around the browser's Web Speech API.
 * Chrome and Edge support both; other browsers may only speak.
 */

let voiceCfg = { name: '', lang: 'en-IN', rate: 1, pitch: 1, volume: 1 }
let voiceMuted = false

export const canSpeak = () => typeof window !== 'undefined' && 'speechSynthesis' in window
export const Recognition = typeof window !== 'undefined' ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null
export const canListen = () => !!Recognition

export function configureVoice(v) { voiceCfg = { ...voiceCfg, ...(v || {}) } }
export function setVoiceMuted(m) { voiceMuted = !!m; if (m) stopSpeaking() }

/** Voices load asynchronously in Chrome — resolve once they are there. */
export function loadVoices() {
  if (!canSpeak()) return Promise.resolve([])
  const have = window.speechSynthesis.getVoices()
  if (have.length) return Promise.resolve(have)
  return new Promise((resolve) => {
    const done = () => resolve(window.speechSynthesis.getVoices())
    window.speechSynthesis.addEventListener('voiceschanged', done, { once: true })
    setTimeout(done, 1500)
  })
}

const QUALITY = /natural|neural|online|google|premium|enhanced/i
/** The saved voice when this device has it, otherwise the best voice for the language. */
export function pickVoice(voices, name, lang) {
  if (!voices?.length) return null
  const exact = name && voices.find((v) => v.name === name)
  if (exact) return exact
  const base = (lang || 'en-IN').toLowerCase()
  const score = (v) => {
    const l = (v.lang || '').toLowerCase().replace('_', '-')
    return (l === base ? 100 : l.startsWith(base.split('-')[0]) ? 40 : 0) + (QUALITY.test(v.name) ? 10 : 0) + (v.localService ? 0 : 2)
  }
  return [...voices].sort((a, b) => score(b) - score(a))[0]
}

/* Voice-orb rhythm while the assistant talks. The browser gives no audio level for speech synthesis, so each spoken
 * word (boundary event) gives a beat, on top of a natural syllable-like rhythm while the engine is speaking. */
let lastBeat = 0
export function speechPulse(now = performance.now()) {
  if (!canSpeak() || !window.speechSynthesis.speaking) return 0.05
  const t = now / 1000
  const syll = 0.5 + 0.5 * Math.sin(t * 9.1) * Math.sin(t * 3.3 + 1.1)          // 0‥1, uneven like speech
  const beat = Math.max(0, 1 - (now - lastBeat) / 260)                          // decays 260 ms after a word
  return Math.min(1, 0.22 + 0.33 * syll + 0.45 * beat)
}

let speakSeq = 0
let speakOwner = ''
const LIVE = []

/** Stop speaking. With an owner ('assistant') only that owner's speech is stopped — so the AI bar re-mounting can
 *  never cut off the sign-in greeting. */
export function stopSpeaking(owner) {
  if (owner && speakOwner && owner !== speakOwner) return
  if (owner && !speakOwner) return
  speakSeq += 1
  speakOwner = ''
  pendingSpeech = null
  if (canSpeak()) window.speechSynthesis.cancel()
}

/* Chrome / Edge refuse to speak until the person has clicked or pressed a key on the page (autoplay rule). A
 * greeting asked for before that is kept and spoken on the first click / key press instead of being lost. */
let pendingSpeech = null
const activated = () => !navigator.userActivation || navigator.userActivation.hasBeenActive
function flushPending() {
  if (!pendingSpeech) return
  const { text, opts, resolve } = pendingSpeech
  pendingSpeech = null
  speak(text, opts).then(resolve)
}
if (typeof window !== 'undefined') {
  ;['pointerdown', 'keydown', 'touchstart'].forEach((ev) => window.addEventListener(ev, () => setTimeout(flushPending, 30), true))
}
/** `maxWait` (ms): give up when the first click comes later than this — a greeting a minute late sounds odd. */
export function speakWhenAllowed(text, { maxWait = 120000, ...opts } = {}) {
  if (activated()) return speak(text, opts)
  const queue = () => new Promise((resolve) => {
    pendingSpeech?.resolve({ spoken: false })
    pendingSpeech = { text, opts, resolve }
    setTimeout(() => { if (pendingSpeech?.text === text) { pendingSpeech = null; resolve({ spoken: false }) } }, maxWait)
  })
  // no click yet — but the app window may be allowed to speak anyway (started with the autoplay switch by
  // start_windows.bat, or the site is trusted): try straight away and only wait for a click when the browser refuses
  return speak(text, { ...opts, probe: true }).then((r) => (r.spoken ? r : queue()))
}
// Chrome loads its voices lazily — ask for them as soon as the app loads so the greeting can start on time
if (typeof window !== 'undefined' && 'speechSynthesis' in window) { try { window.speechSynthesis.getVoices() } catch { /* ignore */ } }

/**
 * Speak text. Long text is split into sentences (Chrome cuts long utterances).
 * Resolves when finished (or failed / cancelled) — never rejects. `force` ignores the person's mute (admin tests).
 */
export async function speak(text, { force = false, voice: override, onStart, owner = '', probe = false } = {}) {
  const t = String(text || '').trim()
  if (!t || !canSpeak() || (voiceMuted && !force)) return { spoken: false }
  const v = { ...voiceCfg, ...(override || {}) }
  const voices = await loadVoices()
  let chosen = pickVoice(voices, v.name, v.lang)
  // Hindi / Marathi answers: a voice that can read Devanagari (Marathi falls back to a Hindi voice when the device has none)
  if (override?.lang && !override?.name) {
    const want = override.lang.toLowerCase().split('-')[0]
    const has = (code) => voices.find((x) => (x.lang || '').toLowerCase().startsWith(code))
    if (!chosen || !(chosen.lang || '').toLowerCase().startsWith(want)) chosen = has(want) ? pickVoice(voices, '', override.lang) : (want === 'mr' && has('hi') ? pickVoice(voices, '', 'hi-IN') : chosen)
  }
  const synth = window.speechSynthesis
  // Chrome drops an utterance spoken straight after cancel() — only cancel when something is really playing
  if (synth.speaking || synth.pending) { synth.cancel(); await new Promise((r) => setTimeout(r, 60)) }
  const parts = t.split(/(?<=[.!?।])\s+/).filter(Boolean)   // sentence ends only — not the dot in 891.385
  const token = ++speakSeq
  speakOwner = owner
  return new Promise((resolve) => {
    let i = 0
    let settled = false
    let started = false
    let quiet = 0
    const finish = (spoken, blocked = false) => {
      if (settled) return
      settled = true
      clearInterval(watch)
      clearTimeout(guard)
      LIVE.length = 0
      if (token === speakSeq) speakOwner = ''
      resolve({ spoken, blocked })
    }
    // Chrome sometimes never fires 'end' (or garbage-collects the utterance): watch the engine itself
    const watch = setInterval(() => {
      if (token !== speakSeq) return finish(false)                 // a newer speak() / stopSpeaking() took over
      if (synth.speaking || synth.pending) { started = true; quiet = 0; return }
      quiet += 1
      if ((started && quiet >= 3) || quiet >= (probe ? 5 : 12)) { if (!started && probe) synth.cancel(); finish(started, !started && probe) }   // 0.75 s silent after speaking, 3 s never started
    }, 250)
    const guard = setTimeout(() => finish(true), 8000 + t.length * 90 / (v.rate || 1))
    const next = () => {
      if (settled) return
      if (i >= parts.length) { finish(true); return }
      const u = new SpeechSynthesisUtterance(parts[i].trim())
      LIVE.push(u)                                                  // keep a reference so 'end' fires (Chrome GC bug)
      if (chosen) { u.voice = chosen; u.lang = chosen.lang } else u.lang = v.lang
      u.rate = v.rate; u.pitch = v.pitch; u.volume = v.volume
      u.onstart = () => { started = true; lastBeat = performance.now(); if (i === 0) onStart?.() }
      u.onboundary = () => { lastBeat = performance.now() }          // each spoken word: a beat for the voice orb
      u.onend = () => { i += 1; next() }
      u.onerror = (e) => {
        if (e.error === 'interrupted' || e.error === 'canceled') finish(true)
        else if (e.error === 'not-allowed' && !started) { synth.cancel(); finish(false, true) }   // autoplay rule: no click yet
        else { i += 1; next() }
      }
      synth.speak(u)
    }
    next()
  })
}

/* ------------------------------------------------------------------ wake phrase matching */
const LEADS = {
  hey: ['hey', 'hay', 'hei', 'he', 'hai', 'a', 'ae', 'e', 'ay', 'ey', 'eh', 'hee', 'hea', 'hy', 'heyy', 'hayy'],
  hello: ['hello', 'hallo', 'helo', 'hullo', 'hellow', 'halo', 'helalo', 'helo', 'hailo'],
  hi: ['hi', 'hai', 'high', 'hiya'],
  ok: ['ok', 'okay', 'okey', 'o.k'],
  namaste: ['namaste', 'namaskar'],
}
const DEV_C = { क: 'k', ख: 'kh', ग: 'g', घ: 'gh', च: 'ch', छ: 'chh', ज: 'j', झ: 'jh', ट: 't', ठ: 'th', ड: 'd', ढ: 'dh', ण: 'n', त: 't', थ: 'th', द: 'd', ध: 'dh', न: 'n',
  प: 'p', फ: 'f', ब: 'b', भ: 'bh', म: 'm', य: 'y', र: 'r', ल: 'l', ळ: 'l', व: 'v', श: 'sh', ष: 'sh', स: 's', ह: 'h' }
const DEV_V = { अ: 'a', आ: 'a', इ: 'i', ई: 'i', उ: 'u', ऊ: 'u', ए: 'e', ऐ: 'ai', ओ: 'o', औ: 'au', ऍ: 'e', ऑ: 'o' }
const DEV_M = { 'ा': 'a', 'ि': 'i', 'ी': 'i', 'ु': 'u', 'ू': 'u', 'े': 'e', 'ै': 'ai', 'ो': 'o', 'ौ': 'au', 'ॅ': 'e', 'ॉ': 'o', 'ं': 'n', 'ँ': 'n' }
/** Rough Devanagari → Latin ("हे नवनिधी" → "he navanidhi") so the wake phrase is recognised whatever language the mic is in. */
export function romanize(text) {
  return String(text || '').replace(/[\u0900-\u097f]+/g, (w) => {
    let out = ''
    const ch = [...w]
    for (let i = 0; i < ch.length; i += 1) {
      const c = ch[i]
      if (DEV_C[c]) {
        out += DEV_C[c]
        const nx = ch[i + 1]
        if (nx === '्') { i += 1 } else if (DEV_M[nx]) { out += DEV_M[nx]; i += 1 } else if (i + 1 < ch.length) out += 'a'
      } else if (DEV_V[c]) out += DEV_V[c]
      else if (DEV_M[c]) out += DEV_M[c]
    }
    return out || 'x'
  })
}
const clean = (s) => romanize(String(s || '').normalize('NFC')).toLowerCase().normalize('NFKD').replace(/[^a-z0-9 ]+/g, ' ').replace(/\s+/g, ' ').trim()

function lev(a, b) {
  if (a === b) return 0
  const m = a.length; const n = b.length
  if (!m || !n) return m || n
  let prev = Array.from({ length: n + 1 }, (_, j) => j)
  for (let i = 1; i <= m; i += 1) {
    const cur = [i]
    for (let j = 1; j <= n; j += 1) cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1))
    prev = cur
  }
  return prev[n]
}
const similar = (a, b) => 1 - lev(a, b) / Math.max(a.length, b.length, 1)
/** Sound-alike spelling: speech engines write Indian names many ways (dh/d, ee/i, w/v, doubled letters). */
const phon = (s) => s.replace(/([bcdgkpt])h/g, '$1').replace(/w/g, 'v').replace(/ee|ea|ie|y/g, 'i').replace(/oo|ou/g, 'u')
  .replace(/(.)\1+/g, '$1')
const sounds = (cand, name) => similar(cand, name) >= 0.72 || similar(phon(cand), phon(name)) >= 0.75
/** The start of the name is what engines get right ("Navneet", "Navnit", "Navni" for "Navnidhi"). */
const sameStart = (cand, name) => {
  if (cand.length < 4 || name.length < 5) return false
  const c = phon(cand); const n = phon(name)
  const k = Math.min(4, n.length - 1)
  return c.slice(0, k) === n.slice(0, k) || (c.length >= 5 && similar(c.slice(0, 5), n.slice(0, 5)) >= 0.8 && c[0] === n[0])
}

/**
 * Build a matcher for the admin's wake phrases ("Hey Navnidhi", "Hello Navnidhi" …).
 * Speech engines spell the name many ways ("nav nidhi", "navnidi"), so the name part is matched loosely while a
 * greeting word in front is required — "Navnidhi" alone is said all day in the office.
 * match(text) → null | { phrase, rest } (rest = words said after the wake phrase).
 */
export function wakeMatcher(phrases = [], alsoAccept = []) {
  const extra = alsoAccept.map((x) => clean(x).replace(/ /g, '')).filter(Boolean)
  const rules = phrases.map((p) => {
    const w = clean(p).split(' ')
    const lead = w[0]
    // the last part of the name alone ("Hey Nidhi") is accepted too — it is how engines often cut it
    const name = w.slice(1).join('')
    const tail = w.length === 2 && name.length >= 7 ? name.slice(Math.ceil(name.length / 2) - 1) : ''
    return { phrase: p, leads: new Set([lead, ...(LEADS[lead] || [])]), name, tail }
  }).filter((r) => r.name)
  const allLeads = [...new Set(rules.flatMap((r) => [...r.leads]))].filter((l) => l.length >= 2).sort((a, b) => b.length - a.length)
  return (text) => {
    let words = clean(text).split(' ').filter(Boolean)
    // "heynavnidhi" written as one word → "hey navnidhi"
    words = words.flatMap((wd) => {
      const l = allLeads.find((x) => wd.length >= x.length + 4 && wd.startsWith(x))
      return l && rules.some((r) => sounds(wd.slice(l.length), r.name) || sameStart(wd.slice(l.length), r.name)) ? [l, wd.slice(l.length)] : [wd]
    })
    // the same words in their original script, so a Hindi / Marathi question after the wake phrase stays as said
    const orig = String(text || '').normalize('NFC').toLowerCase().replace(/[^a-z0-9\u00c0-\u024f\u0900-\u097f ]+/g, ' ').split(' ').filter(Boolean)
    const restOf = (k) => (orig.length === words.length ? orig : words).slice(k).join(' ')
    for (let i = 0; i < words.length; i += 1) {
      for (const r of rules) {
        if (!r.leads.has(words[i])) continue
        for (let n = 1; n <= 3 && i + n < words.length + 1; n += 1) {
          const cand = words.slice(i + 1, i + 1 + n).join('')
          if (!cand) continue
          const ok = sounds(cand, r.name) || extra.includes(cand) || extra.some((x) => similar(cand, x) >= 0.85)
            || (n === 1 && !/^navig/.test(cand) && sameStart(cand, r.name))
            || (n === 1 && r.tail && phon(cand) === phon(r.tail))
          if (ok) {
            return { phrase: r.phrase, rest: restOf(i + 1 + n) }
          }
        }
      }
    }
    return null
  }
}

/**
 * Always-on recognition that heals itself. Chrome ends a session after a pause, on network hiccups, or refuses to
 * start while the previous session is still closing — every one of those is retried, and a watchdog replaces a
 * session that has gone silent without telling us.
 * onText(text, final, alternatives) · onLive(bool) session running · onSpeech(bool) someone is talking.
 */
export class Listener {
  constructor({ lang = 'en-IN', onText, onError, onLive, onSpeech } = {}) {
    Object.assign(this, { lang, onText, onError, onLive, onSpeech })
    this.want = false
    this.rec = null
    this.fails = 0
    this.last = 0
    this.dog = null
    this.closing = null      // session we aborted that has not reported 'end' yet
    this.started = false
    this.openedAt = 0
  }

  /** Switch language (e.g. Marathi questions, English wake phrase) — restarts the session cleanly. */
  setLang(lang) {
    if (!lang || lang === this.lang) return
    this.lang = lang
    if (this.rec) { this._drop(); this._again(0) }
  }

  /** Fresh session (used after a timeout so a stale Chrome session can never keep us deaf). */
  restart() {
    if (!this.want) return
    this._drop()
    this._again(0)
  }

  start() {
    if (!Recognition) { this.onError?.('unsupported'); return }
    const fresh = !this.want            // switched on again (ear button / after Stop) — not just "keep listening"
    this.want = true
    if (fresh) { this.fails = 0; this.heardAt = 0; this.freshAt = Date.now(); this.freshRetry = false }
    if (!this.rec) { if (this.closing) this._again(150); else this._open() }
    if (!this.dog) this.dog = setInterval(() => this._check(), 1000)
  }

  stop() {
    this.want = false
    clearInterval(this.dog)
    this.dog = null
    clearTimeout(this.retry)
    this._drop()
    this.onLive?.(false)
    this.onSpeech?.(false)
  }

  _drop() {
    const r = this.rec
    this.rec = null
    if (r) {
      r.onresult = null; r.onerror = null; r.onstart = null
      r.onspeechstart = null; r.onspeechend = null; r.onsoundstart = null; r.onsoundend = null
      // Chrome ignores (or half-starts) a new session while the old one is closing: wait for its 'end' (max 1 s)
      this.closing = r
      // …and give the engine a moment after 'end' before the next start (it is still releasing the microphone)
      const done = () => { if (this.closing === r) { clearTimeout(this.closeT); this.closeT = setTimeout(() => { if (this.closing === r) this.closing = null; if (this.want && !this.rec) this._again(0) }, 600) } }
      r.onend = done
      clearTimeout(this.closeT)
      this.closeT = setTimeout(() => { if (this.closing === r) { this.closing = null; if (this.want && !this.rec) this._again(0) } }, 1200)
      try { r.abort() } catch { done() }
    }
  }

  _again(delay) {
    clearTimeout(this.retry)
    this.retry = setTimeout(() => { if (this.want && !this.rec) this._open() }, delay)
  }

  _check() {
    if (!this.want) return
    if (!this.rec) { if (!this.closing) this._again(0); return }
    // asked to start but Chrome never confirmed within 2 s (normally ~0.2 s): a dead session — replace it
    if (!this.started && Date.now() - this.openedAt > 2000) { this._drop(); this.onLive?.(false); return }
    // Chrome sometimes gives a "deaf" session when it is started again soon after being stopped: it reports start but
    // never hears anything. Right after switching back on, replace a session with no sound for 8 s (twice at most).
    if (this.freshAt && !this.heardAt && this.started && Date.now() - this.freshAt < 30000 && Date.now() - this.last > 8000) {
      this.freshAt = this.freshRetry ? 0 : Date.now(); this.freshRetry = !this.freshRetry
      this._drop(); this.onLive?.(false); this._again(150); return
    }
    // no start / result / sound for 20 s: the session died quietly — replace it
    if (Date.now() - this.last > 20000) { this._drop(); this.onLive?.(false); this._again(150) }
  }

  _open() {
    if (this.closing) { this._again(150); return }       // the previous session is still shutting down
    const r = new Recognition()
    this.started = false
    this.openedAt = Date.now()
    const mine = () => this.rec === r
    r.lang = this.lang
    r.continuous = true
    r.interimResults = true
    r.maxAlternatives = 3
    this.last = Date.now()
    r.onstart = () => { if (!mine()) return; this.started = true; this.last = Date.now(); this.onLive?.(true) }
    r.onsoundstart = () => { if (mine()) { this.last = Date.now(); this.heardAt = this.last } }
    r.onspeechstart = () => { if (!mine()) return; this.last = Date.now(); this.onSpeech?.(true) }
    r.onspeechend = () => { if (mine()) this.onSpeech?.(false) }
    r.onresult = (e) => {
      if (!mine()) return
      this.last = Date.now()
      this.heardAt = this.last
      this.fails = 0
      for (let i = e.resultIndex; i < e.results.length; i += 1) {
        const res = e.results[i]
        const alts = Array.from(res).map((a) => a.transcript)
        this.onText?.(alts[0] || '', res.isFinal, alts, Number(res[0]?.confidence) || 0)
      }
    }
    r.onerror = (e) => {
      if (!mine()) return
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed' || e.error === 'audio-capture') {
        this.want = false
        this.onError?.(e.error)
      } else if (e.error !== 'no-speech' && e.error !== 'aborted') this.fails += 1   // network, etc.
    }
    r.onend = () => {
      if (!mine()) return
      this.rec = null
      this.onLive?.(false)
      this.onSpeech?.(false)
      if (this.want) this._again(Math.min(5000, 450 + this.fails * 800))
    }
    this.rec = r
    try {
      r.start()
    } catch {
      // the previous session is still closing — try again shortly instead of staying deaf
      this.rec = null
      this.fails += 1
      if (this.want) this._again(400)
    }
  }
}
