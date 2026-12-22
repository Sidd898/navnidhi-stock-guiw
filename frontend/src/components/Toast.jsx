import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, Info, OctagonAlert, X } from 'lucide-react'
import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react'
import { play } from '../lib/sound'

const Ctx = createContext(null)
const SOUND = { success: 'success', error: 'error', warning: 'warning', info: 'notify' }
const ICON = { success: CheckCircle2, error: OctagonAlert, warning: AlertTriangle, info: Info }
const TONE = {
  success: 'text-emerald-600',
  error: 'text-red-600',
  warning: 'text-amber-500',
  info: 'text-sky-600',
}

export function ToastProvider({ children }) {
  const [items, setItems] = useState([])
  const seq = useRef(0)
  const dismiss = useCallback((id) => setItems((xs) => xs.map((x) => (x.id === id ? { ...x, leaving: true } : x))), [])
  const push = useCallback((type, title, message, { duration = 4200, action } = {}) => {
    const id = ++seq.current
    play(SOUND[type])
    setItems((xs) => [...xs.slice(-3), { id, type, title, message, action }])
    if (duration) setTimeout(() => dismiss(id), duration)
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id || !x.leaving)), duration + 400)
    return id
  }, [dismiss])
  // stable object: components may list `toast` in effect deps without re-running on every toast
  const api = useMemo(() => ({
    success: (t, m, o) => push('success', t, m, o),
    error: (t, m, o) => push('error', t, m, { duration: 7000, ...o }),
    warning: (t, m, o) => push('warning', t, m, o),
    info: (t, m, o) => push('info', t, m, o),
    dismiss,
  }), [push, dismiss])
  return (
    <Ctx.Provider value={api}>
      {children}
      <div className="pointer-events-none fixed top-4 right-4 z-[90] flex w-[380px] max-w-[calc(100vw-2rem)] flex-col gap-2" aria-live="polite">
        {items.map((t) => {
          const Icon = ICON[t.type]
          return (
            <div
              key={t.id}
              className={clsx(
                'pointer-events-auto flex items-start gap-3 rounded-xl border border-slate-200 bg-white/95 p-3.5 shadow-lg ring-1 ring-black/5 backdrop-blur',
                t.leaving ? 'toast-out' : 'toast-in',
              )}
            >
              <Icon size={18} className={clsx('mt-0.5 shrink-0', TONE[t.type])} />
              <div className="min-w-0 flex-1">
                <div className="text-sm font-semibold text-slate-900">{t.title}</div>
                {t.message && <div className="mt-0.5 text-xs leading-relaxed text-slate-500">{t.message}</div>}
                {t.action && (
                  <button onClick={() => { t.action.onClick(); dismiss(t.id) }} className="mt-1.5 text-xs font-semibold text-brand-600 hover:underline">
                    {t.action.label}
                  </button>
                )}
              </div>
              <button onClick={() => dismiss(t.id)} className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"><X size={14} /></button>
            </div>
          )
        })}
      </div>
    </Ctx.Provider>
  )
}

export const useToast = () => useContext(Ctx)
