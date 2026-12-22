import clsx from 'clsx'
import { ChevronDown, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { speechPulse } from '../../lib/speech'

/*
 * ChatGPT-style voice orb.
 *
 *   listening — breathes softly; when you talk it swells and its edge ripples with your real microphone level
 *   thinking  — the clouds inside swirl faster and the orb pulses gently
 *   speaking  — pulses with the assistant's voice (every spoken word gives it a beat)
 *
 * Drawn on a canvas at 60 fps without re-rendering React. The microphone level comes from a Web Audio analyser on the
 * same microphone the speech recogniser uses (no extra permission prompt — the site already has the microphone).
 */

const SPEAKING = new Set(['speak', 'say', 'greet'])
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v))

/** Live microphone loudness 0‥1 in a ref (null while off). */
export function useMicLevel(on) {
  const level = useRef(null)
  useEffect(() => {
    if (!on || !navigator.mediaDevices?.getUserMedia) { level.current = null; return undefined }
    let stream; let ctx; let raf; let alive = true
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }).then((s) => {
      if (!alive) { s.getTracks().forEach((t) => t.stop()); return }
      stream = s
      ctx = new (window.AudioContext || window.webkitAudioContext)()
      const an = ctx.createAnalyser()
      an.fftSize = 512
      ctx.createMediaStreamSource(s).connect(an)
      const buf = new Uint8Array(an.fftSize)
      const tick = () => {
        an.getByteTimeDomainData(buf)
        let sum = 0
        for (let i = 0; i < buf.length; i += 1) { const v = (buf[i] - 128) / 128; sum += v * v }
        const rms = Math.sqrt(sum / buf.length)
        level.current = clamp((rms - 0.012) * 9)
        raf = requestAnimationFrame(tick)
      }
      tick()
    }).catch(() => { level.current = null })
    return () => {
      alive = false
      cancelAnimationFrame(raf)
      stream?.getTracks().forEach((t) => t.stop())
      ctx?.close().catch(() => {})
      level.current = null
    }
  }, [on])
  return level
}

/** The orb itself. `micRef` = live mic level ref, `fallback` = coarse level from the recogniser (0‥1). */
export function AiOrb({ phase, size = 220, micRef, fallback = 0, className }) {
  const canvas = useRef(null)
  const state = useRef({ phase, fallback })
  state.current.phase = phase
  state.current.fallback = fallback

  useEffect(() => {
    const cv = canvas.current
    if (!cv) return undefined
    const dpr = Math.min(window.devicePixelRatio || 1, 2)
    cv.width = size * dpr
    cv.height = size * dpr
    const g = cv.getContext('2d')
    g.scale(dpr, dpr)
    const calm = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    const c = size / 2
    let lvl = 0
    let spin = 0
    let last = performance.now()
    let raf
    const clouds = [
      { a: 0.0, sp: 0.55, d: 0.42, r: 0.62, col: '255,255,255', o: 0.62 },
      { a: 2.1, sp: -0.42, d: 0.48, r: 0.55, col: '255,255,255', o: 0.5 },
      { a: 4.0, sp: 0.33, d: 0.36, r: 0.5, col: '186,230,253', o: 0.55 },
      { a: 1.2, sp: -0.6, d: 0.5, r: 0.46, col: '167,139,250', o: 0.32 },   // a touch of the app's violet
      { a: 3.3, sp: 0.75, d: 0.3, r: 0.38, col: '255,255,255', o: 0.45 },
    ]

    const frame = (now) => {
      const dt = Math.min(0.05, (now - last) / 1000)
      last = now
      const t = now / 1000
      const { phase: ph, fallback: fb } = state.current
      // target level for this phase
      let target
      if (ph === 'listen') target = micRef?.current ?? fb
      else if (SPEAKING.has(ph)) target = speechPulse(now)
      else if (ph === 'think') target = 0.1
      else target = 0.06
      lvl += (target - lvl) * (target > lvl ? 0.32 : 0.09)
      const speed = calm ? 0.35 : ph === 'think' ? 2.6 : ph === 'listen' ? 0.9 + lvl * 2.2 : SPEAKING.has(ph) ? 1.3 + lvl : 0.6
      spin += dt * speed

      const breathe = (calm ? 0.01 : 0.028) * Math.sin(t * 1.7)
      const pulse = ph === 'think' && !calm ? 0.035 * Math.sin(t * 3.4) : 0
      const R = size * 0.29 * (1 + breathe + pulse + lvl * 0.2)   // room for the glow inside the canvas
      const amp = calm ? 0.01 : 0.014 + lvl * 0.075 + (ph === 'think' ? 0.012 : 0)

      g.clearRect(0, 0, size, size)
      // edge of the blob
      const path = new Path2D()
      const N = 72
      for (let i = 0; i <= N; i += 1) {
        const th = (i / N) * Math.PI * 2
        const k = 1 + amp * (0.55 * Math.sin(3 * th + spin * 1.3) + 0.35 * Math.sin(5 * th - spin * 1.9) + 0.4 * Math.sin(2 * th + spin * 0.8))
        const x = c + Math.cos(th) * R * k
        const y = c + Math.sin(th) * R * k
        if (i === 0) path.moveTo(x, y); else path.lineTo(x, y)
      }
      path.closePath()

      // soft glow around it
      g.save()
      g.shadowColor = `rgba(59,130,246,${0.28 + lvl * 0.4})`
      g.shadowBlur = size * (0.07 + lvl * 0.07)
      g.fillStyle = '#3b82f6'
      g.fill(path)
      g.restore()

      g.save()
      g.clip(path)
      const base = g.createRadialGradient(c - R * 0.25, c - R * 0.45, R * 0.1, c, c + R * 0.2, R * 1.25)
      base.addColorStop(0, '#f0f9ff')
      base.addColorStop(0.35, '#7dd3fc')
      base.addColorStop(0.72, '#2563eb')
      base.addColorStop(1, '#1e3a8a')
      g.fillStyle = base
      g.fillRect(0, 0, size, size)
      // drifting clouds
      for (const cl of clouds) {
        const a = cl.a + spin * cl.sp
        const x = c + Math.cos(a) * R * cl.d
        const y = c + Math.sin(a * 1.15) * R * cl.d * 0.9
        const rr = R * cl.r * (1 + 0.08 * Math.sin(t * 0.9 + cl.a) + lvl * 0.15)
        const cg = g.createRadialGradient(x, y, 0, x, y, rr)
        cg.addColorStop(0, `rgba(${cl.col},${cl.o})`)
        cg.addColorStop(1, `rgba(${cl.col},0)`)
        g.fillStyle = cg
        g.beginPath(); g.arc(x, y, rr, 0, Math.PI * 2); g.fill()
      }
      // glassy highlight
      const hl = g.createRadialGradient(c - R * 0.35, c - R * 0.5, 0, c - R * 0.35, c - R * 0.5, R * 0.7)
      hl.addColorStop(0, 'rgba(255,255,255,.55)')
      hl.addColorStop(1, 'rgba(255,255,255,0)')
      g.fillStyle = hl
      g.fillRect(0, 0, size, size)
      g.restore()
      g.strokeStyle = 'rgba(255,255,255,.55)'
      g.lineWidth = Math.max(1, size / 160)
      g.stroke(path)

      raf = requestAnimationFrame(frame)
    }
    raf = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(raf)
  }, [size, micRef])

  return <canvas ref={canvas} className={clsx('block shrink-0', className)} style={{ width: size, height: size }} aria-hidden="true" data-testid="ai-orb" />
}

