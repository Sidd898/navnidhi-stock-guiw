/**
 * Workbook editor helpers: Excel-style column filter dropdown, quick workbook / sheet switcher,
 * keyboard-shortcut reference and the running clock of the full-screen status bar.
 */
import clsx from 'clsx'
import { Check, FileSpreadsheet, Filter, FilterX, Keyboard, Loader2, Search, Sheet as SheetIcon, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../../lib/api'
import { Button } from '../ui'
import LiveClock from '../LiveClock'
import { usePortalHost, useTabActiveRef } from '../../lib/tabs'

export { LiveClock }

// Only real Microsoft Excel (Windows) shortcuts — the same keys do the same thing here.
export const SHORTCUTS = [
  { group: 'Move', keys: ['Arrow keys'], label: 'One cell up / down / left / right' },
  { group: 'Move', keys: ['Ctrl', 'Arrow'], label: 'To the edge of the data (next filled / empty boundary)' },
  { group: 'Move', keys: ['Home'], label: 'Start of the row' },
  { group: 'Move', keys: ['Ctrl', 'Home'], label: 'First cell below / right of the frozen panes' },
  { group: 'Move', keys: ['Ctrl', 'End'], label: 'Last used cell' },
  { group: 'Move', keys: ['PgUp / PgDn'], label: 'One screen up / down' },
  { group: 'Move', keys: ['Alt', 'PgUp / PgDn'], label: 'One screen left / right' },
  { group: 'Move', keys: ['Enter / Shift+Enter'], label: 'Down / up — inside a selection it moves within the selection' },
  { group: 'Move', keys: ['Tab / Shift+Tab'], label: 'Right / left — inside a selection it moves within the selection' },
  { group: 'Move', keys: ['Ctrl', 'G'], label: 'Go To a cell (also F5)' },
  { group: 'Move', keys: ['Ctrl', 'Backspace'], label: 'Scroll back to the active cell' },
  { group: 'Select', keys: ['Shift', 'Arrow'], label: 'Extend the selection by one cell' },
  { group: 'Select', keys: ['Ctrl', 'Shift', 'Arrow'], label: 'Extend the selection to the edge of the data' },
  { group: 'Select', keys: ['Shift', 'Home'], label: 'Extend to the start of the row' },
  { group: 'Select', keys: ['Ctrl', 'Shift', 'Home / End'], label: 'Extend to the first / last used cell' },
  { group: 'Select', keys: ['Shift', 'Space'], label: 'Select the entire row' },
  { group: 'Select', keys: ['Ctrl', 'Space'], label: 'Select the entire column' },
  { group: 'Select', keys: ['Ctrl', 'A'], label: 'Select the data — press again for the whole sheet' },
  { group: 'Select', keys: ['Shift', 'Backspace'], label: 'Keep only the active cell selected' },
  { group: 'Edit', keys: ['F2'], label: 'Edit the active cell — F2 again switches Edit / Enter mode' },
  { group: 'Edit', keys: ['Esc'], label: 'Cancel the entry' },
  { group: 'Edit', keys: ['Ctrl', 'Enter'], label: 'Fill the selected cells with the entry' },
  { group: 'Edit', keys: ['F4'], label: 'While editing a formula: $A$1 → A$1 → $A1 → A1' },
  { group: 'Edit', keys: ['Delete'], label: 'Clear the selected cells (visible rows only when filtered)' },
  { group: 'Edit', keys: ['Backspace'], label: 'Clear the active cell and start typing' },
  { group: 'Edit', keys: ['Ctrl', 'D'], label: 'Fill down (formulas adjust like Excel)' },
  { group: 'Edit', keys: ['Ctrl', 'R'], label: 'Fill right' },
  { group: 'Edit', keys: ['Ctrl', ';'], label: "Enter today's date" },
  { group: 'Edit', keys: ['Ctrl', 'Shift', ';'], label: 'Enter the current time' },
  { group: 'Edit', keys: ['Ctrl', "'"], label: 'Copy the formula from the cell above' },
  { group: 'Edit', keys: ['Ctrl', 'Shift', "'"], label: 'Copy the value from the cell above' },
  { group: 'Edit', keys: ['Alt', '='], label: 'AutoSum' },
  { group: 'Edit', keys: ['Ctrl', 'Z'], label: 'Undo' },
  { group: 'Edit', keys: ['Ctrl', 'Y'], label: 'Redo' },
  { group: 'Edit', keys: ['Ctrl', 'C / X / V'], label: 'Copy / cut / paste (also to and from Excel)' },
  { group: 'Edit', keys: ['Ctrl', '-'], label: 'Delete the selected rows' },
  { group: 'Data', keys: ['Ctrl', 'Shift', 'L'], label: 'Filter on / off — drop-downs on the heading row', bar: 'filter' },
  { group: 'Data', keys: ['Alt', '↓'], label: 'On a heading: open its filter · in data: pick from drop-down list', bar: 'drop-down' },
  { group: 'Data', keys: ['Ctrl', 'Alt', 'L'], label: 'Reapply the filter' },
  { group: 'Data', keys: ['Ctrl', 'F'], label: 'Find' },
  { group: 'Data', keys: ['Shift', 'F4'], label: 'Find next' },
  { group: 'Data', keys: ['Ctrl', 'H'], label: 'Replace' },
  { group: 'Sheets & view', keys: ['Ctrl', 'PgDn / PgUp'], label: 'Next / previous sheet', bar: 'sheet' },
  { group: 'Sheets & view', keys: ['Ctrl', 'F6'], label: 'Switch workbook / sheet — pick NG, UB, LLABDHI … and a sheet (also Ctrl+Tab)', bar: 'workbooks' },
  { group: 'Sheets & view', keys: ['Ctrl', '`'], label: 'Show formulas on / off' },
  { group: 'Sheets & view', keys: ['F9'], label: 'Calculate now (reload the values)' },
  { group: 'Sheets & view', keys: ['Ctrl', 'S'], label: 'Save — changes are already saved automatically' },
  { group: 'Sheets & view', keys: ['Shift', 'F10'], label: 'Right-click menu of the selection' },
  { group: 'Sheets & view', keys: ['Ctrl', 'Shift', 'F1'], label: 'Full screen on / off' },
  { group: 'Sheets & view', keys: ['Esc'], label: 'Leave full screen', bar: 'exit' },
  { group: 'Sheets & view', keys: ['F1'], label: 'This list', bar: 'all shortcuts' },
]
export const BROWSER_NOTE = 'In a normal browser tab the browser keeps Ctrl+PgDn / PgUp and Ctrl+Tab for its own tabs — '
  + 'in full screen (Ctrl+Shift+F1) the editor receives them; Ctrl+F6 always opens the workbook / sheet switcher. '
  + 'App tabs: Alt+Q switch · Alt+T new · Alt+W close.'

const Kbd = ({ children }) => <kbd className="rounded-md border border-slate-200 border-b-2 bg-white px-1.5 py-px font-sans text-[11px] font-semibold text-slate-700">{children}</kbd>

/* ------------------------------------------------------------------ filter dropdown */
const OPS = [
  ['contains', 'Contains'], ['not', 'Does not contain'], ['equals', 'Equals'], ['begins', 'Begins with'], ['ends', 'Ends with'],
  ['gt', 'Greater than'], ['ge', 'Greater than or equal'], ['lt', 'Less than'], ['le', 'Less than or equal'],
]

export function FilterMenu({ code, sheet, start, col, heading, anchor, filters, onApply, onClose }) {
  const spec = filters[col]
  const [res, setRes] = useState(null)
  const [err, setErr] = useState(null)
  const [q, setQ] = useState('')
  const [mode, setMode] = useState(spec && spec.text !== undefined ? 'text' : 'values')
  const [checked, setChecked] = useState(null)
  const [blanks, setBlanks] = useState(spec?.values ? !!spec.blanks : true)
  const [op, setOp] = useState(spec?.op || 'contains')
  const [text, setText] = useState(spec?.text || '')
  const box = useRef(null)
  const listRef = useRef(null)
  const searchRef = useRef(null)
  const [fi, setFi] = useState(-1)                  // keyboard focus in the value list (-1 = search box)
  const [pos, setPos] = useState({ left: anchor.left, top: anchor.bottom + 4 })

  useEffect(() => {
    let alive = true
    const others = Object.entries(filters).filter(([c]) => c !== col).map(([c, f]) => ({ col: c, ...f }))
    api.sheetFilter(code, { sheet, start, filters: others, values_for: col }).then((r) => {
      if (!alive) return
      setRes(r)
      setChecked(new Set(spec?.values ? spec.values : r.values.map((x) => x.v)))
    }).catch((e) => alive && setErr(e.message))
    return () => { alive = false }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    const w = el.offsetWidth
    const h = el.offsetHeight
    setPos({ left: Math.max(8, Math.min(anchor.right - w, window.innerWidth - w - 8, anchor.left)), top: Math.max(8, Math.min(anchor.bottom + 4, window.innerHeight - h - 8)) })
  }, [res, mode]) // eslint-disable-line react-hooks/exhaustive-deps

  const tabOn = useTabActiveRef()      // hidden app tab: ignore keys
  const portalHost = usePortalHost()   // pop-ups live inside their tab
  useEffect(() => {
    const down = (e) => { if (box.current && !box.current.contains(e.target)) onClose() }
    const key = (e) => { if (!tabOn.current) return; if (e.key === 'Escape' || (e.altKey && e.key === 'ArrowUp')) { e.preventDefault(); e.stopPropagation(); onClose() } }
    window.addEventListener('mousedown', down)
    window.addEventListener('keydown', key, true)
    return () => { window.removeEventListener('mousedown', down); window.removeEventListener('keydown', key, true) }
  }, [onClose])

  const values = res?.values || []
  const shown = useMemo(() => {
    const t = q.trim().toUpperCase()
    return t ? values.filter((x) => x.v.toUpperCase().includes(t)) : values
  }, [values, q])
  const LIMIT = 400
  const allOn = checked && shown.every((x) => checked.has(x.v)) && (q || blanks)
  const toggleAll = () => {
    setChecked((s) => {
      const n = new Set(s)
      if (allOn) shown.forEach((x) => n.delete(x.v))
      else shown.forEach((x) => n.add(x.v))
      return n
    })
    if (!q) setBlanks(!allOn)
  }
  const toggle = (v) => setChecked((s) => { const n = new Set(s); if (n.has(v)) n.delete(v); else n.add(v); return n })

  const ok = () => {
    if (mode === 'text') {
      onApply(text.trim() ? { text: text.trim(), op } : null)
      return
    }
    const pool = q.trim() ? shown : values
    const pick = pool.filter((x) => checked.has(x.v)).map((x) => x.v)
    const useBlanks = q.trim() ? false : blanks
    const everything = !q.trim() && pick.length === values.length && (blanks || !res.blanks) && res.values_total <= values.length
    onApply(everything ? null : { values: pick, blanks: useBlanks })
  }
  const nothing = mode === 'values' && checked && !(q.trim() ? shown : values).some((x) => checked.has(x.v)) && !(blanks && !q.trim())
  // keyboard like Excel's filter list: ↓ from the search box into the list, Space ticks, Enter = OK
  const listItems = mode === 'values' && res && checked
    ? [{ k: 'all' }, ...shown.slice(0, LIMIT).map((x) => ({ k: 'v', v: x.v })), ...(!q && res.blanks > 0 ? [{ k: 'blank' }] : [])]
    : []
  const toggleItem = (it) => { if (!it) return; if (it.k === 'all') toggleAll(); else if (it.k === 'blank') setBlanks((b) => !b); else toggle(it.v) }
  useEffect(() => { setFi(-1) }, [q, mode])
  useEffect(() => {
    if (fi < 0) return
    listRef.current?.querySelector(`[data-li="${fi}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [fi])
  const listKey = (e) => {
    if (mode !== 'values') return
    if (e.key === 'ArrowDown') { e.preventDefault(); const n = Math.min(listItems.length - 1, fi + 1); setFi(n); if (fi < 0) listRef.current?.focus() }
    else if (e.key === 'ArrowUp' && !e.altKey) { e.preventDefault(); const n = fi - 1; setFi(n); if (n < 0) searchRef.current?.focus() }
    else if (e.key === ' ' && fi >= 0) { e.preventDefault(); toggleItem(listItems[fi]) }
    else if (e.key === 'Enter') { e.preventDefault(); if (!nothing && res) ok() }
  }

  return createPortal(
    <div ref={box} className="animate-pop fixed z-[75] flex w-[300px] flex-col rounded-xl bg-white text-sm shadow-2xl ring-1 ring-black/10" style={{ ...pos, animationDuration: '.12s' }}
      onMouseDown={(e) => e.stopPropagation()}>
      <div className="flex items-start gap-2 border-b border-slate-100 px-3 pt-2.5 pb-2">
        <div className="mt-0.5 rounded-md bg-brand-50 p-1 text-brand-700"><Filter size={13} /></div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13px] font-semibold text-slate-900" title={heading || ''}>{heading ? `Filter “${heading}”` : `Filter column ${col}`}</div>
          <div className="text-[11px] text-slate-500">Column {col} · ↑ ↓ Space to tick · Enter = OK</div>
        </div>
        <button onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700" aria-label="Close"><X size={14} /></button>
      </div>
      <div className="flex gap-1 px-3 pt-2">
        {[['values', 'By value'], ['text', 'Text / number']].map(([m, l]) => (
          <button key={m} onClick={() => setMode(m)} className={clsx('flex-1 rounded-md px-2 py-1 text-xs font-medium transition', mode === m ? 'bg-brand-900 text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200')}>{l}</button>
        ))}
      </div>
      {mode === 'values' ? (
        <div className="px-3 pt-2">
          <div className="relative">
            <Search size={13} className="absolute top-2 left-2 text-slate-400" />
            <input ref={searchRef} autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search values"
              onKeyDown={listKey}
              className="h-8 w-full rounded-md border border-slate-200 pr-2 pl-7 text-[13px] outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-100" />
          </div>
          <div ref={listRef} tabIndex={-1} onKeyDown={listKey} className="mt-2 h-60 overflow-y-auto rounded-md border border-slate-200 py-1 outline-none">
            {err ? <div className="p-3 text-xs text-red-600">{err}</div> : !res || !checked ? (
              <div className="flex h-full items-center justify-center gap-2 text-xs text-slate-500"><Loader2 size={14} className="animate-spin" /> Reading the column…</div>
            ) : (
              <>
                <Row li={0} focus={fi === 0} on={!!allOn} onClick={toggleAll} label={q ? `(Select all search results)` : '(Select all)'} strong />
                {shown.slice(0, LIMIT).map((x, n) => <Row key={x.v} li={n + 1} focus={fi === n + 1} on={checked.has(x.v)} onClick={() => toggle(x.v)} label={x.v} n={x.n} />)}
                {!q && res.blanks > 0 && <Row li={Math.min(shown.length, LIMIT) + 1} focus={fi === Math.min(shown.length, LIMIT) + 1} on={blanks} onClick={() => setBlanks((b) => !b)} label="(Blanks)" n={res.blanks} muted />}
                {shown.length > LIMIT && <div className="px-2 py-1.5 text-[11px] text-slate-500">{shown.length - LIMIT} more — type to narrow the list.</div>}
                {!shown.length && <div className="px-2 py-3 text-center text-xs text-slate-500">No value matches “{q}”.</div>}
              </>
            )}
          </div>
          {res && <div className="mt-1 text-[10.5px] text-slate-400">{res.values_total.toLocaleString('en-IN')} distinct values in {res.base.toLocaleString('en-IN')} rows{Object.keys(filters).some((c) => c !== col) ? ' (other filters applied)' : ''}</div>}
        </div>
      ) : (
        <div className="space-y-2 px-3 pt-3">
          <select value={op} onChange={(e) => setOp(e.target.value)} className="h-8 w-full rounded-md border border-slate-200 bg-white px-2 text-[13px] outline-none focus:border-brand-400">
            {OPS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <input autoFocus value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') ok() }}
            placeholder={['gt', 'ge', 'lt', 'le'].includes(op) ? 'Number, e.g. 1.5' : 'Text, e.g. END CUT'}
            className="h-8 w-full rounded-md border border-slate-200 px-2 text-[13px] outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-100" />
          <p className="text-[11px] text-slate-500">Not case-sensitive. Number comparisons ignore thousands separators.</p>
        </div>
      )}
      <div className="mt-3 flex items-center gap-2 border-t border-slate-100 px-3 py-2">
        {spec && <Button size="sm" variant="danger" onClick={() => onApply(null)}><FilterX size={13} /> Clear</Button>}
        <div className="ml-auto flex gap-1.5">
          <Button size="sm" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button size="sm" onClick={ok} disabled={(mode === 'values' && (!res || nothing))}>OK</Button>
        </div>
      </div>
    </div>,
    portalHost,
  )
}

function Row({ on, onClick, label, n, strong, muted, li, focus }) {
  return (
    <button type="button" tabIndex={-1} data-li={li} onClick={onClick} className={clsx('flex w-full items-center gap-2 px-2 py-[3px] text-left text-[12.5px] hover:bg-slate-50', focus && 'bg-brand-50 ring-1 ring-brand-300 ring-inset')}>
      <span className={clsx('flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-[3px] border', on ? 'border-brand-700 bg-brand-700 text-white' : 'border-slate-300 bg-white')}>{on && <Check size={10} strokeWidth={3} />}</span>
      <span className={clsx('min-w-0 flex-1 truncate', strong && 'font-semibold text-slate-800', muted ? 'text-slate-500 italic' : 'text-slate-700')} title={label}>{label}</span>
      {n !== undefined && <span className="shrink-0 text-[10.5px] text-slate-400 tabular-nums">{n}</span>}
    </button>
  )
}

/* ------------------------------------------------------------------ Alt+↓ in a data cell: Excel's "Pick From Drop-down List" */
export function PickList({ code, sheet, start, col, anchor, onPick, onClose }) {
  const [items, setItems] = useState(null)
  const [i, setI] = useState(0)
  const box = useRef(null)
  useEffect(() => {
    let alive = true
    api.sheetFilter(code, { sheet, start, filters: [], values_for: col }).then((r) => {
      if (!alive) return
      // like Excel: the text entries of the column (numbers and dates are not offered)
      setItems(r.values.map((x) => x.v).filter((v) => !/^[+-]?[\d,]*\.?\d+%?$/.test(v) && !/^\d{1,2}[./-]\d{1,2}[./-]\d{2,4}$/.test(v)).sort((a, b) => a.localeCompare(b)))
    }).catch(() => alive && setItems([]))
    return () => { alive = false }
  }, [code, sheet, start, col])
  const portalHost = usePortalHost()
  useEffect(() => { box.current?.focus() }, [items])
  useEffect(() => { box.current?.querySelector(`[data-pi="${i}"]`)?.scrollIntoView({ block: 'nearest' }) }, [i])
  useEffect(() => {
    const down = (e) => { if (box.current && !box.current.contains(e.target)) onClose() }
    window.addEventListener('mousedown', down)
    return () => window.removeEventListener('mousedown', down)
  }, [onClose])
  const key = (e) => {
    e.stopPropagation()
    if (e.key === 'Escape' || (e.altKey && e.key === 'ArrowUp')) { e.preventDefault(); onClose(); return }
    if (!items?.length) return
    if (e.key === 'ArrowDown') { e.preventDefault(); setI((n) => Math.min(items.length - 1, n + 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setI((n) => Math.max(0, n - 1)) }
    else if (e.key === 'PageDown') { e.preventDefault(); setI((n) => Math.min(items.length - 1, n + 10)) }
    else if (e.key === 'PageUp') { e.preventDefault(); setI((n) => Math.max(0, n - 10)) }
    else if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); onPick(items[i]) }
    else if (e.key.length === 1) {                           // type a letter: jump to the first entry starting with it
      const ch = e.key.toUpperCase()
      const at = items.findIndex((v, n) => n > i && v.toUpperCase().startsWith(ch))
      const any = at >= 0 ? at : items.findIndex((v) => v.toUpperCase().startsWith(ch))
      if (any >= 0) setI(any)
    }
  }
  return createPortal(
    <div ref={box} tabIndex={-1} onKeyDown={key} onMouseDown={(e) => e.stopPropagation()}
      className="animate-pop fixed z-[75] max-h-64 w-56 overflow-y-auto rounded-md bg-white py-1 text-[12.5px] shadow-xl ring-1 ring-black/15 outline-none"
      style={{ left: Math.max(8, Math.min(anchor.left, window.innerWidth - 232)), top: Math.min(anchor.bottom + 1, window.innerHeight - 270), animationDuration: '.1s' }}>
      {!items ? <div className="flex items-center gap-2 px-3 py-2 text-xs text-slate-500"><Loader2 size={13} className="animate-spin" /> Reading the column…</div>
        : !items.length ? <div className="px-3 py-2 text-xs text-slate-500">No text entries in this column.</div>
          : items.map((v, n) => (
            <button key={v} type="button" tabIndex={-1} data-pi={n} onMouseEnter={() => setI(n)} onClick={() => onPick(v)}
              className={clsx('block w-full truncate px-3 py-[3px] text-left', n === i ? 'bg-brand-700 text-white' : 'text-slate-800')}>{v}</button>
          ))}
    </div>,
    portalHost,
  )
}

/* ------------------------------------------------------------------ workbook & sheet switcher (Ctrl+F6) */
/**
 * Ctrl+F6 (Excel's "next workbook" key) opens this: the workbooks on the left (Processing, NG, LLABDHI, UB …), the
 * sheets of the highlighted workbook on the right. ↑↓ choose, → / Tab go to the sheets, ← back, Enter opens.
 * Ctrl+F6 again moves to the next workbook (Ctrl+Shift+F6 previous). Typing searches every sheet of every workbook
 * ("ng rm", "ub scrap"). Opening a workbook without choosing a sheet returns to the sheet last used in it.
 */
export function WorkbookSwitcher({ open, onClose, books, code, sheet, lastSheets = {}, onPick }) {
  const portalHost = usePortalHost()
  const [q, setQ] = useState('')
  const [bi, setBi] = useState(0)            // highlighted workbook
  const [si, setSi] = useState(0)            // highlighted sheet
  const [col, setCol] = useState('books')    // 'books' | 'sheets'
  const [fi, setFi] = useState(0)            // highlighted search result
  const listRef = useRef(null)
  const inputRef = useRef(null)
  const sheetsOf = (b) => (b?.sheets || []).filter((x) => !x.hidden)
  const startSheet = (b) => {
    const list = sheetsOf(b)
    const want = b?.code === code ? sheet : lastSheets[b?.code]
    return Math.max(0, list.findIndex((x) => x.name === want))
  }
  useEffect(() => {
    if (!open) return
    const n = Math.max(0, books.findIndex((b) => b.code === code))
    setQ(''); setCol('books'); setBi(n); setSi(startSheet(books[n])); setFi(0)
    setTimeout(() => inputRef.current?.focus(), 0)
  }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  // Ctrl+F6 pressed again while open (the editor forwards it): next / previous workbook
  useEffect(() => {
    if (!open) return undefined
    const h = (e) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === 'F6' || e.key === 'Tab')) {
        e.preventDefault(); e.stopPropagation()
        setQ(''); setCol('books')
        setBi((n) => { const m = (n + (e.shiftKey ? -1 : 1) + books.length) % books.length; setSi(startSheet(books[m])); return m })
      }
    }
    window.addEventListener('keydown', h, true)
    return () => window.removeEventListener('keydown', h, true)
  }, [open, books]) // eslint-disable-line react-hooks/exhaustive-deps

  const found = useMemo(() => {
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean)
    if (!words.length) return null
    const out = []
    books.forEach((b) => {
      const bt = `${b.label} ${b.code}`.toLowerCase()
      sheetsOf(b).forEach((x) => {
        const st = x.name.trim().toLowerCase()
        if (words.every((w) => bt.includes(w) || st.includes(w))) {
          const score = (words.some((w) => st === w) ? 0 : 2) + (words.some((w) => b.code.toLowerCase() === w || b.label.toLowerCase() === w) ? 0 : 1)
          out.push({ b, x, score })
        }
      })
    })
    return out.sort((a, c) => a.score - c.score).slice(0, 60)
  }, [q, books])
  useEffect(() => { setFi(0) }, [q])
  useEffect(() => { listRef.current?.querySelector('[data-hl="1"]')?.scrollIntoView({ block: 'nearest' }) }, [bi, si, fi, col])

  if (!open) return null
  const book = books[bi]
  const sheets = sheetsOf(book)
  const pick = (b, name) => { onPick(b.code, name || null) }
  const key = (e) => {
    const k = e.key
    if (k === 'Escape') { e.preventDefault(); onClose(); return }
    if (found) {
      if (k === 'ArrowDown') { e.preventDefault(); setFi((n) => Math.min(found.length - 1, n + 1)) }
      if (k === 'ArrowUp') { e.preventDefault(); setFi((n) => Math.max(0, n - 1)) }
      if (k === 'Enter' && found[fi]) { e.preventDefault(); pick(found[fi].b, found[fi].x.name) }
      return
    }
    if (k === 'ArrowDown' || k === 'ArrowUp') {
      e.preventDefault()
      const d = k === 'ArrowDown' ? 1 : -1
      if (col === 'books') setBi((n) => { const m = Math.max(0, Math.min(books.length - 1, n + d)); setSi(startSheet(books[m])); return m })
      else setSi((n) => Math.max(0, Math.min(sheets.length - 1, n + d)))
      return
    }
    if ((k === 'ArrowRight' || (k === 'Tab' && !e.shiftKey)) && col === 'books' && sheets.length) { e.preventDefault(); setCol('sheets'); return }
    if ((k === 'ArrowLeft' || (k === 'Tab' && e.shiftKey)) && col === 'sheets') { e.preventDefault(); setCol('books'); return }
    if (k === 'Home' && !q) { e.preventDefault(); if (col === 'books') { setBi(0); setSi(startSheet(books[0])) } else setSi(0); return }
    if (k === 'End' && !q) { e.preventDefault(); if (col === 'books') { setBi(books.length - 1); setSi(startSheet(books[books.length - 1])) } else setSi(sheets.length - 1); return }
    if (k === 'Enter' && book) { e.preventDefault(); pick(book, col === 'sheets' ? sheets[si]?.name : (book.code === code ? null : lastSheets[book.code] || null)) }
  }
  return createPortal(
    <div className="fixed inset-0 z-[72] flex items-start justify-center bg-slate-900/40 p-4 pt-[10vh] backdrop-blur-[2px]" onMouseDown={onClose} data-testid="book-switcher">
      <div className="animate-pop w-full max-w-2xl overflow-hidden rounded-2xl bg-white shadow-2xl ring-1 ring-black/10" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-2 border-b border-slate-100 px-4">
          <Search size={16} className="text-slate-400" />
          <input ref={inputRef} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={key} placeholder="Type to search every sheet — e.g. “ng rm”"
            aria-label="Search workbooks and sheets" className="h-12 flex-1 bg-transparent text-[15px] outline-none" />
          <Kbd>Esc</Kbd>
        </div>
        <div ref={listRef}>
          {found ? (
            <div className="max-h-[52vh] overflow-y-auto p-1.5">
              {!found.length && <div className="p-6 text-center text-sm text-slate-500">No sheet matches “{q}”.</div>}
              {found.map(({ b, x }, n) => (
                <button key={`${b.code}:${x.name}`} data-hl={n === fi ? '1' : '0'} onMouseEnter={() => setFi(n)} onClick={() => pick(b, x.name)}
                  className={clsx('flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left', n === fi ? 'bg-brand-50' : 'hover:bg-slate-50')}>
                  <span className="rounded-md bg-emerald-50 p-1.5 text-emerald-700"><SheetIcon size={14} /></span>
                  <span className="min-w-0 flex-1 truncate text-sm"><b className="font-semibold text-slate-800">{b.label}</b><span className="mx-1.5 text-slate-300">›</span><span className="text-slate-700">{x.name.trim()}</span></span>
                  {b.code === code && x.name === sheet && <span className="text-[11px] text-brand-600">open</span>}
                </button>
              ))}
            </div>
          ) : (
            <div className="grid max-h-[52vh] grid-cols-[minmax(0,5fr)_minmax(0,7fr)] grid-rows-[minmax(0,1fr)] overflow-hidden">
              <div className="overflow-y-auto border-r border-slate-100 p-1.5" role="listbox" aria-label="Workbooks">
                <div className="px-2.5 pt-1 pb-1.5 text-[10px] font-semibold tracking-widest text-slate-400 uppercase">Workbooks</div>
                {books.map((b, n) => (
                  <button key={b.code} role="option" aria-selected={n === bi} data-hl={col === 'books' && n === bi ? '1' : '0'}
                    onMouseEnter={() => { if (n !== bi) { setBi(n); setSi(startSheet(b)) } }} onClick={() => pick(b, b.code === code ? null : lastSheets[b.code] || null)}
                    className={clsx('flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left',
                      n === bi ? (col === 'books' ? 'bg-brand-700 text-white' : 'bg-brand-50 text-brand-800') : 'text-slate-700 hover:bg-slate-50')}>
                    <FileSpreadsheet size={15} className={clsx('shrink-0', n === bi && col === 'books' ? 'text-white' : 'text-emerald-600')} />
                    <span className="min-w-0 flex-1"><span className="block truncate text-sm font-semibold">{b.label}</span>
                      <span className={clsx('block truncate text-[10.5px]', n === bi && col === 'books' ? 'text-white/70' : 'text-slate-400')}>{sheetsOf(b).length} sheets{b.code === code ? ' · open' : ''}</span></span>
                  </button>
                ))}
              </div>
              <div className="overflow-y-auto p-1.5" role="listbox" aria-label="Sheets">
                <div className="px-2.5 pt-1 pb-1.5 text-[10px] font-semibold tracking-widest text-slate-400 uppercase">Sheets in {book?.label}</div>
                {sheets.map((x, n) => (
                  <button key={x.name} role="option" aria-selected={n === si} data-hl={col === 'sheets' && n === si ? '1' : '0'}
                    onMouseEnter={() => { setSi(n); setCol('sheets') }} onClick={() => pick(book, x.name)}
                    className={clsx('flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-sm',
                      n === si ? (col === 'sheets' ? 'bg-brand-700 text-white' : 'bg-slate-100 text-slate-900') : 'text-slate-700 hover:bg-slate-50')}>
                    <SheetIcon size={14} className={clsx('shrink-0', n === si && col === 'sheets' ? 'text-white' : 'text-slate-400')} />
                    <span className="min-w-0 flex-1 truncate">{x.name.trim()}</span>
                    {book.code === code && x.name === sheet && <span className={clsx('text-[10.5px]', n === si && col === 'sheets' ? 'text-white/80' : 'text-brand-600')}>open</span>}
                    {book.code !== code && lastSheets[book.code] === x.name && <span className={clsx('text-[10.5px]', n === si && col === 'sheets' ? 'text-white/80' : 'text-slate-400')}>last used</span>}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-slate-100 bg-slate-50 px-4 py-2 text-[11px] text-slate-500">
          <span className="flex items-center gap-1"><Kbd>↑</Kbd><Kbd>↓</Kbd> choose</span>
          <span className="flex items-center gap-1"><Kbd>→</Kbd><Kbd>←</Kbd> workbooks / sheets</span>
          <span className="flex items-center gap-1"><Kbd>Enter</Kbd> open</span>
          <span className="flex items-center gap-1"><Kbd>Ctrl</Kbd><Kbd>F6</Kbd> next workbook</span>
        </div>
      </div>
    </div>,
    portalHost,
  )
}

/* ------------------------------------------------------------------ shortcut reference */
export function ShortcutHelp({ open, onClose }) {
  const tabOn = useTabActiveRef()      // hidden app tab: ignore keys
  const portalHost = usePortalHost()   // pop-ups live inside their tab
  useEffect(() => {
    if (!open) return undefined
    const h = (e) => { if (!tabOn.current) return; if (e.key === 'Escape' || e.key === 'F1') { e.preventDefault(); e.stopPropagation(); onClose() } }
    window.addEventListener('keydown', h, true)
    return () => window.removeEventListener('keydown', h, true)
  }, [open, onClose])
  if (!open) return null
  const groups = [...new Set(SHORTCUTS.map((s) => s.group))]
  return createPortal(
    <div className="fixed inset-0 z-[72] flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[2px]" onMouseDown={onClose}>
      <div className="animate-pop flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl ring-1 ring-black/10" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 border-b border-slate-100 px-5 py-3.5">
          <div className="rounded-lg bg-brand-50 p-2 text-brand-700"><Keyboard size={18} /></div>
          <div className="flex-1"><div className="font-semibold text-slate-900">Keyboard shortcuts</div><div className="text-xs text-slate-500">The same keys as Microsoft Excel</div></div>
          <button onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-slate-100" aria-label="Close"><X size={16} /></button>
        </div>
        <div className="grid gap-x-8 gap-y-4 overflow-y-auto px-5 py-4 sm:grid-cols-2 lg:grid-cols-3">
          {groups.map((g) => (
            <div key={g}>
              <div className="mb-1.5 text-[10.5px] font-semibold tracking-wider text-slate-400 uppercase">{g}</div>
              <div className="space-y-1.5">
                {SHORTCUTS.filter((s) => s.group === g).map((s) => (
                  <div key={s.label} className="flex items-start justify-between gap-3 text-[12.5px]">
                    <span className="text-slate-700">{s.label}</span>
                    <span className="flex shrink-0 items-center gap-0.5">{s.keys.map((k, n) => <span key={k} className="flex items-center gap-0.5">{n > 0 && <span className="text-[10px] text-slate-300">+</span>}<Kbd>{k}</Kbd></span>)}</span>
                  </div>
                ))}
              </div>
            </div>
          ))}
          <div className="rounded-lg bg-amber-50 px-3 py-2 text-[11.5px] text-amber-800 ring-1 ring-amber-100 sm:col-span-2 lg:col-span-3">{BROWSER_NOTE}</div>
        </div>
      </div>
    </div>,
    portalHost,
  )
}
