import clsx from 'clsx'
import { AlertTriangle, ExternalLink, FunctionSquare, KeyRound, Loader2, PenLine, Save } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../lib/api'
import { useSnapshot } from '../../lib/snapshot'
import { pingSession } from '../../lib/worksession'
import { Modal } from '../rm/fields'
import { useToast } from '../Toast'
import { Button, Spinner } from '../ui'

/** Edit the RM-sheet row of one coil in its customer's live workbook (every change → History, old → new). */
export function CoilEditModal({ coil, open, onClose, onSaved }) {
  const toast = useToast()
  const snap = useSnapshot()
  const [row, setRow] = useState(null)
  const [err, setErr] = useState(null)
  const [vals, setVals] = useState({})
  const [busy, setBusy] = useState(false)
  const [conflicts, setConflicts] = useState(null)

  const load = () => {
    setRow(null)
    setErr(null)
    setConflicts(null)
    api.sheetCoil(coil).then((r) => { setRow(r); setVals(Object.fromEntries(r.fields.map((f) => [f.ref, f.edit]))) }).catch((e) => setErr(e.message))
  }
  useEffect(() => { if (open && coil) load() }, [open, coil]) // eslint-disable-line react-hooks/exhaustive-deps

  const changed = row ? row.fields.filter((f) => !f.formula && (vals[f.ref] ?? '') !== (f.edit ?? '')) : []

  const save = async (force = false) => {
    if (!changed.length) return
    setBusy(true)
    try {
      const res = await api.sheetCells(row.code, { sheet: row.sheet, force, changes: changed.map((f) => ({ ref: f.ref, input: vals[f.ref] ?? '', old: force ? null : f.edit })) })
      toast.success(`Coil ${row.coil} updated`, `${res.saved} field${res.saved === 1 ? '' : 's'} saved to ${row.file} · recorded in History.`)
      pingSession()
      setTimeout(() => snap?.refresh?.(), 2500)
      onSaved?.(res)
      onClose()
    } catch (e) {
      if (e.status === 409) setConflicts(e.data?.conflicts || [])
      else toast.error('Not saved', e.message)
    } finally { setBusy(false) }
  }

  return (
    <Modal open={open} onClose={onClose} icon={PenLine} width="max-w-2xl"
      title={row ? `Edit coil ${row.coil}` : `Edit coil ${coil}`}
      subtitle={row ? `${row.label} · ${row.file} · sheet ${row.sheet.trim()} · row ${row.row}` : 'Loading the coil row from the live workbook…'}
      footer={row && <>
        <Button variant="ghost" as={Link} to={`/sheets/${encodeURIComponent(row.code)}?sheet=${encodeURIComponent(row.sheet)}&cell=${row.fields.find((f) => f.key)?.ref || `A${row.row}`}`} onClick={onClose} className="mr-auto">
          <ExternalLink size={14} /> Open in workbook
        </Button>
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button onClick={() => save(false)} disabled={!changed.length || busy}>{busy ? <Loader2 size={15} className="animate-spin" /> : <Save size={15} />} Save {changed.length ? `${changed.length} change${changed.length === 1 ? '' : 's'}` : ''}</Button>
      </>}>
      {err && <div className="flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2.5 text-sm text-amber-900"><AlertTriangle size={16} className="mt-0.5 shrink-0" /> {err}</div>}
      {!row && !err && <Spinner />}
      {conflicts && (
        <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <div className="font-semibold">These cells were changed by someone else meanwhile</div>
          <ul className="mt-1 text-xs">{conflicts.map((c) => <li key={c.ref}><span className="font-mono">{c.ref}</span>: {c.expected || 'empty'} → now <b>{c.current || 'empty'}</b></li>)}</ul>
          <div className="mt-2 flex gap-2"><Button size="sm" variant="secondary" onClick={load}>Reload their values</Button><Button size="sm" onClick={() => save(true)}>Save mine anyway</Button></div>
        </div>
      )}
      {row && (
        <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
          {row.fields.map((f) => {
            const dirty = !f.formula && (vals[f.ref] ?? '') !== (f.edit ?? '')
            return (
              <label key={f.ref} className="block">
                <span className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                  <span className="truncate">{f.header}</span>
                  <span className="font-mono text-[10px] font-normal text-slate-400 normal-case">{f.ref}</span>
                  {f.key && <KeyRound size={11} className="text-amber-500" title="Coil number column" />}
                  {f.formula && <FunctionSquare size={11} className="text-sky-600" />}
                </span>
                {f.formula ? (
                  <div className="flex h-9 items-center justify-between rounded-lg bg-slate-50 px-2.5 text-sm text-slate-700 ring-1 ring-slate-200" title={f.edit}>
                    <span className="truncate">{f.display || '—'}</span><span className="ml-2 shrink-0 font-mono text-[10.5px] text-sky-700">{f.edit}</span>
                  </div>
                ) : (
                  <input value={vals[f.ref] ?? ''} onChange={(e) => setVals((v) => ({ ...v, [f.ref]: e.target.value }))}
                    inputMode={f.kind === 'number' ? 'decimal' : undefined} placeholder={f.kind === 'date' ? 'dd.mm.yyyy' : ''}
                    className={clsx('h-9 w-full rounded-lg border bg-white px-2.5 text-sm text-slate-800 outline-none focus:ring-2',
                      dirty ? 'border-amber-400 bg-amber-50/40 focus:ring-amber-100' : 'border-slate-200 focus:border-brand-400 focus:ring-brand-100')} />
                )}
                {dirty && <span className="mt-0.5 block truncate text-[10.5px] text-slate-500">was: {f.edit || 'empty'}</span>}
              </label>
            )
          })}
        </div>
      )}
      {row && <p className="mt-4 text-[11.5px] text-slate-500">Calculated columns (fx) update automatically. Numbers in MT; dates as dd.mm.yyyy. The RM register is updated from the sheet automatically.</p>}
    </Modal>
  )
}

export function EditCoilButton({ coil, className, size = 'md', label = 'Edit coil info' }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button size={size} variant="secondary" className={className} onClick={(e) => { e.preventDefault(); e.stopPropagation(); setOpen(true) }}><PenLine size={14} /> {label}</Button>
      {open && (
        // React events bubble out of portals: keep clicks inside the dialog from reaching e.g. a clickable table row
        <span onClick={(e) => e.stopPropagation()} onMouseDown={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
          <CoilEditModal coil={coil} open={open} onClose={() => setOpen(false)} />
        </span>
      )}
    </>
  )
}
