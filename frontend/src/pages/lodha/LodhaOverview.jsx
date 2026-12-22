import clsx from 'clsx'
import {
  AlertTriangle, ArrowRight, Boxes, CalendarClock, ChevronDown, Download, Factory, Hourglass, Layers, PackageCheck, PackagePlus,
  ShieldAlert, Tag, Truck,
} from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import DataTable from '../../components/DataTable'
import { BarList, BOOK_OPTIONS, NoLodhaData, ageTone } from '../../components/lodha/parts'
import { Badge, Button, Card, CardHeader, KpiCard, Meter, PageHeader, ProgressBar, Spinner } from '../../components/ui'
import { dmy, int, longDate, mt } from '../../lib/format'
import { BOOK_COLORS, STAGE_COLORS, lodhaApi } from '../../lib/lodha'
import { useLodha, useLodhaData } from '../../lib/lodhaCtx'

function Tip({ active, payload, label, labelFmt }) {
  if (!active || !payload?.length) return null
  return (
    <div className="rounded-lg bg-white px-3 py-2 text-xs shadow-lg ring-1 ring-slate-200">
      <div className="mb-1 font-semibold text-slate-800">{labelFmt ? labelFmt(label) : label}</div>
      {payload.map((p) => (
        <div key={p.dataKey} className="flex items-center gap-2 text-slate-600">
          <span className="h-2 w-2 rounded-full" style={{ background: p.color }} />{p.name}<span className="tabular ml-auto pl-4 font-semibold text-slate-900">{mt(p.value)} MT</span>
        </div>
      ))}
    </div>
  )
}