const LABEL = { heard: 'I’m here', greet: 'Speaking', listen: 'Listening', think: 'Thinking', speak: 'Speaking', say: 'Speaking' }

/**
 * Floating voice orb (bottom-right, above the page — the app stays fully visible and usable). The words you say and the
 * answer appear in the AI bar as usual. Tap the orb while it talks to interrupt and ask something new; Esc stops.
 */
export function VoiceStage({ va, aiName }) {
  const [hidden, setHidden] = useState(false)
  const show = va.active && !hidden
  const mic = useMicLevel(va.active && va.phase === 'listen')

  useEffect(() => { if (!va.active) setHidden(false) }, [va.active])
  useEffect(() => {
    if (!va.active) return undefined
    const k = (e) => { if (e.key === 'Escape') { e.preventDefault(); va.cancel() } }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [va.active, va])

  if (!show) return null
  const speaking = SPEAKING.has(va.phase)
  return (
    <div className="animate-pop pointer-events-auto fixed right-1 bottom-24 z-40 flex flex-col items-center sm:right-2 sm:bottom-28"
      role="status" aria-label={`${aiName} voice — ${LABEL[va.phase] || ''}`} data-testid="voice-stage" data-phase={va.phase}>
      <div className="group relative">
        <button type="button" onClick={speaking ? va.talk : undefined} tabIndex={speaking ? 0 : -1}
          title={speaking ? 'Tap to interrupt and ask something new' : LABEL[va.phase]}
          className={clsx('block rounded-full outline-none', speaking ? 'cursor-pointer' : 'cursor-default')} aria-label={speaking ? 'Interrupt and ask' : LABEL[va.phase]}>
          <AiOrb phase={va.phase} size={128} micRef={mic} fallback={va.level} />
        </button>
        <div className="absolute -top-1 -right-1 flex gap-1 opacity-0 transition group-hover:opacity-100 focus-within:opacity-100">
          <button onClick={() => setHidden(true)} title="Hide the orb (voice keeps going)" aria-label="Hide orb"
            className="flex h-7 w-7 items-center justify-center rounded-full bg-white/95 text-slate-500 shadow ring-1 ring-slate-200 hover:text-slate-800">
            <ChevronDown size={15} />
          </button>
          <button onClick={va.cancel} title="Stop (Esc)" aria-label="Stop voice" data-testid="voice-stop"
            className="flex h-7 w-7 items-center justify-center rounded-full bg-slate-900 text-white shadow hover:bg-black">
            <X size={14} />
          </button>
        </div>
      </div>
      <div className="-mt-3 rounded-full bg-white/90 px-3 py-1 text-[10.5px] font-semibold tracking-[0.2em] text-slate-600 uppercase shadow-sm ring-1 ring-slate-200/80 backdrop-blur" aria-live="polite">
        {va.followUp && va.phase === 'listen' ? 'Your turn' : LABEL[va.phase] || ''}{va.phase === 'listen' || va.phase === 'think' ? '…' : ''}
      </div>
      {speaking && <div className="mt-1 text-[10.5px] text-slate-400">tap to interrupt</div>}
    </div>
  )
}
