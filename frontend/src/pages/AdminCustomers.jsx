import clsx from 'clsx'
import { Building2, Loader2, Pencil, Plus, RotateCcw, Search, Trash2, X } from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { AdminOnly } from '../components/auth/Account'
import { FieldShell, Modal, TextInput } from '../components/rm/fields'
import { useToast } from '../components/Toast'
import { Badge, Button, Card, CardHeader, EmptyState, PageHeader, Spinner } from '../components/ui'
import { authApi } from '../lib/auth'
import { useSnapshot } from '../lib/snapshot'

const n = (x) => (x == null ? '—' : Number(x).toLocaleString('en-IN'))

/** Chip input for name lists (file-name aliases, processing-file names). Enter or comma adds a chip. */
function ChipInput({ value, onChange, placeholder, locked = [] }) {
  const [draft, setDraft] = useState('')
  const add = (raw) => {
    const items = raw.split(/[,;\n]/).map((s) => s.trim().toUpperCase().replace(/\s+/g, ' ')).filter(Boolean)
    if (items.length) onChange([...new Set([...value, ...items])])
    setDraft('')
  }
  return (
    <div className="flex min-h-10 flex-wrap items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 py-1.5 focus-within:border-brand-500 focus-within:ring-4 focus-within:ring-brand-500/10">
      {value.map((v) => (
        <span key={v} className="inline-flex items-center gap-1 rounded-md bg-slate-100 py-0.5 pr-1 pl-2 font-mono text-[11.5px] text-slate-700">
          {v}
          {!locked.includes(v) && <button type="button" onClick={() => onChange(value.filter((x) => x !== v))} className="rounded p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700"><X size={11} /></button>}
        </span>
      ))}
      <input value={draft} onChange={(e) => (/[,;]/.test(e.target.value) ? add(e.target.value) : setDraft(e.target.value))}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); add(draft) }
          if (e.key === 'Backspace' && !draft && value.length && !locked.includes(value[value.length - 1])) onChange(value.slice(0, -1))
        }}
        onBlur={() => draft && add(draft)} placeholder={value.length ? '' : placeholder} className="min-w-[120px] flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-slate-300" />
    </div>
  )
}

function CustomerForm({ open, editing, onClose, onSaved }) {
  const toast = useToast()
  const [f, setF] = useState({ code: '', name: '', aliases: [], proc_names: [] })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  useEffect(() => {
    if (!open) return
    setErr(null)
    setF(editing ? { code: editing.code, name: editing.name, aliases: editing.aliases, proc_names: editing.proc_names } : { code: '', name: '', aliases: [], proc_names: [] })
  }, [open, editing])
  const code = f.code.trim().toUpperCase().replace(/\s+/g, ' ')
  const aliases = code && !f.aliases.includes(code) ? [code, ...f.aliases] : f.aliases
  const save = async () => {
    setBusy(true)
    setErr(null)
    try {
      const body = { name: f.name, aliases, proc_names: f.proc_names.length || editing?.catch_all ? f.proc_names : [code] }
      const c = editing ? await authApi.updateCustomer(editing.code, body) : await authApi.createCustomer({ code, ...body })
      toast.success(editing ? 'Customer updated' : 'Customer added', `${c.code} · ${c.name}`)
      onSaved()
      onClose()
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  return (
    <Modal open={open} onClose={onClose} icon={editing ? Pencil : Plus} width="max-w-lg" title={editing ? `Edit ${editing.code}` : 'Add customer'}
      subtitle="How the app recognises this customer in file names and in the processing file."
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy || !code || !f.name.trim()}>{busy && <Loader2 size={14} className="animate-spin" />}{editing ? 'Save changes' : 'Add customer'}</Button></>}>
      <div className="space-y-4">
        <div className="grid grid-cols-[160px_1fr] gap-3">
          <FieldShell label="Code" required hint={editing ? 'Cannot be changed' : 'Short, as in the files'}>
            <TextInput value={f.code} onChange={(v) => setF((x) => ({ ...x, code: v.toUpperCase() }))} disabled={!!editing} autoFocus={!editing} placeholder="e.g. JINDAL" className="font-mono disabled:bg-slate-50 disabled:text-slate-500" />
          </FieldShell>
          <FieldShell label="Name" required><TextInput value={f.name} onChange={(v) => setF((x) => ({ ...x, name: v }))} autoFocus={!!editing} placeholder="e.g. Jindal Stainless Ltd" /></FieldShell>
        </div>
        <FieldShell label="Names in file names" hint="The stock file name contains one of these, e.g. “JSL STOCK 14.11.2026.xlsx”">
          <ChipInput value={aliases} locked={code ? [code] : []} onChange={(v) => setF((x) => ({ ...x, aliases: v }))} placeholder="Type a name and press Enter" />
        </FieldShell>
        {!editing?.catch_all && (
          <FieldShell label="Names in the processing file (CUS NAME column)" hint="Rows with one of these names belong to this customer">
            <ChipInput value={f.proc_names} onChange={(v) => setF((x) => ({ ...x, proc_names: v }))} placeholder={code ? `Defaults to ${code}` : 'Type a name and press Enter'} />
          </FieldShell>
        )}
        {err && <div className="rounded-lg bg-red-50 px-3 py-2 text-[13px] font-medium text-red-700 ring-1 ring-red-600/15">{err}</div>}
      </div>
    </Modal>
  )
}

