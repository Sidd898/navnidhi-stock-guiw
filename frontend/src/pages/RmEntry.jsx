import clsx from 'clsx'
import {
  ArrowRight, Boxes, CheckCircle2, ClipboardList, Database, Download, FileSpreadsheet, Hash, History,
  Loader2, PackagePlus, Pencil, RotateCcw, Ruler, Save, ScanLine, ShieldAlert, Sigma, Sparkles, Truck, Wand2, Weight,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Chips, Combo, FieldShell, Kbd, Modal, TextInput, focusNext } from '../components/rm/fields'
import RmGate from '../components/rm/RmGate'
import { useToast } from '../components/Toast'
import { AnimatedNumber, Badge, Button, Card, EmptyState, PageHeader, Spinner } from '../components/ui'
import { dmy, mt } from '../lib/format'
import { rm, todayIso, uid } from '../lib/rm'
import { useRmAuth } from '../lib/rmAuth'
import { useSnapshot } from '../lib/snapshot'
import { useTabActiveRef } from '../lib/tabs'

const SECTIONS = [
  { id: 'receipt', title: 'Receipt', icon: Truck, keys: ['party', 'recv_date', 'challan'] },
  { id: 'identity', title: 'Coil identity', icon: Hash, keys: ['mother_coil'] },
  { id: 'spec', title: 'Specification', icon: Ruler, keys: ['grade', 'thick', 'width', 'length', 'finish', 'edge', 'nos'] },
  { id: 'weight', title: 'Weight & storage', icon: Weight, keys: ['net_wt', 'location', 'remarks'] },
]
const KEEP_ON_NEXT = ['recv_date', 'challan', 'party', 'grade', 'thick', 'width', 'length', 'finish', 'edge', 'nos', 'location']
const UNIT = { thick: 'mm', width: 'mm', net_wt: 'MT' }

// ---------------------------------------------------------------------------- customer strip
function CustomerStrip({ customers, value, onSelect }) {
  return (
    <div className="stagger grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5 2xl:grid-cols-9">
      {customers.map((c, i) => {
        const active = c.code === value
        return (
          <button
            key={c.code}
            onClick={() => onSelect(c.code)}
            className={clsx(
              'group relative overflow-hidden rounded-xl border p-3 text-left transition-all duration-200',
              active ? 'border-brand-700 bg-brand-950 text-white shadow-lg shadow-brand-900/20' : 'border-slate-200 bg-white hover:-translate-y-0.5 hover:border-brand-300 hover:shadow-md',
            )}
          >
            {active && <div className="steel-sheen absolute inset-0 opacity-50" />}
            <div className="relative flex items-center justify-between gap-2">
              <span className={clsx('truncate text-[13px] font-semibold', active ? 'text-white' : 'text-slate-900')}>{c.code}</span>
              {i < 9 && <Kbd className={clsx(active && 'border-white/20 bg-white/10 text-white/70')}>Alt {i + 1}</Kbd>}
            </div>
            <div className={clsx('relative mt-1.5 tabular text-[15px] font-semibold', active ? 'text-sky-200' : 'text-slate-800')}>
              {mt(c.rm)} <span className={clsx('text-[10px] font-medium', active ? 'text-white/50' : 'text-slate-400')}>MT RM</span>
            </div>
            <div className={clsx('relative mt-0.5 truncate font-mono text-[10.5px]', active ? 'text-white/60' : 'text-slate-400')}>
              {c.has_parties ? 'Party-wise series' : c.next_coil ? `next ${c.next_coil}` : '—'}
            </div>
            {c.live_entries > 0 && (
              <span className={clsx('absolute right-2 bottom-2 rounded-full px-1.5 text-[9.5px] font-bold', active ? 'bg-sky-400/20 text-sky-200' : 'bg-emerald-50 text-emerald-700')}>
                +{c.live_entries} live
              </span>
            )}
          </button>
        )
      })}
    </div>
  )
}

