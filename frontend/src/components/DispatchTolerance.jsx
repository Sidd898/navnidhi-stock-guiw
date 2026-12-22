import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, Loader2, OctagonAlert, Scale, Send } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Modal } from './rm/fields'
import { Button } from './ui'
import { Notes, inputSm, n3 } from './prod'
import { useToast } from './Toast'
import { dispatchApi } from '../lib/fg'

/**
 * Weight tolerance for dispatch: the FG weights come from the production reports, the billed weight is the weighed one.
 * Scrap adjustment = final dispatch qty − FG qty.  + : extra out of the coil's scrap · − : FG weight too high, back to scrap.
 */
export const TOL_DEFAULT = { plus_warn: 0.4, plus_danger: 0.5, minus_warn: 0.25, minus_danger: 0.3, pcs_spread: 0.2 }
const E = 0.0005

export function tolLevel(diff, R = TOL_DEFAULT) {
  if (diff > E) return diff > R.plus_danger + E ? 'danger' : diff > R.plus_warn + E ? 'warn' : 'ok'
  if (diff < -E) { const d = -diff; return d > R.minus_danger + E ? 'danger' : d > R.minus_warn + E ? 'warn' : 'ok' }
  return 'ok'
}
const FLAG = {
  ok: { cls: 'bg-emerald-50 text-emerald-700 ring-emerald-600/25', dot: 'bg-emerald-500', label: 'OK', icon: CheckCircle2 },
  warn: { cls: 'bg-amber-50 text-amber-800 ring-amber-500/40', dot: 'bg-amber-500', label: 'Warning', icon: AlertTriangle },
  danger: { cls: 'bg-red-50 text-red-700 ring-red-600/30', dot: 'bg-red-500', label: 'Danger', icon: OctagonAlert },
}

/** Line state: FG qty, final qty, mode (+ balance weight of a part row) → adjustment + level. */
export function lineState(fgQty, qty, mode, R, bal = null) {  // eslint-disable-line
  const q = Number(qty)
  if (qty === '' || qty == null || Number.isNaN(q)) return { diff: 0, level: 'ok', kind: 'none' }
  if (mode === 'part' && bal != null && bal !== '' && !Number.isNaN(Number(bal))) {
    // part row whose balance keeps its own weight (billing spread): scrap = dispatched + balance − FG
    const b = Number(bal)
    const diff = q + b - fgQty
    return { diff: Math.abs(diff) <= E ? 0 : diff, level: tolLevel(diff, R), kind: 'partbal', rest: b }
  }
  if (q > fgQty + E) { const diff = q - fgQty; return { diff, level: tolLevel(diff, R), kind: 'plus' } }
  if (q < fgQty - E) {
    if (mode === 'full') { const diff = q - fgQty; return { diff, level: tolLevel(diff, R), kind: 'minus' } }
    return { diff: 0, level: 'ok', kind: 'part', rest: fgQty - q }
  }
  return { diff: 0, level: 'ok', kind: 'exact' }
}

export function ScrapChip({ diff, level, className }) {
  const f = FLAG[level] || FLAG.ok
  const exact = Math.abs(diff) <= E
  return (
    <span data-testid="scrap-chip" data-level={exact ? 'ok' : level}
      title={exact ? 'Final weight = FG weight' : diff > 0 ? 'Billed more than the FG weight — the extra comes out of the coil\'s scrap' : 'Billed less than the FG weight — the difference goes back to the coil\'s scrap'}
      className={clsx('tabular inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-semibold whitespace-nowrap ring-1 ring-inset', exact ? FLAG.ok.cls : f.cls, className)}>
      <span className={clsx('h-1.5 w-1.5 rounded-full', exact ? FLAG.ok.dot : f.dot)} />
      {exact ? '0.000' : `${diff > 0 ? '+' : '−'}${Math.abs(diff).toFixed(3)}`}
    </span>
  )
}

export function TolLegend({ R }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] text-slate-600" data-testid="tol-legend">
      <span className="font-semibold text-slate-700">Scrap = final − FG:</span>
      <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-emerald-500" /> OK +{n3(R.plus_warn)} to −{n3(R.minus_warn)}</span>
      <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-amber-500" /> Warning to +{n3(R.plus_danger)} / −{n3(R.minus_danger)}</span>
      <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-red-500" /> Danger above +{n3(R.plus_danger)} / below −{n3(R.minus_danger)}</span>
    </div>
  )
}

