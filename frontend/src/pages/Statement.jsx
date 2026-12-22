import clsx from 'clsx'
import {
  Building2, Check, Columns3, Download, Factory, FileSpreadsheet, FileText, Filter, Loader2, PenLine, RotateCcw, Search, Stamp,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Modal } from '../components/rm/fields'
import { useToast } from '../components/Toast'
import { Button, Card, EmptyState, PageHeader, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { dmy, mt } from '../lib/format'

const SECTION_COLOR = { rm: '#1d4f88', wip: '#f59e0b', fg: '#10b981', scrap: '#64748b' }
const SECTION_HINT = {
  rm: 'Coils received and not yet processed',
  wip: 'Planned / under processing',
  fg: 'Processed packets ready for dispatch',
  scrap: 'Generated, dispatched and balance',
}
const fmt = (v, kind) => {
  if (v === null || v === undefined || v === '') return ''
  if (kind === 'mt') return mt(v)
  if (kind === 'date') return dmy(v)
  return String(v)
}
const longDay = (iso) => (iso ? new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString('en-GB', { day: '2-digit', month: 'long', year: 'numeric' }) : '')

function Field({ label, children }) {
  return (
    <label className="block">
      <span className="mb-1 block text-[11px] font-semibold tracking-wide text-slate-500 uppercase">{label}</span>
      {children}
    </label>
  )
}
const inputCls = 'h-9 w-full rounded-lg border border-slate-200 bg-white px-2.5 text-sm text-slate-800 outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-100'
const EMPTY_FILTERS = { grade: '', party: '', thick: '', width: '', q: '', fg_only: '', fg_exclude: '', fg_cond: '' }
const SECTION_SHORT = { rm: 'Raw material', wip: 'WIP', fg: 'Finished goods', scrap: 'Scrap' }
const COLS_KEY = 'nv.statement.columns'
const list = (s) => String(s || '').split(',').filter(Boolean)
// columns <-> 'rm:coil,grade|fg:coil,qty' (URL and download link)
const colsToText = (c) => Object.entries(c || {}).filter(([, v]) => v?.length).map(([k, v]) => `${k}:${v.join(',')}`).join('|')
const colsFromText = (s) => Object.fromEntries(String(s || '').split('|').map((p) => p.split(':')).filter(([k, v]) => k && v).map(([k, v]) => [k, v.split(',').filter(Boolean)]))
const savedColumns = () => { try { return JSON.parse(localStorage.getItem(COLS_KEY) || '{}') || {} } catch { return {} } }

const TAG_GROUPS = [['process', 'Process'], ['packing', 'Packing'], ['other', 'Other']]
function FgConditionFilter({ tags, only, exclude, cond, onChange }) {
  const state = (id) => (only.includes(id) ? 'only' : exclude.includes(id) ? 'exclude' : 'all')
  const set = (id, mode) => {
    const o = only.filter((x) => x !== id)
    const e = exclude.filter((x) => x !== id)
    if (mode === 'only') o.push(id)
    if (mode === 'exclude') e.push(id)
    onChange({ fg_only: o.join(','), fg_exclude: e.join(',') })
  }
  const active = only.length + exclude.length + (cond ? 1 : 0)
  return (
    <Card className="p-4">
      <div className="mb-1 flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-slate-500 uppercase"><Factory size={12} /> FG by processing condition</div>
        {active > 0 && <button onClick={() => onChange({ fg_only: '', fg_exclude: '', fg_cond: '' })} className="flex items-center gap-1 text-xs text-brand-700 hover:underline"><RotateCcw size={11} /> Reset</button>}
      </div>
      <p className="mb-3 text-[11px] leading-4 text-slate-500">From the PROCESS column of the FG sheet (or the processing file). <b>Only</b> keeps packets with that condition, <b>Exclude</b> leaves them out — e.g. exclude End cut.</p>
      <div className="space-y-3">
        {TAG_GROUPS.map(([g, label]) => {
          const items = tags.filter((x) => x.group === g)
          if (!items.length) return null
          return (
            <div key={g}>
              <div className="mb-1 text-[10.5px] font-semibold tracking-wide text-slate-400 uppercase">{label}</div>
              <div className="space-y-1">
                {items.map((x) => {
                  const st = state(x.id)
                  return (
                    <div key={x.id} className={clsx('flex items-center gap-2 rounded-lg px-2 py-1 transition', st === 'only' && 'bg-emerald-50', st === 'exclude' && 'bg-red-50')}>
                      <div className="min-w-0 flex-1">
                        <div className={clsx('truncate text-[13px] font-medium', st === 'exclude' ? 'text-red-800 line-through decoration-red-300' : 'text-slate-800')}>{x.label}</div>
                        <div className="text-[10.5px] text-slate-500 tabular-nums">{x.count} pkt · {mt(x.qty)} MT</div>
                      </div>
                      <div className="inline-flex shrink-0 rounded-md bg-slate-100 p-0.5 text-[10.5px] font-semibold" role="radiogroup" aria-label={x.label}>
                        {[['all', 'All'], ['only', 'Only'], ['exclude', 'Exclude']].map(([m, l]) => (
                          <button key={m} type="button" role="radio" aria-checked={st === m} onClick={() => set(x.id, m)}
                            className={clsx('rounded px-1.5 py-0.5 transition', st === m
                              ? (m === 'only' ? 'bg-emerald-600 text-white shadow-sm' : m === 'exclude' ? 'bg-red-600 text-white shadow-sm' : 'bg-white text-slate-800 shadow-sm')
                              : 'text-slate-500 hover:text-slate-800')}>{l}</button>
                        ))}
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          )
        })}
        <Field label="Condition contains">
          <input className={inputCls} value={cond} onChange={(e) => onChange({ fg_cond: e.target.value })} placeholder="e.g. ECOPLAST, SUNPACK" />
        </Field>
      </div>
    </Card>
  )
}

function ColumnChooser({ preview, columns, setColumns, fgGroups, setFgGroups }) {
  const blocks = preview ? preview.sections.map((k) => [k, preview.blocks[k]]).filter(([, b]) => b?.all_columns) : []
  if (!blocks.length) return null
  const shown = (k, b) => columns[k]?.length ? columns[k] : b.all_columns.map(([c]) => c)
  const toggle = (k, b, c) => {
    const cur = shown(k, b)
    let next = cur.includes(c) ? cur.filter((x) => x !== c) : b.all_columns.map(([x]) => x).filter((x) => x === c || cur.includes(x))
    if (!next.some((x) => x !== 'sr')) return
    if (next.length === b.all_columns.length) next = []
    setColumns((all) => ({ ...all, [k]: next }))
  }
  const custom = blocks.some(([k]) => columns[k]?.length) || !fgGroups
  return (
    <Card className="p-4">
      <div className="mb-1 flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-slate-500 uppercase"><Columns3 size={12} /> Columns</div>
        {custom && <button onClick={() => { setColumns({}); setFgGroups(true) }} className="flex items-center gap-1 text-xs text-brand-700 hover:underline"><RotateCcw size={11} /> All columns</button>}
      </div>
      <p className="mb-3 text-[11px] text-slate-500">Tap a column to include or leave it out. Your choice is remembered on this computer.</p>
      <div className="space-y-3">
        {blocks.map(([k, b]) => {
          const on = shown(k, b)
          return (
            <div key={k}>
              <div className="mb-1 flex items-center gap-1.5 text-[10.5px] font-semibold tracking-wide text-slate-400 uppercase">
                <span className="h-2 w-2 rounded-full" style={{ background: SECTION_COLOR[k] }} />{SECTION_SHORT[k]}
                <span className="font-normal normal-case">· {on.length}/{b.all_columns.length}</span>
              </div>
              <div className="flex flex-wrap gap-1">
                {b.all_columns.map(([c, label]) => {
                  const sel = on.includes(c)
                  return (
                    <button key={c} type="button" onClick={() => toggle(k, b, c)} aria-pressed={sel}
                      className={clsx('inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[11.5px] font-medium transition',
                        sel ? 'border-brand-200 bg-brand-50 text-brand-800 hover:bg-brand-100' : 'border-dashed border-slate-300 bg-white text-slate-400 hover:border-slate-400 hover:text-slate-600')}>
                      {sel && <Check size={11} />}{label}
                    </button>
                  )
                })}
              </div>
              {k === 'fg' && (
                <label className="mt-2 flex cursor-pointer items-center gap-2 text-[12px] text-slate-700">
                  <input type="checkbox" className="h-3.5 w-3.5 accent-brand-700" checked={fgGroups} onChange={(e) => setFgGroups(e.target.checked)} />
                  Summary by grade &amp; size
                </label>
              )}
            </div>
          )
        })}
      </div>
    </Card>
  )
}

function DocTable({ block }) {
  const [all, setAll] = useState(false)
  const rows = all ? block.rows : block.rows.slice(0, 60)
  return (
    <div>
      <div className="overflow-x-auto rounded-md border border-slate-300">
        <table className="w-full border-collapse text-[11.5px]">
          <thead>
            <tr className="bg-[#123a63] text-white">
              {block.columns.map(([k, label, kind]) => (
                <th key={k} className={clsx('border-r border-white/15 px-2 py-1.5 font-semibold whitespace-nowrap', kind === 'mt' || kind === 'int' ? 'text-right' : 'text-left')}>{label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className={i % 2 ? 'bg-slate-50' : 'bg-white'}>
                {block.columns.map(([k, , kind]) => (
                  <td key={k} className={clsx('border-t border-r border-slate-200 px-2 py-1 text-slate-800', k === 'coil' ? 'min-w-[150px] break-all' : k === 'size' ? 'whitespace-nowrap' : kind === 'text' ? 'break-words' : 'whitespace-nowrap', (kind === 'mt' || kind === 'int') && 'text-right tabular-nums')}>
                    {fmt(r[k], kind)}{k === 'coil' && r.sub ? <span className="ml-1 text-[10px] text-slate-500">({r.sub})</span> : null}
                  </td>
                ))}
              </tr>
            ))}
            {block.totals && (
              <tr className="bg-[#e8eef6] font-semibold">
                {block.columns.map(([k, , kind], i) => (
                  <td key={k} className={clsx('border-t border-r border-slate-300 px-2 py-1.5 whitespace-nowrap text-slate-900', (kind === 'mt' || kind === 'int') && 'text-right tabular-nums')}>
                    {block.total_row
                      ? (block.total_row[k] !== undefined ? (String(block.total_row[k]).startsWith('TOTAL') ? block.total_row[k] : fmt(block.total_row[k], kind)) : '')
                      : i === 0 ? 'TOTAL' : block.totals[k] !== undefined && k !== 'label' ? fmt(block.totals[k], kind) : ''}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {block.rows.length > 60 && (
        <button onClick={() => setAll((a) => !a)} className="mt-1.5 text-xs font-medium text-brand-700 hover:underline">
          {all ? 'Show fewer rows' : `Show all ${block.rows.length} rows (the download always has every row)`}
        </button>
      )}
    </div>
  )
}

function LetterheadModal({ open, onClose, value, onSaved }) {
  const toast = useToast()
  const [lh, setLh] = useState(value || {})
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) setLh(value || {}) }, [open, value])
  const set = (k) => (e) => setLh((x) => ({ ...x, [k]: e.target.value }))
  const save = async () => {
    setBusy(true)
    try {
      const r = await api.saveLetterhead(lh)
      onSaved(r)
      toast.success('Letterhead saved', 'Used on every statement PDF and Excel file.')
      onClose()
    } catch (e) { toast.error('Not saved', e.message) } finally { setBusy(false) }
  }
  return (
    <Modal open={open} onClose={onClose} icon={Stamp} title="Statement letterhead" subtitle="Company details printed at the top of every customer statement." width="max-w-xl"
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy || !lh.name?.trim()}>{busy ? 'Saving…' : 'Save letterhead'}</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="sm:col-span-2"><Field label="Company name"><input className={inputCls} value={lh.name || ''} onChange={set('name')} /></Field></div>
        <div className="sm:col-span-2"><Field label="Tagline"><input className={inputCls} value={lh.tagline || ''} onChange={set('tagline')} /></Field></div>
        <div className="sm:col-span-2"><Field label="Address"><textarea rows={2} className={clsx(inputCls, 'h-auto py-2')} value={lh.address || ''} onChange={set('address')} /></Field></div>
        <Field label="GSTIN"><input className={inputCls} value={lh.gstin || ''} onChange={set('gstin')} /></Field>
        <Field label="Phone"><input className={inputCls} value={lh.phone || ''} onChange={set('phone')} /></Field>
        <div className="sm:col-span-2"><Field label="Email"><input className={inputCls} value={lh.email || ''} onChange={set('email')} /></Field></div>
      </div>
      <p className="mt-3 text-xs text-slate-500">Saved to the .env file (COMPANY_NAME, COMPANY_ADDRESS, COMPANY_GSTIN …) so it survives restarts.</p>
    </Modal>
  )
}

export default function Statement() {
  const [params, setParams] = useSearchParams()
  const toast = useToast()
  const { isAdmin } = useAuth()
  const [opts, setOpts] = useState(null)
  const [err, setErr] = useState(null)
  const [customer, setCustomer] = useState(params.get('customer') || '')
  const [sections, setSections] = useState(() => (params.get('sections') || 'rm,wip,fg,scrap').split(',').filter(Boolean))
  const [filters, setFilters] = useState(() => Object.fromEntries(Object.keys(EMPTY_FILTERS).map((k) => [k, params.get(k) || ''])))
  const [columns, setColumns] = useState(() => (params.get('columns') ? colsFromText(params.get('columns')) : savedColumns()))
  const [fgGroups, setFgGroups] = useState(() => params.get('fg_groups') !== '0')
  const [preview, setPreview] = useState(null)
  const [loading, setLoading] = useState(false)
  const [lhOpen, setLhOpen] = useState(false)
  const [confirm, setConfirm] = useState(null)
  const seq = useRef(0)

  useEffect(() => {
    api.statementOptions().then((o) => {
      setOpts(o)
      setCustomer((c) => {
        const found = o.customers.find((x) => x.code === c || x.name.toLowerCase() === c.toLowerCase())
        return found ? found.code : (o.customers.find((x) => x.stock > 0)?.code || o.customers[0]?.code || '')
      })
    }).catch((e) => setErr(e.message))
  }, [])

  const cust = opts?.customers.find((c) => c.code === customer)
  const cleanFilters = useMemo(() => Object.fromEntries(Object.entries(filters).filter(([, v]) => v && String(v).trim())), [filters])

  const colText = colsToText(columns)
  useEffect(() => { try { localStorage.setItem(COLS_KEY, JSON.stringify(columns)) } catch { /* private mode */ } }, [colText]) // eslint-disable-line react-hooks/exhaustive-deps
  const extra = useMemo(() => ({ ...(colText ? { columns: colText } : {}), ...(fgGroups ? {} : { fg_groups: '0' }) }), [colText, fgGroups])

  useEffect(() => {
    if (!customer || !opts) return undefined
    const p = new URLSearchParams({ customer, sections: sections.join(','), ...cleanFilters, ...extra })
    setParams(p, { replace: true })
    if (!sections.length) { setPreview(null); return undefined }
    const id = ++seq.current
    setLoading(true)
    const t = setTimeout(() => {
      api.statementPreview({ customer, sections, filters: cleanFilters, columns: colsFromText(colText), fg_groups: fgGroups })
        .then((r) => { if (id === seq.current) setPreview(r) })
        .catch((e) => { if (id === seq.current) { setPreview(null); toast.error('Preview failed', e.message) } })
        .finally(() => { if (id === seq.current) setLoading(false) })
    }, 250)
    return () => clearTimeout(t)
  }, [customer, sections, cleanFilters, extra, opts]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (id) => setSections((s) => (s.includes(id) ? s.filter((x) => x !== id) : opts.sections.map((x) => x.id).filter((x) => x === id || s.includes(x))))
  const setF = (k) => (e) => setFilters((f) => ({ ...f, [k]: e.target.value }))
  const url = (format) => api.statementUrl({ customer, sections: sections.join(','), format, ...cleanFilters, ...extra })
  const setFg = (patch) => setFilters((f) => ({ ...f, ...patch }))
  const download = (format) => setConfirm(format)

  if (err) return <EmptyState title="Statement unavailable" message={err} />
  if (!opts) return <Spinner />

  const lh = preview?.letterhead || opts.letterhead
  const hasFilters = Object.keys(cleanFilters).length > 0
  const basicFilters = ['grade', 'party', 'thick', 'width', 'q'].some((k) => cleanFilters[k])
  const fgTags = cust?.fg_tags || []

  return (
    <div>
      <PageHeader eyebrow="Tools" title="Customer Statement"
        subtitle="A professional FG / RM / WIP / scrap statement on the company letterhead — pick what to include, check the preview, then download as PDF or Excel."
        actions={isAdmin ? <Button variant="secondary" onClick={() => setLhOpen(true)}><PenLine size={15} /> Letterhead</Button> : null} />
      <div className="grid gap-5 lg:grid-cols-[320px_minmax(0,1fr)]">
        {/* options */}
        <div className="space-y-4 lg:sticky lg:top-20 lg:max-h-[calc(100vh-6.5rem)] lg:self-start lg:overflow-y-auto lg:pr-1 lg:pb-2">
          <Card className="p-4">
            <Field label="Customer">
              <select className={inputCls} value={customer} onChange={(e) => { setCustomer(e.target.value); setFilters(EMPTY_FILTERS) }}>
                {opts.customers.map((c) => <option key={c.code} value={c.code}>{c.name}{c.stock ? ` — ${mt(c.stock)} MT` : ' — no stock'}</option>)}
              </select>
            </Field>
            <div className="mt-4">
              <div className="mb-1.5 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Include in the statement</div>
              <div className="space-y-1.5">
                {opts.sections.map((s) => {
                  const on = sections.includes(s.id)
                  const qty = s.id === 'fg' ? cust?.fg_pending : cust?.[s.id]
                  return (
                    <button key={s.id} type="button" onClick={() => toggle(s.id)}
                      className={clsx('flex w-full items-center gap-3 rounded-xl border px-3 py-2 text-left transition', on ? 'border-brand-300 bg-brand-50/50' : 'border-slate-200 hover:bg-slate-50')}>
                      <span className={clsx('flex h-5 w-5 shrink-0 items-center justify-center rounded-md border', on ? 'border-brand-700 bg-brand-700 text-white' : 'border-slate-300 bg-white')}>{on && <Check size={13} />}</span>
                      <span className="h-8 w-1 shrink-0 rounded-full" style={{ background: SECTION_COLOR[s.id] }} />
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-medium text-slate-800">{s.label}</span>
                        <span className="block text-[11px] text-slate-500">{SECTION_HINT[s.id]}</span>
                      </span>
                      {qty !== undefined && s.id !== 'scrap' && <span className="text-xs font-semibold text-slate-600 tabular-nums">{mt(qty)}</span>}
                    </button>
                  )
                })}
              </div>
            </div>
          </Card>
          <Card className="p-4">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-slate-500 uppercase"><Filter size={12} /> Filters (optional)</div>
              {basicFilters && <button onClick={() => setFilters((f) => ({ ...f, grade: '', party: '', thick: '', width: '', q: '' }))} className="flex items-center gap-1 text-xs text-brand-700 hover:underline"><RotateCcw size={11} /> Clear</button>}
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="col-span-2">
                <Field label="Grade">
                  <select className={inputCls} value={filters.grade} onChange={setF('grade')}>
                    <option value="">All grades</option>
                    {(cust?.grades || []).map((g) => <option key={g} value={g}>{g}</option>)}
                  </select>
                </Field>
              </div>
              {cust?.parties?.length > 0 && (
                <div className="col-span-2">
                  <Field label="Party">
                    <select className={inputCls} value={filters.party} onChange={setF('party')}>
                      <option value="">All parties</option>
                      {cust.parties.map((p) => <option key={p} value={p}>{p}</option>)}
                    </select>
                  </Field>
                </div>
              )}
              <Field label="Thickness"><input className={inputCls} value={filters.thick} onChange={setF('thick')} placeholder="e.g. 0.6" inputMode="decimal" /></Field>
              <Field label="Width"><input className={inputCls} value={filters.width} onChange={setF('width')} placeholder="e.g. 1250" inputMode="decimal" /></Field>
              <div className="col-span-2">
                <Field label="Coil contains">
                  <div className="relative"><Search size={14} className="absolute top-2.5 left-2.5 text-slate-400" /><input className={clsx(inputCls, 'pl-8')} value={filters.q} onChange={setF('q')} placeholder="coil / mother coil" /></div>
                </Field>
              </div>
            </div>
          </Card>
          {sections.includes('fg') && fgTags.length > 0 && (
            <FgConditionFilter tags={fgTags} only={list(filters.fg_only)} exclude={list(filters.fg_exclude)} cond={filters.fg_cond} onChange={setFg} />
          )}
          <ColumnChooser preview={preview} columns={columns} setColumns={setColumns} fgGroups={fgGroups} setFgGroups={setFgGroups} />
          <div className="grid grid-cols-2 gap-2">
            <Button onClick={() => download('pdf')} disabled={!preview || !sections.length} variant="pdf"><FileText size={15} /> PDF</Button>
            <Button onClick={() => download('xlsx')} disabled={!preview || !sections.length} variant="success"><FileSpreadsheet size={15} /> Excel</Button>
          </div>
        </div>

        {/* preview */}
        <div className="relative min-w-0">
          <div className="mb-2 flex items-center justify-between text-xs text-slate-500">
            <span className="font-semibold tracking-wide uppercase">Preview</span>
            {loading && <span className="flex items-center gap-1.5"><Loader2 size={13} className="animate-spin" /> Updating…</span>}
          </div>
          {!sections.length ? (
            <EmptyState icon={FileText} title="Nothing selected" message="Tick at least one section — raw material, WIP, finished goods or scrap." />
          ) : !preview ? <Spinner label="Building preview…" /> : (
            <div className={clsx('mx-auto max-w-[900px] rounded-sm bg-white px-6 py-7 shadow-[0_1px_3px_rgba(15,23,42,.08),0_12px_32px_rgba(15,23,42,.10)] ring-1 ring-slate-200 transition sm:px-10', loading && 'opacity-60')}>
              {/* letterhead */}
              <div className="flex items-start justify-between gap-4 border-b-[3px] border-[#123a63] pb-3">
                <div className="flex items-start gap-3">
                  <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-[#123a63] text-white"><Building2 size={22} /></div>
                  <div>
                    <div className="text-xl font-bold tracking-tight text-[#123a63]">{lh.name}</div>
                    {lh.tagline && <div className="text-[11.5px] text-slate-500">{lh.tagline}</div>}
                    {lh.address && <div className="mt-0.5 max-w-md text-[11px] whitespace-pre-line text-slate-600">{lh.address}</div>}
                  </div>
                </div>
                <div className="shrink-0 text-right text-[11px] leading-5 text-slate-600">
                  {lh.gstin && <div>GSTIN: <b>{lh.gstin}</b></div>}
                  {lh.phone && <div>{lh.phone}</div>}
                  {lh.email && <div>{lh.email}</div>}
                </div>
              </div>
              <div className="mt-4 flex flex-wrap items-end justify-between gap-3">
                <div>
                  <div className="text-[11px] font-semibold tracking-[.2em] text-slate-400 uppercase">Stock statement</div>
                  <div className="text-lg font-semibold text-slate-900">{preview.customer.name}</div>
                  {preview.filters_text && <div className="text-xs text-slate-500">{preview.filters_text}</div>}
                </div>
                <div className="text-right text-xs text-slate-600">
                  <div>As on <b>{longDay(preview.as_on)}</b></div>
                  <div className="text-slate-400">Stock data of {longDay(preview.data_date)}</div>
                </div>
              </div>
              {/* summary */}
              <div className={clsx('mt-4 grid gap-2', { 1: 'grid-cols-1', 2: 'grid-cols-2', 3: 'grid-cols-3' }[preview.summary.length] || 'grid-cols-2 sm:grid-cols-4')}>
                {preview.summary.map((s) => (
                  <div key={s.key} className="rounded-lg border border-slate-200 p-2.5" style={{ borderTop: `3px solid ${SECTION_COLOR[s.key]}` }}>
                    <div className="text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">{s.label}</div>
                    <div className="mt-0.5 text-lg font-bold text-slate-900 tabular-nums">{mt(s.qty)} <span className="text-[11px] font-medium text-slate-400">MT</span></div>
                    <div className="text-[11px] text-slate-500">{s.count} {s.unit}</div>
                  </div>
                ))}
              </div>
              {preview.sections.some((s) => s !== 'scrap') && (
                <div className="mt-2 text-right text-xs text-slate-600">Total material in stock: <b className="text-slate-900">{mt(preview.total_stock)} MT</b></div>
              )}
              {/* sections */}
              {preview.sections.map((key, i) => {
                const b = preview.blocks[key]
                if (!b) return null
                return (
                  <section key={key} className="mt-6">
                    <h3 className="mb-2 flex items-center gap-2 text-sm font-bold text-[#123a63]">
                      <span className="flex h-5 w-5 items-center justify-center rounded text-[11px] text-white" style={{ background: SECTION_COLOR[key] }}>{i + 1}</span>
                      {b.title}
                    </h3>
                    {b.facts && (
                      <div className="mb-3 grid gap-2 sm:grid-cols-3">
                        {b.facts.map((f) => (
                          <div key={f.label} className={clsx('rounded-lg border px-3 py-2', f.strong ? 'border-slate-400 bg-slate-50' : 'border-slate-200')}>
                            <div className="text-[11px] text-slate-500">{f.label}</div>
                            <div className={clsx('tabular-nums', f.strong ? 'text-base font-bold text-slate-900' : 'text-sm font-semibold text-slate-700')}>{mt(f.qty)} MT</div>
                          </div>
                        ))}
                      </div>
                    )}
                    {b.groups && b.groups.rows.length > 0 && (
                      <div className="mb-3">
                        <div className="mb-1 text-[11.5px] font-semibold text-slate-600">{b.groups.title}</div>
                        <DocTable block={b.groups} />
                      </div>
                    )}
                    {b.rows_title && <div className="mb-1 text-[11.5px] font-semibold text-slate-600">{b.rows_title}</div>}
                    {b.rows.length ? <DocTable block={b} /> : <div className="rounded-lg border border-dashed border-slate-300 px-3 py-4 text-center text-xs text-slate-500">No {b.title.toLowerCase()} {hasFilters ? 'for these filters' : 'at present'}.</div>}
                    {b.note && <p className="mt-1.5 text-[11px] text-slate-500">{b.note}</p>}
                  </section>
                )
              })}
              <div className="mt-10 flex items-end justify-between border-t border-slate-200 pt-3 text-[10.5px] text-slate-400">
                <span>Generated {new Date(preview.generated_at).toLocaleString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })} · computer-generated statement</span>
                <span className="text-right text-slate-600">For <b>{lh.name}</b><br /><br />Authorised signatory</span>
              </div>
            </div>
          )}
        </div>
      </div>

      <Modal open={!!confirm} onClose={() => setConfirm(null)} icon={confirm === 'pdf' ? FileText : FileSpreadsheet} tone={confirm === 'pdf' ? 'red' : 'brand'}
        title={`Download ${confirm === 'pdf' ? 'PDF' : 'Excel'} statement`} subtitle={preview ? `${preview.customer.name} · as on ${longDay(preview.as_on)}` : ''}
        footer={<>
          <Button variant="ghost" onClick={() => setConfirm(null)}>Change sections</Button>
          <Button as="a" href={confirm ? url(confirm) : undefined} onClick={() => setTimeout(() => setConfirm(null), 50)}><Download size={15} /> Download</Button>
        </>}>
        <div className="text-sm text-slate-600">The file will contain:</div>
        <div className="mt-2 space-y-1.5">
          {opts.sections.map((s) => {
            const on = sections.includes(s.id)
            const sm = preview?.summary.find((x) => x.key === s.id)
            return (
              <div key={s.id} className={clsx('flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm', on ? 'bg-emerald-50 text-emerald-900' : 'bg-slate-50 text-slate-400 line-through')}>
                {on ? <Check size={14} className="text-emerald-600" /> : <span className="w-3.5" />} <span className="flex-1">{s.label}</span>
                {on && sm && <span className="text-xs tabular-nums">{mt(sm.qty)} MT</span>}
              </div>
            )
          })}
        </div>
        {preview?.filters_text && <p className="mt-2 text-xs text-slate-500">Filters: {preview.filters_text}</p>}
        {preview && preview.sections.some((k) => preview.blocks[k]?.all_columns && preview.blocks[k].columns.length < preview.blocks[k].all_columns.length) && (
          <p className="mt-1 text-xs text-slate-500">Columns: {preview.sections.filter((k) => preview.blocks[k]?.all_columns).map((k) => `${SECTION_SHORT[k]} ${preview.blocks[k].columns.length} of ${preview.blocks[k].all_columns.length}`).join(' · ')}</p>
        )}
      </Modal>
      <LetterheadModal open={lhOpen} onClose={() => setLhOpen(false)} value={opts.letterhead} onSaved={(r) => { setOpts((o) => ({ ...o, letterhead: r })); setPreview((p) => (p ? { ...p, letterhead: r } : p)) }} />
    </div>
  )
}
