import clsx from 'clsx'
import {
  AlertTriangle, ArrowLeft, Check, ChevronDown, ChevronLeft, ChevronRight, Clipboard, Copy, Download, Eraser, FileSpreadsheet, Filter, FilterX,
  History as HistoryIcon, Keyboard, Loader2, Maximize2, Minimize2, RefreshCw, Rows3, Search, Sheet as SheetIcon, Trash2, Undo2, X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Modal } from '../components/rm/fields'
import Grid, { colIndex, colName, parseRef, scrollIntoView, useGeometry } from '../components/sheets/Grid'
import { useToast } from '../components/Toast'
import { Badge, Button, Card, EmptyState, PageHeader, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { pingSession } from '../lib/worksession'
import { FilterMenu, LiveClock, PickList, SHORTCUTS, ShortcutHelp, WorkbookSwitcher } from '../components/sheets/EditorTools'
import { usePortalHost, useTabPane } from '../lib/tabs'
import { cycleAbs, shiftFormula, todayText } from '../lib/xlref'

const CHUNK = 150

/*
 * Every sheet keeps its own view, like Excel: going NG › RM → FG → RM brings RM back exactly as it was left — the
 * selected cell, the scroll position, the Find box with its results, the filters and the undo history. Kept per app
 * tab (two tabs on the same sheet don't disturb each other) for as long as the app is open. A workbook opened
 * without a sheet returns to the sheet last used in it.
 */
const VIEWS = new Map()          // `${tab}|${code}|${sheet}` → saved view (sheet names trimmed: links may drop a trailing space)
const vkey = (tab, code, sheet) => `${tab}|${code}|${String(sheet || '').trim().toUpperCase()}`
const LAST_SHEET = new Map()     // `${tab}|${code}` → sheet name
const lastSheetsOf = (tab) => {
  const out = {}
  for (const [k, v] of LAST_SHEET) { const [t, code] = k.split('|'); if (t === tab) out[code] = v }
  return out
}
const kb = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`)
const when = (iso) => new Date(iso).toLocaleString('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })

/* ------------------------------------------------------------------ workbook list */
function WorkbookList() {
  const [list, setList] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => { api.sheets().then((r) => setList(r.workbooks)).catch((e) => setErr(e.message)) }, [])
  return (
    <div>
      <PageHeader eyebrow="Tools" title="Workbook Editor"
        subtitle="Open any stock workbook of your session and edit it like Excel — every change is saved to the session copy and recorded in History." />
      {err && <EmptyState icon={AlertTriangle} title="Workbooks unavailable" message={err} />}
      {!list && !err && <Spinner />}
      {list && !list.length && (
        <EmptyState icon={FileSpreadsheet} title="No workbooks in this session" message="Upload the stock files and the job work processing file first."
          action={<Button as={Link} to="/uploads">Upload files</Button>} />
      )}
      {list && list.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {list.map((w) => (
            <Link key={w.code} to={`/sheets/${encodeURIComponent(w.code)}`}
              className="group rounded-2xl border border-slate-200 bg-white p-4 shadow-sm transition hover:-translate-y-0.5 hover:border-brand-200 hover:shadow-md">
              <div className="flex items-start gap-3">
                <div className={clsx('rounded-xl p-2.5', w.kind === 'customer' ? 'bg-emerald-50 text-emerald-700' : 'bg-brand-50 text-brand-700')}><FileSpreadsheet size={20} /></div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="truncate font-semibold text-slate-900">{w.label}</span>
                    {w.writes > 0 && <Badge tone="info">{w.writes} edit{w.writes === 1 ? '' : 's'}</Badge>}
                  </div>
                  <div className="mt-0.5 truncate text-xs text-slate-500" title={w.file}>{w.file}</div>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {w.sheets.filter((s) => !s.hidden).map((s) => <span key={s.name} className="rounded bg-slate-100 px-1.5 py-px text-[10.5px] text-slate-600">{s.name.trim()}</span>)}
                  </div>
                </div>
                <span className="text-[11px] text-slate-400">{kb(w.size)}</span>
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ helpers */
function rangeOf(sel) {
  if (!sel) return null
  return { r0: Math.min(sel.ar, sel.r), r1: Math.max(sel.ar, sel.r), c0: Math.min(sel.ac, sel.c), c1: Math.max(sel.ac, sel.c) }
}
function refText(sel) {
  const g = rangeOf(sel)
  if (!g) return ''
  if (sel.rows) return g.r0 === g.r1 ? `${g.r0}:${g.r0}` : `${g.r0}:${g.r1}`
  if (sel.cols) return `${colName(g.c0)}:${colName(g.c1)}`
  const a = `${colName(g.c0)}${g.r0}`
  return g.r0 === g.r1 && g.c0 === g.c1 ? a : `${a}:${colName(g.c1)}${g.r1}`
}
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true } catch {
    const ta = document.createElement('textarea')
    ta.value = text
    document.body.appendChild(ta)
    ta.select()
    const ok = document.execCommand('copy')
    ta.remove()
    return ok
  }
}

/* ------------------------------------------------------------------ editor */
function Editor({ code }) {
  const nav = useNavigate()
  const pane = useTabPane()
  const tabKey = pane.id || '-'
  const tabOn = pane.activeRef
  const portalHost = usePortalHost()
  const [switcher, setSwitcher] = useState(false)
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const [books, setBooks] = useState([])
  const [meta, setMeta] = useState(null)
  const [err, setErr] = useState(null)
  const [tick, setTick] = useState(0)
  const [sel, setSel] = useState({ ar: 2, ac: 0, r: 2, c: 0 })
  const [editing, setEditing] = useState(null)
  const [saving, setSaving] = useState(0)
  const [savedAt, setSavedAt] = useState(null)
  const [conflict, setConflict] = useState(null)
  const [confirmDel, setConfirmDel] = useState(null)
  const [findOpen, setFindOpen] = useState(false)
  const [findQ, setFindQ] = useState('')
  const [matches, setMatches] = useState(null)
  const [matchesQ, setMatchesQ] = useState('')       // the query the current matches belong to
  const [mIdx, setMIdx] = useState(0)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [menu, setMenu] = useState(null)
  const [undo, setUndo] = useState([])
  const [nameBox, setNameBox] = useState(null)
  const full = params.get('full') === '1'
  const [filterMode, setFilterMode] = useState(false)
  const [filters, setFilters] = useState({})          // column letter → {values, blanks} | {text, op}
  const [visible, setVisible] = useState(null)        // {rows:Set, shown, total, start, end} of the active filter
  const [filterMenu, setFilterMenu] = useState(null)  // {c, rect}
  const [filterRow, setFilterRow] = useState(null)    // the sheet's heading row that carries the filter drop-downs
  const [pick, setPick] = useState(null)              // Alt+↓ pick list {c, rect}
  const [helpOpen, setHelpOpen] = useState(false)
  const [redo, setRedo] = useState([])
  const [clipRange, setClipRange] = useState(null)    // copied / cut range (marching ants)
  const [showFormulas, setShowFormulas] = useState(false)
  const [replaceOpen, setReplaceOpen] = useState(false)
  const [replaceQ, setReplaceQ] = useState('')
  const clipRef = useRef(null)                        // internal clipboard: formulas paste with adjusted references
  const nameRef = useRef(null)
  const data = useRef(new Map())
  const loaded = useRef(new Set())
  const pending = useRef(new Map())
  const gridRef = useRef(null)
  const scrollRef = useRef(null)
  const findRef = useRef(null)
  const findTimer = useRef(0)
  const findSeq = useRef(0)
  const barRef = useRef(null)
  const viewRef = useRef(null)            // the current sheet's view (kept up to date every render)
  const shownSheet = useRef('')           // the sheet the view belongs to
  const lastScroll = useRef({ top: 0, left: 0 })
  const sheet = params.get('sheet') || meta?.sheet || ''
  const hidden = useMemo(() => {
    if (!visible) return null
    const h = new Set()
    for (let n = visible.start; n <= visible.end; n += 1) if (!visible.rows.has(n)) h.add(n)
    return h
  }, [visible])
  const isHidden = (r) => !!hidden && hidden.has(r)
  const headRow = filterRow || meta?.filter_row || meta?.header_row || 0
  const filterStart = filterRow ? filterRow + 1 : Math.max(meta?.filter_row || meta?.header_row || 0, 1) + 1
  // columns that carry a drop-down: the filled span of the heading row (like Excel's AutoFilter range)
  const filterSpan = useMemo(() => {
    if (!filterMode || !filterRow) return null
    const row = data.current.get(filterRow) || {}
    const cols = Object.keys(row).filter((k) => row[k]?.[0] !== '').map(colIndex)
    if (!cols.length) return null
    return [Math.min(...cols), Math.max(...cols)]
  }, [filterMode, filterRow, tick]) // eslint-disable-line react-hooks/exhaustive-deps
  const g = useGeometry(meta, hidden)
  const refresh = () => setTick((t) => t + 1)

  useEffect(() => { api.sheets().then((r) => setBooks(r.workbooks)).catch(() => {}) }, [code])

  // load meta whenever workbook / sheet changes
  useEffect(() => {
    let alive = true
    saveView()                                          // the sheet being left keeps its view
    shownSheet.current = ''
    setMeta(null)
    setErr(null)
    data.current = new Map()
    loaded.current = new Set()
    pending.current = new Map()
    setUndo([])
    setRedo([])
    setMatches(null)
    setFilters({})
    setVisible(null)
    setFilterMenu(null)
    setFilterMode(false)
    setFilterRow(null)
    setPick(null)
    api.sheetMeta(code, params.get('sheet') || undefined).then((m) => {
      if (!alive) return
      setMeta(m)
      shownSheet.current = m.sheet
      LAST_SHEET.set(`${tabKey}|${code}`, m.sheet)
      const target = parseRef(params.get('cell') || '')
      const saved = !target && VIEWS.get(vkey(tabKey, code, m.sheet))
      if (saved) { restoreView(saved); return }
      const start = target || { r: Math.min((m.header_row || 0) + 1, m.grid_rows), c: 0 }
      setSel({ ar: start.r, ac: start.c, r: start.r, c: start.c })
      if (target) setTimeout(() => jumpTo(target.r, target.c, m), 60)
    }).catch((e) => alive && setErr(e.message))
    return () => { alive = false }
  }, [code, params.get('sheet')]) // eslint-disable-line react-hooks/exhaustive-deps

  function saveView() {
    const v = viewRef.current
    const name = shownSheet.current
    if (!v || !name) return
    const el = scrollRef.current
    const top = el ? el.scrollTop : lastScroll.current.top
    const left = el ? el.scrollLeft : lastScroll.current.left
    VIEWS.set(vkey(tabKey, code, name), { ...v, top, left })
  }
  function restoreView(v) {
    setSel(v.sel)
    setFilterMode(v.filterMode); setFilterRow(v.filterRow); setFilters(v.filters); setVisible(v.visible)
    setFindOpen(v.findOpen); setReplaceOpen(v.replaceOpen); setFindQ(v.findQ); setReplaceQ(v.replaceQ)
    setMatches(v.matches); setMatchesQ(v.matchesQ); setMIdx(v.mIdx)
    setUndo(v.undo || []); setRedo(v.redo || [])
    lastScroll.current = { top: v.top, left: v.left }
    // the grid needs a frame to lay out the rows (and the filter's hidden rows) before it can scroll there
    const put = () => { const el = scrollRef.current; if (el) { el.scrollTop = v.top; el.scrollLeft = v.left } }
    requestAnimationFrame(() => requestAnimationFrame(put))
    setTimeout(put, 120)
    setTimeout(() => { put(); if (tabOn.current && !v.findOpen) gridRef.current?.focus({ preventScroll: true }) }, 260)
  }
  // a workbook switch / closed tab unmounts the editor: keep the view of the sheet on screen
  useEffect(() => () => saveView(), []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const el = scrollRef.current
    if (!el || !meta) return undefined
    const h = () => { lastScroll.current = { top: el.scrollTop, left: el.scrollLeft } }
    el.addEventListener('scroll', h, { passive: true })
    return () => el.removeEventListener('scroll', h)
  }, [meta])

  const loadChunk = useCallback((k, force = false) => {
    if (!meta) return Promise.resolve()
    if (!force && loaded.current.has(k)) return Promise.resolve()
    if (!force && pending.current.has(k)) return pending.current.get(k)
    const p = (async () => {
      try {
        const res = await api.sheetRows(code, meta.sheet, k * CHUNK + 1, CHUNK)
        for (let n = k * CHUNK + 1; n <= (k + 1) * CHUNK; n += 1) data.current.delete(n)
        for (const [n, cells] of res.rows) data.current.set(n, cells)
        loaded.current.add(k)
        refresh()
      } catch (e) {
        toast.error('Could not load rows', e.message)
      } finally { pending.current.delete(k) }
    })()
    pending.current.set(k, p)
    return p
  }, [code, meta, toast])
  // make sure rows a..b are in memory (fill, replace and Ctrl+Arrow read cells that may not be on screen)
  const ensureRows = useCallback(async (a, b) => {
    const jobs = []
    for (let k = Math.floor((Math.max(1, a) - 1) / CHUNK); k <= Math.floor((Math.max(1, b) - 1) / CHUNK); k += 1) if (!loaded.current.has(k)) jobs.push(loadChunk(k))
    if (jobs.length) await Promise.all(jobs)
  }, [loadChunk])

  const onNeedRows = useCallback((from, to, fr) => {
    if (fr) loadChunk(0)
    for (let k = Math.floor((from - 1) / CHUNK); k <= Math.floor((to - 1) / CHUNK); k += 1) {
      if (hidden) {                    // filtered view: only chunks that have a visible row
        let any = false
        for (let n = k * CHUNK + 1; n <= (k + 1) * CHUNK && !any; n += 1) any = !hidden.has(n)
        if (!any) continue
      }
      loadChunk(k)
    }
  }, [loadChunk, hidden])

  /* ---------------- Excel-style filters (rows computed by the backend) */
  const applyFilters = useCallback(async (next) => {
    const cols = Object.keys(next)
    setFilters(next)
    if (!cols.length || !meta) { setVisible(null); return }
    try {
      const r = await api.sheetFilter(code, { sheet: meta.sheet, start: filterStart, filters: cols.map((col) => ({ col, ...next[col] })) })
      setVisible({ rows: new Set(r.rows), shown: r.shown, total: r.total, start: r.start, end: r.end })
      const first = r.rows[0]
      if (first) requestAnimationFrame(() => { if (scrollRef.current) scrollRef.current.scrollTop = 0; setSel({ ar: first, ac: sel?.c || 0, r: first, c: sel?.c || 0 }) })
    } catch (e) { toast.error('Filter failed', e.message) }
  }, [code, meta, filterStart, toast, sel?.c])
  const clearFilters = () => { setFilters({}); setVisible(null) }
  const filteredCols = useMemo(() => new Set(Object.keys(filters).map(colIndex)), [filters])

  const reloadAll = useCallback(() => {
    const ks = [...loaded.current]
    loaded.current = new Set()
    ks.forEach((k) => loadChunk(k, true))
  }, [loadChunk])

  const cellAt = (r, c) => data.current.get(r)?.[colName(c)]
  const editOf = (r, c) => cellAt(r, c)?.[1] ?? ''

  function jumpTo(r, c, m = meta, focus = true) {
    if (!m) return
    if (isHidden(r)) {                // target is filtered out: show all rows again, then go there
      clearFilters()
      toast.info('Filters cleared', `Row ${r} was hidden by the filter.`)
      setTimeout(() => goTo(r, c, m, focus), 80)
      return
    }
    goTo(r, c, m, focus)
  }
  function goTo(r, c, m, focus = true) {
    setSel({ ar: r, ac: c, r, c })
    requestAnimationFrame(() => {
      const geo = gRef.current
      scrollIntoView(scrollRef.current, m, geo, r, c)
      if (focus) gridRef.current?.focus({ preventScroll: true })
    })
    // right after a sheet opens (deep link ?cell=) the grid may not be laid out yet: scroll once more when it is
    setTimeout(() => scrollIntoView(scrollRef.current, m, gRef.current, r, c), 180)
  }
  const gRef = useRef(null)
  gRef.current = g

  /* ---------------- saving */
  const save = useCallback(async (changes, { force = false, record = true, label } = {}) => {
    if (!changes.length || !meta) return null
    const body = {
      sheet: meta.sheet,
      force,
      changes: changes.map((ch) => ({ ref: `${colName(ch.c)}${ch.r}`, input: ch.input, old: force ? null : (ch.old ?? editOf(ch.r, ch.c)) })),
    }
    const before = changes.map((ch) => ({ r: ch.r, c: ch.c, before: ch.old ?? editOf(ch.r, ch.c), input: ch.input }))
    // optimistic
    for (const ch of changes) {
      const row = { ...(data.current.get(ch.r) || {}) }
      const prev = row[colName(ch.c)]
      if (ch.input === '' && prev && !prev[3]) delete row[colName(ch.c)]
      else row[colName(ch.c)] = [ch.input.startsWith('=') ? '…' : ch.input, ch.input, ch.input.startsWith('=') ? 1 : 0, prev?.[3] ?? 0, /^-?[\d,]*\.?\d+$/.test(ch.input) ? 1 : 0]
      data.current.set(ch.r, row)
    }
    refresh()
    setSaving((s) => s + 1)
    const rows = changes.map((c) => c.r)
    const lo = Math.min(...rows)
    const hi = Math.max(...rows)
    try {
      const res = await api.sheetCells(code, body)
      if (res.saved) {
        const span = res.rows?.length ? [res.rows[0][0], res.rows[res.rows.length - 1][0]] : [lo, hi]
        for (let n = Math.min(lo, span[0]); n <= Math.max(hi, span[1]); n += 1) data.current.delete(n)
        for (const [n, cells] of res.rows || []) data.current.set(n, cells)
        setMeta((m) => ({ ...m, max_row: res.max_row, last_data_row: res.last_data_row, grid_rows: Math.max(m.grid_rows, res.last_data_row + 200) }))
        if (record) {
          setUndo((u) => [...u.slice(-49), { label: label || `Edit ${body.changes[0].ref}${changes.length > 1 ? ` (+${changes.length - 1})` : ''}`, cells: before }])
          setRedo([])
        }
        setSavedAt(new Date())
        pingSession()
        if (res.not_recalculated?.length) toast.warning('Some formulas were not recalculated', `${res.not_recalculated.map((x) => x.ref).join(', ')} will update when the file is opened in Excel.`)
      } else {
        for (let n = lo; n <= hi; n += 1) data.current.delete(n)
        loadChunk(Math.floor((lo - 1) / CHUNK), true)
      }
      refresh()
      return res
    } catch (e) {
      for (let k = Math.floor((lo - 1) / CHUNK); k <= Math.floor((hi - 1) / CHUNK); k += 1) loadChunk(k, true)
      if (e.status === 409) setConflict({ changes, conflicts: e.data?.conflicts || [] })
      else toast.error('Not saved', e.message)
      return null
    } finally { setSaving((s) => s - 1) }
  }, [code, meta, loadChunk, toast]) // eslint-disable-line react-hooks/exhaustive-deps

  const cur = sel ? (sel.act || { r: sel.ar, c: sel.ac }) : null   // the active cell (Excel keeps it where the selection began)
  const visCol = (c, d) => { let x = c; do { x += d } while (x > 0 && x < meta.ncols - 1 && !g.widths[x]); return Math.max(0, Math.min(meta.ncols - 1, x)) }
  const firstCol = () => { let c = 0; while (c < meta.ncols - 1 && !g.widths[c]) c += 1; return c }
  const scrollTo = (r, c) => requestAnimationFrame(() => scrollIntoView(scrollRef.current, meta, gRef.current, r, c))
  const select = (r, c, extend) => {
    setSel((s) => (extend ? { ar: s.ar, ac: s.ac, r, c } : { ar: r, ac: c, r, c }))
    scrollTo(r, c)
  }

  const move = (dir, extend = false, by = 1) => {
    if (!meta) return
    setSel((s) => {
      let { r, c } = extend ? s : (s.act || { r: s.ar, c: s.ac })
      const maxC = meta.ncols - 1
      if (dir === 'down') { r = Math.min(meta.grid_rows, r + by); while (hidden?.has(r) && r < meta.grid_rows) r += 1 }
      if (dir === 'up') { r = Math.max(1, r - by); while (hidden?.has(r) && r > 1) r -= 1 }
      if (dir === 'right') { for (let i = 0; i < by; i += 1) { do { c = Math.min(maxC, c + 1) } while (c < maxC && !g.widths[c]) } }
      if (dir === 'left') { for (let i = 0; i < by; i += 1) { do { c = Math.max(0, c - 1) } while (c > 0 && !g.widths[c]) } }
      const n = extend ? { ar: s.ar, ac: s.ac, r, c } : { ar: r, ac: c, r, c }
      requestAnimationFrame(() => scrollIntoView(scrollRef.current, meta, gRef.current, r, c))
      return n
    })
  }

  // Enter / Tab: inside a multi-cell selection the active cell walks through it (wrapping), like Excel
  const advance = (dir) => {
    const rg = rangeOf(sel)
    if (!rg || (rg.r0 === rg.r1 && rg.c0 === rg.c1) || sel.rows || sel.cols) { move(dir); return }
    let { r, c } = cur
    const rowsVis = []
    for (let n = rg.r0; n <= rg.r1 && rowsVis.length < 20000; n += 1) if (!isHidden(n)) rowsVis.push(n)
    const colsVis = []
    for (let n = rg.c0; n <= rg.c1; n += 1) if (g.widths[n]) colsVis.push(n)
    if (!rowsVis.length || !colsVis.length) return
    let ri = Math.max(0, rowsVis.indexOf(r))
    let ci = Math.max(0, colsVis.indexOf(c))
    const R = rowsVis.length
    const C = colsVis.length
    if (dir === 'down') { ri += 1; if (ri >= R) { ri = 0; ci = (ci + 1) % C } }
    if (dir === 'up') { ri -= 1; if (ri < 0) { ri = R - 1; ci = (ci - 1 + C) % C } }
    if (dir === 'right') { ci += 1; if (ci >= C) { ci = 0; ri = (ri + 1) % R } }
    if (dir === 'left') { ci -= 1; if (ci < 0) { ci = C - 1; ri = (ri - 1 + R) % R } }
    r = rowsVis[ri]
    c = colsVis[ci]
    setSel((s) => ({ ...s, act: { r, c } }))
    scrollTo(r, c)
  }

  // Ctrl+Arrow: Excel's "edge of the data region" jump (filtered-out rows are skipped)
  const filled = (r, c) => { const x = cellAt(r, c); return !!x && x[0] !== '' }
  const edge = async (r, c, dir) => {
    if (dir === 'left' || dir === 'right') {
      const d = dir === 'right' ? 1 : -1
      const nxt = (x) => { let y = x + d; while (y >= 0 && y < meta.ncols && !g.widths[y]) y += d; return y }
      let n = nxt(c)
      if (n < 0 || n >= meta.ncols) return c
      if (filled(r, c) && filled(r, n)) {
        for (;;) { const m = nxt(n); if (m < 0 || m >= meta.ncols || !filled(r, m)) return n; n = m }
      }
      for (; n >= 0 && n < meta.ncols; n = nxt(n)) if (filled(r, n)) return n
      return d > 0 ? meta.ncols - 1 : firstCol()
    }
    const d = dir === 'down' ? 1 : -1
    const last = meta.grid_rows
    const nxt = (x) => { let y = x + d; while (y >= 1 && y <= last && hidden?.has(y)) y += d; return y }
    const need = async (n) => { const k = Math.floor((n - 1) / CHUNK); if (!loaded.current.has(k)) await loadChunk(k) }
    let n = nxt(r)
    if (n < 1 || n > last) return r
    await need(r)
    await need(n)
    if (filled(r, c) && filled(n, c)) {
      for (;;) {
        const m = nxt(n)
        if (m < 1 || m > last) return n
        await need(m)
        if (!filled(m, c)) return n
        n = m
      }
    }
    for (; n >= 1 && n <= last; n = nxt(n)) {
      if (d > 0 && n > (meta.last_data_row || 0)) return last          // nothing filled below: bottom of the grid
      await need(n)
      if (filled(n, c)) return n
    }
    return d > 0 ? last : 1
  }
  const jumpEdge = async (dir, extend) => {
    const from = extend ? { r: sel.r, c: sel.c } : cur
    const to = await edge(from.r, from.c, dir)
    if (dir === 'up' || dir === 'down') select(to, from.c, extend)
    else select(from.r, to, extend)
  }

  const commit = async (value, { move: dir, stay, fill, within } = {}) => {
    const ed = editing
    if (!ed) return
    setEditing(null)
    if (!stay) gridRef.current?.focus({ preventScroll: true })
    const v = value ?? ''
    const rg = rangeOf(sel)
    if (fill && rg && (rg.r1 > rg.r0 || rg.c1 > rg.c0)) {      // Ctrl+Enter: the entry goes into every selected cell
      const r1 = Math.min(rg.r1, rg.r0 + 5000)
      await ensureRows(rg.r0, r1)
      const changes = []
      for (let r = rg.r0; r <= r1; r += 1) {
        if (isHidden(r)) continue
        for (let c = rg.c0; c <= rg.c1; c += 1) {
          if (!g.widths[c]) continue
          const input = v.startsWith('=') ? shiftFormula(v, r - ed.r, c - ed.c) : v
          if (input !== editOf(r, c)) changes.push({ r, c, input, old: editOf(r, c) })
        }
      }
      if (changes.length > 5000) { toast.warning('Too many cells', 'Fill at most 5,000 cells at a time.'); return }
      if (changes.length) await save(changes, { label: `Fill ${refText(sel)}` })
      return
    }
    if (dir) (within ? advance : move)(dir)
    if (v !== (ed.original ?? '')) await save([{ r: ed.r, c: ed.c, input: v, old: ed.original ?? '' }])
  }

  // Ctrl+D / Ctrl+R: copy the first row / column of the selection into the rest (formulas adjust)
  const fillDir = async (dir) => {
    const rg = rangeOf(sel)
    if (!rg) return
    let { r0, c0 } = rg
    const { r1, c1 } = rg
    if (dir === 'down' && r0 === r1) { r0 -= 1; while (r0 > 1 && isHidden(r0)) r0 -= 1 }   // one row selected: copy the cell above
    if (dir === 'right' && c0 === c1) { c0 = visCol(c0, -1) }
    if (r0 < 1 || c0 < 0 || (dir === 'down' && r0 === r1) || (dir === 'right' && c0 === c1)) return
    const last = Math.min(r1, r0 + 5000)
    await ensureRows(r0, last)
    const changes = []
    for (let r = r0; r <= last; r += 1) {
      if (isHidden(r)) continue
      for (let c = c0; c <= c1; c += 1) {
        if (!g.widths[c]) continue
        if ((dir === 'down' && r === r0) || (dir === 'right' && c === c0)) continue
        const sr = dir === 'down' ? r0 : r
        const sc = dir === 'right' ? c0 : c
        const src = editOf(sr, sc)
        const input = src.startsWith('=') ? shiftFormula(src, r - sr, c - sc) : src
        if (input !== editOf(r, c)) changes.push({ r, c, input, old: editOf(r, c) })
      }
    }
    if (changes.length > 5000) { toast.warning('Too many cells', 'Fill at most 5,000 cells at a time.'); return }
    if (changes.length) save(changes, { label: `Fill ${dir} ${refText(sel)}` })
  }

  // Alt+=: AutoSum of the numbers above (or to the left); SUBTOTAL when rows are filtered, like Excel
  const autoSum = () => {
    const { r, c } = cur
    const num = (rr, cc) => { const x = cellAt(rr, cc); return !!x && x[4] === 1 }
    let ref = ''
    let a = r - 1
    while (a >= 1 && (isHidden(a) || !num(a, c)) && a > r - 3 && !filled(a, c)) a -= 1
    if (a >= 1 && num(a, c)) {
      let top = a
      while (top - 1 >= 1 && (num(top - 1, c) || isHidden(top - 1))) top -= 1
      ref = `${colName(c)}${top}:${colName(c)}${a}`
    } else {
      let b = c - 1
      if (b >= 0 && num(r, b)) {
        let left = b
        while (left - 1 >= 0 && num(r, left - 1)) left -= 1
        ref = `${colName(left)}${r}:${colName(b)}${r}`
      }
    }
    const f = ref ? (hidden ? `=SUBTOTAL(9,${ref})` : `=SUM(${ref})`) : '=SUM()'
    setEditing({ r, c, value: f, original: editOf(r, c), origin: 'cell' })
  }

  const clearRange = () => {
    const rg = rangeOf(sel)
    if (!rg) return
    const changes = []
    for (let r = rg.r0; r <= rg.r1; r += 1) for (let c = rg.c0; c <= rg.c1; c += 1) {
      if (isHidden(r)) continue           // like Excel: a filtered range clears only the visible rows
      const e = editOf(r, c)
      if (e !== '') changes.push({ r, c, input: '', old: e })
    }
    if (!changes.length) return
    if (changes.length > 5000) { toast.warning('Too many cells', 'Clear at most 5,000 cells at a time.'); return }
    save(changes, { label: `Clear ${refText(sel)}` })
  }

  const copySel = async (cut = false) => {
    const rg = rangeOf(sel)
    if (!rg) return
    const lines = []
    const cells = []
    const rows = []
    for (let r = rg.r0; r <= rg.r1; r += 1) {
      if (isHidden(r)) continue
      const cols = []
      const edits = []
      for (let c = rg.c0; c <= rg.c1; c += 1) { if (!g.widths[c] && sel.rows) continue; const x = cellAt(r, c); cols.push(x ? (x[2] ? x[0] : x[1]) : ''); edits.push(x?.[1] ?? '') }
      lines.push(cols.join('\t'))
      cells.push(edits)
      rows.push(r)
    }
    const text = lines.join('\n')
    if (await copyText(text)) {
      clipRef.current = { text, cells, rows, c0: rg.c0, cut }
      setClipRange({ ...rg })
      toast.info(cut ? 'Cut' : 'Copied', `${refText(sel)} — select the destination and press Ctrl+V. Esc cancels.`, { duration: 1800 })
    }
  }

  const pasteText = async (text) => {
    if (!sel || !text) return
    const clip = clipRef.current
    const mine = clip && text.replace(/\r/g, '').replace(/\n$/, '') === clip.text
    const rows = mine ? clip.cells : text.replace(/\r/g, '').replace(/\n$/, '').split('\n').map((l) => l.split('\t'))
    const rg = rangeOf(sel)
    const changes = []
    const put = (r, c, v) => { if (c < meta.ncols && v !== editOf(r, c)) changes.push({ r, c, input: v.trim() === '' ? '' : v, old: editOf(r, c) }) }
    // destination rows: visible rows only (a filtered range never receives values into hidden rows)
    const destRows = []
    for (let r = rg.r0; destRows.length < Math.max(rows.length, rg.r1 - rg.r0 + 1) && r <= meta.grid_rows; r += 1) if (!isHidden(r)) destRows.push(r)
    await ensureRows(rg.r0, destRows[destRows.length - 1] || rg.r0)
    const single = rows.length === 1 && rows[0].length === 1
    if (single && (rg.r1 > rg.r0 || rg.c1 > rg.c0)) {               // one cell copied → fills the whole selection
      for (const r of destRows.filter((x) => x <= rg.r1)) for (let c = rg.c0; c <= rg.c1; c += 1) {
        const v = rows[0][0]
        put(r, c, mine && !clip.cut && v.startsWith('=') ? shiftFormula(v, r - clip.rows[0], c - clip.c0) : v)
      }
    } else {
      rows.forEach((cols, i) => {
        const r = destRows[i]
        if (!r) return
        cols.forEach((v, j) => {
          const c = rg.c0 + j
          put(r, c, mine && !clip.cut && v.startsWith('=') ? shiftFormula(v, r - clip.rows[i], c - (clip.c0 + j)) : v)
        })
      })
    }
    if (mine && clip.cut) {                                         // cut: the source cells are emptied (unless pasted over)
      const hit = new Set(changes.map((x) => `${x.r}:${x.c}`))
      clip.rows.forEach((r, i) => clip.cells[i].forEach((v, j) => {
        const c = clip.c0 + j
        const inDest = destRows.includes(r) && c >= rg.c0 && c < rg.c0 + clip.cells[0].length && destRows.indexOf(r) < rows.length
        if (v !== '' && !hit.has(`${r}:${c}`) && !inDest) changes.push({ r, c, input: '', old: editOf(r, c) })
      }))
      clipRef.current = null
      setClipRange(null)
    }
    if (changes.length > 5000) { toast.warning('Too much to paste', 'Paste at most 5,000 cells at a time.'); return }
    if (changes.length) save(changes, { label: `Paste into ${colName(rg.c0)}${rg.r0}` })
  }

  useEffect(() => {
    const onPaste = (e) => {
      if (document.activeElement !== gridRef.current || editing) return
      e.preventDefault()
      pasteText(e.clipboardData.getData('text/plain'))
    }
    document.addEventListener('paste', onPaste)
    return () => document.removeEventListener('paste', onPaste)
  })

  const doUndo = async () => {
    const last = undo[undo.length - 1]
    if (!last) return
    const res = await save(last.cells.map((x) => ({ r: x.r, c: x.c, input: x.before ?? '', old: editOf(x.r, x.c) })), { record: false })
    if (res) {
      setUndo((u) => u.slice(0, -1))
      setRedo((rd) => [...rd.slice(-49), last])
      const f = last.cells[0]
      jumpTo(f.r, f.c)
      toast.info('Undone', last.label, { duration: 1800 })
    }
  }
  const doRedo = async () => {
    const last = redo[redo.length - 1]
    if (!last) return
    const res = await save(last.cells.map((x) => ({ r: x.r, c: x.c, input: x.input ?? '', old: editOf(x.r, x.c) })), { record: false })
    if (res) {
      setRedo((rd) => rd.slice(0, -1))
      setUndo((u) => [...u.slice(-49), last])
      const f = last.cells[0]
      jumpTo(f.r, f.c)
      toast.info('Redone', last.label, { duration: 1800 })
    }
  }

  const deleteRows = async () => {
    const { r0, r1 } = confirmDel
    setConfirmDel(null)
    const rows = []
    for (let r = r0; r <= r1; r += 1) if (!isHidden(r)) rows.push(r)
    try {
      const res = await api.sheetDeleteRows(code, meta.sheet, rows)
      toast.success(`${res.deleted} row${res.deleted === 1 ? '' : 's'} deleted`, 'Rows below moved up. Recorded in History.')
      setMeta((m) => ({ ...m, max_row: res.max_row, last_data_row: res.last_data_row }))
      setUndo([])
      data.current = new Map()
      reloadAll()
      setSel({ ar: r0, ac: 0, r: r0, c: 0 })
      if (Object.keys(filters).length) applyFilters(filters)   // row numbers moved: re-apply the filter
      pingSession()
    } catch (e) { toast.error('Rows not deleted', e.message) }
  }

  const askDelete = () => {
    const rg = rangeOf(sel)
    if (!rg) return
    let count = 0
    for (let r = rg.r0; r <= rg.r1; r += 1) if (!isHidden(r)) count += 1
    if (count > 500) { toast.warning('Too many rows', 'Delete at most 500 rows at a time.'); return }
    const preview = []
    for (let r = rg.r0; r <= rg.r1 && preview.length < 5; r += 1) {
      if (isHidden(r)) continue
      const cells = data.current.get(r) || {}
      preview.push({ r, text: Object.keys(cells).sort((a, b) => colIndex(a) - colIndex(b)).slice(0, 8).map((k) => cells[k][0]).filter(Boolean).join(' · ') })
    }
    setConfirmDel({ r0: rg.r0, r1: rg.r1, preview, count })
  }

  /* ---------------- find */
  // search as you type (debounced); the typing focus stays in the find box, the grid follows the first match
  const runFind = async (q = findQ) => {
    clearTimeout(findTimer.current)
    const qq = q.trim()
    const seq = ++findSeq.current
    if (!qq) { setMatches(null); setMatchesQ(''); return }
    try {
      const r = await api.sheetFind(code, qq, meta.sheet)
      if (seq !== findSeq.current) return              // a newer search was started meanwhile
      setMatches(r.matches)
      setMatchesQ(qq)
      setMIdx(0)
      if (r.matches.length) jumpTo(r.matches[0].row, colIndex(r.matches[0].col), meta, false)
    } catch (e) { if (seq === findSeq.current) toast.error('Find failed', e.message) }
  }
  const onFindInput = (v) => {
    setFindQ(v)
    clearTimeout(findTimer.current)
    findTimer.current = setTimeout(() => runFind(v), 220)
  }
  useEffect(() => () => clearTimeout(findTimer.current), [])
  const stepMatch = (d) => {
    if (!matches?.length) return
    const i = (mIdx + d + matches.length) % matches.length
    setMIdx(i)
    jumpTo(matches[i].row, colIndex(matches[i].col), meta, false)
  }

  // Ctrl+H: replace in the cell contents (formula text included, like Excel's default "Look in: Formulas")
  const replaceIn = (text) => {
    const q = findQ.trim()
    if (!q) return null
    const rx = new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi')
    return rx.test(text) ? text.replace(rx, replaceQ) : null
  }
  const replaceOne = async () => {
    if (!matches?.length || matchesQ !== findQ.trim()) { await runFind(); return }
    const m = matches[mIdx]
    await ensureRows(m.row, m.row)
    const c = colIndex(m.col)
    const old = editOf(m.row, c)
    const nv = replaceIn(old)
    if (nv === null) { stepMatch(1); return }
    await save([{ r: m.row, c, input: nv, old }], { label: `Replace in ${m.ref}` })
    runFind()
  }
  const replaceAll = async () => {
    const q = findQ.trim()
    if (!q) return
    const r = await api.sheetFind(code, q, meta.sheet)
    if (!r.matches.length) { toast.info('Replace', `Nothing matches “${q}”.`); return }
    const rows = r.matches.map((m) => m.row)
    await ensureRows(Math.min(...rows), Math.max(...rows))
    const changes = []
    for (const m of r.matches) {
      const c = colIndex(m.col)
      const old = editOf(m.row, c)
      const nv = replaceIn(old)
      if (nv !== null && nv !== old) changes.push({ r: m.row, c, input: nv, old })
    }
    if (!changes.length) { toast.info('Replace', 'The matches are calculated values — nothing to replace in the cell contents.'); return }
    const res = await save(changes, { label: `Replace “${q}” → “${replaceQ}”` })
    if (res) toast.success(`Made ${changes.length} replacement${changes.length === 1 ? '' : 's'}`, r.matches.length >= 300 ? 'Up to 300 at a time — press Replace All again for more.' : 'Ctrl+Z undoes it.')
    runFind()
  }
  const openFind = (withReplace) => {
    setFindOpen(true)
    setReplaceOpen(!!withReplace)
    setTimeout(() => findRef.current?.select(), 0)
  }

  /* ---------------- keyboard */
  const cellRect = (r, c) => gridRef.current?.querySelector(`[data-r="${r}"][data-c="${c}"]`)?.getBoundingClientRect()
  const openDropDown = () => {                                // Alt+↓
    const { r, c } = cur
    const rect = cellRect(r, c)
    if (!rect) return
    if (filterMode && r === filterRow && filterSpan && c >= filterSpan[0] && c <= filterSpan[1]) setFilterMenu({ c, rect })
    else if (r > (headRow || 0)) setPick({ c, r, rect })
  }
  // every key here is a real Microsoft Excel shortcut
  const onKey = (e) => {
    if (editing || !meta || !sel) return
    const ctrl = e.ctrlKey || e.metaKey
    const k = e.key
    const lk = k.length === 1 ? k.toLowerCase() : k
    const stop = () => e.preventDefault()
    const arrows = { ArrowDown: 'down', ArrowUp: 'up', ArrowLeft: 'left', ArrowRight: 'right' }
    const rg = rangeOf(sel)
    // ---- Ctrl combinations
    if (ctrl && !e.altKey) {
      if (arrows[k]) { stop(); jumpEdge(arrows[k], e.shiftKey); return }
      if (k === 'Home') { stop(); select(Math.min(meta.grid_rows, (g.fr || 0) + 1), Math.max(firstCol(), g.fc || 0), e.shiftKey); return }
      if (k === 'End') { stop(); select(meta.last_data_row || 1, Math.max(0, (meta.max_col || 1) - 1), e.shiftKey); return }
      if (k === ' ' && e.shiftKey) { stop(); selectAll(); return }
      if (k === ' ') { stop(); setSel({ ar: 1, ac: rg.c0, r: Math.max(1, meta.last_data_row || 1), c: rg.c1, cols: true, act: cur }); return }
      if (lk === 'a') { stop(); selectAll(); return }
      if (lk === 'c') { stop(); copySel(false); return }
      if (lk === 'x') { stop(); copySel(true); return }
      if (lk === 'z') { stop(); doUndo(); return }
      if (lk === 'y') { stop(); doRedo(); return }
      if (lk === 'd') { stop(); fillDir('down'); return }
      if (lk === 'r') { stop(); fillDir('right'); return }
      if (lk === 'f' && !e.shiftKey) { stop(); openFind(false); return }
      if (lk === 'h') { stop(); openFind(true); return }
      if (lk === 'g') { stop(); goToBox(); return }
      if (k === 'Backspace') { stop(); scrollTo(cur.r, cur.c); return }
      if (k === ';' || k === ':') { stop(); setEditing({ r: cur.r, c: cur.c, value: e.shiftKey || k === ':' ? new Date().toTimeString().slice(0, 5) : todayText(), original: editOf(cur.r, cur.c), origin: 'type' }); return }
      if (k === "'" || k === '"') {                          // Ctrl+' formula above · Ctrl+Shift+' value above
        stop()
        let up = cur.r - 1
        while (up > 1 && isHidden(up)) up -= 1
        const x = up >= 1 ? cellAt(up, cur.c) : null
        const v = e.shiftKey || k === '"' ? (x?.[0] ?? '') : (x?.[1] ?? '')
        setEditing({ r: cur.r, c: cur.c, value: v, original: editOf(cur.r, cur.c), origin: 'cell' })
        return
      }
      if (k === '-' || k === '_') { stop(); askDelete(); return }
      if (k === '`' || k === '~') { stop(); setShowFormulas((v) => !v); return }
      return
    }
    // ---- Alt combinations
    if (e.altKey && !ctrl) {
      if (k === 'ArrowDown') { stop(); openDropDown(); return }
      if (k === '=') { stop(); autoSum(); return }
      if (k === 'PageDown' || k === 'PageUp') {
        stop()
        const vis = Math.max(1, g.colAt((scrollRef.current?.scrollLeft || 0) + (scrollRef.current?.clientWidth || 600)) - g.colAt(scrollRef.current?.scrollLeft || 0) - 1)
        move(k === 'PageDown' ? 'right' : 'left', e.shiftKey, vis)
        return
      }
      return
    }
    // ---- plain keys
    if (arrows[k]) { stop(); move(arrows[k], e.shiftKey); return }
    if (k === 'PageDown' || k === 'PageUp') { stop(); move(k === 'PageDown' ? 'down' : 'up', e.shiftKey, Math.max(5, Math.floor((scrollRef.current?.clientHeight || 400) / 22) - 3)); return }
    if (k === 'Home') { stop(); select(e.shiftKey ? sel.r : cur.r, firstCol(), e.shiftKey); return }
    if (k === 'Enter') { stop(); advance(e.shiftKey ? 'up' : 'down'); return }
    if (k === 'Tab') { stop(); advance(e.shiftKey ? 'left' : 'right'); return }
    if (k === ' ' && e.shiftKey) { stop(); setSel({ ar: rg.r0, ac: 0, r: rg.r1, c: g.ncols - 1, rows: true, act: cur }); return }
    if (k === 'Backspace' && e.shiftKey) { stop(); setSel({ ar: cur.r, ac: cur.c, r: cur.r, c: cur.c }); return }
    if (k === 'Delete') { stop(); clearRange(); return }
    if (k === 'Backspace') { stop(); setEditing({ r: cur.r, c: cur.c, value: '', original: editOf(cur.r, cur.c), origin: 'type' }); return }
    if (k === 'F2') { stop(); const v = editOf(cur.r, cur.c); setEditing({ r: cur.r, c: cur.c, value: v, original: v, origin: 'cell' }); return }
    if (k === 'F4' && e.shiftKey) { stop(); if (matches?.length && matchesQ === findQ.trim()) stepMatch(1); else openFind(false); return }
    if (k === 'F5') { stop(); goToBox(); return }
    if (k === 'F9') { stop(); data.current = new Map(); reloadAll(); toast.info('Calculated', 'Values reloaded from the workbook.', { duration: 1500 }); return }
    if ((k === 'F10' && e.shiftKey) || k === 'ContextMenu') { stop(); const rect = cellRect(cur.r, cur.c); if (rect) setMenu({ x: rect.left + 8, y: rect.bottom }); return }
    if (k === 'Escape') { setMenu(null); if (clipRange) { stop(); clipRef.current = null; setClipRange(null) } return }
    if (k.length === 1) {                                     // typing replaces the active cell (Enter mode); the selection stays
      stop()
      setEditing({ r: cur.r, c: cur.c, value: k, original: editOf(cur.r, cur.c), origin: 'type' })
    }
  }
  const selectAll = () => {                                   // Ctrl+A: the used range first, then the whole sheet
    const used = { ar: 1, ac: 0, r: Math.max(1, meta.last_data_row || 1), c: Math.max(0, (meta.max_col || 1) - 1) }
    const rg = rangeOf(sel)
    const isUsed = rg && rg.r0 === 1 && rg.c0 === 0 && rg.r1 === used.r && rg.c1 === used.c
    setSel(isUsed ? { ar: 1, ac: 0, r: meta.grid_rows, c: meta.ncols - 1, act: cur } : { ...used, act: cur })
  }
  const goToBox = () => { nameRef.current?.focus() }

  /* ---------------- full screen, workbook / sheet switching, shortcuts */
  const visibleSheets = (meta?.sheets || []).filter((s) => !s.hidden)
  const openBook = (target, sheetName = null) => {
    if (!target || target === code) return
    if (saving > 0) { toast.info('Saving…', 'One moment — the last change is still being saved.'); return }
    const q = new URLSearchParams()
    const want = sheetName || LAST_SHEET.get(`${tabKey}|${target}`)        // back to the sheet last used there
    if (want) q.set('sheet', want)
    if (full) q.set('full', '1')
    const qs = q.toString()
    nav(`/sheets/${encodeURIComponent(target)}${qs ? `?${qs}` : ''}`)
  }
  const openSwitcher = () => {
    setSwitcher(true)
    api.sheets().then((r) => setBooks(r.workbooks)).catch(() => {})       // fresh sheet lists
  }
  const pickFromSwitcher = (c, name) => {
    setSwitcher(false)
    if (c !== code) { openBook(c, name); return }
    if (name && name !== sheet) openSheet(name)
    else requestAnimationFrame(() => gridRef.current?.focus({ preventScroll: true }))
  }
  const openSheet = (name) => {
    const p = new URLSearchParams(params)
    p.set('sheet', name)
    p.delete('cell')
    setParams(p, { replace: true })
  }
  const stepSheet = (d) => {
    if (visibleSheets.length < 2) return
    const i = visibleSheets.findIndex((s) => s.name === sheet)
    openSheet(visibleSheets[(i + d + visibleSheets.length) % visibleSheets.length].name)
  }
  const setFull = (on) => {
    const p = new URLSearchParams(params)
    if (on) p.set('full', '1')
    else p.delete('full')
    setParams(p, { replace: true })
    try {
      // in full screen the browser hands Excel's Ctrl+PgDn / PgUp / Ctrl+Tab to the page (Keyboard Lock; Esc still exits)
      if (on && !document.fullscreenElement) document.documentElement.requestFullscreen?.().then(() => navigator.keyboard?.lock?.(['PageUp', 'PageDown', 'Tab', 'F6']).catch(() => {})).catch(() => {})
      if (!on && document.fullscreenElement) { navigator.keyboard?.unlock?.(); document.exitFullscreen?.().catch(() => {}) }
    } catch { /* not allowed (embedded preview) — the in-page full screen still works */ }
    setTimeout(() => { if (sel) jumpTo(sel.r, sel.c) }, 80)
  }
  // Ctrl+Shift+L: AutoFilter on the sheet's heading row. Like Excel, a selection inside one row makes that row the
  // heading; otherwise the detected heading of the sheet (or the active row when the sheet has none) is used.
  const toggleFilterMode = () => {
    if (filterMode) { clearFilters(); setFilterMode(false); setFilterRow(null); setFilterMenu(null); return }
    const rg = rangeOf(sel)
    const oneRow = rg && rg.r0 === rg.r1 && rg.c1 > rg.c0 && !sel.rows
    const row = oneRow ? rg.r0 : (meta?.filter_row || meta?.header_row || cur?.r || 1)
    setFilterRow(row)
    setFilterMode(true)
    loadChunk(Math.floor((row - 1) / CHUNK))
    if (!oneRow && !meta?.filter_row && !meta?.header_row) toast.info('Filter on row ' + row, 'This sheet has no clear heading row — select the heading cells and press Ctrl+Shift+L to use another row.')
    requestAnimationFrame(() => scrollIntoView(scrollRef.current, meta, gRef.current, row, cur?.c || 0))
  }
  // browser full screen ended with Esc → leave the in-page full screen too
  useEffect(() => {
    const h = () => { if (!document.fullscreenElement && full) setFull(false) }
    document.addEventListener('fullscreenchange', h)
    return () => document.removeEventListener('fullscreenchange', h)
  })
  // page-wide Excel keys (also when the focus is on the toolbar); grid keys are handled in onKey above
  useEffect(() => {
    const h = (e) => {
      if (e.defaultPrevented || !tabOn.current) return     // another app tab is in front
      const ctrl = e.ctrlKey || e.metaKey
      const k = e.key
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '') || editing
      const overlay = menu || filterMenu || pick || helpOpen || confirmDel || conflict || switcher
      if (ctrl && e.shiftKey && k === 'F1') { e.preventDefault(); setFull(!full); return }
      if (k === 'F1' && !ctrl) { e.preventDefault(); setHelpOpen((o) => !o); return }
      if (ctrl && !e.shiftKey && k.toLowerCase() === 's') { e.preventDefault(); toast.success('Saved', saving > 0 ? 'Saving the last change…' : 'Every change is saved to the session copy automatically.', { duration: 1600 }); return }
      if (ctrl && !e.altKey && (k === 'PageDown' || k === 'PageUp') && !e.shiftKey) { e.preventDefault(); stepSheet(k === 'PageDown' ? 1 : -1); return }
      if (ctrl && (k === 'Tab' || k === 'F6')) { e.preventDefault(); if (!switcher) openSwitcher(); return }   // workbook / sheet switcher
      if (typing || overlay) {
        if (k === 'Escape' && full && !typing && !overlay && !findOpen) setFull(false)
        return
      }
      if (ctrl && e.shiftKey && !e.altKey && k.toLowerCase() === 'l') { e.preventDefault(); toggleFilterMode(); return }
      if (ctrl && e.altKey && k.toLowerCase() === 'l') { e.preventDefault(); if (Object.keys(filters).length) applyFilters(filters); return }
      if (k === 'Escape' && full && !findOpen) { setFull(false) }
    }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  })

  const onContext = (e, h) => setMenu({ x: e.clientX, y: e.clientY, rows: !!h.row || sel?.rows })

  useEffect(() => {
    if (!menu) return undefined
    const close = () => setMenu(null)
    window.addEventListener('mousedown', close)
    window.addEventListener('scroll', close, true)
    return () => { window.removeEventListener('mousedown', close); window.removeEventListener('scroll', close, true) }
  }, [menu])

  // warn before leaving with a save in flight
  useEffect(() => {
    const h = (e) => { if (saving > 0) { e.preventDefault(); e.returnValue = '' } }
    window.addEventListener('beforeunload', h)
    return () => window.removeEventListener('beforeunload', h)
  }, [saving])

  viewRef.current = meta ? { sel, filterMode, filterRow, filters, visible, findOpen, replaceOpen, findQ, replaceQ, matches, matchesQ, mIdx, undo, redo } : null

  /* ---------------- derived */
  const active = cur ? cellAt(cur.r, cur.c) : null
  const barValue = editing ? editing.value : (active?.[1] ?? '')
  const rg = rangeOf(sel)
  const stats = useMemo(() => {
    if (!rg || (rg.r0 === rg.r1 && rg.c0 === rg.c1)) return null
    let sum = 0
    let count = 0
    let nums = 0
    const cap = Math.min(rg.r1, rg.r0 + 5000)
    for (let r = rg.r0; r <= cap; r += 1) {
      const row = data.current.get(r)
      if (!row || isHidden(r)) continue
      for (let c = rg.c0; c <= rg.c1; c += 1) {
        const x = row[colName(c)]
        if (!x || x[0] === '') continue
        count += 1
        if (x[4]) { const v = parseFloat(String(x[0]).replace(/,/g, '')); if (!Number.isNaN(v)) { sum += v; nums += 1 } }
      }
    }
    return { sum, count, nums }
  }, [rg?.r0, rg?.r1, rg?.c0, rg?.c1, tick, hidden]) // eslint-disable-line react-hooks/exhaustive-deps
  const book = books.find((b) => b.code === code)
  const headerOf = (c) => (headRow ? data.current.get(headRow)?.[colName(c)]?.[0] : undefined)

  if (err) {
    return <EmptyState icon={AlertTriangle} title="Workbook could not be opened" message={err} action={<Button as={Link} to="/sheets" variant="secondary"><ArrowLeft size={15} /> All workbooks</Button>} />
  }

  const shell = (
    <div className={clsx('flex flex-col overflow-hidden bg-white', full
      ? 'fixed inset-0 z-[55]'
      : 'h-[calc(100dvh-64px-12px-96px)] min-h-[420px] rounded-xl border border-slate-200 shadow-sm')}>
      {/* toolbar */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-slate-200 bg-slate-50/80 px-2 py-1.5">
        {full
          ? <button onClick={() => setFull(false)} className="rounded-md p-1.5 text-slate-500 hover:bg-white hover:text-slate-800" title="Exit full screen (Esc)"><Minimize2 size={16} /></button>
          : <Link to="/sheets" className="rounded-md p-1.5 text-slate-500 hover:bg-white hover:text-slate-800" title="All workbooks"><ArrowLeft size={16} /></Link>}
        <div className="relative">
          <button onClick={openSwitcher} title="Switch workbook / sheet (Ctrl+F6)" data-testid="book-button" className="flex h-8 max-w-[340px] items-center gap-2 rounded-lg bg-white px-2.5 text-sm font-semibold text-slate-800 shadow-sm ring-1 ring-slate-200 hover:bg-slate-50">
            <FileSpreadsheet size={15} className="shrink-0 text-emerald-600" />
            <span className="truncate">{book?.file || meta?.file || code}</span>
            <ChevronDown size={14} className="shrink-0 text-slate-400" />
          </button>
        </div>
        <div className="mx-1 h-5 w-px bg-slate-200" />
        <Button size="sm" variant="ghost" onClick={doUndo} disabled={!undo.length || saving > 0} title={undo.length ? `Undo: ${undo[undo.length - 1].label} (Ctrl+Z)` : 'Nothing to undo'}><Undo2 size={14} /> <span className="max-md:hidden">Undo</span></Button>
        <Button size="sm" variant="ghost" onClick={doRedo} disabled={!redo.length || saving > 0} title={redo.length ? `Redo: ${redo[redo.length - 1].label} (Ctrl+Y)` : 'Nothing to redo'}><Undo2 size={14} className="-scale-x-100" /></Button>
        <Button size="sm" variant="ghost" onClick={() => copySel(false)} title="Copy (Ctrl+C)"><Copy size={14} /> <span className="max-xl:hidden">Copy</span></Button>
        <Button size="sm" variant="ghost" onClick={clearRange} title="Clear contents (Delete)"><Eraser size={14} /> <span className="max-xl:hidden">Clear</span></Button>
        <Button size="sm" variant="danger" onClick={askDelete} title="Delete the selected rows"><Trash2 size={14} /> <span className="max-md:hidden">Delete rows</span></Button>
        <div className="mx-1 h-5 w-px bg-slate-200" />
        <Button size="sm" variant={findOpen ? 'secondary' : 'ghost'} onClick={() => { if (findOpen) setFindOpen(false); else openFind(false) }} title="Find (Ctrl+F) · Replace (Ctrl+H)"><Search size={14} /> <span className="max-md:hidden">Find</span></Button>
        <Button size="sm" variant={filterMode ? 'secondary' : 'ghost'} onClick={toggleFilterMode} aria-pressed={filterMode}
          className={filterMode ? 'text-brand-800 ring-brand-300' : ''} title={filterMode ? `Filter on row ${filterRow} — click to remove (Ctrl+Shift+L)` : 'Filter: drop-downs on the heading row (Ctrl+Shift+L, then Alt+↓ on a heading)'}><Filter size={14} /> <span className="max-md:hidden">Filter</span></Button>
        <Button size="sm" variant={historyOpen ? 'secondary' : 'ghost'} onClick={() => setHistoryOpen((o) => !o)}><HistoryIcon size={14} /> <span className="max-md:hidden">Changes</span></Button>
        <Button size="sm" variant="ghost" onClick={() => { data.current = new Map(); reloadAll() }} title="Reload from the session copy"><RefreshCw size={14} /></Button>
        <div className="ml-auto flex items-center gap-2">
          <span className="flex items-center gap-1.5 text-[11.5px] whitespace-nowrap text-slate-500 max-sm:hidden">
            {saving > 0 ? <><Loader2 size={13} className="animate-spin text-brand-600" /> Saving…</> : savedAt ? <><Check size={13} className="text-emerald-600" /> Saved {savedAt.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}</> : <span className="max-2xl:hidden">Changes save automatically</span>}
          </span>
          <Button size="sm" variant="secondary" as="a" href={api.sheetDownloadUrl(code)}><Download size={14} /> <span className="max-sm:hidden">Download</span></Button>
          {showFormulas && <button onClick={() => setShowFormulas(false)} className="rounded-md bg-amber-50 px-2 py-1 text-[11px] font-medium text-amber-800 ring-1 ring-amber-200" title="Ctrl+` to switch back">Showing formulas</button>}
          <Button size="sm" variant="ghost" onClick={() => setHelpOpen(true)} title="Keyboard shortcuts — the same as Excel (F1)"><Keyboard size={14} /></Button>
          <Button size="sm" variant={full ? 'secondary' : 'primary'} onClick={() => setFull(!full)} title={full ? 'Exit full screen (Esc)' : 'Full screen (Ctrl+Shift+F1)'}>
            {full ? <Minimize2 size={14} /> : <Maximize2 size={14} />} <span className="max-lg:hidden">{full ? 'Exit full screen' : 'Full screen'}</span>
          </Button>
        </div>
      </div>

      {/* find bar */}
      {findOpen && (
        <div className="flex items-center gap-2 border-b border-slate-200 bg-amber-50/50 px-2 py-1.5">
          <Search size={14} className="text-slate-400" />
          <input ref={findRef} value={findQ} onChange={(e) => onFindInput(e.target.value)} placeholder={`Find in ${meta?.sheet?.trim() || 'sheet'} — coil no., grade, remark…`}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); if (matches && findQ.trim() && matchesQ === findQ.trim()) stepMatch(e.shiftKey ? -1 : 1); else runFind() } if (e.key === 'Escape') { setFindOpen(false); setReplaceOpen(false); gridRef.current?.focus() } if (e.key === 'F4' && e.shiftKey) { e.preventDefault(); stepMatch(1) } }}
            className="h-7 w-72 max-w-full rounded-md border border-slate-200 bg-white px-2 text-sm outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-100" />
          <Button size="sm" variant="secondary" onClick={() => runFind()}>Find all</Button>
          {matches && <span className="text-xs text-slate-600">{matches.length ? `${mIdx + 1} of ${matches.length}${matches.length >= 500 ? '+' : ''}` : 'No matches'}</span>}
          <button onClick={() => stepMatch(-1)} disabled={!matches?.length} className="rounded p-1 text-slate-500 hover:bg-white disabled:opacity-30"><ChevronLeft size={15} /></button>
          <button onClick={() => stepMatch(1)} disabled={!matches?.length} className="rounded p-1 text-slate-500 hover:bg-white disabled:opacity-30"><ChevronRight size={15} /></button>
          <button onClick={() => setReplaceOpen((o) => !o)} className="text-xs text-brand-700 hover:underline">{replaceOpen ? 'Hide replace' : 'Replace… (Ctrl+H)'}</button>
          <button onClick={() => { setFindOpen(false); setReplaceOpen(false); setMatches(null); setMatchesQ(''); clearTimeout(findTimer.current); gridRef.current?.focus() }} className="ml-auto rounded p-1 text-slate-400 hover:bg-white"><X size={15} /></button>
        </div>
      )}
      {findOpen && replaceOpen && (
        <div className="flex items-center gap-2 border-b border-slate-200 bg-amber-50/50 px-2 py-1.5">
          <span className="w-[14px]" />
          <input value={replaceQ} onChange={(e) => setReplaceQ(e.target.value)} placeholder="Replace with…"
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); replaceOne() } if (e.key === 'Escape') { setFindOpen(false); setReplaceOpen(false); gridRef.current?.focus() } }}
            className="h-7 w-72 max-w-full rounded-md border border-slate-200 bg-white px-2 text-sm outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-100" />
          <Button size="sm" variant="secondary" onClick={replaceOne} disabled={!findQ.trim()}>Replace</Button>
          <Button size="sm" variant="secondary" onClick={replaceAll} disabled={!findQ.trim()}>Replace All</Button>
          <span className="text-[11px] text-slate-500">Not case-sensitive · replaces inside the cell contents (formulas too) · Ctrl+Z undoes</span>
        </div>
      )}

      {/* formula bar */}
      <div className="flex items-center gap-0 border-b border-slate-200">
        <input ref={nameRef} value={nameBox ?? refText(sel)} onChange={(e) => setNameBox(e.target.value)} onFocus={(e) => { setNameBox(refText(sel)); setTimeout(() => e.target.select(), 0) }}
          onBlur={() => setNameBox(null)}
          onKeyDown={(e) => { if (e.key === 'Enter') { const t = parseRef(nameBox || ''); if (t && meta && t.c < meta.ncols) { setNameBox(null); jumpTo(Math.min(t.r, meta.grid_rows), t.c) } else toast.warning('Not a cell', 'Type a reference like F120') } if (e.key === 'Escape') { setNameBox(null); gridRef.current?.focus() } }}
          title="Go To (Ctrl+G / F5) — type e.g. F250 and press Enter"
          className="h-8 w-24 shrink-0 border-r border-slate-200 bg-white px-2 text-center font-mono text-xs text-slate-700 outline-none focus:bg-brand-50" />
        <span className="px-2 font-serif text-sm text-slate-400 italic select-none">fx</span>
        <input ref={barRef} value={barValue} spellCheck={false}
          placeholder={cur && headerOf(cur.c) ? `${headerOf(cur.c)}` : ''}
          onFocus={() => { if (!editing && cur) setEditing({ r: cur.r, c: cur.c, value: active?.[1] ?? '', original: active?.[1] ?? '', origin: 'bar', caretEnd: false }) }}
          onChange={(e) => setEditing((ed) => (ed ? { ...ed, value: e.target.value } : { r: cur.r, c: cur.c, value: e.target.value, original: active?.[1] ?? '', origin: 'bar' }))}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); commit(barValue, { fill: true }) } else if (e.key === 'Enter') { e.preventDefault(); commit(barValue, { move: e.shiftKey ? 'up' : 'down', within: true }) }
            if (e.key === 'Tab') { e.preventDefault(); commit(barValue, { move: e.shiftKey ? 'left' : 'right', within: true }) }
            if (e.key === 'Escape') { e.preventDefault(); setEditing(null); gridRef.current?.focus() }
            if (e.key === 'F4') {
              e.preventDefault()
              const el = e.currentTarget
              const res = cycleAbs(el.value, el.selectionStart ?? el.value.length)
              if (res) { setEditing((ed) => (ed ? { ...ed, value: res.value } : ed)); requestAnimationFrame(() => { try { el.setSelectionRange(res.caret, res.caret) } catch { /* gone */ } }) }
            }
          }}
          onBlur={() => { if (editing?.origin === 'bar') commit(editing.value, { stay: true }) }}
          className="h-8 min-w-0 flex-1 bg-white px-2 font-mono text-[12.5px] text-slate-800 outline-none" />
        {cur && headerOf(cur.c) && <span className="max-w-[220px] shrink-0 truncate border-l border-slate-200 px-2 text-[11px] text-slate-500 max-md:hidden" title="Column heading">{headerOf(cur.c)}</span>}
      </div>

      {/* grid + history drawer */}
      <div className="relative flex min-h-0 flex-1">
        <div className="relative min-w-0 flex-1">
          {!meta ? <div className="flex h-full items-center justify-center"><Spinner label="Opening workbook…" /></div> : (
            <Grid meta={meta} data={data.current} tick={tick} sel={sel} setSel={setSel} editing={editing?.origin === 'bar' ? null : editing}
              setEditing={setEditing} onCommit={commit} onNeedRows={onNeedRows} onKey={onKey} onContext={onContext} gridRef={gridRef} scrollRef={scrollRef}
              hidden={hidden} filterRow={filterMode ? filterRow : null} filterSpan={filterSpan} filteredCols={filteredCols}
              onFilterOpen={(c, rect) => setFilterMenu({ c, rect })} clip={clipRange} showFormulas={showFormulas} />
          )}
        </div>
        {historyOpen && <HistoryDrawer code={code} sheet={meta?.sheet} tick={savedAt} onClose={() => setHistoryOpen(false)} onJump={(ref) => { const t = parseRef(ref); if (t) jumpTo(t.r, t.c) }} />}
      </div>

      {/* sheet tabs + status */}
      <div className="flex items-center gap-1 border-t border-slate-200 bg-slate-50 px-1.5 py-1">
        <div className="no-scrollbar flex min-w-0 flex-1 items-center gap-0.5 overflow-x-auto">
          {(meta?.sheets || book?.sheets || []).filter((s) => !s.hidden).map((s) => (
            <button key={s.name} onClick={() => openSheet(s.name)}
              className={clsx('flex shrink-0 items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition',
                s.name === sheet ? 'bg-white text-emerald-700 shadow-sm ring-1 ring-slate-200' : 'text-slate-500 hover:bg-white/70 hover:text-slate-800')}>
              <SheetIcon size={12} /> {s.name.trim()}
            </button>
          ))}
        </div>
        <div className="flex shrink-0 items-center gap-3 px-2 text-[11px] text-slate-500 tabular-nums">
          {visible && (
            <span className="flex items-center gap-1.5 rounded-md bg-brand-50 px-2 py-0.5 font-medium text-brand-800 ring-1 ring-brand-100">
              <Filter size={11} /> {visible.shown.toLocaleString('en-IN')} of {visible.total.toLocaleString('en-IN')} rows
              <button onClick={() => applyFilters(filters)} className="ml-1 text-brand-600 hover:underline" title="Re-apply the filter after editing">Reapply</button>
              <button onClick={clearFilters} className="rounded p-0.5 text-brand-600 hover:bg-brand-100" title="Clear all filters"><FilterX size={12} /></button>
            </span>
          )}
          {stats && stats.nums > 0 && <span>Sum <b className="text-slate-700">{stats.sum.toLocaleString('en-IN', { maximumFractionDigits: 3 })}</b></span>}
          {stats && <span className="max-sm:hidden">Count <b className="text-slate-700">{stats.count}</b></span>}
          {meta && <span className="max-md:hidden">{meta.last_data_row} rows</span>}
          {meta?.rm_sheet && <span className="max-lg:hidden text-emerald-700" title="Edits to this RM sheet also update the RM register">RM register linked</span>}
          {full && <LiveClock className="border-l border-slate-200 pl-3 font-semibold text-slate-700" />}
        </div>
      </div>
      {full && (
        <div className="no-scrollbar flex items-center gap-4 overflow-x-auto border-t border-slate-200 bg-brand-950 px-3 py-1 text-[11px] whitespace-nowrap text-brand-100/80">
          <span className="font-semibold text-white">Full screen</span>
          {SHORTCUTS.filter((s) => s.bar).map((s) => (
            <span key={s.label} className="flex items-center gap-1.5">{s.keys.map((k) => <kbd key={k} className="rounded bg-white/10 px-1.5 py-px font-sans text-[10.5px] text-white ring-1 ring-white/15">{k}</kbd>)}<span>{s.bar}</span></span>
          ))}
          <button onClick={() => setHelpOpen(true)} className="ml-auto text-sky-300 hover:text-white hover:underline">All shortcuts</button>
        </div>
      )}

      {/* context menu */}
      {menu && (
        <div className="animate-pop fixed z-[60] w-52 rounded-xl bg-white p-1 text-sm shadow-xl ring-1 ring-black/5" style={{ left: Math.min(menu.x, window.innerWidth - 220), top: Math.min(menu.y, window.innerHeight - 200), animationDuration: '.12s' }}
          onMouseDown={(e) => e.stopPropagation()}>
          <MenuItem icon={Copy} onClick={() => { setMenu(null); copySel(true) }} kbd="Ctrl+X">Cut</MenuItem>
          <MenuItem icon={Copy} onClick={() => { setMenu(null); copySel(false) }} kbd="Ctrl+C">Copy</MenuItem>
          <MenuItem icon={Clipboard} onClick={async () => { setMenu(null); try { pasteText(await navigator.clipboard.readText()) } catch { toast.info('Paste', 'Use Ctrl+V to paste.') } }} kbd="Ctrl+V">Paste</MenuItem>
          <MenuItem icon={Eraser} onClick={() => { setMenu(null); clearRange() }} kbd="Del">Clear contents</MenuItem>
          <div className="my-1 h-px bg-slate-100" />
          <MenuItem icon={Rows3} danger kbd="Ctrl+-" onClick={() => { setMenu(null); askDelete() }}>Delete row{rg && rg.r1 > rg.r0 ? `s ${rg.r0}–${rg.r1}` : ` ${rg?.r0}`}</MenuItem>
        </div>
      )}

      {/* delete rows */}
      <Modal open={!!confirmDel} onClose={() => setConfirmDel(null)} icon={Trash2} tone="red" title={confirmDel ? `Delete ${confirmDel.count} row${confirmDel.count > 1 ? 's' : ''}?` : ''}
        subtitle={confirmDel ? `Rows ${confirmDel.r0}${confirmDel.r1 > confirmDel.r0 ? `–${confirmDel.r1}` : ''} of ${meta?.sheet?.trim()} — rows below move up, like Excel’s “Delete row”.` : ''}
        footer={<><Button variant="ghost" onClick={() => setConfirmDel(null)}>Cancel</Button><Button variant="destructive" onClick={deleteRows}><Trash2 size={15} /> Delete</Button></>}>
        <div className="space-y-1">
          {confirmDel?.preview.map((p) => (
            <div key={p.r} className="flex gap-2 rounded-lg bg-slate-50 px-2.5 py-1.5 text-xs"><span className="w-10 shrink-0 font-mono text-slate-400">{p.r}</span><span className="truncate text-slate-700">{p.text || <i className="text-slate-400">empty</i>}</span></div>
          ))}
          {confirmDel && confirmDel.count > 5 && <div className="px-2.5 text-xs text-slate-500">… and {confirmDel.count - 5} more</div>}
          {confirmDel && hidden && <div className="px-2.5 pt-1 text-xs text-amber-700">Only the rows visible under the filter are deleted.</div>}
        </div>
        {meta?.rm_sheet && <p className="mt-3 text-xs text-slate-500">Coils removed here that have no RM movements are also removed from the RM register; the deletion is recorded in History.</p>}
      </Modal>

      {/* conflict */}
      <Modal open={!!conflict} onClose={() => setConflict(null)} icon={AlertTriangle} tone="amber" title="Someone changed these cells"
        subtitle="The values below changed after you loaded the sheet (another tab or an entry form)."
        footer={<>
          <Button variant="ghost" onClick={() => setConflict(null)}>Keep their values</Button>
          <Button onClick={() => { const c = conflict; setConflict(null); save(c.changes, { force: true }) }}>Save mine anyway</Button>
        </>}>
        <div className="overflow-hidden rounded-lg border border-slate-200 text-xs">
          <div className="grid grid-cols-[70px_1fr_1fr_1fr] bg-slate-50 px-2 py-1.5 font-semibold text-slate-500"><span>Cell</span><span>You saw</span><span>Now</span><span>Your value</span></div>
          {conflict?.conflicts.map((x) => (
            <div key={x.ref} className="grid grid-cols-[70px_1fr_1fr_1fr] gap-1 border-t border-slate-100 px-2 py-1.5">
              <span className="font-mono">{x.ref}</span><span className="truncate text-slate-500 line-through">{x.expected || '—'}</span>
              <span className="truncate font-medium text-amber-700">{x.current || '—'}</span>
              <span className="truncate text-brand-700">{conflict.changes.find((ch) => `${colName(ch.c)}${ch.r}` === x.ref)?.input || '—'}</span>
            </div>
          ))}
        </div>
      </Modal>

      {filterMenu && meta && (
        <FilterMenu code={code} sheet={meta.sheet} start={filterStart} col={colName(filterMenu.c)} heading={headerOf(filterMenu.c)} anchor={filterMenu.rect}
          filters={filters} onClose={() => { setFilterMenu(null); gridRef.current?.focus({ preventScroll: true }) }}
          onApply={(spec) => {
            const next = { ...filters }
            if (spec) next[colName(filterMenu.c)] = spec
            else delete next[colName(filterMenu.c)]
            setFilterMenu(null)
            applyFilters(next)
            gridRef.current?.focus({ preventScroll: true })
          }} />
      )}
      {pick && meta && (
        <PickList code={code} sheet={meta.sheet} start={filterStart} col={colName(pick.c)} anchor={pick.rect}
          onClose={() => { setPick(null); gridRef.current?.focus({ preventScroll: true }) }}
          onPick={(v) => {
            const { r, c } = pick
            setPick(null)
            gridRef.current?.focus({ preventScroll: true })
            const old = editOf(r, c)
            if (v !== old) save([{ r, c, input: v, old }], { label: `Pick ${colName(c)}${r}` })
          }} />
      )}
      <ShortcutHelp open={helpOpen} onClose={() => { setHelpOpen(false); gridRef.current?.focus({ preventScroll: true }) }} />
      <WorkbookSwitcher open={switcher} books={books} code={code} sheet={meta?.sheet} lastSheets={switcher ? lastSheetsOf(tabKey) : undefined}
        onClose={() => { setSwitcher(false); requestAnimationFrame(() => gridRef.current?.focus({ preventScroll: true })) }} onPick={pickFromSwitcher} />
    </div>
  )
  return full ? createPortal(shell, portalHost) : shell
}