export default function LodhaOverview() {
  const { hasData, status, books, date } = useLodha()
  const nav = useNavigate()
  const { data: s, loading, error } = useLodhaData((d, b) => lodhaApi.summary(d, b))
  const [showIdle, setShowIdle] = useState(false)
  if (status && !hasData) return <NoLodhaData />
  if (error) return <div className="pt-10 text-center text-sm text-red-600">{error}</div>
  if (!s) return <Spinner label="Reading the Lodha stock…" />
  const t = s.totals
  const scopeLabel = (BOOK_OPTIONS.find((b) => b.id === books) || BOOK_OPTIONS[0]).label
  const stale = s.files.filter((f) => f.stale)
  const active = s.books.filter((b) => b.active)
  const idle = s.books.filter((b) => !b.active)
  const maxBook = Math.max(...active.map((b) => b.total), 0.001)
  const toRm = (params) => nav(`/lodha/rm?${new URLSearchParams(params)}`)

  return (
    <div className={clsx(loading && 'opacity-70 transition-opacity')}>
      <PageHeader
        eyebrow="Lodha stock" title="Company stock overview"
        subtitle={<>Stock of <b className="font-semibold text-slate-700">{longDate(s.date)}</b> · {scopeLabel} · {int(t.coils)} open coils</>}
        actions={<>
          <Button variant="secondary" as="a" href={lodhaApi.exportUrl(date, 'rm', { books })}><Download size={15} /> RM stock (Excel)</Button>
          <Button variant="secondary" as="a" href={lodhaApi.exportUrl(date, 'fg', { books })}><Download size={15} /> FG stock (Excel)</Button>
        </>}
      />

      {stale.length > 0 && (
        <div className="mb-5 flex items-start gap-3 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900 ring-1 ring-amber-200">
          <CalendarClock size={17} className="mt-0.5 shrink-0" />
          <div>Some files are older than {longDate(s.date)} — shown from their own date: {stale.map((f) => `${f.kind_label} (${dmy(f.date)})`).join(', ')}.
            <Link to="/lodha/uploads" className="ml-1 font-semibold underline">Upload newer files</Link></div>
        </div>
      )}

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <KpiCard label="Total in hand" value={t.total} color="#0b2340" icon={Layers} sub={`${int(t.coils)} open coils`}
          footer={<ProgressBar height={6} segments={[{ label: 'RM', value: t.rm, color: STAGE_COLORS.rm }, { label: 'WIP', value: t.wip, color: STAGE_COLORS.wip }, { label: 'FG', value: t.fg, color: STAGE_COLORS.fg }]} />} />
        <KpiCard label="RM (raw coils)" value={t.rm} color={STAGE_COLORS.rm} icon={Boxes} sub={`${int(t.rm_coils)} coils with RM`} onClick={() => toRm({ stage: 'rm' })} />
        <KpiCard label="WIP" value={t.wip} color={STAGE_COLORS.wip} icon={Factory} sub={`${int(t.wip_coils)} coils in process`} onClick={() => nav('/lodha/processing?wip=1')} />
        <KpiCard label="FG ready" value={t.fg} color={STAGE_COLORS.fg} icon={PackageCheck}
          sub={<>{int(t.fg_lines)} FG lines{t.fg_hold > 0 && <span className="text-amber-600"> · {mt(t.fg_hold)} on hold</span>}</>} onClick={() => nav('/lodha/fg')} />
        <KpiCard label="Inward · last 7 days" value={s.recent_inward_qty} color="#6366f1" icon={PackagePlus} sub={`${int(s.recent_inward_count)} coils received`}
          onClick={() => document.getElementById('recent-inward')?.scrollIntoView({ behavior: 'smooth' })} />
      </div>

      {/* stock books */}
      <Card className="mt-6">
        <CardHeader icon={Layers} title="Stock by book & location" subtitle="Lodha main stock book and the LLP / PVT auto stock books — RM, WIP and FG still open" />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b border-slate-100 text-left text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
              <th className="px-5 py-2.5">Book</th><th className="px-3 py-2.5 text-right">RM</th><th className="px-3 py-2.5 text-right">WIP</th>
              <th className="px-3 py-2.5 text-right">FG</th><th className="px-3 py-2.5 text-right">Total MT</th><th className="w-[22%] px-3 py-2.5">Share</th>
              <th className="px-3 py-2.5 text-right">Coils</th><th className="px-3 py-2.5">Last inward</th><th className="px-5 py-2.5">Last dispatch</th>
            </tr></thead>
            <tbody>
              {active.map((b) => (
                <tr key={b.book} className="cursor-pointer border-b border-slate-50 hover:bg-slate-50" onClick={() => toRm({ book: b.book })}>
                  <td className="px-5 py-2.5"><div className="flex items-center gap-2.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: BOOK_COLORS[b.book] || '#94a3b8' }} /><span className="font-medium text-slate-800">{b.label}</span></div></td>
                  <td className="tabular px-3 py-2.5 text-right">{mt(b.rm)}</td><td className="tabular px-3 py-2.5 text-right">{mt(b.wip)}</td>
                  <td className="tabular px-3 py-2.5 text-right">{mt(b.fg)}</td><td className="tabular px-3 py-2.5 text-right font-semibold text-slate-900">{mt(b.total)}</td>
                  <td className="px-3 py-2.5"><div className="flex items-center gap-2"><Meter value={b.total / maxBook * 100} color={BOOK_COLORS[b.book] || '#94a3b8'} height={7} className="flex-1" /><span className="tabular w-11 text-right text-xs text-slate-500">{(b.total / (t.total || 1) * 100).toFixed(1)}%</span></div></td>
                  <td className="tabular px-3 py-2.5 text-right">{int(b.coils)}</td>
                  <td className="px-3 py-2.5 text-slate-600">{dmy(b.last_inward)}</td><td className="px-5 py-2.5 text-slate-600">{dmy(b.last_dispatch)}</td>
                </tr>
              ))}
              <tr className="bg-slate-50/70 font-semibold text-slate-900">
                <td className="px-5 py-2.5">Total</td><td className="tabular px-3 py-2.5 text-right">{mt(t.rm)}</td><td className="tabular px-3 py-2.5 text-right">{mt(t.wip)}</td>
                <td className="tabular px-3 py-2.5 text-right">{mt(t.fg)}</td><td className="tabular px-3 py-2.5 text-right">{mt(t.total)}</td><td /><td className="tabular px-3 py-2.5 text-right">{int(t.coils)}</td><td colSpan={2} />
              </tr>
            </tbody>
          </table>
        </div>
        {idle.length > 0 && (
          <div className="border-t border-slate-100 px-5 py-2.5 text-xs text-slate-500">
            <button onClick={() => setShowIdle((v) => !v)} className="flex items-center gap-1 font-medium hover:text-slate-700">
              <ChevronDown size={14} className={clsx('transition', showIdle && 'rotate-180')} /> {idle.length} book{idle.length > 1 ? 's' : ''} with no open stock (history only)
            </button>
            {showIdle && <div className="mt-2 flex flex-wrap gap-2 pb-1">{idle.map((b) => (
              <span key={b.book} className="rounded-md bg-slate-100 px-2 py-1">{b.label} · {int(b.history_coils)} coils on record · last inward {dmy(b.last_inward)}</span>
            ))}</div>}
          </div>
        )}
      </Card>

      {/* charts */}
      <div className="mt-6 grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader icon={Hourglass} title="Aging" subtitle="Open coils by receive date (RM + WIP + FG) and FG lines by process date" />
          <div className="h-64 px-2 pt-4 pb-2">
            <ResponsiveContainer>
              <BarChart data={s.aging} margin={{ left: 0, right: 16 }} barGap={2}>
                <CartesianGrid vertical={false} stroke="#eef2f7" />
                <XAxis dataKey="bucket" tick={{ fontSize: 11, fill: '#64748b' }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} width={48} />
                <Tooltip content={<Tip />} cursor={{ fill: '#f8fafc' }} />
                <Legend wrapperStyle={{ fontSize: 12 }} iconType="circle" iconSize={8} />
                <Bar dataKey="rm" name="Open coils" fill="#1d4f88" radius={[4, 4, 0, 0]} onClick={(d) => toRm({ aging: d.bucket })} className="cursor-pointer" />
                <Bar dataKey="fg" name="FG lines" fill="#10b981" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
        <Card>
          <CardHeader icon={Truck} title="Weekly movement" subtitle="Last 12 weeks — coils received, processing planned, FG dispatched" />
          <div className="h-64 px-2 pt-4 pb-2">
            <ResponsiveContainer>
              <BarChart data={s.trend} margin={{ left: 0, right: 16 }} barGap={1}>
                <CartesianGrid vertical={false} stroke="#eef2f7" />
                <XAxis dataKey="week" tickFormatter={(w) => `${w.slice(8)}.${w.slice(5, 7)}`} tick={{ fontSize: 11, fill: '#64748b' }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={false} tickLine={false} width={48} />
                <Tooltip content={<Tip labelFmt={(w) => `Week of ${longDate(w)}`} />} cursor={{ fill: '#f8fafc' }} />
                <Legend wrapperStyle={{ fontSize: 12 }} iconType="circle" iconSize={8} />
                <Bar dataKey="inward" name="Inward" fill="#6366f1" radius={[3, 3, 0, 0]} />
                <Bar dataKey="processed" name="Processed" fill="#f59e0b" radius={[3, 3, 0, 0]} />
                <Bar dataKey="dispatched" name="Dispatched" fill="#10b981" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card>
          <CardHeader icon={Tag} title="By grade" subtitle="Open stock — click a grade for its coils" />
          <div className="p-5"><BarList items={s.by_grade} onPick={(i) => toRm({ grade: i.name })} /></div>
        </Card>
        <Card>
          <CardHeader icon={Boxes} title="By make" subtitle="Mill / supplier of the open coils" />
          <div className="p-5"><BarList items={s.by_make} color="#0ea5e9" onPick={(i) => toRm({ make: i.name })} /></div>
        </Card>
        <div className="space-y-6">
          <Card>
            <CardHeader icon={Layers} title="By thickness (mm)" />
            <div className="p-5"><BarList items={s.by_thick} color="#6366f1" /></div>
          </Card>
          {s.by_point.length > 0 && (
            <Card>
              <CardHeader icon={Factory} title="Lodha unloading points" subtitle="Where the open Lodha coils lie" />
              <div className="p-5"><BarList items={s.by_point} color="#f59e0b" /></div>
            </Card>
          )}
        </div>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader icon={PackageCheck} title="FG ready by customer" subtitle={`${int(t.fg_lines)} lines · ${mt(t.fg_sheet_qty)} MT on the FG sheets`}
            action={<Link to="/lodha/fg" className="flex items-center gap-1 text-xs font-semibold text-brand-700 hover:underline">All FG <ArrowRight size={13} /></Link>} />
          <div className="p-5"><BarList items={s.fg_by_customer} color="#10b981" onPick={(i) => nav(`/lodha/fg?customer=${encodeURIComponent(i.name)}`)} /></div>
        </Card>
        <Card>
          <CardHeader icon={ShieldAlert} title="Data checks" subtitle="Differences found inside the workbooks"
            action={<Link to="/lodha/checks" className="flex items-center gap-1 text-xs font-semibold text-brand-700 hover:underline">Open <ArrowRight size={13} /></Link>} />
          <div className="divide-y divide-slate-100">
            {Object.entries(s.checks).length === 0 && <div className="px-5 py-6 text-sm text-emerald-700">No differences found.</div>}
            {Object.entries(s.checks).map(([k, n]) => (
              <Link key={k} to={`/lodha/checks?type=${k}`} className="flex items-center gap-3 px-5 py-3 text-sm hover:bg-slate-50">
                <AlertTriangle size={15} className={k === 'negative' ? 'text-red-500' : 'text-amber-500'} />
                <span className="flex-1 text-slate-700">{CHECK_TEXT[k] || k}</span>
                <Badge tone={k === 'negative' ? 'critical' : 'warning'}>{n}</Badge>
              </Link>
            ))}
          </div>
          <div className="border-t border-slate-100 px-5 py-3">
            <div className="mb-2 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Reserved coils</div>
            <div className="text-sm text-slate-700"><b>{int(s.reserved_count)}</b> open coils are marked RESERVE — <b>{mt(s.reserved_qty)} MT</b>
              <button className="ml-2 text-xs font-semibold text-brand-700 hover:underline" onClick={() => toRm({ q: 'RESERVE' })}>Show</button></div>
          </div>
        </Card>
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader icon={Factory} title={`Processing — ${longDate(s.processing_day.date)}`}
            subtitle={`${int(s.processing_day.wos)} work orders · ${int(s.processing_day.coils)} coils · ${mt(s.processing_day.planned)} MT planned`}
            action={<Link to="/lodha/processing" className="flex items-center gap-1 text-xs font-semibold text-brand-700 hover:underline">Processing <ArrowRight size={13} /></Link>} />
          <DataTable dense pageSize={8} rows={s.processing_day.rows} rowKey={(r) => r.id}
            onRowClick={(r) => nav(`/lodha/coils/${encodeURIComponent(r.coil)}`)}
            columns={[
              { key: 'wo', header: 'W/O', render: (r) => <span className="text-xs">{r.wo}</span> },
              { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium text-slate-800">{r.coil}</span> },
              { key: 'size', header: 'Size', render: (r) => <span className="text-xs text-slate-500">{r.grade} · {r.thick} × {r.width} × {r.length}</span> },
              { key: 'process', header: 'Process' },
              { key: 'customer', header: 'Customer' },
              { key: 'planned', header: 'Planned', align: 'right', render: (r) => mt(r.planned) },
            ]} />
        </Card>
        <Card id="recent-inward">
          <CardHeader icon={PackagePlus} title="Received in the last 7 days" subtitle={`${int(s.recent_inward_count)} coils · ${mt(s.recent_inward_qty)} MT`} />
          <DataTable dense pageSize={8} rows={s.recent_inward} rowKey={(r) => r.id}
            onRowClick={(r) => nav(`/lodha/coils/${encodeURIComponent(r.coil)}`)}
            columns={[
              { key: 'recv', header: 'Date', render: (r) => dmy(r.recv) },
              { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium text-slate-800">{r.coil}</span> },
              { key: 'make', header: 'Make' },
              { key: 'size', header: 'Grade · size', render: (r) => <span className="text-xs text-slate-500">{r.grade} · {r.thick} × {r.width}</span> },
              { key: 'book_label', header: 'Book', render: (r) => <span className="text-xs">{r.book_label}</span> },
              { key: 'net', header: 'Net MT', align: 'right', render: (r) => mt(r.net) },
            ]} />
        </Card>
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader icon={Tag} title="Reserved coils" subtitle="Open coils whose remarks say RESERVE" />
          <DataTable dense pageSize={8} rows={s.reserved} rowKey={(r) => r.id} onRowClick={(r) => nav(`/lodha/coils/${encodeURIComponent(r.coil)}`)}
            columns={[
              { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium text-slate-800">{r.coil}</span> },
              { key: 'grade', header: 'Grade' },
              { key: 'remarks', header: 'Remarks', render: (r) => <span className="text-xs text-slate-600">{r.remarks}</span> },
              { key: 'open_qty', header: 'Open MT', align: 'right', render: (r) => mt(r.open_qty) },
            ]} />
        </Card>
        <Card>
          <CardHeader icon={Hourglass} title="Oldest open coils" subtitle="Longest in stock since receipt" />
          <DataTable dense pageSize={8} rows={s.oldest} rowKey={(r) => r.id} onRowClick={(r) => nav(`/lodha/coils/${encodeURIComponent(r.coil)}`)}
            columns={[
              { key: 'coil', header: 'Coil', render: (r) => <span className="font-medium text-slate-800">{r.coil}</span> },
              { key: 'book_label', header: 'Book', render: (r) => <span className="text-xs">{r.book_label}</span> },
              { key: 'recv', header: 'Received', render: (r) => dmy(r.recv) },
              { key: 'age', header: 'Days', align: 'right', render: (r) => <span className={ageTone(r.age)}>{int(r.age)}</span> },
              { key: 'open_qty', header: 'Open MT', align: 'right', render: (r) => mt(r.open_qty) },
            ]} />
        </Card>
      </div>
    </div>
  )
}

export const CHECK_TEXT = {
  fg_mismatch: 'FG on the RM sheet ≠ FG lines in stock',
  wip_mismatch: 'WIP on the RM sheet ≠ WIP in the processing file',
  closed_with_stock: 'Marked CLOSED but stock still shown',
  duplicate_coil: 'Same coil open on two rows',
  negative: 'Negative balance',
  balance: 'Row does not balance (net − out − stock − scrap)',
  no_coil: 'Open stock without a coil number',
}
