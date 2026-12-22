import clsx from 'clsx'
import {
  AlertCircle, CheckCircle2, CloudUpload, Download, Factory, FileSpreadsheet, Loader2, RefreshCcw, Trash2, Users, X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Badge, Button, Card, CardHeader, EmptyState, PageHeader } from '../components/ui'
import { api } from '../lib/api'
import { dmy, int, longDate } from '../lib/format'
import { useSnapshot } from '../lib/snapshot'
import { useAuth } from '../lib/auth'

const fmtSize = (b) => (b > 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.round(b / 1024)} KB`)

export default function Uploads() {
  const { isAdmin } = useAuth()
  const { refresh, setDate } = useSnapshot()
  const nav = useNavigate()
  const [queue, setQueue] = useState([]) // {file, detect}
  const [results, setResults] = useState(null)
  const [busy, setBusy] = useState(false)
  const [drag, setDrag] = useState(false)
  const [overrideDate, setOverrideDate] = useState('')
  const [stored, setStored] = useState([])
  const inputRef = useRef(null)

  const loadStored = useCallback(() => api.files().then(setStored), [])
  useEffect(() => { loadStored() }, [loadStored])

  const addFiles = async (list) => {
    const files = [...list].filter((f) => /\.xlsx?m?$/i.test(f.name))
    if (!files.length) return
    setResults(null)
    let det = []
    try {
      det = await fetch('/api/detect', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(files.map((f) => f.name)) }).then((r) => r.json())
    } catch { /* detection preview is optional */ }
    setQueue((q) => {
      const names = new Set(q.map((x) => x.file.name))
      return [...q, ...files.filter((f) => !names.has(f.name)).map((f) => ({ file: f, detect: det.find((d) => d.filename === f.name) }))]
    })
  }

  const upload = async () => {
    setBusy(true)
    try {
      const res = await api.upload(queue.map((q) => q.file), overrideDate || null)
      setResults(res.results)
      setQueue([])
      const okDates = res.results.filter((r) => r.ok).map((r) => r.file.date).sort()
      await refresh(okDates[okDates.length - 1])
      loadStored()
    } catch (e) {
      setResults([{ filename: 'Upload', ok: false, error: e.message }])
    } finally {
      setBusy(false)
    }
  }

  const remove = async (f) => {
    if (!window.confirm(`Remove ${f.filename} from snapshot ${dmy(f.date)}?`)) return
    await api.deleteFile(f.id)
    await refresh()
    loadStored()
  }

  const byDate = useMemo(() => {
    const m = {}
    stored.forEach((f) => { (m[f.date] ||= []).push(f) })
    return Object.entries(m).sort((a, b) => b[0].localeCompare(a[0]))
  }, [stored])

  const missingDate = queue.some((q) => q.detect && !q.detect.date)

  return (
    <>
      <PageHeader eyebrow="Data" title="Data uploads"
        subtitle="Upload the job-work processing file and customer stock files. The date and customer are detected from the file name, e.g. 'NG STOCK 14.11.2026.xlsx'." />

      <Card>
        <div
          onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); addFiles(e.dataTransfer.files) }}
          onClick={() => inputRef.current?.click()}
          className={clsx(
            'm-5 flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-12 text-center transition',
            drag ? 'border-brand-500 bg-brand-50' : 'border-slate-200 bg-slate-50/60 hover:border-brand-200 hover:bg-brand-50/40',
          )}
        >
          <div className="mb-3 rounded-2xl bg-white p-3 text-brand-600 shadow-sm ring-1 ring-slate-200"><CloudUpload size={26} /></div>
          <div className="text-sm font-semibold text-slate-900">Drop Excel files here or click to browse</div>
          <div className="mt-1 text-xs text-slate-500">.xlsx · multiple files · re-uploading a customer for the same date replaces the old file</div>
          <input ref={inputRef} type="file" multiple accept=".xlsx,.xlsm" className="hidden" onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
        </div>

        {queue.length > 0 && (
          <div className="border-t border-slate-100">
            <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
              <div className="text-sm font-semibold text-slate-900">{queue.length} file{queue.length > 1 ? 's' : ''} ready</div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="flex items-center gap-2 text-xs text-slate-500">
                  Date override
                  <input type="date" value={overrideDate} onChange={(e) => setOverrideDate(e.target.value)}
                    className={clsx('h-8 rounded-lg border px-2 text-xs', missingDate && !overrideDate ? 'border-red-300' : 'border-slate-200')} />
                </label>
                <Button variant="ghost" size="sm" onClick={() => setQueue([])}>Clear</Button>
                <Button onClick={upload} disabled={busy}>
                  {busy ? <Loader2 size={15} className="animate-spin" /> : <CloudUpload size={15} />} {busy ? 'Processing…' : 'Upload & process'}
                </Button>
              </div>
            </div>
            <ul className="divide-y divide-slate-100 border-t border-slate-100">
              {queue.map((q) => (
                <li key={q.file.name} className="flex items-center gap-3 px-5 py-2.5 text-sm">
                  <FileSpreadsheet size={17} className="shrink-0 text-emerald-600" />
                  <span className="min-w-0 flex-1 truncate font-medium text-slate-800">{q.file.name}</span>
                  <DetectChip d={q.detect} overrideDate={overrideDate} />
                  <span className="w-16 text-right text-xs text-slate-400">{fmtSize(q.file.size)}</span>
                  <button onClick={() => setQueue((x) => x.filter((y) => y !== q))} className="text-slate-300 hover:text-red-500"><X size={15} /></button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {results && (
          <div className="border-t border-slate-100 px-5 py-4">
            <div className="mb-2 flex items-center justify-between">
              <div className="text-sm font-semibold text-slate-900">
                Processing results · {results.filter((r) => r.ok).length}/{results.length} successful
              </div>
              {results.some((r) => r.ok) && (
                <Button size="sm" variant="secondary" onClick={() => { const d = results.find((r) => r.ok)?.file.date; if (d) setDate(d); nav('/') }}>
                  Open dashboard
                </Button>
              )}
            </div>
            <ul className="space-y-1.5">
              {results.map((r) => (
                <li key={r.filename} className={clsx('flex items-start gap-2.5 rounded-lg px-3 py-2 text-sm', r.ok ? 'bg-emerald-50/70' : 'bg-red-50')}>
                  {r.ok ? <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-emerald-600" /> : <AlertCircle size={16} className="mt-0.5 shrink-0 text-red-600" />}
                  <div className="min-w-0 flex-1">
                    <div className="font-medium text-slate-800">{r.filename}</div>
                    {r.ok ? (
                      <div className="text-xs text-slate-600">
                        {r.file.kind === 'processing' ? 'Processing register' : `Customer · ${r.file.customer_name}`} · {dmy(r.file.date)} · {statsText(r.file)}
                        {r.replaced && <span className="text-amber-700"> · replaced previous upload</span>}
                        {r.warnings?.map((w) => <div key={w} className="text-amber-700">⚠ {w}</div>)}
                      </div>
                    ) : (
                      <div className="text-xs text-red-700">{r.error}</div>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
      </Card>

      <Card className="mt-6">
        <CardHeader title="Stored snapshots" subtitle="Files kept on the server, grouped by snapshot date" icon={FileSpreadsheet}
          action={<Button variant="ghost" size="sm" onClick={loadStored}><RefreshCcw size={13} /> Refresh</Button>} />
        {byDate.length === 0 && <EmptyState icon={FileSpreadsheet} title="No files uploaded yet" />}
        {byDate.map(([d, files]) => {
          const hasProc = files.some((f) => f.kind === 'processing')
          return (
            <div key={d} className="border-b border-slate-100 last:border-0">
              <div className="flex flex-wrap items-center gap-3 bg-slate-50/70 px-5 py-2.5">
                <div className="text-sm font-semibold text-slate-900">{longDate(d)}</div>
                <Badge tone={hasProc ? 'ok' : 'critical'} dot>{hasProc ? 'Processing file' : 'Processing file missing'}</Badge>
                <span className="text-xs text-slate-500">{files.filter((f) => f.kind === 'customer').length} customer files</span>
                <Button size="sm" variant="ghost" className="ml-auto" onClick={() => { setDate(d); nav('/') }}>View dashboard →</Button>
              </div>
              <table className="w-full text-sm">
                <tbody className="divide-y divide-slate-100">
                  {files.map((f) => (
                    <tr key={f.id} className="hover:bg-slate-50/60">
                      <td className="w-10 py-2.5 pl-5">
                        {f.kind === 'processing' ? <Factory size={16} className="text-brand-600" /> : <Users size={16} className="text-slate-400" />}
                      </td>
                      <td className="px-2 py-2.5">
                        <div className="font-medium text-slate-800">{f.kind === 'processing' ? 'Job Work Processing' : f.customer_name}</div>
                        <div className="text-xs text-slate-400">{f.filename}</div>
                      </td>
                      <td className="hidden px-3 text-xs text-slate-500 md:table-cell">{statsText(f)}</td>
                      <td className="hidden px-3 text-xs text-slate-500 lg:table-cell">
                        {f.calc_date && f.calc_date !== f.date ? <Badge tone="warning">recalculated {dmy(f.calc_date)}</Badge> : f.kind === 'customer' ? <Badge tone="ok">current</Badge> : null}
                      </td>
                      <td className="hidden px-3 text-xs text-slate-400 sm:table-cell">{fmtSize(f.size)}</td>
                      <td className="hidden px-3 text-xs text-slate-400 lg:table-cell">{f.uploaded_at?.replace('T', ' ')}</td>
                      <td className="pr-5 text-right whitespace-nowrap">
                        {f.kind === 'customer' && f.customer_code && (
                          <a href={api.liveWorkbookUrl(f.customer_code)} className="mr-1 inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-emerald-700 ring-1 ring-emerald-200 ring-inset hover:bg-emerald-50" title="Live workbook — this file plus every RM entry saved in the app">
                            <FileSpreadsheet size={13} /> Live copy
                          </a>
                        )}
                        <a href={api.fileUrl(f.id)} className="inline-flex rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700" title="Download the original upload (unchanged)"><Download size={15} /></a>
                        {isAdmin && <button onClick={() => remove(f)} className="inline-flex rounded-md p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600" title="Remove"><Trash2 size={15} /></button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        })}
      </Card>
    </>
  )
}

function statsText(f) {
  const s = f.stats || {}
  if (f.kind === 'processing') return `${int(s.rows)} plan lines · ${int(s.customers)} customers`
  return `${int(s.rm_rows)} RM coils · ${int(s.fg_rows)} FG rows${s.scrap_rows ? ` · ${int(s.scrap_rows)} scrap rows` : ''}`
}

function DetectChip({ d, overrideDate }) {
  if (!d) return <Badge>detecting…</Badge>
  const date = overrideDate || d.date
  if (!date) return <Badge tone="critical">no date in name</Badge>
  if (d.kind === 'processing') return <Badge tone="open">Processing · {dmy(date)}</Badge>
  if (!d.customer_code) return <Badge tone="critical">customer not detected</Badge>
  return <Badge tone="ok">{d.customer_name} · {dmy(date)}</Badge>
}