// ---------------------------------------------------------------------------- one template field
function TemplateField({ f, value, set, err, warn, tpl, customer, onEnterPick }) {
  const k = f.key
  const excel = `${f.column} · ${f.header.replace(/\s+/g, ' ').trim()}`
  const label = f.custom ? f.header : f.label
  const common = { error: err, warn }
  let control
  if (k === 'recv_date') {
    control = (
      <>
        <input data-entry-field type="date" value={value || ''} max={todayIso()} onChange={(e) => set(e.target.value)}
          className={clsx('h-10 w-full rounded-lg border bg-white px-3 text-sm outline-none focus:ring-4', err ? 'border-red-300 focus:ring-red-500/10' : 'border-slate-200 focus:border-brand-500 focus:ring-brand-500/10')} />
        <Chips options={[{ value: todayIso() }, { value: new Date(Date.now() - 864e5 - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10) }]}
          value={value} onPick={set} format={(v) => (v === todayIso() ? 'Today' : 'Yesterday')} />
      </>
    )
  } else if (k === 'party') {
    const opts = (tpl.parties || []).map((p) => ({ value: p.name, hint: p.prefix ? `${p.prefix}-${String((p.last_num || 0) + 1).padStart(p.pad || 2, '0')} · ${mt(p.stock)} MT` : 'no series yet' }))
    control = <Combo value={value} onChange={set} options={opts} placeholder="Search J/W customer…" maxShown={10} emptyText="New J/W customer — will be created" {...common} />
  } else if (k === 'challan') {
    const opts = (f.recent || []).map((c, i) => ({ value: c, hint: i === 0 ? 'latest' : '' }))
    control = <Combo value={value} onChange={set} options={opts} placeholder={f.recent?.[0] ? `e.g. ${f.recent[0]}` : 'Challan no.'} {...common} />
  } else if (k === 'mother_coil') {
    control = (
      <Combo value={value} onChange={set} minChars={2} placeholder="Search existing coil…" emptyText="No coil found — free text allowed"
        loadOptions={(q, signal) => rm.autocomplete(q, undefined, signal).then((r) => r.map((x) => ({ value: x.coil_no, hint: `${x.customer_code} · ${mt(x.net_wt)} MT` })))} {...common} />
    )
  } else if (['grade', 'finish', 'edge', 'location', 'length'].includes(k) || (f.custom && f.options)) {
    const opts = (f.options || []).map((o) => ({ value: o.value, hint: o.count ? `${o.count}×` : '' }))
    control = (
      <>
        <Combo value={value} onChange={set} options={opts} placeholder={f.default ? `e.g. ${f.default}` : ''} onPick={onEnterPick} {...common} />
        {(k === 'location' || k === 'length') && <Chips options={opts.map((o) => o.value)} value={value} onPick={set} max={k === 'location' ? 5 : 4} />}
        {k === 'grade' && <Chips options={opts.map((o) => o.value)} value={value} onPick={set} max={6} />}
      </>
    )
  } else if (['thick', 'width', 'nos', 'net_wt'].includes(k) || f.kind === 'number') {
    const st = f.stats
    control = (
      <>
        <div className="relative">
          <TextInput numeric value={value ?? ''} onChange={set} className={clsx(k === 'net_wt' && 'h-12 pr-12 text-lg', UNIT[k] && k !== 'net_wt' && 'pr-10')}
            placeholder={st ? (k === 'net_wt' ? st.median.toFixed(3) : String(st.common?.[0] ?? '')) : ''} {...common} />
          {UNIT[k] && <span className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-xs font-medium text-slate-400">{UNIT[k]}</span>}
        </div>
        {(k === 'thick' || k === 'width') && st?.common && <Chips options={[...st.common].sort((a, b) => a - b)} value={value} onPick={set} max={7} format={(v) => String(v)} />}
      </>
    )
  } else {
    control = <TextInput value={value ?? ''} onChange={set} upper={k !== 'remarks'} placeholder={k === 'remarks' ? 'Optional note' : ''} {...common} />
  }
  const hint = k === 'net_wt' && f.stats ? `Typical for ${customer}: ${f.stats.p01.toFixed(3)} – ${f.stats.p99.toFixed(3)} MT`
    : k === 'thick' && f.stats ? `Range received: ${f.stats.min}–${f.stats.max} mm`
      : k === 'width' && f.stats ? `Range received: ${f.stats.min}–${f.stats.max} mm`
        : k === 'challan' && f.shape ? `Format ${f.shape.replace(/9/g, '#').replace(/A/g, 'X')}` : null
  return (
    <FieldShell name={k} label={label} required={f.required} excel={excel} error={err} warn={warn} hint={hint}
      className={clsx(k === 'remarks' && 'sm:col-span-2', k === 'net_wt' && 'sm:col-span-1')}>
      {control}
    </FieldShell>
  )
}

// ---------------------------------------------------------------------------- live summary
function SummaryPanel({ v, validating, customer, values, onSave, onSaveNext, saving, canCreate }) {
  const s = v?.summary
  const d = v?.derived
  const errCount = v ? Object.keys(v.errors).length : 0
  const warnCount = v?.warnings?.length || 0
  const w = Number(values.net_wt) || 0
  return (
    <div className="space-y-4 lg:sticky lg:top-20">
      <Card className="overflow-hidden">
        <div className="relative overflow-hidden bg-brand-950 px-5 pt-4 pb-5 text-white">
          <div className="steel-sheen absolute inset-0 opacity-40" />
          <div className="relative flex items-center justify-between">
            <span className="text-[10.5px] font-semibold tracking-widest text-brand-200/70 uppercase">Live summary</span>
            {validating ? <Loader2 size={14} className="animate-spin text-brand-200/70" /> : <Sparkles size={14} className="text-sky-300" />}
          </div>
          <div className="relative mt-2 text-[11px] text-brand-200/70">Coil number</div>
          <div key={v?.coil?.coil_no} className="coil-flip relative mt-0.5 font-mono text-[19px] leading-tight font-semibold tracking-tight break-all text-white">
            {v?.coil?.coil_no || <span className="text-white/30">—</span>}
          </div>
          <div className="relative mt-3 grid grid-cols-2 gap-3">
            <div>
              <div className="text-[10.5px] text-brand-200/70">Net weight</div>
              <div className="tabular text-xl font-semibold"><AnimatedNumber value={w} decimals={3} duration={400} /> <span className="text-xs text-white/50">MT</span></div>
            </div>
            <div>
              <div className="text-[10.5px] text-brand-200/70">Available RM</div>
              <div className="tabular text-xl font-semibold text-sky-200"><AnimatedNumber value={d?.avail_rm ?? w} decimals={3} duration={400} /> <span className="text-xs text-white/50">MT</span></div>
            </div>
          </div>
        </div>
        {s && (
          <div className="border-b border-slate-100 px-5 py-4">
            <div className="mb-2.5 flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-700">Ledger effect</span>
              <Badge tone="open">{s.movement} · RM +{mt(w)} MT</Badge>
            </div>
            <Row label={`${customer} RM stock`} before={s.rm_before} after={s.rm_after} />
            <Row label={`${customer} total stock`} before={s.stock_before} after={s.stock_after} />
            {s.party && <Row label={`${s.party.name} RM`} before={s.party.rm_before} after={s.party.rm_after} />}
            <Row label="Open coils" before={s.open_coils_before} after={s.open_coils_after} digits={0} unit="" />
          </div>
        )}
        {d && (
          <div className="border-b border-slate-100 px-5 py-4">
            <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-700"><Sigma size={13} className="text-brand-600" /> Derived by the sheet's own rules</div>
            <dl className="space-y-1.5 text-[12.5px]">
              <Derived k="Available Qty RM" v={`${mt(d.avail_rm)} MT`} note={d.receipt_rule?.all_files ? `receipt rule · ${d.receipt_rule.all_files.confirmed}/${d.receipt_rule.all_files.untouched_rows} rows` : 'receipt rule'} />
              <Derived k="Dispatched · WIP · FG" v="0.000 · 0.000 · 0.000" />
              {d.formulas.filter((f) => f.key !== 'aging').map((f) => (
                <Derived key={f.key} k={f.header} v={`${mt(d[f.key])} MT`} note={`= ${f.display.replace(/\u00a0/g, ' ')}`} />
              ))}
              <Derived k="Aging" v={d.aging === null ? '—' : `${d.aging} days`} />
              {d.theoretical_wt && <Derived k="Theoretical wt" v={`${mt(d.theoretical_wt)} MT`} note="T × W × L × Nos × 7.75" />}
            </dl>
          </div>
        )}
        <div className="px-5 py-4">
          <div className="mb-2 flex items-center gap-3 text-xs">
            <span className={clsx('flex items-center gap-1 font-semibold', errCount ? 'text-red-600' : 'text-emerald-600')}>
              {errCount ? <ShieldAlert size={13} /> : <CheckCircle2 size={13} />}{errCount ? `${errCount} to fix` : 'All checks passed'}
            </span>
            {warnCount > 0 && <span className="font-medium text-amber-600">{warnCount} warning{warnCount > 1 ? 's' : ''}</span>}
          </div>
          {errCount > 0 && (
            <ul className="mb-1.5 space-y-1">
              {Object.entries(v.errors).map(([k, msg]) => (
                <li key={k}>
                  <button type="button" onClick={() => { const el = document.querySelector(`[data-field="${k}"] input, [data-key="${k}"] input`); el?.focus(); el?.scrollIntoView({ block: 'center', behavior: 'smooth' }) }}
                    className="flex w-full gap-1.5 rounded-md bg-red-50 px-2 py-1.5 text-left text-[11.5px] leading-snug text-red-700 hover:bg-red-100">
                    <ShieldAlert size={12} className="mt-0.5 shrink-0" /> <span>{msg}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {v?.warnings?.length > 0 && (
            <ul className="mb-3 space-y-1">
              {v.warnings.map((x) => (
                <li key={x.code} className="flex gap-1.5 rounded-md bg-amber-50 px-2 py-1.5 text-[11.5px] leading-snug text-amber-800">
                  <ShieldAlert size={12} className="mt-0.5 shrink-0" /> <span>{x.message}{x.ack && <b className="ml-1 font-semibold">· needs confirmation</b>}</span>
                </li>
              ))}
            </ul>
          )}
          <div className="grid grid-cols-2 gap-2">
            <Button onClick={onSave} disabled={saving || !canCreate} className="h-10">
              {saving ? <Loader2 size={15} className="animate-spin" /> : <Save size={15} />} Save
            </Button>
            <Button variant="secondary" onClick={onSaveNext} disabled={saving || !canCreate} className="h-10">
              <PackagePlus size={15} /> Save &amp; next
            </Button>
          </div>
          <div className="mt-2.5 flex flex-wrap items-center justify-center gap-x-3 gap-y-1 text-[10.5px] text-slate-400">
            <span><Kbd>Ctrl</Kbd>+<Kbd>Enter</Kbd> save</span>
            <span><Kbd>Ctrl</Kbd>+<Kbd>Shift</Kbd>+<Kbd>Enter</Kbd> save &amp; next</span>
            <span><Kbd>Enter</Kbd> next field</span>
          </div>
          {!canCreate && <p className="mt-2 text-center text-[11px] text-red-500">Your role cannot create entries.</p>}
        </div>
      </Card>
    </div>
  )
}

function Row({ label, before, after, digits = 3, unit = 'MT' }) {
  const up = after > before
  return (
    <div className="flex items-center justify-between py-1 text-[12.5px]">
      <span className="text-slate-500">{label}</span>
      <span className="tabular flex items-center gap-1.5">
        <span className="text-slate-400">{mt(before, digits)}</span>
        <ArrowRight size={11} className="text-slate-300" />
        <span className={clsx('font-semibold', up ? 'text-emerald-700' : 'text-slate-800')}><AnimatedNumber value={after} decimals={digits} duration={500} /></span>
        {unit && <span className="text-[10px] text-slate-400">{unit}</span>}
      </span>
    </div>
  )
}

function Derived({ k, v, note }) {
  return (
    <div>
      <div className="flex items-baseline justify-between gap-2">
        <dt className="truncate text-slate-500">{k}</dt>
        <dd className="tabular shrink-0 font-semibold text-slate-800">{v}</dd>
      </div>
      {note && <div className="truncate font-mono text-[10px] text-slate-400" title={note}>{note}</div>}
    </div>
  )
}

// ---------------------------------------------------------------------------- page
function EntryWorkspace() {
  const toast = useToast()
  const { can } = useRmAuth()
  const { refresh: refreshSnapshots } = useSnapshot()
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const [customers, setCustomers] = useState(null)
  const [loadErr, setLoadErr] = useState(null)
  const [code, setCode] = useState(params.get('customer') || null)
  const [tpl, setTpl] = useState(null)
  const [values, setValues] = useState({})
  const [touched, setTouched] = useState({})
  const [submitted, setSubmitted] = useState(false)
  const [coilMode, setCoilMode] = useState('auto')
  const [manualCoil, setManualCoil] = useState('')
  const [newPrefix, setNewPrefix] = useState('')
  const [sub, setSub] = useState('')
  const [v, setV] = useState(null)
  const [validating, setValidating] = useState(false)
  const [saving, setSaving] = useState(false)
  const [confirm, setConfirm] = useState(null)
  const [recent, setRecent] = useState([])
  const [draftKey, setDraftKey] = useState(uid)
  const formRef = useRef(null)
  const firstRef = useRef(null)

  const loadCustomers = useCallback(() => rm.customers().then(setCustomers).catch((e) => setLoadErr(e)), [])
  useEffect(() => { loadCustomers(); rm.recent(8).then(setRecent).catch(() => {}) }, [loadCustomers])

  // template for the selected customer
  useEffect(() => {
    if (!code) return
    setTpl(null)
    setV(null)
    rm.template(code).then((t) => {
      setTpl(t)
      const fields = t.template.fields
      const get = (k) => fields.find((f) => f.key === k)
      const init = { recv_date: todayIso() }
      const len = get('length')
      if (len && (len.coil_share ?? 0) >= 0.8) init.length = 'COIL'
      const nos = get('nos')
      if (nos?.default_for_coil && init.length === 'COIL') init.nos = String(nos.default_for_coil)
      setValues(init)
      setTouched({})
      setSubmitted(false)
      setCoilMode('auto')
      setManualCoil('')
      setNewPrefix('')
      setSub('')
      setDraftKey(uid())
      setTimeout(() => { const el = formRef.current?.querySelector('[data-entry-field]:not([type=date])'); el?.focus() }, 60)
    }).catch((e) => toast.error('Could not load template', e.message))
  }, [code]) // eslint-disable-line react-hooks/exhaustive-deps

  const selectCustomer = (c) => {
    setCode(c)
    setParams(c ? { customer: c } : {}, { replace: true })
  }

  const fieldMap = useMemo(() => Object.fromEntries((tpl?.template.fields || []).map((f) => [f.key, f])), [tpl])
  const inputFields = useMemo(() => (tpl?.template.fields || []).filter((f) => f.role === 'input' && f.key !== 'coil_no' && f.key !== 'batch_no'), [tpl])

  const payload = useMemo(() => ({
    customer: code,
    values: { ...values, ...(coilMode === 'manual' ? { coil_no: manualCoil } : {}), ...(sub ? { sub_letter: sub } : {}) },
    coil_mode: coilMode,
    new_prefix: newPrefix || undefined,
  }), [code, values, coilMode, manualCoil, newPrefix, sub])

  // debounced server-side validation → live summary
  useEffect(() => {
    if (!code || !tpl) return undefined
    const ctl = new AbortController()
    setValidating(true)
    const t = setTimeout(() => {
      rm.validate(payload, ctl.signal).then((r) => { setV(r); setValidating(false) }).catch((e) => { if (e.name !== 'AbortError') setValidating(false) })
    }, 220)
    return () => { clearTimeout(t); ctl.abort() }
  }, [payload, code, tpl])

  const set = (k) => (val) => { setValues((s) => ({ ...s, [k]: val })); setTouched((t) => ({ ...t, [k]: true })) }
  const errOf = (k) => (touched[k] || submitted) && v?.errors?.[k]
  const warnOf = (k) => (touched[k] || submitted) && v?.warnings?.find((w) => w.field === k)?.message

  const save = async (next = false, acks = []) => {
    setSubmitted(true)
    if (!v) return
    if (Object.keys(v.errors).length) {
      toast.error('Fix the highlighted fields', Object.values(v.errors)[0])
      const k = Object.keys(v.errors)[0]
      formRef.current?.querySelector(`[data-key="${k}"] [data-entry-field]`)?.focus()
      return
    }
    const pending = (v.warnings || []).filter((w) => w.ack && !acks.includes(w.code))
    if (pending.length) { setConfirm({ next, warnings: v.warnings.filter((w) => w.ack) }); return }
    setSaving(true)
    try {
      const r = await rm.create({ ...payload, ack: acks }, draftKey)
      const e = r.entry
      const xl = r.excel?.written ? ` · added to ${r.excel.sheet} row ${r.excel.row}` : ''
      toast.success(`${e.coil_no} saved`, `${e.customer_code}${e.party_name ? ` · ${e.party_name}` : ''} · RM +${mt(e.net_wt)} MT${xl} · dashboard updated`, {
        action: { label: 'Open in register', onClick: () => navigate(`/rm?q=${encodeURIComponent(e.coil_no)}`) },
      })
      setRecent((xs) => [{ ...e, username: e.created_by_name }, ...xs].slice(0, 8))
      loadCustomers()
      refreshSnapshots?.()
      rm.template(code).then(setTpl).catch(() => {})
      setDraftKey(uid())
      setSubmitted(false)
      setTouched({})
      setCoilMode('auto')
      setManualCoil('')
      setSub('')
      setNewPrefix('')
      if (next) {
        setValues((s) => Object.fromEntries(Object.entries(s).filter(([k]) => KEEP_ON_NEXT.includes(k))))
        setTimeout(() => formRef.current?.querySelector('[data-key="batch_no"] [data-entry-field]')?.focus(), 50)
      } else {
        setValues((s) => ({ recv_date: s.recv_date, length: s.length, nos: s.nos, party: s.party }))
        setTimeout(() => formRef.current?.querySelector('[data-entry-field]:not([type=date])')?.focus(), 50)
      }
    } catch (ex) {
      if (ex.status === 409 && ex.pendingAck) setConfirm({ next, warnings: ex.warnings.filter((w) => w.ack) })
      else {
        toast.error('Entry not saved', ex.errors ? Object.values(ex.errors)[0] : ex.message)
        if (ex.status === 409) setDraftKey(uid())
      }
    } finally {
      setSaving(false)
    }
  }

  const repeatLast = async () => {
    if (!code) return
    try {
      const { last } = await rm.defaults(code, values.party)
      if (!last) { toast.info('No previous entry for this customer'); return }
      const map = { challan_no: 'challan', grade: 'grade', thick: 'thick', width: 'width', length: 'length', finish: 'finish', edge: 'edge', nos: 'nos', location: 'location' }
      setValues((s) => {
        const n = { ...s }
        Object.entries(map).forEach(([src, k]) => { if (fieldMap[k] && last[src] !== null && last[src] !== undefined) n[k] = String(last[src]) })
        return n
      })
      toast.info('Filled from the last receipt', `${last.grade || ''} ${last.thick ?? ''}×${last.width ?? ''} · challan ${last.challan_no || '—'}`)
    } catch (e) { toast.error('Could not load last entry', e.message) }
  }

  const copyFrom = (o) => {
    const x = o.raw
    setValues((s) => ({ ...s, ...(x.grade ? { grade: x.grade } : {}), ...(x.thick ? { thick: String(x.thick) } : {}), ...(x.width ? { width: String(x.width) } : {}) }))
    toast.info(`Specs copied from ${x.coil_no}`, `${x.grade} · ${x.thick} × ${x.width} mm`)
  }

  const reset = () => {
    setValues({ recv_date: todayIso(), length: values.length, nos: values.nos })
    setTouched({}); setSubmitted(false); setCoilMode('auto'); setManualCoil(''); setSub(''); setNewPrefix('')
  }

  const tabOn = useTabActiveRef()      // hidden app tab: ignore keys
  // global shortcuts
  useEffect(() => {
    const h = (e) => { if (!tabOn.current) return;
      if (e.altKey && /^[1-9]$/.test(e.key) && customers?.[Number(e.key) - 1]) { e.preventDefault(); selectCustomer(customers[Number(e.key) - 1].code) }
      else if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && code) { e.preventDefault(); save(e.shiftKey) }
      else if (e.altKey && (e.key === 'r' || e.key === 'R') && code) { e.preventDefault(); repeatLast() }
      else if (e.altKey && (e.key === 'n' || e.key === 'N') && code) { e.preventDefault(); reset() }
    }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  })

  const onFormKey = (e) => {
    if (e.key !== 'Enter' || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return
    if (e.target.tagName === 'TEXTAREA' || e.target.tagName === 'BUTTON') return
    if (!e.target.matches('[data-entry-field]')) return
    e.preventDefault()
    const nxt = focusNext(formRef.current, e.target, e.shiftKey)
    if (!nxt && !e.shiftKey) save(false)
  }

  if (loadErr) {
    return <Card><EmptyState icon={Database} title="RM database unavailable" message={loadErr.message} /></Card>
  }
  if (!customers) return <Spinner label="Loading customers & templates…" />

  const nx = v?.next
  const batchField = fieldMap.batch_no
  const appendBatch = nx?.append_batch
  const isMarket = !!tpl?.customer?.has_parties
  const t = tpl?.template

  return (
    <>
      <PageHeader
        eyebrow="Raw material"
        title="RM inward entry"
        subtitle="Fields, coil series and derived values follow each customer's own Excel RM sheet."
        actions={<><Link to="/rm" className="hidden sm:block"><Button variant="secondary"><ClipboardList size={15} /> RM register</Button></Link></>}
      />
      <CustomerStrip customers={customers} value={code} onSelect={selectCustomer} />

      {!code && (
        <Card className="mt-5">
          <EmptyState icon={PackagePlus} title="Select a customer to begin"
            message="Pick a customer above (or press Alt + 1…9). The form adapts to the columns, numbering and formulas detected in that customer's RM sheet." />
        </Card>
      )}

      {code && !tpl && <Spinner label={`Loading ${code} template…`} />}

      {code && tpl && (
        <div className="mt-5 grid grid-cols-1 gap-5 lg:grid-cols-12">
          <div ref={formRef} onKeyDown={onFormKey} className="stagger space-y-4 lg:col-span-8">
            {/* template banner */}
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs text-slate-500">
              <span className="flex items-center gap-1.5 font-medium text-slate-700"><FileSpreadsheet size={14} className="text-emerald-600" />{tpl.template.source_file}</span>
              <span>sheet <b className="font-semibold text-slate-700">{tpl.template.sheet.trim()}</b> · header row {tpl.template.header_row}</span>
              <span>template v{tpl.template.version}</span>
              <span>{inputFields.length + 1} entry fields</span>
              {tpl.workbook && <span className="text-emerald-700" title={tpl.workbook.path}>Saves to live copy{tpl.workbook.app_rows > 0 ? ` · ${tpl.workbook.app_rows} app ${tpl.workbook.app_rows === 1 ? 'entry' : 'entries'}` : ''}</span>}
              <div className="ml-auto flex items-center gap-1.5">
                {tpl.workbook && (
                  <a href={rm.workbookUrl(code)} download title={`Download ${tpl.workbook.filename} with every saved RM entry`}
                    className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-emerald-700 transition hover:bg-emerald-50">
                    <Download size={13} /> Download live sheet
                  </a>
                )}
                <Button size="sm" variant="ghost" onClick={repeatLast} title="Alt + R"><History size={13} /> Repeat last <Kbd>Alt R</Kbd></Button>
                <Button size="sm" variant="ghost" onClick={reset} title="Alt + N"><RotateCcw size={13} /> Clear <Kbd>Alt N</Kbd></Button>
              </div>
            </div>

            {SECTIONS.map((sec) => {
              const fs = sec.keys.map((k) => fieldMap[k]).filter((f) => f && f.role === 'input')
              const customs = sec.id === 'weight' ? inputFields.filter((f) => f.custom) : []
              if (sec.id !== 'identity' && !fs.length && !customs.length) return null
              return (
                <Card key={sec.id} className="relative p-5 focus-within:z-20">
                  <div className="mb-4 flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2">
                      <div className="rounded-md bg-brand-50 p-1.5 text-brand-600"><sec.icon size={15} /></div>
                      <h3 className="text-sm font-semibold text-slate-900">{sec.title}</h3>
                    </div>
                    {sec.id === 'identity' && (
                      <div className="w-64 max-w-[55%]">
                        <Combo value="" onChange={() => {}} minChars={2} placeholder="Copy specs from coil…" upper emptyText="No match"
                          loadOptions={(q, signal) => rm.autocomplete(q, undefined, signal).then((r) => r.map((x) => ({ value: x.coil_no, hint: `${x.grade || ''} ${x.thick ?? ''}×${x.width ?? ''}`, raw: x })))}
                          onPick={copyFrom} />
                      </div>
                    )}
                  </div>

                  {sec.id === 'identity' ? (
                    <div className="space-y-4">
                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                        <div data-key="batch_no" className="sm:col-span-2">
                          <FieldShell
                            label={batchField ? batchField.header : 'Mill batch / coil no.'}
                            required={batchField?.required}
                            excel={batchField ? `${batchField.column} · ${batchField.header}` : 'part of coil no.'}
                            error={errOf('batch_no')}
                            warn={warnOf('batch_no')}
                            hint={appendBatch ? `Appended to the coil number — ${Math.round((nx.batch_share || 0) * 100)}% of recent ${code} coils carry it` : batchField ? 'Stored in its own column for this customer' : 'Optional for this customer'}
                          >
                            <TextInput value={values.batch_no || ''} onChange={set('batch_no')} upper placeholder="e.g. H1A0822735" {...{ error: errOf('batch_no'), warn: warnOf('batch_no') }} />
                          </FieldShell>
                        </div>
                        {nx?.uses_sub_letters && coilMode === 'auto' && (
                          <FieldShell label="Sub-coil letter" hint={`Split lot of ${nx.prefix}-${String(nx.last?.num || 0).padStart(nx.pad, '0')}`}>
                            <TextInput value={sub} onChange={(x) => setSub(x.replace(/[^a-zA-Z]/g, '').slice(0, 1).toUpperCase())} placeholder="—" upper />
                          </FieldShell>
                        )}
                      </div>

                      {/* coil number composer */}
                      <div data-key="coil_no" className={clsx('rounded-xl border p-4 transition', v?.errors?.coil_no && (submitted || coilMode === 'manual') ? 'border-red-200 bg-red-50/40' : 'border-brand-100 bg-gradient-to-br from-brand-50/70 to-white')}>
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2 text-[12.5px] font-medium text-slate-700">
                            <ScanLine size={14} className="text-brand-600" /> {t.fields.find((f) => f.key === 'coil_no')?.header || 'Coil no.'}
                            <Badge tone={coilMode === 'auto' ? 'open' : 'warning'}>{coilMode === 'auto' ? 'Auto' : 'Manual'}</Badge>
                          </div>
                          <Button size="sm" variant="ghost" onClick={() => { if (coilMode === 'auto') { setManualCoil(v?.coil?.coil_no || ''); setCoilMode('manual') } else setCoilMode('auto') }}>
                            {coilMode === 'auto' ? <><Pencil size={12} /> Enter manually</> : <><Wand2 size={12} /> Back to auto</>}
                          </Button>
                        </div>
                        {coilMode === 'auto' ? (
                          <>
                            <div key={v?.coil?.coil_no} className="coil-flip mt-2 font-mono text-2xl font-semibold tracking-tight break-all text-brand-950">
                              {v?.coil?.coil_no || (nx?.need_prefix ? <span className="text-base text-amber-700">Assign a prefix below</span> : nx?.need_party ? <span className="text-base text-slate-400">Select the J/W customer</span> : <span className="text-slate-300">…</span>)}
                            </div>
                            {nx?.basis && <div className="mt-1 text-[11.5px] text-slate-500">{nx.basis}{nx.last?.date ? ` (${dmy(nx.last.date)})` : ''}</div>}
                            {nx?.need_prefix && (
                              <div className="mt-3 flex flex-wrap items-end gap-3">
                                <FieldShell label={`New coil prefix for ${values.party}`} error={v?.errors?.new_prefix && newPrefix ? v.errors.new_prefix : null} className="w-48">
                                  <TextInput value={newPrefix} onChange={(x) => setNewPrefix(x.toUpperCase().replace(/[^A-Z]/g, '').slice(0, 8))} upper placeholder={nx.suggested_prefix} />
                                </FieldShell>
                                <Button size="sm" variant="secondary" onClick={() => setNewPrefix(nx.suggested_prefix)} className="mb-0.5">Use {nx.suggested_prefix}</Button>
                                <p className="mb-1.5 text-[11px] text-slate-500">This J/W customer has no Navnidhi series in the sheet yet; the series starts at 01.</p>
                              </div>
                            )}
                          </>
                        ) : (
                          <div className="mt-2">
                            <Combo value={manualCoil} onChange={setManualCoil} minChars={2} placeholder="Type the full coil number"
                              error={v?.errors?.coil_no} emptyText="No existing coil — number is free"
                              loadOptions={(q, signal) => rm.autocomplete(q, undefined, signal).then((r) => r.map((x) => ({ value: x.coil_no, hint: `exists · ${x.customer_code}` })))} />
                            {v?.errors?.coil_no ? <p className="mt-1 text-[11.5px] font-medium text-red-600">{v.errors.coil_no}</p>
                              : <p className="mt-1 text-[11.5px] text-slate-500">Alphanumeric allowed. Duplicates are blocked across all customers.</p>}
                          </div>
                        )}
                      </div>

                      {fs.length > 0 && (
                        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                          {fs.map((f) => (
                            <div key={f.key} data-key={f.key}>
                              <TemplateField f={f} value={values[f.key]} set={set(f.key)} err={errOf(f.key)} warn={warnOf(f.key)} tpl={tpl} customer={code} />
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className={clsx('grid grid-cols-1 gap-4', sec.id === 'spec' ? 'sm:grid-cols-2 xl:grid-cols-3' : 'sm:grid-cols-2')}>
                      {[...fs, ...customs].map((f) => (
                        <div key={f.key} data-key={f.key} className={clsx(f.key === 'remarks' && 'sm:col-span-2')}>
                          <TemplateField f={f} value={values[f.key]} set={set(f.key)} err={errOf(f.key)} warn={warnOf(f.key)} tpl={tpl} customer={code} />
                        </div>
                      ))}
                    </div>
                  )}
                </Card>
              )
            })}

            {isMarket && (
              <p className="px-1 text-[11.5px] text-slate-400">Market job work: each J/W customer runs its own coil series ({(tpl.parties || []).filter((p) => p.prefix).length} series detected in the sheet).</p>
            )}
          </div>

          <div className="lg:col-span-4">
            <SummaryPanel v={v} validating={validating} customer={code} values={values} saving={saving}
              canCreate={can('rm.create')} onSave={() => save(false)} onSaveNext={() => save(true)} />
            <RecentList recent={recent} />
          </div>
        </div>
      )}

      <Modal
        open={!!confirm}
        onClose={() => setConfirm(null)}
        title="Confirm before committing"
        subtitle="These checks need an explicit confirmation. They will be stored with the entry in the audit trail."
        icon={ShieldAlert}
        tone="amber"
        footer={(
          <>
            <Button variant="secondary" onClick={() => setConfirm(null)}>Go back</Button>
            <Button autoFocus onClick={() => { const c = confirm; setConfirm(null); save(c.next, c.warnings.map((w) => w.code)) }}>
              <CheckCircle2 size={15} /> Confirm &amp; save
            </Button>
          </>
        )}
      >
        <ul className="space-y-2">
          {confirm?.warnings.map((w) => (
            <li key={w.code} className="flex gap-2 rounded-lg bg-amber-50 px-3 py-2.5 text-sm text-amber-900"><ShieldAlert size={15} className="mt-0.5 shrink-0 text-amber-600" />{w.message}</li>
          ))}
        </ul>
        {v?.coil?.coil_no && <p className="mt-3 text-xs text-slate-500">Coil <b className="font-mono text-slate-800">{v.coil.coil_no}</b> · {mt(Number(values.net_wt) || 0)} MT</p>}
      </Modal>
    </>
  )
}

function RecentList({ recent }) {
  if (!recent?.length) return null
  return (
    <Card className="mt-4">
      <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
        <span className="flex items-center gap-2 text-xs font-semibold text-slate-700"><Boxes size={14} className="text-brand-600" /> Recent app entries</span>
        <Link to="/rm?source=entry" className="text-[11px] font-medium text-brand-600 hover:underline">View all</Link>
      </div>
      <ul className="divide-y divide-slate-100">
        {recent.map((r) => (
          <li key={r.id} className="animate-fade flex items-center gap-3 px-5 py-2.5">
            <div className="min-w-0 flex-1">
              <Link to={`/rm?q=${encodeURIComponent(r.coil_no)}`} className={clsx('block truncate font-mono text-[12.5px] font-semibold hover:underline', r.status === 'reversed' ? 'text-slate-400 line-through' : 'text-slate-800')}>{r.coil_no}</Link>
              <div className="truncate text-[11px] text-slate-400">{r.customer_code}{r.party_name ? ` · ${r.party_name}` : ''} · {dmy(r.recv_date)} · {r.username || '—'}</div>
            </div>
            <span className="tabular text-[12.5px] font-semibold text-slate-700">{mt(r.net_wt)}</span>
          </li>
        ))}
      </ul>
    </Card>
  )
}

export default function RmEntry() {
  return (
    <RmGate>
      <EntryWorkspace />
    </RmGate>
  )
}