function MenuItem({ icon: Icon, children, onClick, kbd, danger }) {
  return (
    <button onClick={onClick} className={clsx('flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left', danger ? 'text-red-600 hover:bg-red-50' : 'text-slate-700 hover:bg-slate-50')}>
      <Icon size={14} className={danger ? '' : 'text-slate-400'} /> <span className="flex-1">{children}</span>
      {kbd && <span className="text-[10.5px] text-slate-400">{kbd}</span>}
    </button>
  )
}

function HistoryDrawer({ code, sheet, tick, onClose, onJump }) {
  const [edits, setEdits] = useState(null)
  useEffect(() => { api.sheetHistory(code).then((r) => setEdits(r.edits)).catch(() => setEdits([])) }, [code, tick])
  return (
    <aside className="flex w-80 shrink-0 flex-col border-l border-slate-200 bg-white max-md:absolute max-md:inset-y-0 max-md:right-0 max-md:z-20 max-md:shadow-xl">
      <div className="flex items-center justify-between border-b border-slate-100 px-3 py-2">
        <div><div className="text-sm font-semibold text-slate-900">Changes</div><div className="text-[11px] text-slate-500">Edits to this workbook in your session</div></div>
        <button onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-slate-100"><X size={15} /></button>
      </div>
      <div className="flex-1 overflow-y-auto">
        {!edits ? <Spinner /> : !edits.length ? <div className="p-6 text-center text-xs text-slate-500">No edits yet.</div> : edits.map((e) => (
          <button key={e.id} onClick={() => e.sheet === sheet && onJump(e.cell)} className="block w-full border-b border-slate-50 px-3 py-2 text-left hover:bg-slate-50">
            <div className="flex items-center gap-2 text-[11px] text-slate-500">
              <span className="rounded bg-slate-100 px-1 font-mono text-slate-700">{e.cell}</span>
              {e.sheet !== sheet && <span className="truncate">{e.sheet.trim()}</span>}
              <span className="ml-auto shrink-0">{when(e.at)}</span>
            </div>
            <div className="mt-1 flex items-center gap-1.5 text-xs">
              <span className="max-w-[45%] truncate text-slate-400 line-through" title={e.old_value}>{e.old_value || 'empty'}</span>
              <span className="text-slate-300">→</span>
              <span className="truncate font-medium text-slate-800" title={e.new_value}>{e.new_value || 'empty'}</span>
            </div>
            <div className="mt-0.5 text-[10.5px] text-slate-400">by {e.username}</div>
          </button>
        ))}
      </div>
    </aside>
  )
}

export default function SheetEditor() {
  const { code } = useParams()
  return code ? <Editor key={code} code={code} /> : <WorkbookList />
}
