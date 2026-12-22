import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, Cog, Download, Eye, FileSpreadsheet, Loader2, Mail, OctagonAlert, PlusCircle } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { mailApi } from '../../lib/mail'
import { Modal } from '../rm/fields'
import { useToast } from '../Toast'
import { Button } from '../ui'

/**
 * Work orders straight from an email: "Show" and "Add to processing".
 * A work order `w` is { att_id, filename, kind, wo_key, lodha, posted: {id} | null, message_id }.
 * Add to processing runs the same checks and writes as uploading the file in Processing Entry.
 */

const LODHA_TEXT = 'Lodha stock work order — it is not added to the job-work processing file (Lodha processing comes from the Lodha stock files).'
const n3 = (v) => (v == null ? '—' : Number(v).toFixed(3))
const colName = (i) => { let s = ''; let n = i + 1; while (n > 0) { const r = (n - 1) % 26; s = String.fromCharCode(65 + r) + s; n = Math.floor((n - 1) / 26) } return s }

/** The work order from an attachment row of the reader (same shape as a list row's `wo`). */
export function woFromAttachment(a, m) {
  if (!a || !['work_order', 'work_order_doc'].includes(a.kind)) return null
  return { att_id: a.id, filename: a.filename, kind: a.kind, wo_key: a.info?.wo_key || a.info?.scan?.wo_no, message_id: m?.id,
    lodha: a.lodha ?? (a.kind === 'work_order_doc' || m?.stock === 'lodha'), posted: a.posted || (a.info?.posted ? { id: a.info.posted.work_order_id } : null) }
}

export function useWorkOrderActions({ onChanged, onOpenMail, canProcess = true } = {}) {
  const toast = useToast()
  const nav = useNavigate()
  const [view, setView] = useState(null)
  const [check, setCheck] = useState(null)
  const [busyId, setBusyId] = useState(null)

  const openPosted = useCallback((id) => nav(`/work-orders?tab=posted${id ? `&wo=${id}` : ''}`), [nav])

  const add = useCallback(async (w, confirm = false) => {
    if (!w) return
    if (w.lodha) { toast.info('Not for the job-work processing file', LODHA_TEXT); return }
    if (w.posted) { openPosted(w.posted.id); return }
    setBusyId(w.att_id)
    try {
      const r = await mailApi.addToProcessing(w.att_id, confirm)
      if (r.status === 'posted') {
        const res = r.result
        const p = res.excel?.processing || {}
        setCheck(null)
        toast.success(`${res.work_order?.wo_key || w.wo_key} added to processing`,
          `${p.count} line(s) added to ${p.file} (rows ${p.rows?.[0]}–${p.rows?.[1]}) · RM sheet updated for ${(res.excel?.rm || []).map((x) => x.coil).join(', ')}`,
          { action: { label: 'View', onClick: () => openPosted(res.work_order?.id) } })
        setView((v) => (v && v.att_id === w.att_id ? { ...v, posted: { id: res.work_order?.id } } : v))
        onChanged?.(res.work_order)
      } else {
        setCheck({ w, status: r.status, preview: r.preview })
      }
    } catch (e) {
      toast.error('Could not add the work order', e.message)
    } finally { setBusyId(null) }
  }, [toast, onChanged, openPosted])

  const element = (
    <>
      {view && <WoQuickView w={view} onClose={() => setView(null)} onAdd={canProcess ? () => add(view) : null} busy={busyId === view.att_id}
        onOpenMail={onOpenMail ? () => { onOpenMail(view); setView(null) } : null} onPosted={openPosted} />}
      {check && <WoCheckModal c={check} busy={busyId === check.w.att_id} onClose={() => setCheck(null)} onConfirm={() => add(check.w, true)}
        onEdit={() => { nav(`/work-orders?mail_att=${check.w.att_id}`); setCheck(null) }} />}
    </>
  )
  return { show: setView, add, busyId, element }
}

