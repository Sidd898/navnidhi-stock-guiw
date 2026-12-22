import clsx from 'clsx'
import {
  AlertTriangle, ArrowRight, ArrowUpRight, Check, CheckCircle2, CircleDot, ClipboardList, Copy, Download, FileSpreadsheet, FileText, Factory, Info,
  PackageCheck, PackageOpen, RotateCcw, Sparkles, Truck, UserPlus, XCircle,
} from 'lucide-react'
import { Fragment, useState } from 'react'
import { Link } from 'react-router-dom'
import { dmy, mt, pct, signed, STOCK_COLORS } from '../../lib/format'
import { authUrl } from '../../lib/session'
import { CoilStatus } from '../coil'
import { CoilLabel } from '../CoilSearchBox'
import { AnimatedNumber, Badge, Meter, ProgressBar, SeverityIcon } from '../ui'

/* ------------------------------------------------------------------ tiny markdown (bold / italic / code) */
/** Split the assistant's light markdown (**bold**, *italic*, `code`) into typed segments. */
export function parseMd(text) {
  const segs = []
  if (!text) return segs
  const rx = /(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|`[^`]+`)/g
  let last = 0
  let m
  while ((m = rx.exec(text))) {
    if (m.index > last) segs.push({ type: 'text', text: text.slice(last, m.index) })
    const t = m[0]
    if (t.startsWith('**')) segs.push({ type: 'strong', text: t.slice(2, -2) })
    else if (t.startsWith('`')) segs.push({ type: 'code', text: t.slice(1, -1) })
    else segs.push({ type: 'em', text: t.slice(1, -1) })
    last = m.index + t.length
  }
  if (last < text.length) segs.push({ type: 'text', text: text.slice(last) })
  return segs
}

export function MdSeg({ seg, children }) {
  const body = children ?? seg.text
  if (seg.type === 'strong') return <strong className="font-semibold text-slate-900">{body}</strong>
  if (seg.type === 'code') return <code className="rounded bg-slate-100 px-1 py-px text-[0.85em]">{body}</code>
  if (seg.type === 'em') return <em className="text-slate-700">{body}</em>
  return body
}

export function Md({ text, className }) {
  if (!text) return null
  return <span className={className}>{parseMd(text).map((s, i) => <MdSeg key={i} seg={s} />)}</span>
}

/* ------------------------------------------------------------------ cells */
const TAG_TONE = (v) => {
  const s = String(v || '').toLowerCase()
  if (/dispatch|closed|done|match/.test(s)) return 'ok'
  if (/pending|wip|process|review|open/.test(s)) return 'warning'
  if (/mismatch|critical|missing/.test(s)) return 'critical'
  return 'neutral'
}

function Cell({ col, row, onNavigate }) {
  const v = row[col.key]
  const strong = col.strong ? 'font-semibold text-slate-900' : ''
  switch (col.format) {
    case 'mt':
      return <span className={clsx('tabular', strong)}>{v === null || v === undefined ? '—' : mt(v)}</span>
    case 'date':
      return <span className="tabular whitespace-nowrap">{dmy(v)}</span>
    case 'age':
      return v === null || v === undefined ? '—' : (
        <span className={clsx('tabular font-medium', v > 180 ? 'text-red-600' : v > 60 ? 'text-amber-600' : 'text-slate-600')}>{v} d</span>
      )
    case 'pct':
      return <span className="tabular">{pct(v, 2)}</span>
    case 'signed':
      return <span className={clsx('tabular', Math.abs(v || 0) > 0.0005 ? 'text-red-600' : 'text-slate-500')}>{signed(v)}</span>
    case 'status':
      return <Badge tone={v}>{undefined}</Badge>
    case 'tag':
      return v ? <Badge tone={TAG_TONE(v)}>{v}</Badge> : '—'
    case 'coil':
      return row.link
        ? <Link to={row.link} onClick={onNavigate} className="font-medium whitespace-nowrap text-brand-600 hover:underline">{v || '—'}</Link>
        : <span className="font-medium whitespace-nowrap">{v || '—'}</span>
    default:
      if (row.link && col.linkable) {
        return <Link to={row.link} onClick={onNavigate} className={clsx('font-medium text-brand-600 hover:underline', strong)}>{v ?? '—'}</Link>
      }
      return <span className={strong}>{v === null || v === undefined || v === '' ? '—' : String(v)}</span>
  }
}

