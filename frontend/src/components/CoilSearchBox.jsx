import clsx from 'clsx'
import { ArrowRight, CornerDownLeft, Loader2, ScanSearch, Search } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, coilHref, coilSearchHref } from '../lib/api'
import { mt } from '../lib/format'
import { useSnapshot } from '../lib/snapshot'
import { CoilStatus } from './coil'

/** Debounced coil search shared by the header palette and the search page. */
export function useCoilSearch(q, { limit = 8, customer, status, delay = 140 } = {}) {
  const { date, version } = useSnapshot()
  const [state, setState] = useState({ data: null, loading: false, error: null })
  useEffect(() => {
    const query = q.trim()
    if (!date || query.length < 1) {
      setState({ data: null, loading: false, error: null })
      return undefined
    }
    const ctrl = new AbortController()
    setState((s) => ({ ...s, loading: true }))
    const t = setTimeout(() => {
      api.coilSearch(date, query, { limit, customer, status, signal: ctrl.signal })
        .then((data) => setState({ data, loading: false, error: null }))
        .catch((error) => error.name !== 'AbortError' && setState({ data: null, loading: false, error }))
    }, delay)
    return () => { clearTimeout(t); ctrl.abort() }
  }, [q, date, version, limit, customer, status, delay])
  return state
}

/** Highlights the coil id inside the normalised display string. */
export function CoilLabel({ r, size = 'sm' }) {
  if (!/[A-Z0-9]/i.test(r.display || r.coil || ''))
    return <span className="text-sm font-medium text-amber-700" title="Coil number cell has no letters or digits">Invalid coil no. “{r.coil || r.display || ''}”</span>
  return (
    <span className={clsx('min-w-0 truncate', size === 'lg' ? 'text-base' : 'text-sm')}>
      {r.id ? (
        <>
          <span className="font-semibold text-slate-900">{r.id}</span>
          {r.batch && <span className="text-slate-400">-{r.batch}</span>}
        </>
      ) : (
        <span className="font-semibold text-slate-900">{r.display}</span>
      )}
    </span>
  )
}

export default function CoilSearchBox() {
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const inputRef = useRef(null)
  const boxRef = useRef(null)
  const { data, loading } = useCoilSearch(q, { limit: 8 })
  const results = data?.results || []

  useEffect(() => setActive(0), [data])
  useEffect(() => {
    const onKey = (e) => {
      // not when the key was already used (e.g. typing "/" into a workbook-editor cell)
      if (e.key === '/' && !e.defaultPrevented && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) {
        e.preventDefault()
        // on small screens the search box sits behind a button in the top bar — ask the bar to open it
        if (inputRef.current && inputRef.current.offsetParent === null) window.dispatchEvent(new Event('nv:open-search'))
        else inputRef.current?.focus()
      }
    }
    const onClick = (e) => { if (!boxRef.current?.contains(e.target)) setOpen(false) }
    window.addEventListener('keydown', onKey)
    window.addEventListener('mousedown', onClick)
    return () => { window.removeEventListener('keydown', onKey); window.removeEventListener('mousedown', onClick) }
  }, [])

  const go = (r) => {
    setOpen(false)
    setQ('')
    inputRef.current?.blur()
    nav(coilHref(r.key))
  }
  const seeAll = () => {
    setOpen(false)
    nav(coilSearchHref(q.trim()))
    setQ('')
    inputRef.current?.blur()
  }
  const onKeyDown = (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => Math.min(a + 1, results.length)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)) }
    else if (e.key === 'Enter') {
      e.preventDefault()
      if (active < results.length && results[active]) go(results[active])
      else if (q.trim()) seeAll()
    } else if (e.key === 'Escape') { setOpen(false); inputRef.current?.blur() }
  }

  const pq = data?.query
  const show = open && q.trim().length > 0

  return (
    <div ref={boxRef} className="relative w-full max-w-md">
      <Search size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
      <input
        ref={inputRef}
        value={q}
        onChange={(e) => { setQ(e.target.value); setOpen(true) }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
        placeholder="Search any coil — L478, NG 456, batch no…"
        className="h-9 w-full rounded-lg border border-slate-200 bg-slate-50 pr-16 pl-9 text-sm text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:bg-white focus:ring-2 focus:ring-brand-100"
        spellCheck={false}
        autoComplete="off"
      />
      <span className="pointer-events-none absolute top-1/2 right-2.5 -translate-y-1/2">
        {loading ? <Loader2 size={14} className="animate-spin text-slate-400" />
          : <kbd className="rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-400">/</kbd>}
      </span>

      {show && (
        <div className="absolute top-11 right-0 left-0 z-50 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl shadow-slate-900/10 sm:-right-24">
          {pq && (
            <div className="flex items-center gap-2 border-b border-slate-100 bg-slate-50/80 px-3 py-2 text-[11px] text-slate-500">
              <ScanSearch size={13} className="text-brand-600" />
              {pq.kind === 'id' ? (
                <span>Coil ID <b className="text-slate-800">{pq.canonical}</b>{pq.aliases?.length ? <> · also <b className="text-slate-700">{pq.aliases.map((a) => `${a}-${pq.num}`).join(', ')}</b></> : null}</span>
              ) : pq.kind === 'number' ? (
                <span>Coil number <b className="text-slate-800">{pq.num}</b> in any series</span>
              ) : (
                <span>Batch / coil text <b className="text-slate-800">{pq.normalized}</b></span>
              )}
              <span className="ml-auto">{data.total} match{data.total === 1 ? '' : 'es'}</span>
            </div>
          )}
          {data && results.length === 0 && (
            <div className="px-4 py-8 text-center text-sm text-slate-500">No coil matches “{q}”</div>
          )}
          <ul className="max-h-[420px] overflow-y-auto py-1">
            {results.map((r, i) => (
              <li key={r.key}>
                <button
                  onMouseEnter={() => setActive(i)}
                  onClick={() => go(r)}
                  className={clsx('flex w-full items-center gap-3 px-3 py-2 text-left', active === i ? 'bg-brand-50' : 'hover:bg-slate-50')}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2"><CoilLabel r={r} /></div>
                    <div className="mt-0.5 truncate text-[11px] text-slate-500">
                      {r.customer_name}{r.sub ? ` · ${r.sub}` : ''}{r.grade ? ` · ${r.grade}` : ''}{r.size ? ` · ${r.size}` : ''}
                      <span className="text-slate-400"> · {r.reason}</span>
                    </div>
                  </div>
                  <div className="shrink-0 text-right">
                    <CoilStatus r={r} />
                    {r.stock > 0 && <div className="tabular mt-0.5 text-[11px] font-medium text-slate-600">{mt(r.stock)} MT</div>}
                  </div>
                  {active === i && <CornerDownLeft size={13} className="shrink-0 text-brand-500" />}
                </button>
              </li>
            ))}
          </ul>
          {data && data.total > 0 && (
            <button
              onMouseEnter={() => setActive(results.length)}
              onClick={seeAll}
              className={clsx('flex w-full items-center justify-between border-t border-slate-100 px-3 py-2.5 text-xs font-medium text-brand-700',
                active === results.length ? 'bg-brand-50' : 'hover:bg-slate-50')}
            >
              See all {data.total} results <ArrowRight size={13} />
            </button>
          )}
        </div>
      )}
    </div>
  )
}