/** The two hover buttons on a list row (and the reader's attachment card). */
export function WoButtons({ w, actions, canProcess, size = 'row' }) {
  if (!w) return null
  const stop = (fn) => (e) => { e.stopPropagation(); fn() }
  const busy = actions.busyId === w.att_id
  const base = size === 'row'
    ? 'inline-flex h-7 items-center gap-1 rounded-full px-2.5 text-[12px] font-semibold whitespace-nowrap ring-1 ring-inset transition'
    : 'inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[12.5px] font-semibold whitespace-nowrap ring-1 ring-inset transition'
  return (
    <>
      <button onClick={stop(() => actions.show(w))} title={`Show ${w.filename}`} data-testid="wo-show"
        className={clsx(base, 'bg-white text-slate-700 ring-slate-300 hover:bg-slate-100')}><Eye size={13} /> Show</button>
      {w.posted ? (
        <button onClick={stop(() => actions.add(w))} title="Already in processing — open the posted work order" data-testid="wo-posted"
          className={clsx(base, 'bg-emerald-50 text-emerald-700 ring-emerald-200 hover:bg-emerald-100')}><CheckCircle2 size={13} /> In processing</button>
      ) : canProcess && (
        <button onClick={stop(() => actions.add(w))} disabled={busy} data-testid="wo-add"
          title={w.lodha ? LODHA_TEXT : 'Download this work order and add it to the processing file — same checks as uploading it in Processing Entry'}
          className={clsx(base, w.lodha ? 'cursor-help bg-slate-50 text-slate-400 ring-slate-200' : 'bg-sky-700 text-white ring-sky-700 hover:bg-sky-800 disabled:opacity-70')}>
          {busy ? <Loader2 size={13} className="animate-spin" /> : <PlusCircle size={13} />} {busy ? 'Adding…' : 'Add to processing'}
        </button>
      )}
    </>
  )
}