/** The confirmation before posting: FG qty · billing qty · final dispatch qty (editable) · scrap flag, per FG row. */
export function ConfirmDispatch({ open, onClose, pend, draft, setSel, pv, checking, posting, onPost, R }) {
  const rows = useMemo(() => {
    const by = Object.fromEntries((pend?.rows || []).map((r) => [r.row, r]))
    return Object.keys(draft.sel).map(Number).filter((n) => by[n]).sort((a, b) => a - b).map((n) => ({ r: by[n], s: draft.sel[n] }))
  }, [pend, draft.sel])
  const warnKey = JSON.stringify([pv?.warnings || [], pv?.danger || []])
  const [ackWarn, setAckWarn] = useState(false)
  const [ackDanger, setAckDanger] = useState(false)
  useEffect(() => { setAckWarn(false); setAckDanger(false) }, [warnKey])
  if (!open) return null
  const st = rows.map(({ r, s }) => ({ r, s, ...lineState(r.qty, s.qty, s.mode, R, s.bal_qty) }))
  const tot = st.reduce((a, x) => ({
    fg: a.fg + x.r.qty, billed: a.billed + (x.s.billing?.qty ?? 0), billedN: a.billedN + (x.s.billing?.qty != null ? 1 : 0),
    fin: a.fin + Number(x.s.qty || 0), adj: a.adj + x.diff,
  }), { fg: 0, billed: 0, billedN: 0, fin: 0, adj: 0 })
  const counts = { warn: st.filter((x) => x.level === 'warn').length, danger: st.filter((x) => x.level === 'danger').length }
  const warns = pv?.warnings || []
  const danger = pv?.danger || []
  const errs = pv?.errors || []
  const canPost = pv?.ok && !checking && !posting && (!warns.length || ackWarn) && (!danger.length || ackDanger)
  return (
    <Modal open onClose={onClose} width="max-w-5xl" icon={Scale}
      title={`Confirm dispatch · ${pv?.invoice_text || draft.invoice_no} · ${draft.customer}`}
      subtitle={`${rows.length} FG row(s) · dispatch date ${draft.dispatch_date.split('-').reverse().join('.')} — check the final weights; the FG rows take the final weight when you confirm`}
      footer={(
        <div className="flex w-full flex-wrap items-center justify-between gap-3">
          <div className="flex flex-col gap-1">
            {warns.length > 0 && (
              <label className="flex cursor-pointer items-center gap-2 text-[12.5px] text-amber-800">
                <input type="checkbox" data-testid="ack-warn" checked={ackWarn} onChange={(e) => setAckWarn(e.target.checked)} className="h-4 w-4 accent-amber-600" /> I checked the yellow warnings
              </label>
            )}
            {danger.length > 0 && (
              <label className="flex cursor-pointer items-center gap-2 text-[12.5px] font-semibold text-red-700">
                <input type="checkbox" data-testid="ack-danger" checked={ackDanger} onChange={(e) => setAckDanger(e.target.checked)} className="h-4 w-4 accent-red-600" /> I checked the red rows — post with these weights
              </label>
            )}
          </div>
          <div className="flex items-center gap-2">
            {checking && <span className="flex items-center gap-1.5 text-[12px] text-slate-500"><Loader2 size={13} className="animate-spin" /> Checking…</span>}
            <Button variant="secondary" onClick={onClose}>Back</Button>
            <Button onClick={() => onPost(danger.length > 0 && ackDanger)} disabled={!canPost} data-testid="confirm-post"
              className={danger.length ? 'bg-red-600 hover:bg-red-700' : undefined}>
              {posting ? <Loader2 size={15} className="animate-spin" /> : <Send size={15} />} {posting ? 'Posting…' : 'Confirm & post'}
            </Button>
          </div>
        </div>
      )}>
      <div className="space-y-3" data-testid="confirm-dispatch">
        <div className="grid gap-2 sm:grid-cols-4">
          {[['FG qty', n3(tot.fg)], ['Billing qty', tot.billedN ? n3(tot.billed) : '—'], ['Final dispatch qty', n3(tot.fin)]].map(([k, v]) => (
            <div key={k} className="rounded-lg bg-slate-50 px-3 py-2 ring-1 ring-slate-200"><div className="text-[11px] text-slate-500">{k}</div><div className="tabular text-[16px] font-bold text-slate-900">{v}</div></div>
          ))}
          <div className={clsx('rounded-lg px-3 py-2 ring-1', counts.danger ? 'bg-red-50 ring-red-200' : counts.warn ? 'bg-amber-50 ring-amber-200' : 'bg-emerald-50 ring-emerald-200')}>
            <div className="text-[11px] text-slate-500">Scrap adjustment (net)</div>
            <div className="tabular text-[16px] font-bold text-slate-900">{tot.adj > E ? '+' : tot.adj < -E ? '−' : ''}{Math.abs(tot.adj).toFixed(3)}</div>
            <div className="text-[10.5px] text-slate-600">{counts.danger ? `${counts.danger} red · ` : ''}{counts.warn ? `${counts.warn} yellow · ` : ''}{st.length - counts.danger - counts.warn} green</div>
          </div>
        </div>
        <TolLegend R={R} />
        <div className="max-h-[46vh] overflow-auto rounded-lg ring-1 ring-slate-200">
          <table className="w-full text-[12.5px]" data-testid="confirm-table">
            <thead className="sticky top-0 z-10 bg-slate-50 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
              <tr>
                <th className="px-3 py-2 text-left">Row</th><th className="px-2 py-2 text-left">Coil</th><th className="px-2 py-2 text-left">Size</th>
                <th className="px-2 py-2 text-right">FG qty</th><th className="px-2 py-2 text-right">Billing qty</th>
                <th className="px-2 py-2 text-right">Final dispatch qty</th><th className="px-2 py-2 text-right">Scrap</th><th className="px-3 py-2 text-left">Row goes as</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {st.map(({ r, s, diff, level, kind, rest }) => (
                <tr key={r.row} data-testid="confirm-row" data-row={r.row} data-level={level}
                  className={clsx(level === 'danger' ? 'bg-red-50/60' : level === 'warn' ? 'bg-amber-50/60' : '')}>
                  <td className="px-3 py-1.5 font-mono text-[11.5px] text-slate-400">{r.row}</td>
                  <td className="px-2 py-1.5 font-mono text-[12px] text-slate-800">{r.coil}</td>
                  <td className="px-2 py-1.5 whitespace-nowrap">{r.width} × {r.length || 'COIL'}</td>
                  <td className="tabular px-2 py-1.5 text-right">{n3(r.qty)}</td>
                  <td className="tabular px-2 py-1.5 text-right">{s.billing?.qty != null
                    ? <button onClick={() => setSel(r.row, { qty: String(s.billing.qty), mode: s.billing.qty < r.qty ? 'full' : s.mode })} className="hover:text-brand-700 hover:underline" title="Use the billed weight">{n3(s.billing.qty)}</button>
                    : <span className="text-slate-400">—</span>}</td>
                  <td className="px-2 py-1.5 text-right">
                    <input value={s.qty} inputMode="decimal" data-testid="final-qty" onChange={(e) => setSel(r.row, { qty: e.target.value })}
                      className={clsx(inputSm, 'w-24 text-right font-semibold', level === 'danger' && 'border-red-300 bg-red-50', level === 'warn' && 'border-amber-300 bg-amber-50')} />
                    {kind !== 'partbal' && Math.abs(Number(s.qty || 0) - r.qty) > E && <button onClick={() => setSel(r.row, { qty: String(r.qty) })} className="mt-0.5 block w-full text-right text-[10.5px] text-slate-500 hover:text-brand-700 hover:underline">use FG {n3(r.qty)}</button>}
                  </td>
                  <td className="px-2 py-1.5 text-right">{kind === 'part' ? <span className="text-[11px] text-slate-400">—</span> : <ScrapChip diff={diff} level={level} />}</td>
                  <td className="px-3 py-1.5 text-[11.5px]">
                    {kind === 'partbal' ? (
                      <span className="text-sky-800" data-testid="row-partbal">Part — {Number(s.nos) || ''}{s.nos ? ' pcs go · ' : ''}{r.nos != null && s.nos ? `${(r.nos - Number(s.nos)).toFixed(0)} pc(s) stay pending at ` : 'balance '}{n3(rest)}</span>
                    ) : kind === 'part' || kind === 'minus' ? (
                      <select value={s.mode === 'full' ? 'full' : 'part'} data-testid="row-mode" onChange={(e) => setSel(r.row, { mode: e.target.value })} className={clsx(inputSm, 'w-auto py-0 text-[11.5px]')}>
                        <option value="full">Whole row (rest to scrap)</option>
                        <option value="part">Part — {n3(r.qty - Number(s.qty || 0))} stays pending</option>
                      </select>
                    ) : <span className="text-slate-500">{kind === 'plus' ? 'Whole row (extra from scrap)' : 'Whole row'}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {pv?.coils?.length > 0 && (
          <div className="flex flex-wrap gap-1.5" data-testid="confirm-coils">
            {pv.coils.map((k) => (
              <span key={k.coil_id} className={clsx('rounded-md px-2 py-1 text-[11.5px] ring-1', k.after.scrap < -0.005 ? 'bg-red-50 text-red-800 ring-red-200' : 'bg-white text-slate-700 ring-slate-200')}>
                <b className="font-mono">{k.coil_no}</b> scrap <span className="tabular">{n3(k.before.scrap)} → <b>{n3(k.after.scrap)}</b></span>
              </span>
            ))}
          </div>
        )}
        <Notes items={errs} tone="error" />
        <Notes items={danger} tone="error" />
        <Notes items={warns} tone="warn" />
      </div>
    </Modal>
  )
}

/** Admin: the four limits (MT). */
export function ToleranceRulesModal({ open, onClose, onSaved }) {
  const toast = useToast()
  const [v, setV] = useState(null)
  const [saving, setSaving] = useState(false)
  useEffect(() => { if (open) dispatchApi.rules().then((r) => setV(Object.fromEntries(Object.entries(r.tolerance).map(([k, x]) => [k, String(x)])))).catch(() => setV({ ...TOL_DEFAULT })) }, [open])
  if (!open) return null
  const save = async () => {
    setSaving(true)
    try {
      const r = await dispatchApi.saveRules(Object.fromEntries(Object.entries(v).map(([k, x]) => [k, Number(x)])))
      toast.success('Weight tolerance saved', `+${n3(r.tolerance.plus_warn)} / +${n3(r.tolerance.plus_danger)} · −${n3(r.tolerance.minus_warn)} / −${n3(r.tolerance.minus_danger)} MT`)
      onSaved?.(r.tolerance)
      onClose()
    } catch (e) { toast.error('Not saved', e.message) } finally { setSaving(false) }
  }
  const field = (k, label, tone) => (
    <label key={k} className="text-[12px] text-slate-600">{label}
      <div className="mt-0.5 flex items-center gap-1.5"><span className={clsx('h-2.5 w-2.5 rounded-full', tone)} />
        <input value={v?.[k] ?? ''} inputMode="decimal" data-testid={`rule-${k}`} onChange={(e) => setV((o) => ({ ...o, [k]: e.target.value }))} className={clsx(inputSm, 'w-24 text-right font-semibold')} /> <span>MT</span></div>
    </label>
  )
  return (
    <Modal open onClose={onClose} icon={Scale} title="Dispatch weight tolerance"
      subtitle="Billed weight vs FG weight per FG row. The dispatch takes the billed weight; the difference is a scrap adjustment."
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={!v || saving} data-testid="rules-save">{saving ? <Loader2 size={15} className="animate-spin" /> : null} Save</Button></>}>
      {!v ? <Loader2 className="animate-spin text-slate-400" /> : (
        <div className="space-y-4">
          <div>
            <div className="mb-1.5 text-[12.5px] font-semibold text-slate-800">Billed MORE than FG (extra comes out of scrap)</div>
            <div className="flex gap-6">{field('plus_warn', 'Yellow above', 'bg-amber-500')}{field('plus_danger', 'Red above', 'bg-red-500')}</div>
          </div>
          <div>
            <div className="mb-1.5 text-[12.5px] font-semibold text-slate-800">Billed LESS than FG (difference goes back to scrap)</div>
            <div className="flex gap-6">{field('minus_warn', 'Yellow below −', 'bg-amber-500')}{field('minus_danger', 'Red below −', 'bg-red-500')}</div>
          </div>
          <p className="text-[11.5px] text-slate-500">Green up to the yellow limit. Yellow needs a tick before posting; red needs a separate confirmation.</p>
          <div className="border-t border-slate-100 pt-3">
            <div className="mb-1.5 text-[12.5px] font-semibold text-slate-800">Fewer pieces billed than in FG (billing → dispatch)</div>
            <div className="flex gap-6">{field('pcs_spread', 'Fewer pcs billed: leftover gets FG − billed when within', 'bg-sky-500')}</div>
            <p className="mt-1 text-[11.5px] text-slate-500">E.g. 11 pcs billed 2.307 MT against 12 pcs in FG 2.336 MT: the 11 pcs always go at exactly their billed qty. Within this limit the 1 pc not billed keeps the remaining 2.336 − 2.307 = 0.029 MT as its own line (you may dispatch it too), so the FG balance stays exact. Beyond it the leftover pcs stay pending at their FG weight per pc.</p>
          </div>
        </div>
      )}
    </Modal>
  )
}
