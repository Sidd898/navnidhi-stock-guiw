import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, Eye, EyeOff, Inbox, Loader2, Mail, OctagonAlert, PlusCircle, RefreshCcw, Undo2 } from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { mailApi, mailTime } from '../../lib/mail'
import { notifyMailChanged } from '../../lib/useMail'
import { Modal } from '../rm/fields'
import { useToast } from '../Toast'
import { Button, Card, Segmented } from '../ui'
import { useWorkOrderActions } from './WorkOrderActions'

/**
 * Work order queue — every job-work work order that arrived by email, newest version of each.
 * Each one is checked exactly like Processing Entry (nothing posted); pick several and add them in one go.
 */
const SHOWS = [{ id: 'open', label: 'To process' }, { id: 'done', label: 'Added' }, { id: 'dismissed', label: 'Dismissed' }]
const ST = {
  ready: { label: 'Ready', cls: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20', icon: CheckCircle2 },
  check: { label: 'Needs check', cls: 'bg-amber-50 text-amber-800 ring-amber-600/25', icon: AlertTriangle },
  blocked: { label: 'Blocked', cls: 'bg-red-50 text-red-700 ring-red-600/20', icon: OctagonAlert },
  posted: { label: 'In processing', cls: 'bg-sky-50 text-sky-700 ring-sky-600/20', icon: CheckCircle2 },
  checking: { label: 'Checking…', cls: 'bg-slate-50 text-slate-500 ring-slate-300', icon: Loader2 },
}
const n3 = (v) => (v == null ? '—' : Number(v).toFixed(3))
const dmy = (iso) => (iso ? iso.slice(0, 10).split('-').reverse().join('.') : '')

export default function WorkOrderQueue({ onPosted }) {
  const toast = useToast()
  const nav = useNavigate()
  const [show, setShow] = useState('open')
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [checks, setChecks] = useState({})
  const [checking, setChecking] = useState(false)
  const [sel, setSel] = useState(new Set())
  const [open, setOpen] = useState(new Set())
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(null)
  const [last, setLast] = useState(null)
  const wo = useWorkOrderActions({ canProcess: true, onChanged: () => { load(); onPosted?.() }, onOpenMail: (w) => nav(`/mail?box=all&m=${w.message_id}`) })

  const runChecks = useCallback(async (items) => {
    const ids = items.filter((i) => !i.posted).map((i) => i.att_id)
    if (!ids.length) return
    setChecking(true)
    setChecks((c) => { const n = { ...c }; ids.forEach((id) => { n[id] = { status: 'checking' } }); return n })
    try {
      // a few at a time so the first results show quickly
      for (let i = 0; i < ids.length; i += 4) {
        const r = await mailApi.woQueueCheck(ids.slice(i, i + 4))
        setChecks((c) => ({ ...c, ...r.results }))
      }
    } catch (e) { toast.error('Could not check the work orders', e.message) } finally { setChecking(false) }
  }, [toast])

  const load = useCallback(async () => {
    setErr(null)
    try {
      const d = await mailApi.woQueue({ show })
      setData(d)
      setSel(new Set())
      if (show !== 'done') runChecks(d.items)
    } catch (e) { setErr(e.message) }
  }, [show, runChecks])
  useEffect(() => { setData(null); setChecks({}); load() }, [load])

  const items = data?.items || []
  const statusOf = (i) => (i.posted ? 'posted' : checks[i.att_id]?.status || 'checking')
  const selectable = (i) => ['ready', 'check'].includes(statusOf(i))
  const readyIds = items.filter((i) => statusOf(i) === 'ready').map((i) => i.att_id)
  const selItems = items.filter((i) => sel.has(i.att_id))
  const selWarn = selItems.filter((i) => statusOf(i) === 'check')
  const toggle = (id) => setSel((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  const toggleOpen = (id) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  const allSel = items.some(selectable) && items.filter(selectable).every((i) => sel.has(i.att_id))
  const totals = useMemo(() => selItems.reduce((t, i) => {
    const x = checks[i.att_id]?.totals || {}
    return { coils: t.coils + (x.coils || 0), lines: t.lines + (x.lines || 0), wip: t.wip + (x.wip_added || x.outputs || 0) }
  }, { coils: 0, lines: 0, wip: 0 }), [selItems, checks])

  const doAdd = async (ids, confirmWarnings) => {
    setBusy(true)
    setConfirm(null)
    try {
      const r = await mailApi.woQueueAdd(ids, confirmWarnings)
      setLast(r)
      const c = r.counts
      if (c.posted) toast.success(`${c.posted} work order${c.posted > 1 ? 's' : ''} added to processing`, [c.check && `${c.check} need checking`, c.blocked && `${c.blocked} blocked`].filter(Boolean).join(' · ') || 'Processing file and RM sheets updated')
      else toast.error('Nothing was added', 'See the problems listed above the table')
      onPosted?.()
      notifyMailChanged()
      await load()
    } catch (e) { toast.error('Could not add the work orders', e.message) } finally { setBusy(false) }
  }
  const addSelected = () => {
    const ids = selItems.map((i) => i.att_id)
    if (!ids.length) return
    if (selWarn.length) setConfirm({ ids, warn: selWarn })
    else doAdd(ids, false)
  }
  const dismiss = async (i, on) => {
    try { await mailApi.woQueueDismiss(i.att_id, on); toast.info(on ? `${i.wo_key} dismissed` : `${i.wo_key} back in the queue`); load(); notifyMailChanged() } catch (e) { toast.error('Not changed', e.message) }
  }
  const keyOf = useMemo(() => Object.fromEntries(items.map((i) => [i.att_id, i.wo_key])), [items])

  return (
    <div className="space-y-4" data-testid="wo-queue">
      <div className="flex flex-wrap items-center gap-3">
        <Segmented options={SHOWS.map((s) => ({ ...s, label: `${s.label}${data?.counts?.[s.id] != null ? ` · ${data.counts[s.id]}` : ''}` }))} value={show} onChange={setShow} />
        <Button variant="ghost" size="sm" onClick={() => runChecks(items)} disabled={checking || !items.length}>
          <RefreshCcw size={13} className={checking ? 'animate-spin' : ''} /> Check again
        </Button>
        <div className="ml-auto flex items-center gap-2">
          {show === 'open' && readyIds.length > 0 && <Button variant="secondary" size="sm" onClick={() => setSel(new Set(readyIds))} data-testid="q-select-ready">Select all ready ({readyIds.length})</Button>}
          {show === 'open' && (
            <Button onClick={addSelected} disabled={!sel.size || busy} data-testid="q-add">
              {busy ? <Loader2 size={15} className="animate-spin" /> : <PlusCircle size={15} />}
              {busy ? 'Adding…' : `Add ${sel.size || ''} to processing`}
            </Button>
          )}
        </div>
      </div>
      {sel.size > 0 && (
        <div className="text-[12.5px] text-slate-600">
          {sel.size} selected · {totals.coils} coil(s) · {totals.lines} line(s) · WIP +{n3(totals.wip)} MT
          {selWarn.length > 0 && <span className="text-amber-700"> · {selWarn.length} with warnings (you'll confirm them)</span>}
          <span className="text-slate-400"> · added one after another, each one sees the stock left by the previous</span>
        </div>
      )}

      {last && (
        <Card className="p-4" data-testid="q-result">
          <div className="flex items-start justify-between gap-3">
            <div className="text-[13px] font-semibold text-slate-900">Last run: {last.counts.posted} added · {last.counts.check} need checking · {last.counts.blocked} blocked</div>
            <button onClick={() => setLast(null)} className="text-[12px] text-slate-400 hover:text-slate-700">Hide</button>
          </div>
          <ul className="mt-2 space-y-1 text-[12.5px]">
            {last.results.map((r) => (
              <li key={r.att_id} className="flex flex-wrap items-center gap-2">
                {r.status === 'posted' ? <CheckCircle2 size={14} className="text-emerald-600" /> : r.status === 'check' ? <AlertTriangle size={14} className="text-amber-600" /> : <OctagonAlert size={14} className="text-red-600" />}
                <b className="font-mono text-[12px]">{r.work_order?.wo_key || r.wo_key || keyOf[r.att_id] || `#${r.att_id}`}</b>
                {r.status === 'posted'
                  ? <span className="text-slate-600">{r.lines} line(s) → {r.file} rows {r.rows?.[0]}–{r.rows?.[1]} · <Link className="text-sky-700 hover:underline" to={`/work-orders?tab=posted&wo=${r.work_order?.id}`}>View</Link></span>
                  : <span className={r.status === 'check' ? 'text-amber-800' : 'text-red-700'}>{(r.errors?.[0] || r.warnings?.[0] || '')}</span>}
              </li>
            ))}
          </ul>
        </Card>
      )}

      {err && <Card className="p-4 text-[13px] text-red-700">{err}</Card>}
      {!data && !err && <div className="flex items-center gap-2 py-10 text-[13px] text-slate-500"><Loader2 size={16} className="animate-spin" /> Loading work orders from email…</div>}
      {data && items.length === 0 && (
        <Card className="flex flex-col items-center gap-2 p-10 text-center">
          <Inbox size={26} className="text-slate-300" />
          <div className="text-[14px] font-semibold text-slate-700">{show === 'open' ? 'No work orders waiting' : show === 'done' ? 'No work orders added from email yet' : 'Nothing dismissed'}</div>
          <div className="text-[12.5px] text-slate-500">Job-work work orders that arrive by email (last {data.days} days) appear here automatically.</div>
        </Card>
      )}
      {data && items.length > 0 && (
        <Card className="overflow-hidden">
          <table className="w-full text-left text-[12.5px]" data-testid="q-table">
            <thead className="bg-slate-50 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
              <tr>
                <th className="w-10 px-3 py-2">{show === 'open' && <input type="checkbox" checked={allSel} onChange={() => setSel(allSel ? new Set() : new Set(items.filter(selectable).map((i) => i.att_id)))} className="h-4 w-4 accent-sky-700" aria-label="Select all" />}</th>
                <th className="px-2 py-2">Status</th><th className="px-2 py-2">Work order</th><th className="px-2 py-2">Customer</th>
                <th className="px-2 py-2 text-right">Coils · lines</th><th className="px-2 py-2 text-right">WIP MT</th><th className="px-2 py-2">Received</th><th className="px-2 py-2" />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.map((i) => {
                const c = checks[i.att_id] || {}
                const s = statusOf(i)
                const S = ST[s] || ST.checking
                const expanded = open.has(i.att_id)
                const detail = (c.errors?.length || c.warnings?.length || c.coils?.length)
                return [
                  <tr key={i.att_id} data-testid="q-row" data-att={i.att_id} className={clsx('align-middle', sel.has(i.att_id) && 'bg-sky-50/60')}>
                    <td className="px-3 py-2">{show === 'open' && <input type="checkbox" disabled={!selectable(i)} checked={sel.has(i.att_id)} onChange={() => toggle(i.att_id)} className="h-4 w-4 accent-sky-700 disabled:opacity-30" aria-label={`Select ${i.wo_key}`} />}</td>
                    <td className="px-2 py-2">
                      <button onClick={() => detail && toggleOpen(i.att_id)} className={clsx('inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11.5px] font-semibold ring-1 ring-inset', S.cls)} data-testid="q-status">
                        <S.icon size={12} className={s === 'checking' ? 'animate-spin' : ''} />{S.label}
                        {detail ? (expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />) : null}
                      </button>
                    </td>
                    <td className="px-2 py-2">
                      <div className="font-mono text-[12.5px] font-semibold text-slate-900">{c.wo_key || i.wo_key}</div>
                      <div className="max-w-[260px] truncate text-[11.5px] text-slate-500" title={i.filename}>{c.wo_date ? `Dated ${dmy(c.wo_date)} · ` : ''}{i.filename}{i.versions > 1 ? ` · latest of ${i.versions} copies` : ''}</div>
                    </td>
                    <td className="px-2 py-2">{c.customer_code || i.customer_code || '—'}{c.party ? <span className="text-slate-400"> · {c.party}</span> : null}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{c.totals ? `${c.totals.coils} · ${c.totals.lines}` : '—'}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{c.totals ? n3(c.totals.wip_added || c.totals.outputs) : '—'}</td>
                    <td className="px-2 py-2 whitespace-nowrap text-slate-500"><span title={i.subject}>{mailTime(i.sent_at)}</span><div className="max-w-[160px] truncate text-[11px] text-slate-400">{i.from}</div></td>
                    <td className="px-2 py-2">
                      <div className="flex items-center justify-end gap-1">
                        <button onClick={() => wo.show({ att_id: i.att_id, filename: i.filename, kind: i.kind, wo_key: i.wo_key, message_id: i.message_id, posted: i.posted, lodha: false })} title="Show the work order" className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800" data-testid="q-show"><Eye size={15} /></button>
                        <Link to={`/mail?box=all&m=${i.message_id}`} title="Open the email" className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"><Mail size={15} /></Link>
                        {i.posted ? <Link to={`/work-orders?tab=posted&wo=${i.posted.id}`} className="rounded-md px-2 py-1 text-[11.5px] font-medium text-sky-700 hover:bg-sky-50">View</Link>
                          : show === 'dismissed' ? <button onClick={() => dismiss(i, false)} title="Back to the queue" className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100"><Undo2 size={15} /></button>
                            : <button onClick={() => dismiss(i, true)} title="Dismiss — not to be processed (e.g. cancelled or entered another way)" className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700" data-testid="q-dismiss"><EyeOff size={15} /></button>}
                      </div>
                    </td>
                  </tr>,
                  expanded && (
                    <tr key={`${i.att_id}-d`} className="bg-slate-50/60">
                      <td />
                      <td colSpan={7} className="px-2 pt-1 pb-3">
                        {(c.errors || []).map((t, k) => <div key={`e${k}`} className="flex gap-1.5 text-[12px] text-red-700"><OctagonAlert size={13} className="mt-0.5 shrink-0" />{t}</div>)}
                        {(c.warnings || []).map((t, k) => <div key={`w${k}`} className="flex gap-1.5 text-[12px] text-amber-800"><AlertTriangle size={13} className="mt-0.5 shrink-0" />{t}</div>)}
                        {(c.coils || []).length > 0 && (
                          <div className="mt-1.5 flex flex-wrap gap-1.5">
                            {c.coils.map((k, j) => <span key={j} className={clsx('rounded px-1.5 py-0.5 font-mono text-[11px] ring-1 ring-inset', k.ok ? 'bg-white text-slate-700 ring-slate-200' : 'bg-red-50 text-red-700 ring-red-200')}>{k.coil}{k.take_rm != null ? ` · ${n3(k.take_rm)} MT` : ''}</span>)}
                          </div>
                        )}
                        {s === 'blocked' && <Link to={`/work-orders?mail_att=${i.att_id}`} className="mt-2 inline-block text-[12px] font-medium text-sky-700 hover:underline">Open in Processing Entry to fix →</Link>}
                      </td>
                    </tr>
                  ),
                ]
              })}
            </tbody>
          </table>
        </Card>
      )}
      {data?.lodha_skipped > 0 && <div className="text-[12px] text-slate-500">{data.lodha_skipped} Lodha stock work order email(s) are not listed — Lodha work orders are not posted to the job-work processing file.</div>}
      {wo.element}

      {confirm && (
        <Modal open onClose={() => setConfirm(null)} width="max-w-2xl" icon={AlertTriangle} tone="amber" title={`${confirm.warn.length} work order${confirm.warn.length > 1 ? 's have' : ' has'} warnings`}
          subtitle={`Adding ${confirm.ids.length} work order(s). Check these before they are posted.`}
          footer={<ConfirmFooter n={confirm.warn.reduce((s, i) => s + (checks[i.att_id]?.warnings?.length || 0), 0)} onCancel={() => setConfirm(null)}
            onReadyOnly={confirm.ids.length > confirm.warn.length ? () => doAdd(confirm.ids.filter((id) => !confirm.warn.some((w) => w.att_id === id)), false) : null}
            onConfirm={() => doAdd(confirm.ids, true)} />}>
          <div className="space-y-3" data-testid="q-confirm">
            {confirm.warn.map((i) => (
              <div key={i.att_id}>
                <div className="font-mono text-[12.5px] font-semibold text-slate-900">{i.wo_key}</div>
                {(checks[i.att_id]?.warnings || []).map((t, k) => <div key={k} className="flex gap-1.5 text-[12.5px] text-amber-800"><AlertTriangle size={13} className="mt-0.5 shrink-0" />{t}</div>)}
              </div>
            ))}
          </div>
        </Modal>
      )}
    </div>
  )
}

function ConfirmFooter({ n, onCancel, onConfirm, onReadyOnly }) {
  const [ack, setAck] = useState(false)
  return (
    <>
      <Button variant="ghost" onClick={onCancel}>Cancel</Button>
      {onReadyOnly && <Button variant="secondary" onClick={onReadyOnly} data-testid="q-ready-only">Add only the ready ones</Button>}
      <label className="flex cursor-pointer items-center gap-2 text-[12.5px] text-amber-800">
        <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} className="h-4 w-4 accent-amber-600" data-testid="q-ack" /> I have checked {n} warning{n === 1 ? '' : 's'}
      </label>
      <Button onClick={onConfirm} disabled={!ack} data-testid="q-confirm-add"><PlusCircle size={14} /> Add all</Button>
    </>
  )
}
