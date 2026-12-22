import clsx from 'clsx'
import { CheckCircle2, Download, FileSpreadsheet, Loader2, Trash2, Upload, XCircle } from 'lucide-react'
import { useRef, useState } from 'react'
import { Badge, Button, Card, CardHeader, PageHeader } from '../../components/ui'
import { useAuth } from '../../lib/auth'
import { dmy, int, longDate } from '../../lib/format'
import { lodhaApi } from '../../lib/lodha'
import { useLodha } from '../../lib/lodhaCtx'

const fmtSize = (b) => (b > 1 << 20 ? `${(b / (1 << 20)).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`)
const when = (iso) => {
  try { return new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) } catch { return iso }
}
const KIND_HELP = {
  lodha: 'LODHA STOCK dd.mm.yyyy — sheets LODHA RM and LODHA FG',
  llp: 'AUTO STOCK LLP — RM / FG sheets per location (Hemnil, Kalamboli, Mita, Steelex)',
  pvt: 'Auto Stocks PVT — RM / FG sheets per location (Ramdev, Kalamboli, Mita, Steelex, Lodha)',
  processing: 'LLP PROCESSING — the work-order sheet (W/O, coil, planned, WIP, dispatched)',
}

export default function LodhaUploads() {
  const { status, refresh } = useLodha()
  const { isAdmin } = useAuth()
  const [picked, setPicked] = useState([])
  const [override, setOverride] = useState('')
  const [busy, setBusy] = useState(false)
  const [results, setResults] = useState(null)
  const [drag, setDrag] = useState(false)
  const input = useRef(null)
  const files = (status?.files || []).slice().sort((a, b) => (b.date + b.uploaded_at).localeCompare(a.date + a.uploaded_at))
  const kinds = status?.kinds || {}
  const latestByKind = {}
  files.forEach((f) => { if (!latestByKind[f.kind]) latestByKind[f.kind] = f })

  const add = (list) => setPicked((p) => {
    const names = new Set(p.map((f) => f.name))
    return [...p, ...Array.from(list).filter((f) => /\.xlsx?m?$/i.test(f.name) && !names.has(f.name))]
  })
  const upload = async () => {
    if (!picked.length) return
    setBusy(true); setResults(null)
    try {
      const r = await lodhaApi.upload(picked, override || null)
      setResults(r.results)
      setPicked([])
      await refresh()
    } catch (e) {
      setResults([{ name: 'Upload', ok: false, error: e.message }])
    } finally { setBusy(false) }
  }
  const del = async (f) => {
    if (!window.confirm(`Delete “${f.name}” (${dmy(f.date)})? The stock of that date will no longer include it.`)) return
    try { await lodhaApi.deleteFile(f.id); await refresh() } catch (e) { window.alert(e.message) }
  }

  return (
    <div>
      <PageHeader eyebrow="Lodha stock" title="Upload Lodha stock files"
        subtitle="Upload the daily workbooks. The type and stock date are read from each file; uploading the same type for the same date replaces the older copy." />

      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <CardHeader icon={Upload} title="New files" subtitle="Excel workbooks (.xlsx). You can pick all four at once." />
          <div className="p-5">
            <div onDragOver={(e) => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)}
              onDrop={(e) => { e.preventDefault(); setDrag(false); add(e.dataTransfer.files) }}
              onClick={() => input.current?.click()}
              className={clsx('flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition',
                drag ? 'border-brand-400 bg-brand-50' : 'border-slate-200 hover:border-brand-300 hover:bg-slate-50')}>
              <FileSpreadsheet size={30} className="text-brand-600" />
              <div className="mt-2 text-sm font-semibold text-slate-700">Drop the Lodha workbooks here or click to choose</div>
              <div className="mt-1 text-xs text-slate-500">LODHA STOCK · AUTO STOCK LLP · Auto Stocks PVT · LLP PROCESSING</div>
              <input ref={input} type="file" multiple accept=".xlsx,.xlsm" className="hidden" data-testid="lodha-file-input"
                onChange={(e) => { add(e.target.files); e.target.value = '' }} />
            </div>
            {picked.length > 0 && (
              <ul className="mt-4 divide-y divide-slate-100 rounded-lg ring-1 ring-slate-200">
                {picked.map((f) => (
                  <li key={f.name} className="flex items-center gap-3 px-3 py-2 text-sm">
                    <FileSpreadsheet size={16} className="text-emerald-600" /><span className="flex-1 truncate">{f.name}</span>
                    <span className="text-xs text-slate-400">{fmtSize(f.size)}</span>
                    <button onClick={() => setPicked((p) => p.filter((x) => x !== f))} className="text-slate-400 hover:text-red-600"><XCircle size={15} /></button>
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-4 flex flex-wrap items-end gap-3">
              <label className="text-xs text-slate-500">Stock date (optional)
                <input type="date" value={override} onChange={(e) => setOverride(e.target.value)}
                  className="mt-1 block h-9 rounded-lg px-2 text-sm text-slate-700 ring-1 ring-slate-200 outline-none ring-inset" />
              </label>
              <span className="pb-2 text-xs text-slate-400">Leave empty to use the date found in the file / file name.</span>
              <Button className="ml-auto" disabled={!picked.length || busy} onClick={upload} data-testid="lodha-upload-btn">
                {busy ? <Loader2 size={15} className="animate-spin" /> : <Upload size={15} />}
                {busy ? 'Reading the workbooks…' : `Upload ${picked.length || ''} file${picked.length === 1 ? '' : 's'}`}
              </Button>
            </div>
            {results && (
              <ul className="mt-4 space-y-2" data-testid="lodha-upload-results">
                {results.map((r, i) => (
                  <li key={i} className={clsx('flex items-start gap-2 rounded-lg px-3 py-2 text-sm ring-1', r.ok ? 'bg-emerald-50 text-emerald-900 ring-emerald-200' : 'bg-red-50 text-red-800 ring-red-200')}>
                    {r.ok ? <CheckCircle2 size={16} className="mt-0.5 shrink-0" /> : <XCircle size={16} className="mt-0.5 shrink-0" />}
                    <div><b className="font-semibold">{r.name}</b> — {r.ok
                      ? <>read as <b>{r.kind_label}</b> for {longDate(r.date)} · {int((r.rows?.rm || 0))} RM rows, {int(r.rows?.fg || 0)} FG rows{r.rows?.processing ? `, ${int(r.rows.processing)} processing rows` : ''}{r.replaced?.length ? ' · replaced the older copy' : ''}</>
                      : r.error}</div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader icon={FileSpreadsheet} title="What the dashboard needs" subtitle="Newest copy of each workbook" />
          <ul className="divide-y divide-slate-100">
            {Object.entries(kinds).map(([k, label]) => {
              const f = latestByKind[k]
              return (
                <li key={k} className="flex items-start gap-3 px-5 py-3">
                  {f ? <CheckCircle2 size={17} className="mt-0.5 shrink-0 text-emerald-500" /> : <XCircle size={17} className="mt-0.5 shrink-0 text-red-400" />}
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-slate-800">{label}</div>
                    <div className="text-xs text-slate-500">{f ? `${f.name} · stock of ${longDate(f.date)}` : KIND_HELP[k]}</div>
                  </div>
                </li>
              )
            })}
          </ul>
        </Card>
      </div>

      <Card className="mt-6">
        <CardHeader title="Uploaded files" subtitle={`${files.length} file${files.length === 1 ? '' : 's'} · ${status?.dates?.length || 0} stock date${status?.dates?.length === 1 ? '' : 's'}`} />
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="lodha-files">
            <thead><tr className="border-b border-slate-100 text-left text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
              <th className="px-5 py-2.5">Stock date</th><th className="px-3 py-2.5">File</th><th className="px-3 py-2.5">Type</th>
              <th className="px-3 py-2.5">Sheets read</th><th className="px-3 py-2.5">Uploaded</th><th className="px-5 py-2.5 text-right" />
            </tr></thead>
            <tbody>
              {files.map((f) => (
                <tr key={f.id} className="border-b border-slate-50">
                  <td className="px-5 py-2.5 font-medium whitespace-nowrap">{dmy(f.date)}</td>
                  <td className="px-3 py-2.5"><div className="max-w-[280px] truncate" title={f.name}>{f.name}</div><div className="text-xs text-slate-400">{fmtSize(f.size || 0)}</div></td>
                  <td className="px-3 py-2.5"><Badge tone="info">{f.kind_label}</Badge></td>
                  <td className="px-3 py-2.5 text-xs text-slate-500">{(f.sheets || []).filter((s) => s.used).map((s) => s.sheet).join(', ')}</td>
                  <td className="px-3 py-2.5 text-xs whitespace-nowrap text-slate-500">{when(f.uploaded_at)}<br />{f.by_name || f.by}</td>
                  <td className="px-5 py-2.5 text-right whitespace-nowrap">
                    {f.has_original && <a href={lodhaApi.downloadUrl(f.id)} className="mr-1 inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-brand-700" title="Download the original"><Download size={15} /></a>}
                    {isAdmin && <button onClick={() => del(f)} className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 hover:bg-red-50 hover:text-red-600" title="Delete (admin)"><Trash2 size={15} /></button>}
                  </td>
                </tr>
              ))}
              {!files.length && <tr><td colSpan={6} className="px-5 py-8 text-center text-sm text-slate-400">No files yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  )
}