function WoQuickView({ w, onClose, onAdd, busy, onOpenMail, onPosted }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => { setD(null); setErr(null); mailApi.woSheet(w.att_id).then(setD).catch((e) => setErr(e.message)) }, [w.att_id])
  const posted = w.posted || d?.posted
  return (
    <Modal open onClose={onClose} width="max-w-6xl" icon={FileSpreadsheet} title={w.wo_key || d?.wo_key || w.filename}
      subtitle={d ? `${d.filename} · sheet ${d.sheet}${d.sheets.length > 1 ? ` (of ${d.sheets.join(', ')})` : ''}${w.lodha ? ' · Lodha stock' : ''}` : w.filename}
      footer={(
        <>
          {onOpenMail && <Button variant="ghost" onClick={onOpenMail}><Mail size={14} /> Open email</Button>}
          <Button as="a" variant="secondary" href={mailApi.attachmentUrl(w.att_id)}><Download size={14} /> Download</Button>
          {posted ? <Button variant="secondary" onClick={() => onPosted(posted.id)} data-testid="wo-view-posted"><CheckCircle2 size={14} className="text-emerald-600" /> In processing — view</Button>
            : onAdd && (w.lodha ? <span className="max-w-sm text-[12px] text-slate-500">{LODHA_TEXT}</span>
              : <Button onClick={onAdd} disabled={busy} data-testid="wo-view-add">{busy ? <Loader2 size={14} className="animate-spin" /> : <PlusCircle size={14} />} Add to processing</Button>)}
        </>
      )}>
      {err && <div className="rounded-lg bg-red-50 px-3 py-2 text-[13px] text-red-700">{err}</div>}
      {!d && !err && <div className="flex items-center gap-2 py-10 text-[13px] text-slate-500"><Loader2 size={16} className="animate-spin" /> Opening the work order…</div>}
      {d && (
        <div className="overflow-auto rounded-lg ring-1 ring-slate-200" data-testid="wo-sheet">
          <table className="border-collapse text-[12px]">
            <thead className="sticky top-0 z-[1]">
              <tr className="bg-slate-100 text-[10.5px] font-semibold text-slate-500">
                <th className="sticky left-0 w-9 border border-slate-200 bg-slate-100" />
                {Array.from({ length: d.cols }, (_, i) => <th key={i} className="min-w-[44px] border border-slate-200 px-1 py-0.5">{colName(i)}</th>)}
              </tr>
            </thead>
            <tbody>
              {d.rows.map((r) => (
                <tr key={r.n}>
                  <td className="sticky left-0 border border-slate-200 bg-slate-100 px-1 text-center text-[10.5px] text-slate-500">{r.n}</td>
                  {r.cells.map((v, i) => (
                    <td key={i} title={v.length > 24 ? v : undefined}
                      className={clsx('max-w-[220px] truncate border border-slate-100 px-1.5 py-[3px] whitespace-nowrap', /^-?\d+(\.\d+)?$/.test(v) ? 'text-right tabular-nums text-slate-800' : 'text-slate-800', /N-\d{3,5}\b|^NG-|^UB-/.test(v) && 'font-semibold text-sky-800')}>{v}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {d.more && <div className="border-t border-slate-200 bg-slate-50 px-3 py-1.5 text-[11.5px] text-slate-500">Showing the first {d.rows.length} rows — download the file to see all of it.</div>}
        </div>
      )}
    </Modal>
  )
}

function WoCheckModal({ c, busy, onClose, onConfirm, onEdit }) {
  const [ack, setAck] = useState(false)
  const p = c.preview || {}
  const w = p.wo || {}
  const blocked = c.status === 'blocked'
  const warns = [...(p.warnings || []), ...(p.coils || []).flatMap((x) => (x.warnings || []).map((t) => `${x.coil}: ${t}`))]
  return (
    <Modal open onClose={onClose} width="max-w-3xl" icon={blocked ? OctagonAlert : AlertTriangle} tone={blocked ? 'red' : 'amber'}
      title={blocked ? `${w.wo_key || c.w.wo_key || c.w.filename} can't be added yet` : `Check ${w.wo_key || c.w.wo_key} before adding it`}
      subtitle={blocked ? 'Nothing was posted. Fix the problem below (or open it in Processing Entry), then try again.' : 'Nothing is posted until you confirm — same checks as Processing Entry.'}
      footer={(
        <>
          <Button variant="ghost" onClick={onEdit}><Cog size={14} /> Open in Processing Entry</Button>
          {blocked ? <Button variant="secondary" onClick={onClose}>Close</Button> : (
            <>
              <label className="mr-1 flex cursor-pointer items-center gap-2 text-[12.5px] text-amber-800">
                <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} className="h-4 w-4 accent-amber-600" data-testid="wo-ack" />
                I have checked {warns.length} warning{warns.length > 1 ? 's' : ''}
              </label>
              <Button onClick={onConfirm} disabled={!ack || busy} data-testid="wo-confirm">{busy ? <Loader2 size={14} className="animate-spin" /> : <PlusCircle size={14} />} Add to processing</Button>
            </>
          )}
        </>
      )}>
      <div className="space-y-3 text-[13px]" data-testid="wo-check">
        {w.wo_key && (
          <div className="flex flex-wrap gap-x-5 gap-y-1 rounded-lg bg-slate-50 px-3 py-2 text-[12.5px] text-slate-600">
            <span><b className="text-slate-800">{p.customer_code || w.customer}</b>{p.party ? ` · ${p.party}` : ''}</span>
            {w.wo_date && <span>Dated {w.wo_date.split('-').reverse().join('.')}</span>}
            {p.totals && <span>{p.totals.coils} coil(s) · {p.totals.lines} line(s) · WIP +{n3(p.totals.wip_added)} MT</span>}
            {p.processing_file?.filename && <span>→ {p.processing_file.filename}</span>}
          </div>
        )}
        {(p.errors || []).length > 0 && (
          <ul className="space-y-1 rounded-lg bg-red-50 px-3 py-2 text-red-800 ring-1 ring-red-100">
            {p.errors.map((t, i) => <li key={i} className="flex gap-2"><OctagonAlert size={14} className="mt-0.5 shrink-0" />{t}</li>)}
          </ul>
        )}
        {warns.length > 0 && (
          <ul className="space-y-1 rounded-lg bg-amber-50 px-3 py-2 text-amber-900 ring-1 ring-amber-100">
            {warns.map((t, i) => <li key={i} className="flex gap-2"><AlertTriangle size={14} className="mt-0.5 shrink-0" />{t}</li>)}
          </ul>
        )}
        {(p.coils || []).length > 0 && (
          <table className="w-full text-[12.5px]">
            <thead className="text-[11px] text-slate-500 uppercase"><tr><th className="py-1 text-left">Coil</th><th className="text-left">Register</th><th className="text-right">From RM</th><th className="text-right">WIP added</th><th className="text-right">Lines</th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {p.coils.map((x) => (
                <tr key={x.index}>
                  <td className="py-1 font-mono text-[12px]">{x.coil}</td>
                  <td>{x.register ? x.register.coil_no : <span className="text-red-600">not found</span>}</td>
                  <td className="text-right tabular-nums">{n3(x.take_rm)}</td>
                  <td className="text-right tabular-nums">{n3(x.outputs_total)}</td>
                  <td className="text-right">{(x.lines || []).length}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </Modal>
  )
}