function TableBlock({ b, onNavigate }) {
  const hasCoil = b.columns.some((c) => c.format === 'coil')
  const cols = b.columns.map((c, i) => (i === 0 && !hasCoil ? { ...c, linkable: true } : c))
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      {b.title && (
        <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/70 px-3 py-2">
          <span className="text-xs font-semibold text-slate-700">{b.title}</span>
          <span className="text-[11px] text-slate-400">{b.rows.length + (b.more || 0)} rows</span>
        </div>
      )}
      <div className="max-h-80 overflow-auto">
        <table className="w-full text-[12.5px]">
          <thead className="sticky top-0 z-[1] bg-white">
            <tr className="border-b border-slate-100 text-[10.5px] tracking-wide text-slate-500 uppercase">
              {cols.map((c) => (
                <th key={c.key} className={clsx('px-3 py-2 font-medium whitespace-nowrap', c.align === 'right' ? 'text-right' : 'text-left')}>{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-50">
            {b.rows.map((r, i) => (
              <tr key={i} className="hover:bg-slate-50/70">
                {cols.map((c) => (
                  <td key={c.key} className={clsx('px-3 py-1.5 text-slate-600', c.align === 'right' && 'text-right')}>
                    <Cell col={c} row={r} onNavigate={onNavigate} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
          {b.total && (
            <tfoot className="sticky bottom-0 bg-slate-50">
              <tr className="border-t border-slate-200 font-semibold text-slate-900">
                {cols.map((c, i) => (
                  <td key={c.key} className={clsx('px-3 py-2', c.align === 'right' && 'text-right')}>
                    {i === 0 ? 'Total' : b.total[c.key] !== undefined ? <span className="tabular">{c.format === 'mt' ? mt(b.total[c.key]) : b.total[c.key]}</span> : ''}
                  </td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>
      </div>
      {b.more > 0 && <div className="border-t border-slate-100 px-3 py-1.5 text-[11px] text-slate-400">+ {b.more} more rows — open the full page for everything</div>}
    </div>
  )
}

function KpisBlock({ b }) {
  return (
    <div className={clsx('stagger grid gap-2', b.items.length >= 4 ? 'grid-cols-2 sm:grid-cols-4' : b.items.length === 3 ? 'grid-cols-3' : 'grid-cols-2')}>
      {b.items.map((k) => (
        <div key={k.label} className="relative overflow-hidden rounded-xl border border-slate-200 bg-white px-3 py-2.5">
          <div className="absolute inset-y-0 left-0 w-[3px]" style={{ background: k.color || '#1d4f88' }} />
          <div className="text-[10.5px] font-medium tracking-wide text-slate-500 uppercase">{k.label}</div>
          <div className="mt-0.5 flex items-baseline gap-1">
            <AnimatedNumber
              value={typeof k.value === 'number' ? k.value : k.value}
              decimals={k.decimals ?? (k.unit === 'MT' ? 3 : 0)}
              className="tabular text-lg font-semibold text-slate-900"
            />
            {k.unit && <span className="text-[11px] text-slate-400">{k.unit}</span>}
          </div>
          {k.sub && <div className="text-[11px] text-slate-500">{k.sub}</div>}
        </div>
      ))}
    </div>
  )
}

function BarBlock({ b, onNavigate }) {
  const rows = b.data || []
  const max = Math.max(...rows.map((r) => b.series.reduce((a, s) => a + Math.max(0, r[s.key] || 0), 0)), 0.0001)
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3">
      {b.title && <div className="mb-2.5 text-xs font-semibold text-slate-700">{b.title}</div>}
      <div className="space-y-2">
        {rows.map((r, i) => {
          const tot = b.series.reduce((a, s) => a + Math.max(0, r[s.key] || 0), 0)
          const label = r[b.x]
          return (
            <div key={i} className="grid grid-cols-[minmax(90px,170px)_1fr_auto] items-center gap-3">
              <div className="truncate text-[12px] text-slate-600" title={label}>
                {r.link ? <Link to={r.link} onClick={onNavigate} className="hover:text-brand-600 hover:underline">{label}</Link> : label}
              </div>
              {b.series.length === 1 ? (
                <Meter value={(tot / max) * 100} color={b.series[0].color} height={8} />
              ) : (
                <div style={{ width: `${(tot / max) * 100}%` }}>
                  <ProgressBar height={8} segments={b.series.map((s) => ({ label: s.label, value: r[s.key] || 0, color: s.color }))} />
                </div>
              )}
              <AnimatedNumber value={tot} decimals={3} className="tabular w-20 text-right text-[12px] font-semibold text-slate-800" />
            </div>
          )
        })}
      </div>
      {b.series.length > 1 && (
        <div className="mt-2.5 flex gap-3">
          {b.series.map((s) => (
            <span key={s.key} className="inline-flex items-center gap-1 text-[11px] text-slate-500"><span className="h-2 w-2 rounded-sm" style={{ background: s.color }} />{s.label}</span>
          ))}
        </div>
      )}
    </div>
  )
}

function CoilBlock({ b, onNavigate }) {
  const stock = (b.rm || 0) + (b.wip || 0) + (b.fg || 0)
  const stats = [
    ['Received', b.net], ['Dispatched', b.disp], ['RM', b.rm, STOCK_COLORS.rm], ['WIP', b.wip, STOCK_COLORS.wip], ['FG', b.fg, STOCK_COLORS.fg], ['Scrap', b.scrap, STOCK_COLORS.scrap],
  ]
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-gradient-to-br from-white to-slate-50/70">
      <div className="flex items-start justify-between gap-3 px-3.5 pt-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-base font-semibold text-slate-900">{b.id}</span>
            <CoilStatus r={b} />
            {b.issues > 0 && <Badge tone="warning">{b.issues} issue{b.issues > 1 ? 's' : ''}</Badge>}
          </div>
          <div className="mt-0.5 truncate text-[12px] text-slate-500">
            {b.batch && <span className="font-mono">{b.batch}</span>}{b.batch && ' · '}{b.customer}{b.grade ? ` · Grade ${b.grade}` : ''}
            {b.recv_date ? ` · received ${dmy(b.recv_date)}` : ''}{b.age != null && b.status === 'OPEN' ? ` (${b.age} d)` : ''}
          </div>
        </div>
        <Link to={b.link} onClick={onNavigate} className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-brand-900 px-2.5 py-1.5 text-[11.5px] font-medium text-white hover:bg-brand-800">
          Open coil <ArrowUpRight size={13} />
        </Link>
      </div>
      <div className="grid grid-cols-3 gap-px px-3.5 pt-3 sm:grid-cols-6">
        {stats.map(([l, v, c]) => (
          <div key={l} className="py-1">
            <div className="flex items-center gap-1 text-[10.5px] tracking-wide text-slate-500 uppercase">
              {c && <span className="h-1.5 w-1.5 rounded-full" style={{ background: c }} />}{l}
            </div>
            <AnimatedNumber value={v ?? 0} decimals={3} className="tabular text-[13.5px] font-semibold text-slate-900" />
          </div>
        ))}
      </div>
      <div className="px-3.5 pt-2 pb-3">
        <ProgressBar height={6} segments={[
          { label: 'Dispatched', value: b.disp || 0, color: STOCK_COLORS.disp },
          { label: 'FG', value: b.fg || 0, color: STOCK_COLORS.fg },
          { label: 'WIP', value: b.wip || 0, color: STOCK_COLORS.wip },
          { label: 'RM', value: b.rm || 0, color: STOCK_COLORS.rm },
          { label: 'Scrap', value: b.scrap || 0, color: STOCK_COLORS.scrap },
        ]} />
        <div className="mt-1 text-[11px] text-slate-500">{stock > 0.0005 ? <>In hand <b className="text-slate-700">{mt(stock)} MT</b></> : 'Nothing left in stock'}</div>
      </div>
    </div>
  )
}

const EVENT = {
  received: { icon: PackageOpen, color: '#6366f1' },
  plan: { icon: Factory, color: '#f59e0b' },
  fg: { icon: PackageCheck, color: '#10b981' },
  dispatch: { icon: Truck, color: '#0ea5e9' },
}

function TimelineBlock({ b }) {
  return (
    <ol className="relative space-y-0 rounded-xl border border-slate-200 bg-white px-3.5 py-3">
      {b.events.map((e, i) => {
        const meta = EVENT[e.type] || { icon: CircleDot, color: '#64748b' }
        const last = i === b.events.length - 1
        return (
          <li key={i} className="animate-pop relative flex gap-3 pb-3" style={{ animationDelay: `${Math.min(i, 12) * 45}ms` }}>
            {!last && <span className="absolute top-7 bottom-0 left-[13px] w-px bg-slate-200" />}
            <span className="z-[1] flex h-7 w-7 shrink-0 items-center justify-center rounded-full ring-4 ring-white" style={{ background: `${meta.color}1a`, color: meta.color }}>
              <meta.icon size={14} />
            </span>
            <div className="min-w-0 flex-1 pt-0.5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span className="text-[12.5px] font-medium text-slate-800">{e.title}</span>
                <span className="tabular text-[11px] text-slate-400">{dmy(e.date)}{e.qty != null && <> · <b className="text-slate-600">{mt(e.qty)} MT</b></>}</span>
              </div>
              {e.detail && <div className="truncate text-[11.5px] text-slate-500" title={e.detail}>{e.detail}</div>}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

function IssuesBlock({ b, onNavigate }) {
  return (
    <div className="divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200 bg-white">
      {b.items.map((x, i) => (
        <div key={x.id ?? i} className="flex gap-2.5 px-3 py-2">
          <div className="pt-0.5"><SeverityIcon severity={x.severity} size={14} /></div>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-2 text-[12.5px]">
              <span className="font-medium text-slate-800">{x.title}</span>
              {x.coil && (x.coil_key
                ? <Link to={`/coils/${encodeURIComponent(x.coil_key)}`} onClick={onNavigate} className="text-[11.5px] font-medium text-brand-600 hover:underline">{x.coil}</Link>
                : <span className="text-[11.5px] text-slate-500">{x.coil}</span>)}
              {x.customer && !x.coil && <span className="text-[11.5px] text-slate-500">{x.customer}</span>}
            </div>
            <div className="text-[11.5px] text-slate-500">{x.message}</div>
          </div>
        </div>
      ))}
      {b.more > 0 && <div className="px-3 py-1.5 text-[11px] text-slate-400">+ {b.more} more</div>}
    </div>
  )
}

function CompareBlock({ b }) {
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <table className="w-full text-[12.5px]">
        <thead>
          <tr className="border-b border-slate-100 bg-slate-50/70 text-[10.5px] tracking-wide text-slate-500 uppercase">
            <th className="px-3 py-2 text-left font-medium">Check</th>
            <th className="px-3 py-2 text-right font-medium">Customer</th>
            <th className="px-3 py-2 text-right font-medium">Reference</th>
            <th className="px-3 py-2 text-right font-medium">Variance</th>
            <th className="px-3 py-2 text-left font-medium">Status</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-50">
          {b.rows.map((r) => (
            <tr key={r.metric}>
              <td className="px-3 py-1.5 font-medium text-slate-700" title={r.note}>{r.metric}</td>
              <td className="tabular px-3 py-1.5 text-right">{mt(r.customer)}</td>
              <td className="tabular px-3 py-1.5 text-right">{mt(r.processing ?? r.fg_sheet)}</td>
              <td className={clsx('tabular px-3 py-1.5 text-right', Math.abs(r.variance || 0) > 0.0005 ? 'text-red-600' : 'text-slate-400')}>{signed(r.variance)}</td>
              <td className="px-3 py-1.5"><Badge tone={r.status}>{undefined}</Badge></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Chip({ children, onClick, icon: Icon = Sparkles }) {
  return (
    <button
      onClick={onClick}
      className="group inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3 py-1 text-[12px] text-slate-600 transition hover:-translate-y-px hover:border-brand-200 hover:bg-brand-50 hover:text-brand-700"
    >
      <Icon size={12} className="text-violet-500 group-hover:text-brand-600" />{children}
    </button>
  )
}

/** File download buttons (Excel / PDF exports offered by the assistant). */
function DownloadBlock({ b, onNavigate }) {
  return (
    <div className="rounded-xl border border-emerald-200 bg-gradient-to-br from-emerald-50/80 to-white p-3">
      <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold tracking-wider text-emerald-700 uppercase"><Download size={13} /> {b.title || 'Download'}</div>
      <div className="flex flex-wrap items-center gap-2">
        {b.items.map((it) => {
          const Icon = it.format === 'pdf' ? FileText : FileSpreadsheet
          return (
            <a key={it.url} href={authUrl(it.url)} download={it.filename || true} title={it.filename}
              className={clsx('inline-flex items-center gap-2 rounded-lg px-3 py-2 text-[12.5px] font-semibold shadow-sm ring-1 transition',
                it.format === 'pdf' ? 'bg-white text-red-700 ring-red-200 hover:bg-red-50' : 'bg-emerald-600 text-white ring-emerald-700 hover:bg-emerald-700')}>
              <Icon size={15} /> {it.label}
              <span className={clsx('rounded px-1 text-[10px] font-bold uppercase', it.format === 'pdf' ? 'bg-red-100' : 'bg-white/20')}>{it.format}</span>
            </a>
          )
        })}
        {b.link && (
          <Link to={b.link.href || b.link.to} onClick={onNavigate} className="inline-flex items-center gap-1 rounded-lg px-2 py-2 text-[12px] font-medium text-brand-700 hover:underline">
            {b.link.label} <ArrowRight size={13} />
          </Link>
        )}
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ voice operator card (RM / FG / dispatch / reverse …) */
const OP_ICON = { rm_entry: PackageOpen, fg_entry: PackageCheck, dispatch: Truck, reverse: RotateCcw, create_user: UserPlus, statement: FileText }
const OP_STAGE = {
  fill: { label: 'Collecting details', cls: 'bg-violet-50 text-violet-700 ring-violet-200' },
  confirm: { label: 'Check & confirm', cls: 'bg-amber-50 text-amber-800 ring-amber-200' },
  saved: { label: 'Saved', cls: 'bg-emerald-50 text-emerald-700 ring-emerald-200' },
  cancelled: { label: 'Cancelled', cls: 'bg-slate-100 text-slate-500 ring-slate-200' },
}

function OpBlock({ b, onAsk, onNavigate, live }) {
  const Icon = OP_ICON[b.op] || ClipboardList
  const st = OP_STAGE[b.stage] || OP_STAGE.fill
  const saved = b.stage === 'saved'
  const off = b.stage === 'cancelled'
  return (
    <div className={clsx('overflow-hidden rounded-xl border bg-white shadow-sm',
      saved ? 'border-emerald-200' : b.stage === 'confirm' ? 'border-amber-200' : off ? 'border-slate-200 opacity-75' : 'border-violet-200')}>
      <div className={clsx('flex items-center gap-2 px-3 py-2', saved ? 'bg-emerald-50/70' : b.stage === 'confirm' ? 'bg-amber-50/60' : off ? 'bg-slate-50' : 'bg-violet-50/60')}>
        <span className={clsx('flex h-7 w-7 items-center justify-center rounded-lg text-white', saved ? 'bg-emerald-600' : off ? 'bg-slate-400' : 'bg-gradient-to-br from-brand-700 to-violet-600')}>
          {saved ? <Check size={15} /> : <Icon size={15} />}
        </span>
        <span className="text-[13px] font-semibold text-slate-900">{b.title}</span>
        <span className={clsx('ml-auto rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1', st.cls)}>{st.label}</span>
      </div>
      {b.fields?.length > 0 && (
        <dl className="grid grid-cols-1 gap-x-4 gap-y-1 px-3 py-2.5 text-[12.5px] sm:grid-cols-2">
          {b.fields.map((f) => (
            <div key={f.label} className="flex min-w-0 items-baseline gap-2">
              <dt className="shrink-0 text-slate-400">{f.label}</dt>
              <dd className="min-w-0 truncate font-medium text-slate-800" title={f.value}>{f.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {b.table?.rows?.length > 0 && (
        <div className="mx-3 mb-2.5 overflow-x-auto rounded-lg border border-slate-100">
          <table className="w-full text-[12px]">
            {b.table.head && (
              <thead className="bg-slate-50 text-[10.5px] tracking-wide text-slate-400 uppercase">
                <tr>{b.table.head.map((h, i) => <th key={i} className={clsx('px-2 py-1.5 font-semibold', i > 1 ? 'text-right' : 'text-left')}>{h}</th>)}</tr>
              </thead>
            )}
            <tbody className="divide-y divide-slate-100">
              {b.table.rows.map((r, i) => (
                <tr key={i}>{r.map((c, j) => <td key={j} className={clsx('px-2 py-1.5 tabular', j > 1 ? 'text-right' : 'text-left', c === '…' ? 'text-violet-500' : 'text-slate-700')}>{c}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(b.errors?.length > 0 || b.warnings?.length > 0 || b.info?.length > 0) && (
        <div className="space-y-1 px-3 pb-2.5 text-[12px]">
          {b.errors?.map((m) => <div key={m} className="flex gap-1.5 text-red-700"><XCircle size={13} className="mt-0.5 shrink-0" /><Md text={m} /></div>)}
          {!saved && b.warnings?.map((m) => <div key={m} className="flex gap-1.5 text-amber-800"><AlertTriangle size={13} className="mt-0.5 shrink-0" /><Md text={m} /></div>)}
          {b.info?.map((m) => <div key={m} className="flex gap-1.5 text-slate-500"><Info size={13} className="mt-0.5 shrink-0" /><Md text={m} /></div>)}
        </div>
      )}
      {b.confirm && live && (
        <div className="flex flex-wrap items-center gap-2 border-t border-amber-100 bg-amber-50/40 px-3 py-2">
          <button onClick={() => onAsk?.('yes')} className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-[12.5px] font-semibold text-white shadow-sm hover:bg-emerald-700">
            <CheckCircle2 size={14} /> {b.op === 'reverse' ? 'Yes, reverse' : 'Yes, save'}
          </button>
          <button onClick={() => onAsk?.('cancel')} className="rounded-lg px-3 py-1.5 text-[12.5px] font-medium text-slate-600 ring-1 ring-slate-200 hover:bg-white">Cancel</button>
          <span className="ml-auto text-[11px] text-slate-400">or say / type what to change</span>
        </div>
      )}
      {saved && b.done?.link && (
        <div className="border-t border-emerald-100 px-3 py-2">
          <Link to={b.done.link.to || b.done.link.href} onClick={onNavigate} className="inline-flex items-center gap-1 text-[12px] font-semibold text-emerald-700 hover:underline">
            {b.done.link.label} <ArrowRight size={13} />
          </Link>
        </div>
      )}
    </div>
  )
}

function CodeBlock({ b }) {
  const [copied, setCopied] = useState(false)
  const copy = () => {
    navigator.clipboard?.writeText(b.text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500) }).catch(() => {})
  }
  return (
    <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900">
      <div className="flex items-center justify-between border-b border-slate-700/70 px-3 py-1.5 text-[11px] text-slate-400">
        <span className="font-mono">{b.lang || 'code'}</span>
        <button onClick={copy} className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-slate-800 hover:text-slate-200">
          {copied ? <><Check size={12} /> Copied</> : <><Copy size={12} /> Copy</>}
        </button>
      </div>
      <pre className="max-h-80 overflow-auto px-3 py-2.5 font-mono text-[12px] leading-relaxed text-slate-100"><code>{b.text}</code></pre>
    </div>
  )
}

export function Blocks({ blocks, onAsk, onNavigate, live = true }) {
  if (!blocks?.length) return null
  return (
    <div className="mt-3 space-y-3">
      {blocks.map((b, i) => (
        <Fragment key={i}>
          {b.type === 'op' && (live || b.stage !== 'fill') && <OpBlock b={b} onAsk={onAsk} onNavigate={onNavigate} live={live} />}
          {b.type === 'code' && <CodeBlock b={b} />}
          {b.type === 'table' && <TableBlock b={b} onNavigate={onNavigate} />}
          {b.type === 'kpis' && <KpisBlock b={b} />}
          {b.type === 'download' && <DownloadBlock b={b} onNavigate={onNavigate} />}
          {b.type === 'bar' && <BarBlock b={b} onNavigate={onNavigate} />}
          {b.type === 'coil' && <CoilBlock b={b} onNavigate={onNavigate} />}
          {b.type === 'timeline' && <TimelineBlock b={b} />}
          {b.type === 'issues' && <IssuesBlock b={b} onNavigate={onNavigate} />}
          {b.type === 'compare' && <CompareBlock b={b} />}
          {b.type === 'note' && (
            <div className="flex gap-2 rounded-lg bg-slate-50 px-3 py-2 text-[11.5px] text-slate-500"><Info size={13} className="mt-px shrink-0" /><Md text={b.text} /></div>
          )}
          {b.type === 'links' && (
            <div className="flex flex-wrap gap-2">
              {b.items.map((l) => (
                <Link key={l.to} to={l.to} onClick={onNavigate}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[12px] font-medium text-slate-700 hover:border-brand-200 hover:text-brand-700">
                  {l.label} <ArrowRight size={13} />
                </Link>
              ))}
            </div>
          )}
          {b.type === 'choices' && live && !blocks.some((x) => x.type === 'op' && x.confirm) && (
            <div className="flex flex-wrap gap-2">
              {b.items.map((c) => <Chip key={c.query} icon={CircleDot} onClick={() => onAsk?.(c.query)}>{c.label}</Chip>)}
            </div>
          )}
          {b.type === 'help' && (
            <div className="grid gap-2 sm:grid-cols-2">
              {b.groups.map((g) => (
                <div key={g.name} className="rounded-xl border border-slate-200 bg-white p-3">
                  <div className="mb-1.5 text-[10.5px] font-semibold tracking-wider text-slate-400 uppercase">{g.name}</div>
                  <div className="space-y-1">
                    {g.items.map((it) => (
                      <button key={it.example} onClick={() => onAsk?.(it.example)} className="block w-full truncate rounded-md px-1.5 py-1 text-left text-[12px] text-slate-600 hover:bg-brand-50 hover:text-brand-700" title={it.intent}>
                        “{it.example}”
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
          {b.type === 'coils' && (
            <div className="divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200 bg-white">
              {b.items.map((r) => (
                <Link key={r.key} to={`/coils/${encodeURIComponent(r.key)}`} onClick={onNavigate} className="flex items-center gap-3 px-3 py-2 hover:bg-slate-50">
                  <CoilLabel r={r} />
                  <span className="truncate text-[11.5px] text-slate-500">{r.customer_name}</span>
                  <span className="ml-auto flex items-center gap-2"><CoilStatus r={r} /><ArrowRight size={13} className="text-slate-300" /></span>
                </Link>
              ))}
            </div>
          )}
        </Fragment>
      ))}
    </div>
  )
}

export { Chip }
