import clsx from 'clsx'
import {
  Boxes, CheckCircle2, ClipboardCheck, Copy, Download, Factory, Loader2, PackageCheck, Plus, RotateCcw, Scale, Search, Send,
  Trash2, Wand2,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { LedgerTable, Notes, ReverseModal, Stat, StockChange, fmtDT, inputSm, n3 } from '../components/prod'
import { Modal } from '../components/rm/fields'
import { useToast } from '../components/Toast'
import { Badge, Button, Card, EmptyState, KpiCard, PageHeader, Segmented, Spinner, Tabs } from '../components/ui'
import { dmy, mt } from '../lib/format'
import { fgApi } from '../lib/fg'
import { todayIso } from '../lib/rm'
import { authUrl } from '../lib/session'
import { useAuth } from '../lib/auth'

let seq = 0
const newKey = () => `l${++seq}`
const lenText = (l) => (!l || String(l).toUpperCase() === 'COIL' ? 'COIL' : l)
// one FG row for a processing line; the process (condition) comes from the processing file
const lineFor = (r) => ({
  key: newKey(), proc_row: r.row, width: r.width, length: lenText(r.length), nos: r.nos ?? '', qty: '', planned: r.wip,
  process: (r.condition || '').toUpperCase(), packing: '', remarks: '',
})
const num = (v) => (v === '' || v == null || Number.isNaN(Number(v)) ? 0 : Number(v))
/** FG default-finishes a line when it reaches the open WIP within this much (same rule as the backend). */
const finishTol = (open) => Math.max(0.02, 0.05 * open)

// ---------------------------------------------------------------------------- FG form (one coil)
function FgForm({ coilId, onClose, onPosted }) {
  const toast = useToast()
  const [view, setView] = useState(null)
  const [err, setErr] = useState(null)
  const [lines, setLines] = useState([])
  const [pdate, setPdate] = useState(todayIso())
  const [pv, setPv] = useState(null)
  const [checking, setChecking] = useState(false)
  const [ack, setAck] = useState(false)
  const [posting, setPosting] = useState(false)
  const [finish, setFinish] = useState({})          // proc_row -> true (finished) / false (more packets to come)
  const abort = useRef(null)

  useEffect(() => {
    fgApi.coil(coilId).then((v) => {
      setView(v)
      setLines(v.proc.filter((r) => r.wip > 0.0005).map(lineFor))
    }).catch((e) => setErr(e.message))
  }, [coilId])

  const payload = useMemo(() => ({
    coil_id: coilId, process_date: pdate, finish,
    lines: lines.map((l) => ({ proc_row: l.proc_row, width: l.width, length: l.length, nos: l.nos === '' ? null : l.nos, qty: l.qty === '' ? null : l.qty, process: l.process, packing: l.packing, remarks: l.remarks })),
  }), [coilId, pdate, lines, finish])
  const filled = lines.length > 0 && lines.every((l) => l.qty !== '' && Number(l.qty) > 0)

  useEffect(() => {
    if (!view || !filled) { setPv(null); return undefined }
    const t = setTimeout(() => {
      abort.current?.abort()
      const ac = new AbortController()
      abort.current = ac
      setChecking(true)
      fgApi.preview(payload, ac.signal).then((r) => { setPv(r); setAck(false) }).catch((e) => { if (e.name !== 'AbortError') setPv({ ok: false, errors: [e.message] }) })
        .finally(() => setChecking(false))
    }, 350)
    return () => clearTimeout(t)
  }, [payload, filled, view])

  const set = (key, patch) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)))
  const split = (key) => setLines((ls) => {
    const i = ls.findIndex((l) => l.key === key)
    const copy = { ...ls[i], key: newKey(), qty: '', nos: ls[i].length !== 'COIL' ? ls[i].nos : '' }
    return [...ls.slice(0, i + 1), copy, ...ls.slice(i + 1)]
  })
  const remove = (key) => setLines((ls) => ls.filter((l) => l.key !== key))
  const addFree = () => setLines((ls) => [...ls, { key: newKey(), proc_row: null, width: '', length: 'COIL', nos: 1, qty: '', planned: null, process: '', packing: '', remarks: '' }])
  // the first empty row of every line gets what is still open on that line
  const fillBalance = () => setLines((ls) => {
    const used = {}
    ls.forEach((l) => { if (l.proc_row && l.qty !== '') used[l.proc_row] = (used[l.proc_row] || 0) + num(l.qty) })
    const filled = new Set()
    return ls.map((l) => {
      if (!l.proc_row || l.qty !== '' || filled.has(l.proc_row)) return l
      const bal = (l.planned || 0) - (used[l.proc_row] || 0)
      if (bal <= 0.0005) return l
      filled.add(l.proc_row)
      return { ...l, qty: bal.toFixed(3) }
    })
  })

  const post = async () => {
    setPosting(true)
    try {
      const r = await fgApi.post(payload)
      const t = r.totals || {}
      toast.success(`FG entered for ${r.batch.coil_no}`, `${r.excel.fg.count} row(s) added to ${r.excel.fg.sheet} · RM sheet row ${r.excel.rm.row} · ${t.finished ?? r.excel.processing.rows.length} line(s) finished${t.kept_open ? ` · ${t.kept_open} open with ${n3(t.wip_left)} MT WIP` : ''}`)
      onPosted?.(r)
      onClose()
    } catch (e) {
      toast.error('FG not saved', e.errors?.[0] || e.message)
    } finally { setPosting(false) }
  }

  const c = view?.coil
  const optional = view?.layout?.optional || []
  const done = view?.proc.filter((r) => r.wip <= 0.0005) || []
  const errs = pv?.errors || []
  const warns = pv?.warnings || []
  const usedRows = new Set(lines.map((l) => l.proc_row).filter(Boolean))
  const openRows = (view?.proc || []).filter((r) => r.wip > 0.0005)
  const leftOut = openRows.filter((r) => !usedRows.has(r.row))
  // running balance per processing line: every packet is taken off what is still open on that line
  const procBy = Object.fromEntries((view?.proc || []).map((r) => [r.row, r]))
  const running = {}
  const balAfter = {}
  lines.forEach((l) => {
    if (!l.proc_row) return
    running[l.proc_row] = (running[l.proc_row] || 0) + num(l.qty)
    balAfter[l.key] = (l.planned || 0) - running[l.proc_row]
  })
  const groups = [...usedRows].map((row) => {
    const r = procBy[row] || {}
    const open = r.wip ?? lines.find((l) => l.proc_row === row)?.planned ?? 0
    const made = running[row] || 0
    const auto = made >= open - finishTol(open)
    const srv = pv?.closing?.find((x) => x.row === row)
    const fin = finish[row] ?? (srv ? srv.finish : auto)
    return { row, r, open, made, bal: open - made, fin: made > open + 0.0005 ? true : fin, auto, forced: made > open + 0.0005,
      earlier: Math.max(0, (r.planned || 0) - open) }
  })
  return (
    <Modal open onClose={onClose} width="max-w-6xl" icon={PackageCheck}
      title={c ? `Enter FG · ${c.coil_no}` : 'Enter FG'}
      subtitle={c ? `${c.customer_code}${c.party_name ? ` · ${c.party_name}` : ''} · ${c.grade || '—'} · ${c.thick ?? '—'} × ${c.width ?? '—'} · net ${n3(c.net_wt)} MT · goes to ${view.layout.sheet || 'FG sheet'}` : ''}
      footer={view && (
        <>
          <div className="mr-auto text-[12px] text-slate-500">
            {pv?.ok ? <>Writes <b className="text-slate-700">{lines.length}</b> row(s) to {pv.sheet}, updates RM row of {c.coil_no}; {pv.totals.finished} line(s) finished{pv.totals.kept_open ? `, ${pv.totals.kept_open} stay open` : ''}.</> : 'Enter the weighed QTY of every finished size.'}
          </div>
          {warns.length > 0 && !errs.length && (
            <label className="flex cursor-pointer items-center gap-2 text-[12.5px] text-amber-800">
              <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} className="h-4 w-4 accent-amber-600" />
              Checked {warns.length} warning{warns.length > 1 ? 's' : ''}
            </label>
          )}
          <Button onClick={post} disabled={!pv?.ok || checking || posting || (warns.length > 0 && !ack)}>
            {posting ? <Loader2 size={15} className="animate-spin" /> : <Send size={15} />} {posting ? 'Posting…' : 'Post FG'}
          </Button>
        </>
      )}>
      {err && <Notes items={[err]} tone="error" />}
      {!view && !err && <Spinner />}
      {view && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            <Stat label="WIP (RM sheet)" value={n3(c.wip)} />
            <Stat label="Open processing lines" value={openRows.length} sub={`${n3(openRows.reduce((s, r) => s + r.wip, 0))} MT`} />
            <Stat label="FG now" value={n3(c.avail_fg)} />
            <Stat label="Dispatched" value={n3(c.dispatched)} />
            <div className="rounded-lg border border-slate-200 bg-white px-3 py-2">
              <div className="text-[10.5px] font-semibold tracking-wide text-slate-400 uppercase">Process date</div>
              <input type="date" value={pdate} max={todayIso()} onChange={(e) => setPdate(e.target.value)} className="mt-0.5 h-7 w-full rounded border border-slate-200 px-1.5 text-[13px] outline-none focus:border-brand-500" />
            </div>
          </div>

          <div>
            <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
              <div className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Finished sizes → {view.layout.sheet}</div>
              <div className="flex gap-2">
                <Button size="sm" variant="secondary" onClick={fillBalance} title="Put the open balance of each line into its first empty row"><Wand2 size={13} /> Fill balance</Button>
                <Button size="sm" variant="secondary" onClick={addFree}><Plus size={13} /> Add size</Button>
              </div>
            </div>
            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full text-[12.5px]">
                <thead className="bg-slate-50 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
                  <tr>
                    <th className="px-2.5 py-1.5 text-left">Proc. row</th>
                    <th className="px-2.5 py-1.5 text-right" title="WIP still open on the processing line">Open WIP</th>
                    <th className="px-2.5 py-1.5 text-left">Width</th>
                    <th className="px-2.5 py-1.5 text-left">Length</th>
                    <th className="px-2.5 py-1.5 text-right">Nos</th>
                    <th className="px-2.5 py-1.5 text-right">FG QTY (MT)</th>
                    <th className="px-2.5 py-1.5 text-right" title="Open WIP of the line left after this row">Balance</th>
                    {optional.includes('process') && <th className="px-2.5 py-1.5 text-left">Process</th>}
                    {optional.includes('packing') && <th className="px-2.5 py-1.5 text-left">Packing</th>}
                    {optional.includes('remarks') && <th className="px-2.5 py-1.5 text-left">Remarks</th>}
                    <th className="w-16" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {lines.map((l, i) => {
                    const bal = balAfter[l.key]
                    const firstOfLine = l.proc_row && lines.findIndex((x) => x.proc_row === l.proc_row) === i
                    const balBefore = bal !== undefined ? bal + num(l.qty) : null
                    return (
                      <tr key={l.key} className="hover:bg-slate-50/60">
                        <td className="px-2.5 py-1.5 font-mono text-[11.5px] text-slate-500">{l.proc_row || <Badge tone="warning">no line</Badge>}</td>
                        <td className={clsx('tabular px-2.5 py-1.5 text-right', firstOfLine ? 'text-slate-600' : 'text-slate-400')}>{l.proc_row ? n3(balBefore) : '—'}</td>
                        <td className="px-2.5 py-1.5"><input value={l.width} onChange={(e) => set(l.key, { width: e.target.value.toUpperCase() })} className={clsx(inputSm, 'w-24')} placeholder="1250" /></td>
                        <td className="px-2.5 py-1.5"><input value={l.length} onChange={(e) => set(l.key, { length: e.target.value.toUpperCase() })} className={clsx(inputSm, 'w-20')} placeholder="COIL" /></td>
                        <td className="px-2.5 py-1.5 text-right"><input value={l.nos} inputMode="decimal" onChange={(e) => set(l.key, { nos: e.target.value })} className={clsx(inputSm, 'w-14 text-right')} /></td>
                        <td className="px-2.5 py-1.5 text-right">
                          <input value={l.qty} inputMode="decimal" autoFocus={l === lines[0]} onChange={(e) => set(l.key, { qty: e.target.value })}
                            placeholder={balBefore != null && balBefore > 0.0005 ? n3(balBefore) : '0.000'} className={clsx(inputSm, 'w-24 text-right font-semibold')} />
                        </td>
                        <td className={clsx('tabular px-2.5 py-1.5 text-right font-medium', bal === undefined ? 'text-slate-300' : bal < -0.0005 ? 'text-amber-700' : bal <= 0.0005 ? 'text-emerald-700' : 'text-slate-700')}>
                          {bal === undefined ? '—' : l.qty === '' ? <span className="text-slate-300">{n3(bal)}</span> : n3(bal)}
                        </td>
                        {optional.includes('process') && <td className="px-2.5 py-1.5"><input value={l.process} title={l.process} onChange={(e) => set(l.key, { process: e.target.value.toUpperCase() })} className={clsx(inputSm, 'w-44')} placeholder="from processing file" /></td>}
                        {optional.includes('packing') && <td className="px-2.5 py-1.5"><input value={l.packing} onChange={(e) => set(l.key, { packing: e.target.value.toUpperCase() })} className={clsx(inputSm, 'w-24')} placeholder="optional" /></td>}
                        {optional.includes('remarks') && <td className="px-2.5 py-1.5"><input value={l.remarks} onChange={(e) => set(l.key, { remarks: e.target.value.toUpperCase() })} className={clsx(inputSm, 'w-28')} placeholder="optional" /></td>}
                        <td className="px-1.5 py-1.5 whitespace-nowrap text-right">
                          {l.proc_row && <button title="Another FG row for this line (packet / part coil)" onClick={() => split(l.key)} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-brand-600"><Copy size={14} /></button>}
                          <button title="Remove" onClick={() => remove(l.key)} className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"><Trash2 size={14} /></button>
                        </td>
                      </tr>
                    )
                  })}
                  {lines.length === 0 && <tr><td colSpan={10} className="px-3 py-6 text-center text-slate-400">No finished sizes — add one.</td></tr>}
                </tbody>
              </table>
            </div>
            <p className="mt-1.5 text-[11.5px] text-slate-500">
              One FG row per finished size, like the sheets: slitting → one row per width with length COIL (balance strip as e.g. <span className="font-mono">40-BAL</span>);
              CTL → length in mm, use <Copy size={11} className="inline" /> for one row per packet — each packet is taken off the line's open WIP.
              Process is taken from the processing file.
            </p>
            {groups.length > 0 && (
              <div className="mt-3 grid gap-2 md:grid-cols-2">
                {groups.map((g) => (
                  <div key={g.row} className={clsx('rounded-lg border px-3 py-2.5 text-[12px]', g.fin ? 'border-slate-200 bg-white' : 'border-sky-200 bg-sky-50/50')}>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11.5px] text-slate-500">Row {g.row}</span>
                      <span className="font-semibold text-slate-800">{g.r.width} × {lenText(g.r.length)}</span>
                      <span className="ml-auto truncate text-[11px] text-slate-500" title={g.r.condition}>{g.r.condition || '—'}</span>
                    </div>
                    <div className="tabular mt-1.5 grid grid-cols-4 gap-2 text-[11.5px]">
                      <div><div className="text-[10px] text-slate-400 uppercase">Plan</div>{n3(g.r.planned ?? g.open)}</div>
                      <div><div className="text-[10px] text-slate-400 uppercase">Earlier FG</div>{n3(g.earlier)}</div>
                      <div><div className="text-[10px] text-slate-400 uppercase">This entry</div><b className="text-emerald-700">{n3(g.made)}</b></div>
                      <div><div className="text-[10px] text-slate-400 uppercase">{g.fin ? 'Scrap' : 'Stays in WIP'}</div>
                        <b className={g.fin ? (g.bal < -0.0005 ? 'text-amber-700' : 'text-rose-700') : 'text-sky-700'}>{n3(g.fin ? g.bal : Math.max(0, g.bal))}</b></div>
                    </div>
                    <div className="mt-2 flex gap-1 rounded-md bg-slate-100 p-0.5 text-[11.5px]">
                      <button disabled={g.forced} onClick={() => setFinish((f) => ({ ...f, [g.row]: false }))}
                        className={clsx('flex-1 rounded px-2 py-1', !g.fin ? 'bg-white font-semibold text-sky-800 shadow-sm' : 'text-slate-500 hover:text-slate-700', g.forced && 'cursor-not-allowed opacity-50')}>
                        More packets to come
                      </button>
                      <button onClick={() => setFinish((f) => ({ ...f, [g.row]: true }))}
                        className={clsx('flex-1 rounded px-2 py-1', g.fin ? 'bg-white font-semibold text-slate-800 shadow-sm' : 'text-slate-500 hover:text-slate-700')}>
                        Line finished{g.bal > 0.0005 ? ` · ${n3(g.bal)} to scrap` : ''}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
            {leftOut.length > 0 && (
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[12px] text-slate-600">
                Stays in WIP:
                {leftOut.map((r) => (
                  <button key={r.row} onClick={() => setLines((ls) => [...ls, lineFor(r)])}
                    className="rounded-md border border-dashed border-slate-300 px-2 py-0.5 font-mono text-[11.5px] hover:border-brand-400 hover:text-brand-700">
                    + row {r.row} · {r.width} × {lenText(r.length)} · {n3(r.wip)}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
            <div className="space-y-2">
              {checking && <div className="flex items-center gap-2 text-[12px] text-slate-500"><Loader2 size={13} className="animate-spin" /> Checking…</div>}
              {!filled && <Notes tone="info" items={['Type the FG weight of every row to see the stock change and checks.']} />}
              <Notes items={errs} tone="error" />
              <Notes items={warns} tone="warn" />
              <Notes items={pv?.info} tone="info" />
              {pv?.totals && (
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <Stat label="Taken out of WIP" value={n3(pv.totals.planned)} />
                  <Stat label="FG made" value={n3(pv.totals.actual)} tone="text-emerald-700" />
                  <Stat label="Process loss → scrap" value={n3(pv.totals.loss)} tone={pv.totals.loss > 0.0005 ? 'text-rose-700' : 'text-slate-900'} />
                  <Stat label="Stays in WIP" value={n3(pv.totals.wip_left ?? 0)} tone="text-sky-700" sub={pv.totals.kept_open ? `${pv.totals.kept_open} line(s) open` : 'all lines finished'} />
                </div>
              )}
              {(view.fg.length > 0 || done.length > 0) && (
                <details className="rounded-lg border border-slate-200 px-3 py-2 text-[12px]">
                  <summary className="cursor-pointer font-medium text-slate-600">Already in the files: {view.fg.length} FG row(s), {done.length} closed processing line(s)</summary>
                  <div className="mt-2 space-y-1 font-mono text-[11.5px] text-slate-600">
                    {view.fg.map((r) => <div key={`f${r.row}`}>FG row {r.row} · {r.width} × {r.length} · {n3(r.qty)} · {r.status === 'PENDING' ? 'pending' : r.invoice || r.status.toLowerCase()}</div>)}
                    {done.map((r) => <div key={`p${r.row}`} className="text-slate-400">Proc. row {r.row} · {r.width} × {lenText(r.length)} · planned {n3(r.planned)} · {r.disp != null ? `dispatched ${n3(r.disp)}` : 'FG made'}</div>)}
                  </div>
                </details>
              )}
            </div>
            <StockChange before={pv?.before || c} after={pv?.after || c} fields={['wip', 'avail_fg', 'scrap']} title={`${view.coil.customer_code} RM sheet`} />
          </div>
        </div>
      )}
    </Modal>
  )
}

// ---------------------------------------------------------------------------- WIP queue
function Queue({ reloadKey, onPick }) {
  const [data, setData] = useState(null)
  const [q, setQ] = useState('')
  const [cust, setCust] = useState('all')
  useEffect(() => { setData(null); fgApi.queue().then(setData).catch((e) => setData({ error: e.message, rows: [], kpis: {} })) }, [reloadKey])
  const rows = useMemo(() => {
    const k = q.trim().toUpperCase().replace(/[\s-]/g, '')
    return (data?.rows || []).filter((r) => (cust === 'all' || r.customer === cust)
      && (!k || r.coil_no.toUpperCase().replace(/[\s-]/g, '').includes(k) || r.wo_short.some((w) => w.toUpperCase().includes(k))))
  }, [data, q, cust])
  const k = data?.kpis || {}
  const custs = Object.entries(data?.customers || {}).sort((a, b) => b[1] - a[1])
  return (
    <div className="space-y-5">
      <div className="stagger grid grid-cols-2 gap-3 lg:grid-cols-4">
        <KpiCard label="Coils in WIP" value={k.coils ?? 0} unit="" icon={Factory} color="#1d4f88" sub={`${k.lines ?? 0} open processing lines`} />
        <KpiCard label="WIP waiting for FG" value={mt(k.wip ?? 0)} icon={Scale} color="#f59e0b" sub="from the processing file" />
        <KpiCard label="FG entries posted" value={k.posted ?? 0} unit="" icon={ClipboardCheck} color="#10b981" sub={`${k.today ?? 0} today`} />
        <KpiCard label="FG made in the app" value={mt(k.fg_made ?? 0)} icon={Boxes} color="#6366f1" sub="sum of posted entries" />
      </div>
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div className="relative w-full max-w-sm">
            <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search coil or WO no.…"
              className="h-9 w-full rounded-lg border border-slate-200 pr-3 pl-9 text-sm outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10" />
          </div>
          <Segmented options={[{ id: 'all', label: `All ${data?.rows?.length ?? ''}` }, ...custs.map(([c_, n]) => ({ id: c_, label: `${c_} ${n}` }))]} value={cust} onChange={setCust} />
        </div>
        {!data ? <Spinner /> : data.error ? <div className="p-4"><Notes items={[data.error]} tone="error" /></div> : rows.length === 0 ? (
          <EmptyState icon={CheckCircle2} title="Nothing waiting for FG" message="Coils appear here once a work order puts them into WIP." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-[13px]">
              <thead className="border-b border-slate-100 bg-slate-50/60 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-2 text-left">Coil</th><th className="px-4 py-2 text-left">Customer</th><th className="px-4 py-2 text-left">Planned on</th>
                  <th className="px-4 py-2 text-left">Work order</th><th className="px-4 py-2 text-right">Lines</th><th className="px-4 py-2 text-right">WIP (MT)</th>
                  <th className="px-4 py-2 text-left">Checks</th><th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((r) => (
                  <tr key={r.coil_id || r.coil_no} className="transition hover:bg-brand-50/40">
                    <td className="px-4 py-2.5"><div className="font-mono text-[12.5px] font-semibold text-slate-900">{r.coil_no}</div><div className="text-[11.5px] text-slate-500">{r.grade} · {r.thick} mm{r.party ? ` · ${r.party}` : ''}</div></td>
                    <td className="px-4 py-2.5"><Badge tone="open">{r.customer || '?'}</Badge></td>
                    <td className="px-4 py-2.5 text-slate-600">{dmy(r.plan_date)}<div className={clsx('text-[11.5px]', r.days > 7 ? 'text-amber-700' : 'text-slate-400')}>{r.days} day{r.days === 1 ? '' : 's'} ago</div></td>
                    <td className="px-4 py-2.5 text-[12px] text-slate-600">{r.wo_short.join(', ') || '—'}</td>
                    <td className="tabular px-4 py-2.5 text-right">{r.lines}</td>
                    <td className="tabular px-4 py-2.5 text-right font-semibold text-slate-900">{n3(r.wip)}</td>
                    <td className="px-4 py-2.5">
                      {r.flags.includes('not_in_register') ? <Badge tone="critical">Not in RM register</Badge>
                        : r.flags.includes('rm_wip_differs') ? <Badge tone="warning">RM WIP {n3(r.rm_wip)}</Badge> : <Badge tone="ok" dot>OK</Badge>}
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <Button size="sm" onClick={() => onPick(r)} disabled={!r.coil_id}><PackageCheck size={14} /> Enter FG</Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  )
}

// ---------------------------------------------------------------------------- posted entries
function EntryDetail({ id, onClose, onChanged }) {
  const { isAdmin } = useAuth()
  const toast = useToast()
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  const [rev, setRev] = useState(false)
  const load = useCallback(() => { setD(null); fgApi.detail(id).then(setD).catch((e) => setErr(e.message)) }, [id])
  useEffect(() => { load() }, [load])
  const b = d?.batch
  return (
    <Modal open onClose={onClose} width="max-w-4xl" icon={PackageCheck}
      title={b ? `FG entry #${b.id} · ${b.coil_no}` : 'FG entry'}
      subtitle={b ? `${b.customer_code} · processed ${dmy(b.process_date)} · posted ${fmtDT(b.created_at)} by ${b.created_by_name}` : ''}
      footer={b && (
        <>
          <Button as="a" href={authUrl(d.downloads.customer)} variant="secondary" size="sm"><Download size={14} /> {b.customer_code} stock file</Button>
          <Button as="a" href={authUrl(d.downloads.processing)} variant="secondary" size="sm"><Download size={14} /> Processing file</Button>
          <div className="flex-1" />
          {b.status === 'posted' && (d.can.reverse
            ? <Button variant="danger" size="sm" onClick={() => setRev(true)}><RotateCcw size={14} /> Reverse</Button>
            : isAdmin && <span className="text-[12px] text-slate-500">Dispatched rows — reverse the dispatch first</span>)}
        </>
      )}>
      {err && <Notes items={[err]} tone="error" />}
      {!d && !err && <Spinner />}
      {b && (
        <div className="space-y-4">
          {b.status === 'reversed' && <Notes tone="warn" items={[`Reversed ${fmtDT(b.reversed_at)} by ${b.reversed_by_name || '—'} — ${b.reversal_reason}`]} />}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Stat label="Taken out of WIP" value={n3(b.planned)} />
            <Stat label="FG made" value={n3(b.actual)} tone="text-emerald-700" />
            <Stat label="Loss → scrap" value={n3((b.after?.scrap ?? 0) - (b.before?.scrap ?? 0))} />
            <Stat label="FG rows" value={b.rows_count} />
          </div>
          <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full text-[12.5px]">
                <thead className="bg-slate-50 text-[10.5px] font-semibold text-slate-500 uppercase">
                  <tr><th className="px-3 py-1.5 text-left">FG row</th><th className="px-3 py-1.5 text-left">Width</th><th className="px-3 py-1.5 text-left">Length</th><th className="px-3 py-1.5 text-right">Nos</th><th className="px-3 py-1.5 text-right">QTY</th><th className="px-3 py-1.5 text-left">Status</th></tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {d.rows.map((r) => (
                    <tr key={r.id}>
                      <td className="px-3 py-1.5 font-mono text-[11.5px] text-slate-500">{r.wb_row ?? '—'}</td>
                      <td className="px-3 py-1.5 font-medium">{r.width}</td>
                      <td className="px-3 py-1.5">{r.length}</td>
                      <td className="tabular px-3 py-1.5 text-right">{r.nos ?? '—'}</td>
                      <td className="tabular px-3 py-1.5 text-right font-semibold">{n3(r.qty)}</td>
                      <td className="px-3 py-1.5">{r.status === 'dispatched' ? <Badge tone="open">Dispatched</Badge> : r.status === 'reversed' ? <Badge tone="closed">Reversed</Badge> : <Badge tone="ok" dot>Pending dispatch</Badge>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <StockChange before={b.before} after={b.after} fields={['wip', 'avail_fg', 'scrap']} />
          </div>
          {d.proc_lines.length > 0 && (
            <div className="text-[12px] text-slate-600">
              <span className="font-semibold text-slate-500 uppercase">Processing lines closed:</span>{' '}
              {d.proc_lines.map((p) => `row ${p.wb_row ?? '—'} (${p.width}, WIP ${n3(p.wip_before)} → ${n3(p.wip_after ?? 0)}${Number(p.wip_after) > 0.0005 ? ', open' : ', finished'})`).join(' · ')}
            </div>
          )}
          <LedgerTable rows={d.ledger} cols={['d_wip', 'd_fg', 'd_scrap']} />
        </div>
      )}
      <ReverseModal open={rev} onClose={() => setRev(false)} title={`Reverse FG entry #${b?.id}`}
        subtitle="Removes its FG rows, puts the WIP back on the processing lines and restores the RM row."
        note="Allowed only while none of its FG rows has been dispatched and the coil is unchanged since."
        run={async (reason) => { await fgApi.reverse(b.id, reason); toast.success(`FG entry #${b.id} reversed`, `${b.coil_no} is back in WIP`); load(); onChanged?.() }} />
    </Modal>
  )
}

function Posted({ reloadKey, openId, setOpenId }) {
  const [data, setData] = useState(null)
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('all')
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const t = setTimeout(() => fgApi.list({ q, status: status === 'all' ? undefined : status }).then(setData).catch(() => setData({ rows: [] })), 200)
    return () => clearTimeout(t)
  }, [q, status, reloadKey, tick])
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
        <div className="relative w-full max-w-sm">
          <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search coil…"
            className="h-9 w-full rounded-lg border border-slate-200 pr-3 pl-9 text-sm outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-500/10" />
        </div>
        <Segmented options={[{ id: 'all', label: 'All' }, { id: 'posted', label: 'Posted' }, { id: 'reversed', label: 'Reversed' }]} value={status} onChange={setStatus} />
      </div>
      {!data ? <Spinner /> : data.rows.length === 0 ? (
        <EmptyState icon={PackageCheck} title="No FG entries yet" message="Posted FG entries appear here with their FG rows, RM change and a reversal." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead className="border-b border-slate-100 bg-slate-50/60 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
              <tr>
                <th className="px-4 py-2 text-left">#</th><th className="px-4 py-2 text-left">Coil</th><th className="px-4 py-2 text-left">Customer</th><th className="px-4 py-2 text-left">Process date</th>
                <th className="px-4 py-2 text-left">Sizes</th><th className="px-4 py-2 text-right">WIP closed</th><th className="px-4 py-2 text-right">FG</th>
                <th className="px-4 py-2 text-left">Status</th><th className="px-4 py-2 text-left">Posted</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.rows.map((r) => (
                <tr key={r.id} onClick={() => setOpenId(r.id)} className={clsx('cursor-pointer transition hover:bg-brand-50/40', r.status === 'reversed' && 'opacity-60')}>
                  <td className="px-4 py-2.5 text-slate-500">{r.id}</td>
                  <td className="px-4 py-2.5 font-mono text-[12px] font-semibold text-slate-900">{r.coil_no}</td>
                  <td className="px-4 py-2.5"><Badge tone="open">{r.customer_code}</Badge></td>
                  <td className="px-4 py-2.5 text-slate-600">{dmy(r.process_date)}</td>
                  <td className="max-w-[260px] truncate px-4 py-2.5 text-[12px] text-slate-600" title={r.sizes}>{r.sizes}</td>
                  <td className="tabular px-4 py-2.5 text-right">{n3(r.planned)}</td>
                  <td className="tabular px-4 py-2.5 text-right font-semibold text-emerald-700">+{n3(r.actual)}</td>
                  <td className="px-4 py-2.5">{r.status === 'reversed' ? <Badge tone="warning" dot>Reversed</Badge> : r.dispatched_rows > 0 ? <Badge tone="open" dot>{r.dispatched_rows} dispatched</Badge> : <Badge tone="ok" dot>Posted</Badge>}</td>
                  <td className="px-4 py-2.5 text-[12px] text-slate-500">{fmtDT(r.created_at)}<div>{r.created_by_name}</div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {openId && <EntryDetail id={openId} onClose={() => setOpenId(null)} onChanged={() => setTick((t) => t + 1)} />}
    </Card>
  )
}

// ---------------------------------------------------------------------------- page
export default function FgEntry() {
  const [sp, setSp] = useSearchParams()
  const tab = sp.get('tab') === 'posted' ? 'posted' : 'queue'
  const openId = sp.get('entry') ? Number(sp.get('entry')) : null
  const coilParam = sp.get('coil') ? Number(sp.get('coil')) : null
  const [reloadKey, setReloadKey] = useState(0)
  const [count, setCount] = useState(undefined)
  useEffect(() => { fgApi.list({ status: 'posted' }).then((d) => setCount(d.rows.length)).catch(() => {}) }, [reloadKey])
  const upd = (f) => setSp((p) => { const n = new URLSearchParams(p); f(n); return n })
  return (
    <div>
      <PageHeader
        eyebrow="Production"
        title="FG Entry"
        subtitle="Close WIP into finished goods — FG rows, the RM sheet and the processing file are updated together."
        actions={<Button as={Link} to="/dispatch" variant="secondary"><Send size={15} /> Dispatch</Button>}
      />
      <div className="mb-5">
        <Tabs tabs={[{ id: 'queue', label: 'Waiting for FG' }, { id: 'posted', label: 'FG entries', count }]} value={tab}
          onChange={(t) => upd((n) => { n.set('tab', t); n.delete('entry') })} />
      </div>
      {tab === 'queue'
        ? <Queue reloadKey={reloadKey} onPick={(r) => upd((n) => n.set('coil', r.coil_id))} />
        : <Posted reloadKey={reloadKey} openId={openId} setOpenId={(id) => upd((n) => { if (id) n.set('entry', id); else n.delete('entry') })} />}
      {coilParam && (
        <FgForm key={coilParam} coilId={coilParam} onClose={() => upd((n) => n.delete('coil'))} onPosted={() => setReloadKey((k) => k + 1)} />
      )}
    </div>
  )
}