function Chips({ items }) {
  if (!items?.length) return <span className="text-xs text-slate-300">—</span>
  return <div className="flex flex-wrap gap-1">{items.map((a) => <span key={a} className="rounded bg-slate-100 px-1.5 py-px font-mono text-[11px] text-slate-600">{a}</span>)}</div>
}

function Customers_() {
  const toast = useToast()
  const { refresh } = useSnapshot()
  const [data, setData] = useState(null)
  const [q, setQ] = useState('')
  const [form, setForm] = useState({ open: false, editing: null })
  const [del, setDel] = useState(null)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => authApi.customers().then(setData).catch((e) => toast.error('Customers', e.message)), []) // eslint-disable-line
  useEffect(() => { load() }, [load])
  const changed = () => { load(); refresh?.() }

  const rows = useMemo(() => {
    const s = q.trim().toUpperCase()
    return (data?.customers || []).filter((c) => !s || c.code.includes(s) || c.name.toUpperCase().includes(s) || c.aliases.some((a) => a.includes(s)))
  }, [data, q])

  const remove = async () => {
    setBusy(true)
    try { await authApi.deleteCustomer(del.code, reason); toast.success('Customer deleted', `${del.code} is hidden. Its data is kept and it can be restored.`); setDel(null); setReason(''); changed() } catch (e) { toast.error('Not deleted', e.message) } finally { setBusy(false) }
  }
  const restore = async (c) => {
    try { await authApi.restoreCustomer(c.code); toast.success('Customer restored', c.code); changed() } catch (e) { toast.error('Not restored', e.message) }
  }

  if (!data) return <Spinner />
  return (
    <>
      <PageHeader eyebrow="Admin" title="Customer setup" subtitle="The job-work customers the app recognises in stock files, the processing file, work orders and email."
        actions={<Button onClick={() => setForm({ open: true, editing: null })}><Plus size={15} /> Add customer</Button>} />
      <Card className="overflow-hidden">
        <CardHeader icon={Building2} title="Customer list" subtitle={`${data.customers.length} active`}
          action={<div className="relative"><Search size={14} className="absolute top-1/2 left-2.5 -translate-y-1/2 text-slate-400" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search customers" className="h-8 w-48 rounded-md border border-slate-200 pr-2 pl-8 text-xs outline-none focus:border-brand-500" /></div>} />
        {rows.length === 0 ? <EmptyState icon={Building2} title="No customers found" /> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="border-b border-slate-200 bg-slate-50/70 text-left text-[10.5px] tracking-wide text-slate-500 uppercase">
                <th className="px-5 py-2.5">Customer</th><th className="px-3">In file names</th><th className="px-3">In processing file</th>
                <th className="px-3 text-right">Files</th><th className="px-3 text-right">RM coils</th><th className="px-5 text-right"> </th></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((c) => (
                  <tr key={c.code} className="align-top transition hover:bg-slate-50/60">
                    <td className="px-5 py-3">
                      <div className="flex items-center gap-2"><span className="font-mono text-[13px] font-semibold text-slate-900">{c.code}</span>{c.catch_all && <Badge tone="info">Catch-all</Badge>}</div>
                      <div className="text-xs text-slate-500">{c.name}</div>
                    </td>
                    <td className="px-3 py-3"><Chips items={c.aliases} /></td>
                    <td className="px-3 py-3">{c.catch_all ? <span className="text-xs text-slate-500">Every name no other customer matches</span> : <Chips items={c.proc_names} />}</td>
                    <td className="px-3 py-3 text-right tabular-nums text-slate-600">{n(c.usage?.files)}</td>
                    <td className="px-3 py-3 text-right tabular-nums text-slate-600">{n(c.usage?.rm_coils)}</td>
                    <td className="px-5 py-2.5 text-right whitespace-nowrap">
                      <Button size="sm" variant="ghost" onClick={() => setForm({ open: true, editing: c })}><Pencil size={13} /> Edit</Button>
                      {!c.catch_all && <Button size="sm" variant="danger" onClick={() => setDel(c)}><Trash2 size={13} /></Button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {data.deleted.length > 0 && (
        <Card className="mt-5 overflow-hidden">
          <CardHeader icon={Trash2} title="Deleted customers" subtitle="Hidden from the app. Their files, RM entries and history are kept." />
          <div className="divide-y divide-slate-100">
            {data.deleted.map((c) => (
              <div key={c.code} className="flex items-center gap-4 px-5 py-3 text-sm">
                <span className="font-mono font-semibold text-slate-500">{c.code}</span>
                <span className="text-slate-500">{c.name}</span>
                <span className="text-xs text-slate-400">deleted {new Date(c.deleted_at).toLocaleDateString('en-IN')}</span>
                <Button size="sm" variant="secondary" className="ml-auto" onClick={() => restore(c)}><RotateCcw size={13} /> Restore</Button>
              </div>
            ))}
          </div>
        </Card>
      )}

      <CustomerForm open={form.open} editing={form.editing} onClose={() => setForm({ open: false, editing: null })} onSaved={changed} />
      <Modal open={!!del} onClose={() => setDel(null)} tone="red" icon={Trash2} width="max-w-md" title={`Delete customer ${del?.code}?`}
        subtitle="It disappears from dashboards, file detection and entry forms. Nothing is erased — files, RM entries and history stay, and you can restore it."
        footer={<><Button variant="secondary" onClick={() => setDel(null)}>Cancel</Button><Button onClick={remove} disabled={busy} variant="destructive">{busy && <Loader2 size={14} className="animate-spin" />}Delete customer</Button></>}>
        {del?.usage && (del.usage.files > 0 || del.usage.rm_coils > 0) && (
          <div className={clsx('mb-3 rounded-lg bg-amber-50 px-3 py-2 text-[13px] text-amber-900 ring-1 ring-amber-600/20')}>
            {del.code} has {n(del.usage.files)} uploaded file(s) and {n(del.usage.rm_coils)} RM coil(s).
          </div>
        )}
        <FieldShell label="Reason (optional)"><TextInput value={reason} onChange={setReason} placeholder="e.g. no longer a customer" /></FieldShell>
      </Modal>
    </>
  )
}

export default function AdminCustomers() {
  return <AdminOnly><Customers_ /></AdminOnly>
}
