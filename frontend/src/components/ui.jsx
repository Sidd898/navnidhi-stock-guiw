import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, Info, Loader2, OctagonAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

const reduceMotion = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
const easeOut = (t) => 1 - Math.pow(1 - t, 3)

/** Tween a number from its previous value (0 on mount) to `value`. */
export function useCountUp(value, { duration = 900 } = {}) {
  const [v, setV] = useState(reduceMotion() ? value : 0)
  const from = useRef(reduceMotion() ? value : 0)
  useEffect(() => {
    if (typeof value !== 'number' || Number.isNaN(value)) return undefined
    if (reduceMotion()) { setV(value); from.current = value; return undefined }
    const start = performance.now()
    const a = from.current
    let raf
    const step = (now) => {
      const t = Math.min(1, (now - start) / duration)
      setV(a + (value - a) * easeOut(t))
      if (t < 1) raf = requestAnimationFrame(step)
      else from.current = value
    }
    raf = requestAnimationFrame(step)
    return () => { cancelAnimationFrame(raf); from.current = value }
  }, [value, duration])
  return v
}

const nfCache = {}
const nfFor = (d) => (nfCache[d] ||= new Intl.NumberFormat('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d }))

/** A number that counts up. Accepts a number, or an already formatted string like "1,000.634" / "98.6%". */
export function AnimatedNumber({ value, decimals, format, duration, className }) {
  let num = value
  let dec = decimals
  let prefix = ''
  let suffix = ''
  if (typeof value === 'string') {
    const m = value.trim().match(/^([+-]?)([\d,]+)(?:\.(\d+))?(\s*%?)$/)
    if (!m) return <span className={className}>{value}</span>
    num = Number(m[2].replace(/,/g, '') + (m[3] ? `.${m[3]}` : '')) * (m[1] === '-' ? -1 : 1)
    dec = m[3] ? m[3].length : 0
    prefix = m[1] === '+' ? '+' : ''
    suffix = m[4]
  }
  const v = useCountUp(typeof num === 'number' ? num : 0, { duration })
  if (typeof num !== 'number' || Number.isNaN(num)) return <span className={className}>{value ?? '—'}</span>
  const txt = format ? format(v) : nfFor(dec ?? 0).format(v)
  return <span className={className}>{prefix}{txt}{suffix}</span>
}

/** Width that animates from 0 to `pct` after mount. */
export function useGrow(pct, delay = 60) {
  const [w, setW] = useState(reduceMotion() ? pct : 0)
  useEffect(() => {
    const t = setTimeout(() => setW(pct), delay)
    return () => clearTimeout(t)
  }, [pct, delay])
  return w
}

/** Single-value animated bar (0–100). */
export function Meter({ value, color = '#1d4f88', height = 6, className, track = 'bg-slate-100' }) {
  const w = useGrow(Math.max(0, Math.min(100, value || 0)))
  return (
    <div className={clsx('w-full overflow-hidden rounded-full', track, className)} style={{ height }}>
      <div className="h-full rounded-full transition-[width] duration-[1100ms] ease-out" style={{ width: `${w}%`, background: color }} />
    </div>
  )
}

export function Card({ className, children, ...rest }) {
  return (
    <div className={clsx('rounded-xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(16,24,40,0.04)]', className)} {...rest}>
      {children}
    </div>
  )
}

export function CardHeader({ title, subtitle, action, icon: Icon }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-slate-100 px-5 py-4">
      <div className="flex items-start gap-3">
        {Icon && (
          <div className="mt-0.5 rounded-lg bg-brand-50 p-1.5 text-brand-600">
            <Icon size={16} />
          </div>
        )}
        <div>
          <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
          {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
        </div>
      </div>
      {action}
    </div>
  )
}

export function PageHeader({ title, subtitle, actions, eyebrow }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        {eyebrow && <div className="mb-1 text-xs font-semibold tracking-wider text-brand-600 uppercase">{eyebrow}</div>}
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

export function KpiCard({ label, value, unit = 'MT', sub, color, icon: Icon, footer, onClick }) {
  return (
    <Card
      className={clsx('relative overflow-hidden p-4', onClick && 'cursor-pointer transition hover:border-brand-200 hover:shadow-md')}
      onClick={onClick}
    >
      {color && <div className="absolute inset-y-0 left-0 w-1" style={{ background: color }} />}
      <div className="flex items-start justify-between">
        <div className="text-xs font-medium tracking-wide text-slate-500 uppercase">{label}</div>
        {Icon && (
          <div className="rounded-md p-1.5" style={{ background: color ? `${color}14` : '#f1f5f9', color: color || '#475569' }}>
            <Icon size={15} />
          </div>
        )}
      </div>
      <div className="mt-2 flex items-baseline gap-1.5">
        <AnimatedNumber value={value} className="tabular text-2xl font-semibold tracking-tight text-slate-900" />
        {unit && <span className="text-xs font-medium text-slate-400">{unit}</span>}
      </div>
      {sub && <div className="mt-1 text-xs text-slate-500">{sub}</div>}
      {footer && <div className="mt-3 border-t border-slate-100 pt-2.5 text-xs">{footer}</div>}
    </Card>
  )
}

const BADGE = {
  critical: 'bg-red-50 text-red-700 ring-red-600/15',
  mismatch: 'bg-red-50 text-red-700 ring-red-600/15',
  warning: 'bg-amber-50 text-amber-800 ring-amber-600/20',
  review: 'bg-amber-50 text-amber-800 ring-amber-600/20',
  info: 'bg-sky-50 text-sky-700 ring-sky-600/15',
  expected: 'bg-slate-100 text-slate-600 ring-slate-500/15',
  ok: 'bg-emerald-50 text-emerald-700 ring-emerald-600/15',
  match: 'bg-emerald-50 text-emerald-700 ring-emerald-600/15',
  open: 'bg-brand-50 text-brand-700 ring-brand-600/15',
  closed: 'bg-slate-100 text-slate-500 ring-slate-500/10',
  neutral: 'bg-slate-100 text-slate-600 ring-slate-500/10',
  'n/a': 'bg-slate-50 text-slate-400 ring-slate-400/10',
}
const LABEL = { ok: 'Healthy', match: 'Matched', mismatch: 'Mismatch', review: 'Review', expected: 'Expected gap', 'n/a': 'N/A' }

export function Badge({ tone = 'neutral', children, className, dot }) {
  return (
    <span className={clsx('inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ring-1 ring-inset', BADGE[tone] || BADGE.neutral, className)}>
      {dot && <span className="h-1.5 w-1.5 rounded-full bg-current opacity-80" />}
      {children ?? LABEL[tone] ?? tone}
    </span>
  )
}

export function StatusBadge({ status }) {
  const label = { critical: 'Critical', warning: 'Warning', ok: 'Healthy', info: 'Info' }[status] || LABEL[status] || status
  return <Badge tone={status} dot>{label}</Badge>
}

export function SeverityIcon({ severity, size = 15 }) {
  if (severity === 'critical') return <OctagonAlert size={size} className="text-red-600" />
  if (severity === 'warning') return <AlertTriangle size={size} className="text-amber-500" />
  if (severity === 'ok') return <CheckCircle2 size={size} className="text-emerald-600" />
  return <Info size={size} className="text-sky-600" />
}

export function Spinner({ label = 'Loading…' }) {
  return (
    <div className="flex items-center justify-center gap-2 py-24 text-sm text-slate-500">
      <Loader2 className="animate-spin" size={18} /> {label}
    </div>
  )
}

export function EmptyState({ icon: Icon, title, message, action }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
      {Icon && (
        <div className="mb-4 rounded-2xl bg-brand-50 p-4 text-brand-600">
          <Icon size={28} />
        </div>
      )}
      <h3 className="text-base font-semibold text-slate-900">{title}</h3>
      {message && <p className="mt-1 max-w-md text-sm text-slate-500">{message}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  )
}

const BUTTON_VARIANTS = {
  primary: 'bg-brand-900 text-white hover:bg-brand-800 shadow-sm',
  secondary: 'bg-white text-slate-700 ring-1 ring-inset ring-slate-200 hover:bg-slate-50 shadow-sm',
  ghost: 'text-slate-600 hover:bg-slate-100',
  danger: 'text-red-600 hover:bg-red-50',
  destructive: 'bg-red-600 text-white hover:bg-red-700 shadow-sm',
  success: 'bg-emerald-700 text-white hover:bg-emerald-800 shadow-sm',
  pdf: 'bg-red-700 text-white hover:bg-red-800 shadow-sm',
  // for dark / brand-coloured surfaces (hero cards, banners)
  inverse: 'bg-white text-brand-900 hover:bg-brand-50 hover:text-brand-950 shadow-sm ring-1 ring-inset ring-white/60',
  glass: 'bg-white/10 text-white ring-1 ring-inset ring-white/25 hover:bg-white/20',
}

// Colour utilities passed in className win over the variant's (no white-on-white surprises when a caller restyles).
const colourGroup = (c) => {
  const m = c.match(/^((?:[a-z-]+:)*)!?(bg|text|ring)-(.+)$/)
  if (!m) return null
  if (m[2] === 'text' && !/^(white|black|transparent|current|inherit|[a-z]+-\d{2,3}(\/\d+)?)$/.test(m[3])) return null
  if (m[2] === 'ring' && /^(\d|inset$)/.test(m[3])) return null
  return `${m[1]}${m[2]}`
}

export function Button({ variant = 'primary', size = 'md', className, children, as: As = 'button', ...rest }) {
  const own = new Set(String(className || '').split(/\s+/).map(colourGroup).filter(Boolean))
  const v = (BUTTON_VARIANTS[variant] || BUTTON_VARIANTS.primary).split(' ').filter((c) => !own.has(colourGroup(c))).join(' ')
  const s = { sm: 'h-8 px-2.5 text-xs gap-1.5', md: 'h-9 px-3.5 text-sm gap-2' }[size]
  return (
    <As className={clsx('inline-flex items-center justify-center rounded-lg font-medium whitespace-nowrap transition disabled:cursor-not-allowed disabled:opacity-50 aria-disabled:pointer-events-none aria-disabled:opacity-50', v, s, className)} {...rest}>
      {children}
    </As>
  )
}

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="no-scrollbar flex gap-1 overflow-x-auto border-b border-slate-200">
      {tabs.map((t) => (
        <button
          key={t.id}
          onClick={() => onChange(t.id)}
          className={clsx(
            '-mb-px flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-sm font-medium whitespace-nowrap transition',
            value === t.id ? 'border-brand-600 text-brand-700' : 'border-transparent text-slate-500 hover:text-slate-800',
          )}
        >
          {t.label}
          {t.count !== undefined && (
            <span className={clsx('rounded-full px-1.5 py-px text-[10px] font-semibold', value === t.id ? 'bg-brand-50 text-brand-700' : 'bg-slate-100 text-slate-500')}>
              {t.count}
            </span>
          )}
        </button>
      ))}
    </div>
  )
}

export function Segmented({ options, value, onChange }) {
  return (
    <div className="inline-flex rounded-lg bg-slate-100 p-0.5">
      {options.map((o) => (
        <button
          key={o.id}
          onClick={() => onChange(o.id)}
          className={clsx('rounded-md px-2.5 py-1 text-xs font-medium transition', value === o.id ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700')}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Legend({ items }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
      {items.map((i) => (
        <span key={i.label} className="inline-flex items-center gap-1.5 text-xs text-slate-500">
          <span className="h-2.5 w-2.5 rounded-sm" style={{ background: i.color }} />
          {i.label}
        </span>
      ))}
    </div>
  )
}

export function ProgressBar({ segments, height = 8 }) {
  const total = segments.reduce((a, s) => a + Math.max(0, s.value), 0) || 1
  const grown = useGrow(1, 80)
  return (
    <div className="flex w-full overflow-hidden rounded-full bg-slate-100" style={{ height }}>
      {segments.map((s) => (
        <div
          key={s.label}
          title={`${s.label}: ${s.value.toFixed(3)} MT`}
          className="transition-[width] duration-[1100ms] ease-out"
          style={{ width: `${grown * (Math.max(0, s.value) / total) * 100}%`, background: s.color }}
        />
      ))}
    </div>
  )
}
