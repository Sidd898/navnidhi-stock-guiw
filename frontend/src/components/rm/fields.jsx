import clsx from 'clsx'
import { AlertTriangle, Check, ChevronDown, Loader2, X } from 'lucide-react'
import { forwardRef, useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { usePortalHost, useTabActiveRef } from '../../lib/tabs'

/** Label + hint + error/warn line around an input. */
export function FieldShell({ label, required, hint, excel, error, warn, children, className, htmlFor, aside, name }) {
  return (
    <div className={clsx('min-w-0', className)} data-field={name}>
      <div className="mb-1.5 flex items-baseline justify-between gap-2">
        <label htmlFor={htmlFor} className="truncate text-[12.5px] font-medium text-slate-700">
          {label}
          {required && <span className="ml-0.5 text-red-500">*</span>}
        </label>
        {aside || (excel && <span className="truncate font-mono text-[10px] text-slate-400" title="Column in the customer's Excel RM sheet">{excel}</span>)}
      </div>
      {children}
      {error ? (
        <p className="field-msg mt-1 flex items-start gap-1 text-[11.5px] font-medium text-red-600"><X size={12} className="mt-px shrink-0" />{error}</p>
      ) : warn ? (
        <p className="field-msg mt-1 flex items-start gap-1 text-[11.5px] text-amber-700"><AlertTriangle size={12} className="mt-px shrink-0" />{warn}</p>
      ) : hint ? (
        <p className="mt-1 text-[11.5px] text-slate-400">{hint}</p>
      ) : null}
    </div>
  )
}

export const inputCls = (error, warn, extra) => clsx(
  'h-10 w-full rounded-lg border bg-white px-3 text-sm text-slate-900 shadow-[inset_0_1px_1px_rgba(16,24,40,0.03)] outline-none transition',
  'placeholder:text-slate-300 focus:ring-4',
  error ? 'border-red-300 focus:border-red-400 focus:ring-red-500/10'
    : warn ? 'border-amber-300 focus:border-amber-400 focus:ring-amber-500/10'
      : 'border-slate-200 hover:border-slate-300 focus:border-brand-500 focus:ring-brand-500/10',
  extra,
)

export const TextInput = forwardRef(function TextInput({ error, warn, className, numeric, upper, onChange, ...rest }, ref) {
  return (
    <input
      ref={ref}
      data-entry-field
      autoComplete="off"
      spellCheck={false}
      inputMode={numeric ? 'decimal' : undefined}
      className={inputCls(error, warn, clsx(numeric && 'tabular text-right font-medium', upper && 'uppercase', className))}
      onChange={(e) => {
        let v = e.target.value
        if (numeric) v = v.replace(/[^0-9.]/g, '').replace(/(\..*)\./g, '$1')
        onChange?.(v)
      }}
      {...rest}
    />
  )
})

/**
 * Autocomplete combo: free text + ranked suggestions, full keyboard support.
 * Enter selects the highlighted option (and is swallowed); otherwise it bubbles so the form can advance.
 */
export function Combo({
  value, onChange, options = [], placeholder, error, warn, upper = true, loadOptions, renderOption, onPick,
  emptyText, inputRef, className, autoFocus, id, minChars = 0, maxShown = 8,
}) {
  const [open, setOpen] = useState(false)
  const [hi, setHi] = useState(0)
  const [remote, setRemote] = useState(null)
  const [loading, setLoading] = useState(false)
  const localRef = useRef(null)
  const ref = inputRef || localRef
  const listId = useId()
  const q = (value || '').toString().trim().toUpperCase()

  useEffect(() => {
    if (!loadOptions || !open) return undefined
    if (q.length < minChars) { setRemote([]); return undefined }
    const ctl = new AbortController()
    setLoading(true)
    const t = setTimeout(() => {
      loadOptions(q, ctl.signal).then((r) => { setRemote(r); setLoading(false) }).catch(() => setLoading(false))
    }, 140)
    return () => { clearTimeout(t); ctl.abort() }
  }, [q, open, loadOptions, minChars])

  const shown = useMemo(() => {
    if (loadOptions) return (remote || []).slice(0, maxShown)
    const opts = options.map((o) => (typeof o === 'string' ? { value: o } : o))
    if (!q) return opts.slice(0, maxShown)
    const starts = opts.filter((o) => o.value.toUpperCase().startsWith(q))
    const has = opts.filter((o) => !o.value.toUpperCase().startsWith(q) && o.value.toUpperCase().includes(q))
    return [...starts, ...has].slice(0, maxShown)
  }, [options, q, remote, loadOptions, maxShown])

  useEffect(() => { setHi(0) }, [q])

  const pick = (o) => {
    onChange(o.value)
    onPick?.(o)
    setOpen(false)
  }

  const exact = shown.length === 1 && shown[0].value.toUpperCase() === q

  return (
    <div className={clsx('relative', className)}>
      <input
        id={id}
        ref={ref}
        data-entry-field
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        autoComplete="off"
        spellCheck={false}
        autoFocus={autoFocus}
        value={value ?? ''}
        placeholder={placeholder}
        className={inputCls(error, warn, clsx('pr-8', upper && 'uppercase'))}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        onChange={(e) => { onChange(e.target.value); setOpen(true) }}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true); setHi((h) => Math.min(h + 1, shown.length - 1)) }
          else if (e.key === 'ArrowUp') { e.preventDefault(); setHi((h) => Math.max(h - 1, 0)) }
          else if (e.key === 'Escape') { if (open) { e.stopPropagation(); setOpen(false) } }
          else if (e.key === 'Enter' && !e.ctrlKey && !e.metaKey && open && shown[hi] && q && !exact) { e.preventDefault(); pick(shown[hi]) }
          else if (e.key === 'Enter' && !e.ctrlKey && !e.metaKey && open && exact) { onPick?.(shown[0]); setOpen(false) }
          else if (e.key === 'Tab' && open && q && shown[hi] && !exact && !e.shiftKey) { pick(shown[hi]) }
        }}
      />
      <span className="pointer-events-none absolute top-1/2 right-2.5 -translate-y-1/2 text-slate-300">
        {loading ? <Loader2 size={14} className="animate-spin" /> : <ChevronDown size={14} />}
      </span>
      {open && (shown.length > 0 || (emptyText && q.length >= minChars)) && (
        <div id={listId} role="listbox" className="combo-pop absolute z-30 mt-1 max-h-72 w-full min-w-[220px] overflow-y-auto rounded-lg border border-slate-200 bg-white py-1 shadow-xl ring-1 ring-black/5">
          {shown.length === 0 && <div className="px-3 py-2 text-xs text-slate-400">{emptyText}</div>}
          {shown.map((o, i) => (
            <button
              type="button"
              key={`${o.value}-${i}`}
              role="option"
              aria-selected={i === hi}
              onMouseDown={(e) => { e.preventDefault(); pick(o) }}
              onMouseEnter={() => setHi(i)}
              className={clsx('flex w-full items-center gap-2 px-3 py-1.5 text-left text-sm', i === hi ? 'bg-brand-50 text-brand-900' : 'text-slate-700')}
            >
              {renderOption ? renderOption(o, i === hi) : (
                <>
                  <span className="min-w-0 flex-1 truncate font-medium">{o.label || o.value}</span>
                  {o.hint && <span className="shrink-0 text-[11px] text-slate-400">{o.hint}</span>}
                  {(value || '').toUpperCase() === o.value.toUpperCase() && <Check size={13} className="shrink-0 text-brand-600" />}
                </>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/** Quick chips that set a value (e.g. common thicknesses / locations). */
export function Chips({ options, value, onPick, className, max = 6, format = (v) => v }) {
  if (!options?.length) return null
  return (
    <div className={clsx('mt-1.5 flex flex-wrap gap-1', className)}>
      {options.slice(0, max).map((o) => {
        const v = typeof o === 'object' ? o.value : o
        const active = String(value ?? '').toUpperCase() === String(v).toUpperCase()
        return (
          <button
            type="button"
            tabIndex={-1}
            key={v}
            onClick={() => onPick(String(v))}
            className={clsx(
              'rounded-md px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset transition',
              active ? 'bg-brand-900 text-white ring-brand-900' : 'bg-slate-50 text-slate-600 ring-slate-200 hover:bg-white hover:ring-brand-300',
            )}
          >
            {format(v)}
          </button>
        )
      })}
    </div>
  )
}

export function Modal({ open, onClose, title, subtitle, children, footer, width = 'max-w-lg', icon: Icon, tone = 'brand' }) {
  const tabOn = useTabActiveRef()      // hidden app tab: ignore keys
  const portalHost = usePortalHost()   // pop-ups live inside their tab
  useEffect(() => {
    if (!open) return undefined
    const h = (e) => { if (!tabOn.current) return; if (e.key === 'Escape') onClose?.() }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [open, onClose])
  if (!open) return null
  const toneCls = { brand: 'bg-brand-50 text-brand-600', amber: 'bg-amber-50 text-amber-600', red: 'bg-red-50 text-red-600' }[tone]
  return createPortal(
    <div className="fixed inset-0 z-[70] flex items-end justify-center p-0 sm:items-center sm:p-4" role="dialog" aria-modal="true">
      <div className="animate-fade absolute inset-0 bg-slate-900/40 backdrop-blur-[2px]" onClick={onClose} />
      <div className={clsx('animate-pop relative flex max-h-[92vh] w-full flex-col overflow-hidden rounded-t-2xl bg-white shadow-2xl ring-1 ring-black/5 sm:rounded-2xl', width)}>
        <div className="flex items-start gap-3 border-b border-slate-100 px-5 py-4">
          {Icon && <div className={clsx('rounded-lg p-2', toneCls)}><Icon size={18} /></div>}
          <div className="min-w-0 flex-1">
            <h3 className="text-base font-semibold text-slate-900">{title}</h3>
            {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
          </div>
          {onClose && <button onClick={onClose} className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"><X size={16} /></button>}
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer && <div className="flex items-center justify-end gap-2 border-t border-slate-100 bg-slate-50/60 px-5 py-3">{footer}</div>}
      </div>
    </div>,
    portalHost,
  )
}

export function Kbd({ children, className }) {
  return <kbd className={clsx('rounded border border-slate-200 bg-white px-1 py-px font-mono text-[10px] font-medium text-slate-500 shadow-[0_1px_0_rgba(0,0,0,0.04)]', className)}>{children}</kbd>
}

/** Move focus to the next [data-entry-field] when Enter is pressed (form-level handler). */
export function focusNext(container, from, back = false) {
  const els = [...container.querySelectorAll('[data-entry-field]')].filter((el) => !el.disabled && el.offsetParent !== null)
  const i = els.indexOf(from)
  const nxt = els[back ? i - 1 : i + 1]
  if (nxt) { nxt.focus(); nxt.select?.() }
  return nxt
}
