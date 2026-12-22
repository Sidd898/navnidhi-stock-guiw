import clsx from 'clsx'
import { ArrowRight, CheckCircle2, Factory, FileSpreadsheet, Search, Tags, TriangleAlert, WandSparkles } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api'
import { int, longDate } from '../lib/format'
import { useSnapshot } from '../lib/snapshot'
import { Modal } from './rm/fields'
import { useToast } from './Toast'
import { Badge, Button, Card, CardHeader, Segmented, Spinner } from './ui'


/** Reconciliation card: customers whose FG sheet / processing file write coil names differently from the RM sheet. */
export function CoilNamesCard() {
  const { version, refresh, date, snapshots } = useSnapshot()
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const [open, setOpen] = useState(null)
  const [tick, setTick] = useState(0)
  const latest = snapshots?.[0]?.date

  useEffect(() => {
    let alive = true
    setState((s) => ({ ...s, loading: true, error: null }))
    api.coilNames()
      .then((data) => alive && setState({ data, error: null, loading: false }))
      .catch((error) => alive && setState({ data: null, error, loading: false }))
    return () => { alive = false }
  }, [version, tick])

  const { data, error, loading } = state
  const rows = data?.customers || []
  const totals = rows.reduce((a, c) => ({ coils: a.coils + c.coils, cells: a.cells + c.fg_cells + c.proc_cells }), { coils: 0, cells: 0 })

  return (
    <Card className="mt-6">
      <CardHeader
        title="Coil names"
        icon={Tags}
        subtitle={data ? `The RM sheet name is the correct name — FG sheet and processing file must write every coil exactly as the RM sheet does · files of ${longDate(data.date)}${date && latest && date !== latest ? ' (latest upload)' : ''}` : 'FG sheet and processing file against the RM sheet'}
        action={rows.length > 0 && <Badge tone="warning" dot>{int(totals.coils)} coils · {int(totals.cells)} cells</Badge>}
      />
      {loading && !data ? <div className="px-5 py-6"><Spinner label="Checking coil names…" /></div>
        : error ? <div className="px-5 py-5 text-sm text-red-600">{error.message}</div>
          : rows.length === 0 ? (
            <div className="flex items-center gap-3 px-5 py-5 text-sm text-slate-600">
              <CheckCircle2 size={18} className="text-emerald-600" /> Every FG and processing coil name matches its RM sheet.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-y border-slate-100 bg-slate-50/70 text-left text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                    <th className="px-5 py-2.5">Customer</th>
                    <th className="px-3 py-2.5 text-right">Coils</th>
                    <th className="px-3 py-2.5 text-right">FG cells</th>
                    <th className="px-3 py-2.5 text-right">Processing cells</th>
                    <th className="px-3 py-2.5 text-right">Needs review</th>
                    <th className="px-5 py-2.5" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {rows.map((c) => (
                    <tr key={c.code} className="hover:bg-slate-50/60">
                      <td className="px-5 py-3">
                        <div className="font-medium text-slate-900">{c.name}</div>
                        <div className="text-[11px] text-slate-400">{c.code}</div>
                      </td>
                      <td className="px-3 py-3 text-right tabular-nums font-semibold text-slate-900">{int(c.coils)}</td>
                      <td className="px-3 py-3 text-right tabular-nums text-slate-700">{int(c.fg_cells)}</td>
                      <td className="px-3 py-3 text-right tabular-nums text-slate-700">{int(c.proc_cells)}</td>
                      <td className="px-3 py-3 text-right">{c.review ? <Badge tone="warning">{c.review}</Badge> : <span className="text-slate-300">—</span>}</td>
                      <td className="px-5 py-3 text-right">
                        <Button size="sm" onClick={() => setOpen(c.code)} disabled={!c.coils}>
                          <WandSparkles size={14} /> Fix coil names
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      {open && (
        <CoilNameFixModal code={open} onClose={() => setOpen(null)}
          onDone={() => { setOpen(null); setTick((t) => t + 1); refresh() }} />
      )}
    </Card>
  )
}

function CoilNameFixModal({ code, onClose, onDone }) {
  const toast = useToast()
  const [p, setP] = useState(null)
  const [err, setErr] = useState(null)
  const [sel, setSel] = useState(new Set())
  const [where, setWhere] = useState('all')
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.coilNamesPreview(code)
      .then((d) => { setP(d); setSel(new Set(d.coils.map((g) => g.key))) })
      .catch(setErr)
  }, [code])

  const shown = useMemo(() => {
    if (!p) return []
    const s = q.trim().toUpperCase().replace(/\s+/g, '')
    return p.coils.filter((g) => (where === 'all' || g[where].length > 0)
      && (!s || [g.rm_coil, ...g.old_names].some((n) => n.toUpperCase().replace(/\s+/g, '').includes(s))))
  }, [p, where, q])

  const chosen = p ? p.coils.filter((g) => sel.has(g.key)) : []
  const cells = chosen.reduce((a, g) => ({ fg: a.fg + g.fg.length, proc: a.proc + g.proc.length }), { fg: 0, proc: 0 })
  const allShown = shown.length > 0 && shown.every((g) => sel.has(g.key))
  const toggleShown = () => setSel((cur) => {
    const n = new Set(cur)
    shown.forEach((g) => (allShown ? n.delete(g.key) : n.add(g.key)))
    return n
  })
  const toggle = (k) => setSel((cur) => { const n = new Set(cur); n.has(k) ? n.delete(k) : n.add(k); return n })

  const apply = async () => {
    setBusy(true)
    try {
      const r = await api.coilNamesApply(code, chosen.map((g) => g.key))
      toast.success(`Coil names fixed for ${p.name}`, `${int(r.coils)} coil(s) · ${int(r.fg_cells)} FG-sheet and ${int(r.proc_cells)} processing-file cell(s) now match the RM sheet`)
      if (r.skipped?.length) {
        toast.warning(`${r.skipped.length} cell(s) skipped`, 'They were changed by someone else after the preview — open the preview again to check them')
      }
      onDone()
    } catch (e) {
      toast.error('Coil names not changed', e.message)
      setBusy(false)
    }
  }

  const nFg = p ? p.coils.filter((g) => g.fg.length).length : 0
  const nProc = p ? p.coils.filter((g) => g.proc.length).length : 0
  return (
    <Modal open onClose={busy ? undefined : onClose} width="max-w-6xl" icon={WandSparkles}
      title={p ? `Fix coil names · ${p.name}` : 'Fix coil names'}
      subtitle="Preview — nothing is changed until you apply. The RM sheet name is the correct name: every FG-sheet and processing-file name below is replaced by it."
      footer={p && (
        <>
          <div className="mr-auto text-xs text-slate-500">
            {int(chosen.length)} of {int(p.coils.length)} coils selected · <b className="text-slate-700">{int(cells.fg)}</b> FG cells in {p.fg_sheet || 'FG sheet'} · <b className="text-slate-700">{int(cells.proc)}</b> cells in the processing file
          </div>
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button onClick={apply} disabled={busy || chosen.length === 0}>
            <WandSparkles size={15} /> {busy ? 'Applying…' : `Apply ${int(cells.fg + cells.proc)} changes`}
          </Button>
        </>
      )}>
      {err ? <div className="text-sm text-red-600">{err.message}</div> : !p ? <Spinner label="Building preview…" /> : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-3">
            <Stat icon={Tags} label="Coils to rename" value={p.coils.length} />
            <Stat icon={FileSpreadsheet} label={`FG sheet · ${p.fg_sheet || '—'}`} value={p.fg_cells} />
            <Stat icon={Factory} label="Processing file" value={p.proc_cells} hint={p.proc_file} />
          </div>

          {p.review.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-3.5">
              <div className="flex items-center gap-2 text-sm font-semibold text-amber-900">
                <TriangleAlert size={16} /> {p.review.length} name(s) need a manual check — not changed by this fix
              </div>
              <div className="mt-2 space-y-2">
                {p.review.map((r) => (
                  <div key={r.written} className="rounded-lg bg-white/70 px-3 py-2 text-xs text-slate-700 ring-1 ring-amber-200/70">
                    <span className="font-mono font-semibold">{r.written}</span>
                    <span className="text-slate-500"> · {r.fg_rows.length ? `FG rows ${r.fg_rows.join(', ')}` : ''}{r.fg_rows.length && r.proc_rows.length ? ' · ' : ''}{r.proc_rows.length ? `processing rows ${r.proc_rows.join(', ')}` : ''} fits:</span>
                    <ul className="mt-1 space-y-0.5">
                      {r.candidates.map((c) => (
                        <li key={`${c.coil}-${c.row}`}><span className="font-mono">{c.coil}</span> <span className="text-slate-400">(RM row {c.row ?? '—'})</span> — {c.why.join('; ') || 'no distinguishing evidence'}</li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-3">
            <Segmented value={where} onChange={setWhere}
              options={[{ id: 'all', label: `All coils · ${p.coils.length}` }, { id: 'fg', label: `In FG sheet · ${nFg}` }, { id: 'proc', label: `In processing file · ${nProc}` }]} />
            <div className="relative ml-auto w-full sm:w-64">
              <Search size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a coil…"
                className="h-9 w-full rounded-lg border-0 bg-white pl-8 pr-3 text-sm text-slate-800 ring-1 ring-inset ring-slate-200 placeholder:text-slate-400 focus:ring-2 focus:ring-brand-500" />
            </div>
          </div>

          <div className="overflow-hidden rounded-xl ring-1 ring-slate-200">
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-slate-50 text-left text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  <th className="w-10 px-3 py-2.5">
                    <input type="checkbox" checked={allShown} onChange={toggleShown} className="h-4 w-4 rounded border-slate-300 accent-brand-700" aria-label="Select all shown" />
                  </th>
                  <th className="px-3 py-2.5">Written now (FG / processing)</th>
                  <th className="w-6 px-1 py-2.5" />
                  <th className="px-3 py-2.5">RM sheet name — will be written</th>
                  <th className="px-3 py-2.5">Where</th>
                  <th className="px-3 py-2.5">Note</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {shown.length === 0 && (
                  <tr><td colSpan={6} className="px-3 py-6 text-center text-sm text-slate-400">No coil matches this filter</td></tr>
                )}
                {shown.map((g) => (
                  <tr key={g.key} className={clsx('align-top transition', sel.has(g.key) ? 'bg-white' : 'bg-slate-50/70 text-slate-400')}>
                    <td className="px-3 py-2.5">
                      <input type="checkbox" checked={sel.has(g.key)} onChange={() => toggle(g.key)} className="h-4 w-4 rounded border-slate-300 accent-brand-700" aria-label={`Fix ${g.rm_coil}`} />
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="space-y-0.5">
                        {g.old_names.map((n) => <div key={n} className="whitespace-pre-wrap break-all font-mono text-xs text-red-700/90 line-through decoration-red-300">{n}</div>)}
                      </div>
                    </td>
                    <td className="px-1 py-3 text-slate-300"><ArrowRight size={14} /></td>
                    <td className="px-3 py-2.5">
                      <div className="break-all font-mono text-xs font-semibold text-emerald-800">{g.rm_coil}</div>
                      <div className="mt-0.5 text-[11px] text-slate-400">
                        {g.rm_row ? `RM row ${g.rm_row}` : 'RM register'}{g.recv_date ? ` · received ${g.recv_date.split('-').reverse().join('.')}` : ''}{g.thick ? ` · ${g.thick} × ${g.width}` : ''}
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-xs text-slate-600">
                      {g.fg.length > 0 && <div title={`FG rows ${g.fg.map((x) => x.row).join(', ')}`}>FG · {g.fg.length} row{g.fg.length > 1 ? 's' : ''} <span className="text-slate-400">({rowsText(g.fg)})</span></div>}
                      {g.proc.length > 0 && <div title={`Processing rows ${g.proc.map((x) => x.row).join(', ')}`}>Processing · {g.proc.length} row{g.proc.length > 1 ? 's' : ''} <span className="text-slate-400">({rowsText(g.proc)})</span></div>}
                    </td>
                    <td className="px-3 py-2.5 text-xs">
                      {g.how === 'evidence' ? (
                        <>
                          <span className="font-medium text-amber-700">RM sheet has more than one coil with this number</span>
                          <div className="mt-0.5 max-w-[17rem] text-[11px] leading-snug text-slate-500">This RM row is the one: {g.why.join(' · ')}</div>
                        </>
                      ) : <span className="text-slate-300">—</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Modal>
  )
}

function rowsText(list) {
  const r = list.map((x) => x.row)
  return r.length > 4 ? `${r.slice(0, 3).join(', ')} … ${r[r.length - 1]}` : r.join(', ')
}

function Stat({ icon: Icon, label, value, hint }) {
  return (
    <div className="flex items-center gap-3 rounded-xl bg-slate-50 px-3.5 py-3 ring-1 ring-inset ring-slate-200/70">
      <div className="rounded-lg bg-white p-2 text-brand-700 ring-1 ring-slate-200"><Icon size={16} /></div>
      <div className="min-w-0">
        <div className="text-lg font-semibold tabular-nums text-slate-900">{int(value)}</div>
        <div className="truncate text-[11px] text-slate-500" title={hint}>{label}</div>
      </div>
    </div>
  )
}
