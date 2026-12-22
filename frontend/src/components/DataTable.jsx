import clsx from 'clsx'
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ChevronsUpDown, Search } from 'lucide-react'
import { useMemo, useState } from 'react'

/**
 * columns: [{ key, header, align, render(row), sortValue(row), className, headerClassName }]
 */
export default function DataTable({
  columns,
  rows,
  searchKeys = [],
  searchPlaceholder = 'Search…',
  toolbar,
  pageSize: initialPageSize = 25,
  initialSort,
  onRowClick,
  empty = 'No records',
  rowClassName,
  footer,
  dense = false,
  maxHeight,
  rowKey,
}) {
  const [q, setQ] = useState('')
  const [sort, setSort] = useState(initialSort || null)
  const [page, setPage] = useState(0)
  const [pageSize, setPageSize] = useState(initialPageSize)

  const filtered = useMemo(() => {
    let r = rows || []
    if (q && searchKeys.length) {
      const s = q.toLowerCase()
      r = r.filter((row) => searchKeys.some((k) => String(row[k] ?? '').toLowerCase().includes(s)))
    }
    if (sort) {
      const col = columns.find((c) => c.key === sort.key)
      const get = col?.sortValue || ((x) => x[sort.key])
      r = [...r].sort((a, b) => {
        const va = get(a)
        const vb = get(b)
        if (va === vb) return 0
        if (va === null || va === undefined || va === '') return 1
        if (vb === null || vb === undefined || vb === '') return -1
        const res = typeof va === 'number' && typeof vb === 'number' ? va - vb : String(va).localeCompare(String(vb), undefined, { numeric: true })
        return sort.dir === 'asc' ? res : -res
      })
    }
    return r
  }, [rows, q, sort, columns, searchKeys])

  const pages = Math.max(1, Math.ceil(filtered.length / pageSize))
  const cur = Math.min(page, pages - 1)
  const slice = filtered.slice(cur * pageSize, cur * pageSize + pageSize)

  const toggle = (c) => {
    if (c.sortable === false) return
    setSort((s) => (s?.key === c.key ? (s.dir === 'desc' ? { key: c.key, dir: 'asc' } : null) : { key: c.key, dir: 'desc' }))
  }

  const py = dense ? 'py-1.5' : 'py-2.5'

  return (
    <div className="flex flex-col">
      {(searchKeys.length > 0 || toolbar) && (
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-4 py-3">
          {searchKeys.length > 0 && (
            <div className="relative w-full max-w-xs">
              <Search size={15} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-slate-400" />
              <input
                value={q}
                onChange={(e) => { setQ(e.target.value); setPage(0) }}
                placeholder={searchPlaceholder}
                className="h-8 w-full rounded-lg border border-slate-200 bg-white pr-3 pl-8 text-sm outline-none placeholder:text-slate-400 focus:border-brand-500 focus:ring-2 focus:ring-brand-100"
              />
            </div>
          )}
          <div className="flex flex-1 flex-wrap items-center gap-2">{toolbar}</div>
          <div className="text-xs text-slate-400 tabular">{filtered.length.toLocaleString('en-IN')} rows</div>
        </div>
      )}
      <div className="overflow-auto" style={maxHeight ? { maxHeight } : undefined}>
        <table className="w-full text-sm">
          <thead className="sticky top-0 z-10 bg-slate-50/95 backdrop-blur">
            <tr>
              {columns.map((c) => (
                <th
                  key={c.key}
                  onClick={() => toggle(c)}
                  className={clsx(
                    'border-b border-slate-200 px-3 py-2 text-[11px] font-semibold tracking-wide whitespace-nowrap text-slate-500 uppercase select-none',
                    c.align === 'right' ? 'text-right' : c.align === 'center' ? 'text-center' : 'text-left',
                    c.sortable !== false && 'cursor-pointer hover:text-slate-800',
                    c.headerClassName,
                  )}
                >
                  <span className={clsx('inline-flex items-center gap-1', c.align === 'right' && 'flex-row-reverse')}>
                    {c.header}
                    {c.sortable !== false &&
                      (sort?.key === c.key ? (
                        sort.dir === 'asc' ? <ArrowUp size={12} /> : <ArrowDown size={12} />
                      ) : (
                        <ChevronsUpDown size={12} className="opacity-30" />
                      ))}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {slice.length === 0 && (
              <tr>
                <td colSpan={columns.length} className="px-4 py-12 text-center text-sm text-slate-400">{empty}</td>
              </tr>
            )}
            {slice.map((row, i) => (
              <tr
                key={rowKey ? rowKey(row) : row.id ?? row.key ?? i}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                className={clsx('transition-colors', onRowClick && 'cursor-pointer', 'hover:bg-slate-50/80', rowClassName?.(row))}
              >
                {columns.map((c) => (
                  <td
                    key={c.key}
                    className={clsx(
                      'px-3',
                      c.wrap ? 'whitespace-normal' : 'whitespace-nowrap',
                      py,
                      c.align === 'right' ? 'text-right tabular' : c.align === 'center' ? 'text-center' : 'text-left',
                      c.className,
                    )}
                  >
                    {c.render ? c.render(row) : row[c.key] ?? '—'}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
          {footer}
        </table>
      </div>
      {filtered.length > pageSize && (
        <div className="flex items-center justify-between border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">
          <div className="flex items-center gap-2">
            Rows per page
            <select
              value={pageSize}
              onChange={(e) => { setPageSize(Number(e.target.value)); setPage(0) }}
              className="rounded-md border border-slate-200 bg-white px-1.5 py-1 text-xs"
            >
              {[25, 50, 100, 250].map((n) => <option key={n}>{n}</option>)}
            </select>
          </div>
          <div className="flex items-center gap-3">
            <span className="tabular">
              {cur * pageSize + 1}–{Math.min(filtered.length, (cur + 1) * pageSize)} of {filtered.length.toLocaleString('en-IN')}
            </span>
            <div className="flex gap-1">
              <button disabled={cur === 0} onClick={() => setPage(cur - 1)} className="rounded-md p-1 hover:bg-slate-100 disabled:opacity-30">
                <ChevronLeft size={16} />
              </button>
              <button disabled={cur >= pages - 1} onClick={() => setPage(cur + 1)} className="rounded-md p-1 hover:bg-slate-100 disabled:opacity-30">
                <ChevronRight size={16} />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
