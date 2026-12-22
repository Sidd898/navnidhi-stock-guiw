import { useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { configureSounds, play, setSoundMuted } from '../lib/sound'
import { configureVoice, loadVoices, setVoiceMuted, speakWhenAllowed } from '../lib/speech'
import { isMutedFor } from '../lib/voice'

const WORD = 'NAVNIDHI'
const NAME_AT = 950      // ms after the splash opens: the name line starts typing — and the greeting is spoken with it
const WAIT_TEXT = 650    // the greeting text may arrive a little later; never hold the name back longer than this
const HOLD_MS = 3300

function greeting(d = new Date()) {
  const h = d.getHours()
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'
}

/** Typographic name splash played right after a successful sign-in (every account — admin and user). */
export default function LoginSplash() {
  const { welcome, clearWelcome } = useAuth()
  const [typed, setTyped] = useState(0)
  const [leaving, setLeaving] = useState(false)
  const [line, setLine] = useState('')
  const fallback = useMemo(() => (welcome ? `${greeting()}, ${String(welcome.name).split(' ')[0]}` : ''), [welcome])

  /* One timeline: the chime plays at once; the name line and the spoken greeting (in the admin's tone, e.g.
   * "Hi Ravi, good morning! How are you doing today?") start together at NAME_AT — the moment the name appears.
   * Settings and voices are fetched in parallel straight away so nothing waits on them. */
  useEffect(() => {
    if (!welcome) return undefined
    let alive = true
    const timers = []
    let typer
    setTyped(0)
    setLeaving(false)
    setLine('')
    const muted = isMutedFor(welcome.username)
    setSoundMuted(muted)
    setVoiceMuted(muted)
    const opened = performance.now()
    let started = false
    let texts = null
    const begin = () => {
      if (!alive || started) return
      started = true
      const text = texts?.login_title || fallback
      setLine(text)
      let n = 0
      typer = setInterval(() => { n += 1; setTyped(n); if (n >= text.length) clearInterval(typer) }, 34)
      // speak now, with the name (not tied to this component: the splash may close while it is still talking)
      if (texts?.login) speakWhenAllowed(texts.login, { maxWait: 20000 })
    }
    loadVoices()   // warm the voice list so the first word is not late
    api.voiceSettings().then((d) => {
      if (!alive) return
      configureSounds(d.settings.sounds)
      configureVoice(d.settings.voice)
      play('login')
      texts = d.texts
      const wait = NAME_AT - (performance.now() - opened)
      if (wait <= 0) begin(); else timers.push(setTimeout(begin, wait))
    }).catch(() => { play('login'); begin() })
    timers.push(setTimeout(begin, NAME_AT + WAIT_TEXT))   // never hold the name back for a slow answer
    timers.push(setTimeout(() => setLeaving(true), HOLD_MS))
    timers.push(setTimeout(() => clearWelcome(), HOLD_MS + 600))
    return () => { alive = false; timers.forEach(clearTimeout); clearInterval(typer) }
  }, [welcome, fallback, clearWelcome])

  if (!welcome) return null
  return (
    <div className="fixed inset-0 z-[100] flex cursor-pointer flex-col items-center justify-center overflow-hidden bg-brand-950 select-none"
      style={{ animation: leaving ? 'type-out .6s cubic-bezier(.6,0,.4,1) forwards' : 'fade-in .25s ease-out both' }}
      onClick={() => setLeaving(true)} role="status" aria-label={`Welcome to Navnidhi. ${line || fallback}`}>
      <div className="pointer-events-none absolute inset-0" style={{ background: 'radial-gradient(900px 480px at 50% 46%, rgba(37,99,168,.38), transparent 70%)' }} />
      <div className="pointer-events-none absolute inset-x-0 top-1/2 h-px bg-gradient-to-r from-transparent via-white/[0.06] to-transparent" />

      <div className="relative">
        <div className="type-word text-[44px] leading-none font-extrabold text-white sm:text-[76px]" aria-hidden="true">
          {WORD.split('').map((ch, i) => (
            <span key={i} className="inline-block overflow-hidden align-bottom" style={{ paddingBottom: '0.08em' }}>
              <span className="type-letter" style={{ animationDelay: `${0.1 + i * 0.065}s` }}>{ch}</span>
            </span>
          ))}
        </div>
        {/* light sweep over the word */}
        <div className="type-word type-shine pointer-events-none absolute inset-0 text-[44px] leading-none font-extrabold sm:text-[76px]" aria-hidden="true">
          {WORD.split('').map((ch, i) => <span key={i} className="inline-block" style={{ paddingBottom: '0.08em' }}>{ch}</span>)}
        </div>
      </div>

      <div className="mt-5 flex items-center gap-4">
        <span className="h-px w-16 origin-right bg-sky-300/60 sm:w-24" style={{ animation: 'type-rule .9s .85s cubic-bezier(.16,1,.3,1) both' }} />
        <span className="text-[11px] font-semibold tracking-[0.5em] text-sky-200/80 uppercase sm:text-xs" style={{ animation: 'fade-in .6s 1s both' }}>Steels LLP</span>
        <span className="h-px w-16 origin-left bg-sky-300/60 sm:w-24" style={{ animation: 'type-rule .9s .85s cubic-bezier(.16,1,.3,1) both' }} />
      </div>

      <div className="mt-10 h-7 text-lg font-medium text-white/85 sm:text-xl">
        {line.slice(0, typed)}
        <span className="ml-0.5 inline-block h-[1.05em] w-[2px] translate-y-[3px] bg-sky-300" style={{ animation: 'type-caret 1s steps(1) infinite', opacity: typed ? 1 : 0 }} />
      </div>
      <div className="absolute bottom-7 text-[11px] tracking-[0.3em] text-white/25 uppercase" style={{ animation: 'fade-in .6s 1.6s both' }}>Stock management · Job work</div>
    </div>
  )
}
