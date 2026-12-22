/**
 * Spreadsheet grid for the in-app workbook editor.
 *
 * Windowed rendering: only the rows / columns in view are mounted. Frozen panes (rows and columns), merged
 * cells, column widths and the workbook's cell styles come from the sheet meta returned by the backend.
 * The grid itself is presentational + interaction (selection, keyboard, in-cell editor); loading and saving
 * live in the page (pages/SheetEditor.jsx).
 */
import clsx from 'clsx'
import { Filter as FilterIcon } from 'lucide-react'
import { cycleAbs, nowText, todayText } from '../../lib/xlref'
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'

export const RW = 48 // row-number column width
export const CH = 22 // column-letter header height
const RH = 22 // default row height
const HDR_H = 38 // the sheet's own heading row (wraps)
const SB = 14 // scrollbar allowance

export const colName = (i) => {
  let s = ''
  let n = i + 1
  while (n > 0) {
    const m = (n - 1) % 26
    s = String.fromCharCode(65 + m) + s
    n = Math.floor((n - 1) / 26)
  }
  return s
}
export const colIndex = (name) => [...name.toUpperCase()].reduce((a, ch) => a * 26 + (ch.charCodeAt(0) - 64), 0) - 1
export const parseRef = (ref) => {
  const m = /^\s*([A-Za-z]{1,3})\s*(\d{1,7})\s*$/.exec(ref || '')
  return m ? { r: Number(m[2]), c: colIndex(m[1]) } : null
}

const ALIGN = { left: 'left', center: 'center', centerContinuous: 'center', right: 'right', justify: 'left', fill: 'left', distributed: 'center' }

