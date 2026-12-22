/**
 * UI sound effects — synthesised with the Web Audio API (no audio files, works offline).
 * Configured from the admin's Voice & sounds settings; each person can mute their own browser.
 */

let ctx = null
let cfg = { enabled: true, volume: 0.6, theme: 'soft', events: {} }
let muted = false

const N = { A3: 220, C4: 261.6, D4: 293.7, E4: 329.6, F4: 349.2, G4: 392, A4: 440, B4: 493.9, C5: 523.3, D5: 587.3, E5: 659.3, F5: 698.5, G5: 784, A5: 880, B5: 987.8, C6: 1046.5, E6: 1318.5, G6: 1568, B6: 1975.5 }

// note: [freq, start s, length s, gain, freqEnd?]
const SOUNDS = {
  login: [[N.C5, 0, 0.5, 0.5], [N.E5, 0.09, 0.5, 0.45], [N.G5, 0.18, 0.55, 0.42], [N.C6, 0.28, 0.9, 0.38]],
  logout: [[N.G5, 0, 0.35, 0.4], [N.E5, 0.1, 0.35, 0.4], [N.C5, 0.2, 0.6, 0.4]],
  success: [[N.E5, 0, 0.18, 0.45], [N.A5, 0.09, 0.45, 0.42]],
  error: [[N.A3 * 2, 0, 0.16, 0.5], [N.F4, 0.15, 0.32, 0.5]],
  warning: [[N.D5, 0, 0.14, 0.42], [N.D5, 0.17, 0.22, 0.42]],
  notify: [[N.A5, 0, 0.6, 0.38], [N.E6, 0.0, 0.35, 0.12]],
  send: [[420, 0, 0.13, 0.3, 940]],
  answer: [[N.C6, 0, 0.12, 0.28], [N.G5, 0.07, 0.3, 0.26]],
  wake: [[N.C6, 0, 0.22, 0.3], [N.E6, 0.06, 0.24, 0.28], [N.G6, 0.12, 0.26, 0.24], [N.B6, 0.18, 0.5, 0.2]],
  listen: [[660, 0, 0.14, 0.34, 990]],
  done: [[990, 0, 0.14, 0.3, 620]],
}
const THEME = {
  soft: { wave: 'sine', attack: 0.012, overtone: 0.18 },
  crisp: { wave: 'triangle', attack: 0.004, overtone: 0.08 },
  minimal: { wave: 'sine', attack: 0.006, overtone: 0, only: 1 },
}

function audio() {
  if (typeof window === 'undefined') return null
  const AC = window.AudioContext || window.webkitAudioContext
  if (!AC) return null
  if (!ctx) ctx = new AC()
  if (ctx.state === 'suspended') ctx.resume().catch(() => {})
  return ctx
}

// browsers only allow audio after the first click / key press
if (typeof window !== 'undefined') {
  const unlock = () => { audio(); window.removeEventListener('pointerdown', unlock); window.removeEventListener('keydown', unlock) }
  window.addEventListener('pointerdown', unlock)
  window.addEventListener('keydown', unlock)
}

export function configureSounds(next) { cfg = { ...cfg, ...(next || {}) } }
export function setSoundMuted(m) { muted = !!m }

/** Play one sound. `force` ignores the on/off switches (admin test buttons) but still uses volume & theme. */
export function play(name, { force = false, theme, volume } = {}) {
  if (!force && (muted || !cfg.enabled || cfg.events?.[name] === false)) return
  const notes = SOUNDS[name]
  const ac = audio()
  if (!notes || !ac) return
  const th = THEME[theme || cfg.theme] || THEME.soft
  const vol = (volume ?? cfg.volume ?? 0.6) * 0.5
  if (vol <= 0) return
  const t0 = ac.currentTime + 0.01
  const out = ac.createGain()
  out.gain.value = vol
  out.connect(ac.destination)
  ;(th.only ? notes.slice(0, Math.max(1, Math.ceil(notes.length / 2))) : notes).forEach(([f, at, len, g, f2]) => {
    const parts = [[1, g]]
    if (th.overtone) parts.push([2, g * th.overtone])
    parts.forEach(([mul, gain]) => {
      const o = ac.createOscillator()
      const e = ac.createGain()
      o.type = mul === 1 ? th.wave : 'sine'
      o.frequency.setValueAtTime(f * mul, t0 + at)
      if (f2) o.frequency.exponentialRampToValueAtTime(f2 * mul, t0 + at + len * 0.9)
      e.gain.setValueAtTime(0.0001, t0 + at)
      e.gain.exponentialRampToValueAtTime(gain, t0 + at + th.attack)
      e.gain.exponentialRampToValueAtTime(0.0001, t0 + at + len)
      o.connect(e).connect(out)
      o.start(t0 + at)
      o.stop(t0 + at + len + 0.05)
    })
  })
  setTimeout(() => out.disconnect(), 2500)
}

export const SOUND_LABELS = {
  login: 'Sign in', logout: 'Sign out', success: 'Success', error: 'Error', warning: 'Warning', notify: 'Notification',
  send: 'Question sent', answer: 'Answer arrives', wake: 'Wake word heard', listen: 'Start listening', done: 'Stop listening',
}
