import { useEffect, useState } from 'react'
import { useAuth } from '../lib/auth'

const WORD = 'NAVNIDHI'
const MIN_MS = 2300

/** Animated brand intro shown while the app boots and the first snapshot list loads. */
export default function Splash() {
  const { ready, user } = useAuth()
  const loading = !ready
  const [minDone, setMinDone] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const [gone, setGone] = useState(false)

  useEffect(() => {
    document.getElementById('boot')?.remove()          // static pre-JS splash in index.html
    const t = setTimeout(() => setMinDone(true), MIN_MS)
    return () => clearTimeout(t)
  }, [])
  useEffect(() => {
    if (minDone && !loading && !leaving) {
      setLeaving(true)
      const t = setTimeout(() => setGone(true), 650)
      return () => clearTimeout(t)
    }
    return undefined
  }, [minDone, loading, leaving])

  if (gone) return null
  const status = loading ? 'Checking your session…' : user ? `Welcome back, ${user.full_name || user.username}` : 'Ready'

  return (
    <div
      className="fixed inset-0 z-[100] flex flex-col items-center justify-center overflow-hidden"
      style={{
        background: 'radial-gradient(1200px 600px at 50% 38%, #173f6d 0%, #0f2a4a 45%, #0a1c33 100%)',
        animation: leaving ? 'splash-out .65s cubic-bezier(.6,0,.4,1) forwards' : undefined,
      }}
      aria-label="Loading Navnidhi"
      role="status"
    >
      {/* soft grid */}
      <div className="pointer-events-none absolute inset-0 opacity-[0.07]"
        style={{ backgroundImage: 'linear-gradient(#fff 1px, transparent 1px), linear-gradient(90deg, #fff 1px, transparent 1px)', backgroundSize: '44px 44px', maskImage: 'radial-gradient(circle at 50% 40%, #000 0%, transparent 65%)' }} />

      {/* emblem */}
      <div className="relative mb-8 flex h-28 w-28 items-center justify-center">
        {[0, 1, 2].map((i) => (
          <span key={i} className="absolute inset-0 rounded-[28px] border border-sky-300/40"
            style={{ animation: `splash-ring 2.4s ${0.5 + i * 0.6}s cubic-bezier(.2,.6,.3,1) infinite`, opacity: 0 }} />
        ))}
        <div className="relative flex h-28 w-28 items-center justify-center rounded-[28px] bg-white/[0.06] ring-1 ring-white/15 backdrop-blur"
          style={{ animation: 'pop-in .7s cubic-bezier(.2,.8,.2,1) both' }}>
          <svg viewBox="0 0 64 64" className="h-16 w-16">
            <defs>
              <linearGradient id="nv-g" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stopColor="#7dd3fc" /><stop offset="1" stopColor="#ffffff" />
              </linearGradient>
            </defs>
            <path d="M16 48V16h7l18 20V16h7v32h-7L23 28v20z" fill="url(#nv-g)" fillOpacity="0" stroke="#bae6fd" strokeWidth="1.4" strokeLinejoin="round"
              strokeDasharray="260" strokeDashoffset="260"
              style={{ animation: 'splash-draw 1.1s .25s ease-out forwards, splash-fill .6s 1.15s ease-out forwards' }} />
          </svg>
        </div>
      </div>

      {/* word mark */}
      <div className="flex gap-[0.18em] text-4xl font-semibold tracking-[0.18em] text-white sm:text-5xl">
        {WORD.split('').map((ch, i) => (
          <span key={i} style={{ animation: `splash-letter .6s ${0.55 + i * 0.07}s cubic-bezier(.2,.7,.2,1) both` }}>{ch}</span>
        ))}
      </div>
      <div className="mt-3 text-[13px] tracking-[0.32em] text-sky-200/70 uppercase" style={{ animation: 'fade-up .7s 1.25s both' }}>
        Stock Management · Job Work
      </div>

      {/* progress */}
      <div className="mt-10 h-[3px] w-56 overflow-hidden rounded-full bg-white/10" style={{ animation: 'fade-in .4s 1.1s both' }}>
        <div className="h-full origin-left rounded-full"
          style={{ background: 'linear-gradient(90deg,#38bdf8,#a78bfa,#f472b6)', animation: `splash-bar ${MIN_MS - 900}ms 1.1s cubic-bezier(.4,0,.2,1) both` }} />
      </div>
      <div className="mt-3 h-4 text-[11.5px] text-white/45" style={{ animation: 'fade-in .4s 1.3s both' }}>{status}</div>

      <div className="absolute bottom-6 text-[11px] tracking-wider text-white/25" style={{ animation: 'fade-in .6s 1.6s both' }}>
        Coils · RM · WIP · FG · Dispatch · Reconciliation
      </div>
    </div>
  )
}