export function styleTable(styles) {
  return (styles || []).map((s) => {
    const css = {}
    if (s.b) css.fontWeight = 700
    if (s.i) css.fontStyle = 'italic'
    if (s.u) css.textDecoration = 'underline'
    if (s.color && !/^#?(000000|000)$/i.test(s.color)) css.color = s.color
    if (s.bg && !/^#?FFFFFF$/i.test(s.bg)) css.background = s.bg
    if (s.align && ALIGN[s.align]) css.textAlign = ALIGN[s.align]
    if (s.wrap) { css.whiteSpace = 'normal'; css.lineHeight = '1.15'; css.wordBreak = 'break-word' }
    return { css, border: !!s.border, align: s.align ? ALIGN[s.align] : null }
  })
}

/** Geometry helpers derived from the sheet meta. `hidden` (Set of row numbers) = rows hidden by a filter. */
export function useGeometry(meta, hidden) {
  return useMemo(() => {
    if (!meta) return null
    const widths = meta.widths.map((w) => (w > 0 ? Math.max(18, w) : 0))
    const xs = [0]
    widths.forEach((w) => xs.push(xs[xs.length - 1] + w))
    const hdr = meta.header_row || 0
    const extra = hdr ? HDR_H - RH : 0
    const rows = meta.grid_rows
    let h = (n) => (n === hdr ? HDR_H : RH)
    let y = (n) => (n - 1) * RH + (hdr && n > hdr ? extra : 0)
    let rowAt = (py) => {
      if (hdr && py >= (hdr - 1) * RH) {
        if (py < (hdr - 1) * RH + HDR_H) return hdr
        return Math.floor((py - extra) / RH) + 1
      }
      return Math.floor(py / RH) + 1
    }
    // rows to draw between a and b (inclusive)
    let rowsIn = (a, b) => {
      const out = []
      for (let n = a; n <= b; n += 1) out.push(n)
      return out
    }
    if (hidden && hidden.size) {
      // filtered view: hidden rows take no height (like Excel); prefix sums give each row's top
      const vis = []
      for (let n = 1; n <= rows; n += 1) if (!hidden.has(n)) vis.push(n)
      rowsIn = (a, b) => {                     // only the visible rows — never walk thousands of hidden ones
        let lo = 0
        let hi = vis.length
        while (lo < hi) {
          const mid = (lo + hi) >> 1
          if (vis[mid] < a) lo = mid + 1
          else hi = mid
        }
        const out = []
        for (let i = lo; i < vis.length && vis[i] <= b; i += 1) out.push(vis[i])
        return out
      }
      const base = h
      h = (n) => (hidden.has(n) ? 0 : base(n))
      const pre = new Float64Array(rows + 2)
      for (let n = 1; n <= rows; n += 1) pre[n + 1] = pre[n] + h(n)
      y = (n) => pre[Math.max(1, Math.min(n, rows + 1))]
      rowAt = (py) => {
        let lo = 1
        let hi = rows
        while (lo < hi) {
          const mid = (lo + hi + 1) >> 1
          if (pre[mid] <= py) lo = mid
          else hi = mid - 1
        }
        return lo
      }
    }
    const colAt = (px) => {
      let lo = 0
      let hi = widths.length - 1
      while (lo < hi) {
        const mid = (lo + hi + 1) >> 1
        if (xs[mid] <= px) lo = mid
        else hi = mid - 1
      }
      return lo
    }
    const fr = Math.min(meta.frozen_rows || 0, 30)
    const fc = Math.min(meta.frozen_cols || 0, 8)
    // merges: anchor → span, covered cells → anchor
    const anchors = new Map()
    const covered = new Map()
    for (const [r1, c1, r2, c2] of meta.merges || []) {
      if (r2 - r1 > 200 || c2 - c1 > 50) continue
      const a = `${r1}:${c1 - 1}`
      let w = 0
      for (let c = c1 - 1; c <= c2 - 1; c += 1) w += widths[c] || 0
      anchors.set(a, { w, h: y(r2) + h(r2) - y(r1), r2, c2: c2 - 1 })
      for (let r = r1; r <= r2; r += 1) for (let c = c1 - 1; c <= c2 - 1; c += 1) if (r !== r1 || c !== c1 - 1) covered.set(`${r}:${c}`, a)
    }
    return {
      widths, xs, totalW: xs[xs.length - 1], rows, totalH: y(rows) + h(rows), h, y, rowAt, rowsIn, colAt, fr, fc,
      FH: fr ? y(fr + 1) : 0, FW: xs[fc], anchors, covered, ncols: widths.length,
    }
  }, [meta, hidden])
}

const Cell = memo(function Cell({ r, c, left, top, width, height, cell, st, active, inRange, editing, editValue, onEditChange, onEditKey, onEditBlur, editRef, nextRow, fbtn, heading }) {
  const isNum = cell?.[4] === 1
  const style = {
    left, top, width, height,
    ...(st?.css || {}),
    textAlign: st?.align || (isNum ? 'right' : 'left'),
  }
  let shadow = ''
  if (inRange) shadow = 'inset 0 0 0 9999px rgba(29,79,136,0.10)'
  if (active) shadow = `inset 0 0 0 2px #1d4f88${inRange ? ', inset 0 0 0 9999px rgba(29,79,136,0.04)' : ''}`
  if (shadow) style.boxShadow = shadow
  if (cell?.[2] === 1 && !st?.css?.color) style.color = '#0f3a66'
  if (fbtn) style.paddingRight = 19
  return (
    <div data-r={r} data-c={c}
      className={clsx('absolute overflow-hidden px-1 text-[12px] leading-[21px] whitespace-nowrap text-slate-900 select-none',
        st?.border ? 'border-r border-b border-slate-400/70' : 'border-r border-b border-slate-200/80',
        nextRow && !cell && 'bg-emerald-50/40', active && 'z-[2]')}
      style={style} title={cell && cell[0].length > 18 && !editing ? cell[0] : undefined}>
      {editing ? (
        <input ref={editRef} value={editValue} onChange={(e) => onEditChange(e.target.value)} onKeyDown={onEditKey} onBlur={onEditBlur}
          spellCheck={false}
          className="absolute inset-0 z-10 h-full min-w-full border-0 bg-white px-1 text-[12px] text-slate-900 shadow-[0_0_0_2px_#1d4f88,0_4px_14px_rgba(15,23,42,.18)] outline-none"
          style={{ width: Math.max(width, 160), textAlign: 'left', fontWeight: style.fontWeight }} />
      ) : cell?.[0]}
      {fbtn > 0 && !editing && (
        // Excel AutoFilter drop-down on the sheet's own heading cell (Alt+↓ opens it from the keyboard)
        <button type="button" data-fbtn={c} tabIndex={-1}
          title={fbtn === 2 ? `Filtered — change the filter of ${heading || `column ${colName(c)}`}` : `Filter ${heading || `column ${colName(c)}`} (Alt+↓)`}
          className={clsx('absolute right-[2px] bottom-[2px] z-[3] flex h-[16px] w-[16px] cursor-pointer items-center justify-center rounded-[3px] border shadow-sm transition',
            fbtn === 2 ? 'border-brand-700 bg-brand-700 text-white' : 'border-slate-300 bg-white text-slate-600 hover:border-brand-400 hover:text-brand-700')}>
          {fbtn === 2 ? <FilterIcon size={9} strokeWidth={2.75} /> : <svg width="8" height="8" viewBox="0 0 8 8" aria-hidden="true"><path d="M1 2.5h6L4 6z" fill="currentColor" /></svg>}
        </button>
      )}
    </div>
  )
})

/**
 * Props
 *  meta, data (Map row → {col: [display, edit, isFormula, style, isNumber]}), version (re-render tick)
 *  sel {ar, ac, r, c}, setSel, editing, setEditing, onCommit(value), onNeedRows(from, to)
 *  onKey(e) – page-level shortcuts, onContext(e, cell)
 */
export default function Grid({
  meta, data, tick, sel, setSel, editing, setEditing, onCommit, onNeedRows, onKey, onContext, gridRef, scrollRef, onScrollState,
  hidden, filterRow, filterSpan, filteredCols, onFilterOpen, clip, showFormulas,
}) {
  const g = useGeometry(meta, hidden)
  const styles = useMemo(() => styleTable(meta?.styles), [meta])
  const boxRef = useRef(null)
  const [size, setSize] = useState({ w: 800, h: 500 })
  const [scroll, setScroll] = useState({ top: 0, left: 0 })
  const raf = useRef(0)
  const dragging = useRef(null)
  const editRef = useRef(null)

  useLayoutEffect(() => {
    const el = boxRef.current
    if (!el) return undefined
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    setSize({ w: el.clientWidth, h: el.clientHeight })
    return () => ro.disconnect()
  }, [])

  const onScroll = (e) => {
    const t = e.currentTarget
    cancelAnimationFrame(raf.current)
    raf.current = requestAnimationFrame(() => {
      setScroll({ top: t.scrollTop, left: t.scrollLeft })
      onScrollState?.({ top: t.scrollTop, left: t.scrollLeft })
    })
  }

  // visible window
  const win = useMemo(() => {
    if (!g) return null
    const top = scroll.top
    const r0 = Math.max(g.fr + 1, g.rowAt(Math.max(0, top + g.FH)) - 3)
    const r1 = Math.min(g.rows, g.rowAt(top + size.h) + 4)
    const c0 = Math.max(g.fc, g.colAt(Math.max(0, scroll.left + g.FW)) - 1)
    const c1 = Math.min(g.ncols - 1, g.colAt(scroll.left + size.w) + 1)
    return { r0, r1, c0, c1 }
  }, [g, scroll, size])

  useEffect(() => { if (win) onNeedRows(Math.max(1, win.r0 - 40), win.r1 + 80, g.fr) }, [win, onNeedRows, g])

  useEffect(() => { if (editing && editRef.current) { const el = editRef.current; el.focus(); if (editing.caretEnd !== false) el.setSelectionRange(el.value.length, el.value.length) } }, [editing?.r, editing?.c, editing?.origin]) // eslint-disable-line react-hooks/exhaustive-deps

  const range = sel ? { r0: Math.min(sel.ar, sel.r), r1: Math.max(sel.ar, sel.r), c0: Math.min(sel.ac, sel.c), c1: Math.max(sel.ac, sel.c) } : null
  const act = sel ? (sel.act || { r: sel.ar, c: sel.ac }) : null   // Excel: the active cell stays where the selection started
  const nextRow = (meta?.last_data_row || 0) + 1

  const hit = (e) => {
    const t = e.target.closest('[data-r],[data-row],[data-col]')
    if (!t) return null
    if (t.dataset.r) return { r: Number(t.dataset.r), c: Number(t.dataset.c) }
    if (t.dataset.row) return { row: Number(t.dataset.row) }
    return { col: Number(t.dataset.col) }
  }

  const onMouseDown = (e) => {
    const fb = e.target.closest?.('[data-fbtn]')
    if (fb) {
      e.preventDefault()
      e.stopPropagation()
      onFilterOpen?.(Number(fb.dataset.fbtn), fb.getBoundingClientRect())
      return
    }
    if (e.button === 2) {
      const h = hit(e)
      if (h && h.r && !(range && h.r >= range.r0 && h.r <= range.r1 && h.c >= range.c0 && h.c <= range.c1)) setSel({ ar: h.r, ac: h.c, r: h.r, c: h.c })
      if (h && h.row && !(range && h.row >= range.r0 && h.row <= range.r1)) setSel({ ar: h.row, ac: 0, r: h.row, c: g.ncols - 1, rows: true })
      return
    }
    if (e.target.tagName === 'INPUT') return
    const h = hit(e)
    if (!h) return
    e.preventDefault()
    gridRef.current?.focus({ preventScroll: true })
    if (editing) onCommit(editing.value, { stay: true })
    if (h.r) {
      const cell = canonical(h.r, h.c)
      if (e.shiftKey && sel) setSel({ ...sel, r: cell.r, c: cell.c, rows: false })
      else setSel({ ar: cell.r, ac: cell.c, r: cell.r, c: cell.c })
      dragging.current = 'cell'
    } else if (h.row) {
      if (e.shiftKey && sel) setSel({ ...sel, ac: 0, r: h.row, c: g.ncols - 1, rows: true })
      else setSel({ ar: h.row, ac: 0, r: h.row, c: g.ncols - 1, rows: true })
      dragging.current = 'row'
    } else if (h.col !== undefined) {
      setSel({ ar: Math.max(1, (meta.header_row || 0) + 1), ac: h.col, r: Math.max(nextRow - 1, 1), c: h.col })
    }
  }
  const onMouseOver = (e) => {
    if (!dragging.current || !sel) return
    const h = hit(e)
    if (!h) return
    if (dragging.current === 'cell' && h.r) { if (h.r !== sel.r || h.c !== sel.c) setSel({ ...sel, r: h.r, c: h.c }) }
    if (dragging.current === 'row' && (h.row || h.r)) { const r = h.row || h.r; if (r !== sel.r) setSel({ ...sel, r }) }
  }
  useEffect(() => {
    const up = () => { dragging.current = null }
    window.addEventListener('mouseup', up)
    return () => window.removeEventListener('mouseup', up)
  }, [])

  const canonical = useCallback((r, c) => {
    const a = g?.covered.get(`${r}:${c}`)
    if (!a) return { r, c }
    const [ar, ac] = a.split(':').map(Number)
    return { r: ar, c: ac }
  }, [g])

  const onDouble = (e) => {
    const h = hit(e)
    if (!h?.r) return
    const cell = canonical(h.r, h.c)
    const cur = data.get(cell.r)?.[colName(cell.c)]
    setSel({ ar: cell.r, ac: cell.c, r: cell.r, c: cell.c })
    setEditing({ r: cell.r, c: cell.c, value: cur?.[1] ?? '', original: cur?.[1] ?? '', origin: 'cell' })
  }

  const insertAtCaret = (text) => {
    const el = editRef.current
    if (!el) return
    const a = el.selectionStart ?? el.value.length
    const b = el.selectionEnd ?? a
    const v = el.value.slice(0, a) + text + el.value.slice(b)
    setEditing((ed) => (ed ? { ...ed, value: v } : ed))
    requestAnimationFrame(() => { try { el.setSelectionRange(a + text.length, a + text.length) } catch { /* gone */ } })
  }
  // keys while a cell is being edited — Excel's Enter mode (typing) and Edit mode (F2)
  const editKey = (e) => {
    const ctrl = e.ctrlKey || e.metaKey
    if (e.key === 'Enter' && ctrl) {                       // Ctrl+Enter: fill the selected cells with this entry
      e.preventDefault()
      onCommit(editing.value, { fill: true })
    } else if (e.key === 'Enter' && e.altKey) {
      e.preventDefault()                                   // line breaks inside a cell are not supported here
    } else if (e.key === 'Enter' || e.key === 'Tab') {
      e.preventDefault()
      onCommit(editing.value, { move: e.key === 'Tab' ? (e.shiftKey ? 'left' : 'right') : (e.shiftKey ? 'up' : 'down'), within: true })
    } else if (e.key === 'Escape') {
      e.preventDefault()
      setEditing(null)
      gridRef.current?.focus({ preventScroll: true })
    } else if (e.key === 'F2') {                           // F2: switch between Enter mode and Edit mode
      e.preventDefault()
      setEditing((ed) => (ed ? { ...ed, origin: ed.origin === 'type' ? 'cell' : 'type', caretEnd: false } : ed))
    } else if (e.key === 'F4') {                           // F4: A1 → $A$1 → A$1 → $A1
      e.preventDefault()
      const el = editRef.current
      const res = el && cycleAbs(el.value, el.selectionStart ?? el.value.length)
      if (res) {
        setEditing((ed) => (ed ? { ...ed, value: res.value } : ed))
        requestAnimationFrame(() => { try { el.setSelectionRange(res.caret, res.caret) } catch { /* gone */ } })
      }
    } else if (ctrl && (e.key === ';' || e.key === ':')) {  // Ctrl+; date · Ctrl+Shift+; time
      e.preventDefault()
      insertAtCaret(e.shiftKey || e.key === ':' ? nowText() : todayText())
    } else if (editing.origin === 'type' && !e.shiftKey && !ctrl && ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.key)) {
      e.preventDefault()                                   // Enter mode: arrow keys finish the entry and move
      onCommit(editing.value, { move: { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' }[e.key] })
    }
  }
  const editChange = useCallback((v) => setEditing((ed) => (ed ? { ...ed, value: v } : ed)), [setEditing])
  const editBlur = useCallback(() => { /* commit happens on explicit actions; clicking elsewhere commits via mousedown */ }, [])

  if (!g || !win) return <div ref={boxRef} className="h-full" />

  const renderCell = (r, c, left, top) => {
    const key = `${r}:${c}`
    if (g.covered.has(key) || !g.h(r)) return null
    const w0 = g.widths[c]
    if (!w0) return null
    const span = g.anchors.get(key)
    const raw = data.get(r)?.[colName(c)]
    const cell = showFormulas && raw?.[2] ? [raw[1], raw[1], 1, raw[3], 0] : raw
    const isActive = act && act.r === r && act.c === c
    const fb = filterRow === r && filterSpan && c >= filterSpan[0] && c <= filterSpan[1] ? (filteredCols?.has(c) ? 2 : 1) : 0
    const inRange = range && r >= range.r0 && r <= range.r1 && c >= range.c0 && c <= range.c1 && !(range.r0 === range.r1 && range.c0 === range.c1)
    const isEd = editing && editing.r === r && editing.c === c
    return (
      <Cell key={key} r={r} c={c} left={left} top={top} width={span ? span.w : w0} height={span ? span.h : g.h(r)}
        cell={cell} st={cell ? styles[cell[3]] : null} active={!!isActive} inRange={!!inRange} editing={!!isEd}
        editValue={isEd ? editing.value : undefined} onEditChange={isEd ? editChange : undefined} onEditKey={isEd ? editKey : undefined}
        onEditBlur={isEd ? editBlur : undefined}
        editRef={isEd ? editRef : undefined} nextRow={r === nextRow} fbtn={fb} heading={fb ? cell?.[0] : undefined} />
    )
  }

  const winRows = g.rowsIn(win.r0, win.r1)
  const bodyCells = []
  for (const r of winRows) {
    for (let c = win.c0; c <= win.c1; c += 1) bodyCells.push(renderCell(r, c, RW + g.xs[c], CH + g.y(r)))
  }
  // merged anchors just above the window whose span reaches into view
  g.anchors.forEach((sp, key) => {
    const [ar, ac] = key.split(':').map(Number)
    if (ar < win.r0 && sp.r2 >= win.r0 && ar > g.fr && ac >= g.fc) bodyCells.push(renderCell(ar, ac, RW + g.xs[ac], CH + g.y(ar)))
  })

  if (clip && g.h) {                     // Excel's marching-ants border around the copied / cut range
    const top = CH + g.y(clip.r0)
    const bottom = CH + g.y(clip.r1) + g.h(clip.r1)
    bodyCells.push(<div key="clip" className="nv-clip pointer-events-none absolute z-[4]"
      style={{ left: RW + g.xs[clip.c0], top, width: g.xs[clip.c1 + 1] - g.xs[clip.c0], height: Math.max(4, bottom - top) }} />)
  }
  const selRows = range ? [range.r0, range.r1] : [0, -1]
  const selCols = range ? [range.c0, range.c1] : [0, -1]
  const colHead = (c, left) => g.widths[c] ? (
    <div key={`h${c}`} data-col={c} style={{ left, width: g.widths[c], height: CH }}
      className={clsx('absolute top-0 flex cursor-s-resize items-center justify-center border-r border-b border-slate-200 text-[11px] font-medium select-none',
        c >= selCols[0] && c <= selCols[1] ? 'bg-brand-100/80 text-brand-800' : 'bg-slate-50 text-slate-500')}>
      {colName(c)}
    </div>
  ) : null
  const rowHead = (r, top) => !g.h(r) ? null : (
    <div key={`r${r}`} data-row={r} style={{ top, height: g.h(r), width: RW }}
      className={clsx('absolute left-0 flex cursor-e-resize items-center justify-end border-r border-b border-slate-200 pr-1.5 text-[10.5px] tabular-nums select-none',
        r >= selRows[0] && r <= selRows[1] ? (sel?.rows ? 'bg-brand-700 text-white' : 'bg-brand-100/80 text-brand-800') : r === nextRow ? 'bg-emerald-50 text-emerald-700' : hidden?.size && r > g.fr ? 'bg-slate-50 font-medium text-brand-600' : 'bg-slate-50 text-slate-400')}
      title={r === nextRow ? 'Type in this row to add a new line (formats and formulas continue)' : undefined}>{r === nextRow ? '+' : r}</div>
  )

  const topCols = []
  const frozenTop = []
  for (let c = win.c0; c <= win.c1; c += 1) {
    topCols.push(colHead(c, g.xs[c] - g.FW))
    for (let r = 1; r <= g.fr; r += 1) frozenTop.push(renderCell(r, c, g.xs[c] - g.FW, CH + g.y(r)))
  }
  const leftRows = []
  for (const r of winRows) {
    leftRows.push(rowHead(r, g.y(r) - g.FH))
    for (let c = 0; c < g.fc; c += 1) leftRows.push(renderCell(r, c, RW + g.xs[c], g.y(r) - g.FH))
  }
  const corner = []
  for (let c = 0; c < g.fc; c += 1) {
    corner.push(colHead(c, RW + g.xs[c]))
    for (let r = 1; r <= g.fr; r += 1) corner.push(renderCell(r, c, RW + g.xs[c], CH + g.y(r)))
  }
  for (let r = 1; r <= g.fr; r += 1) corner.push(rowHead(r, CH + g.y(r)))

  return (
    <div ref={boxRef} className="relative h-full overflow-hidden bg-white" style={{ fontFamily: 'Calibri, Carlito, "Segoe UI", Arial, sans-serif' }}
      onMouseDown={onMouseDown} onMouseOver={onMouseOver} onDoubleClick={onDouble}
      onContextMenu={(e) => { const h = hit(e); if (h) { e.preventDefault(); onContext?.(e, h) } }}>
      <div ref={gridRef} tabIndex={0} onKeyDown={onKey} className="absolute inset-0 outline-none">
        <div ref={scrollRef} onScroll={onScroll} className="nv-grid-scroll absolute inset-0 overflow-auto">
          <div style={{ width: RW + g.totalW + 40, height: CH + g.totalH + 60, position: 'relative' }}>{bodyCells}</div>
        </div>
        {/* top strip: column letters + frozen rows */}
        <div className="pointer-events-auto absolute top-0 left-0 overflow-hidden bg-white shadow-[0_1px_0_#cbd5e1]" style={{ right: SB, height: CH + g.FH }}>
          <div className="absolute top-0 bottom-0 overflow-hidden" style={{ left: RW + g.FW, right: 0 }}>
            <div className="absolute top-0 left-0" style={{ transform: `translateX(${-scroll.left}px)` }}>{topCols}{frozenTop}</div>
          </div>
          <div className="absolute top-0 left-0 h-full" style={{ width: RW + g.FW }}>
            <div className="absolute top-0 left-0 border-r border-b border-slate-200 bg-slate-100" style={{ width: RW, height: CH }} />
            {corner}
          </div>
        </div>
        {/* left strip: row numbers + frozen columns */}
        <div className="pointer-events-auto absolute left-0 overflow-hidden bg-white shadow-[1px_0_0_#cbd5e1]" style={{ top: CH + g.FH, bottom: SB, width: RW + g.FW }}>
          <div className="absolute top-0 left-0" style={{ transform: `translateY(${-scroll.top}px)` }}>{leftRows}</div>
        </div>
      </div>
    </div>
  )
}

/** Scroll the grid so that cell (r, c) is fully visible below / right of the frozen panes. */
export function scrollIntoView(scroller, meta, g, r, c) {
  if (!scroller || !g) return
  const H = scroller.clientHeight
  const W = scroller.clientWidth
  if (r > g.fr) {
    const top = g.y(r)
    const bottom = top + g.h(r)
    const viewTop = scroller.scrollTop + g.FH
    const viewBottom = scroller.scrollTop + H - CH - 4
    if (top < viewTop) scroller.scrollTop = top - g.FH
    else if (bottom > viewBottom) scroller.scrollTop = bottom - H + CH + 4
  }
  if (c >= g.fc && g.widths[c]) {
    const left = g.xs[c]
    const right = left + g.widths[c]
    const viewLeft = scroller.scrollLeft + g.FW
    const viewRight = scroller.scrollLeft + W - RW - 4
    if (left < viewLeft) scroller.scrollLeft = left - g.FW
    else if (right > viewRight) scroller.scrollLeft = right - W + RW + 4
  }
}
