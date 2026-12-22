const nf3 = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 3, maximumFractionDigits: 3 })
const nf2 = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const nf1 = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
const nf0 = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })

export const mt = (v, digits = 3) => {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  const f = digits === 3 ? nf3 : digits === 2 ? nf2 : digits === 1 ? nf1 : nf0
  return f.format(v)
}
export const int = (v) => (v === null || v === undefined ? '—' : nf0.format(v))
export const pct = (v, d = 1) => (v === null || v === undefined ? '—' : `${Number(v).toFixed(d)}%`)
export const signed = (v) => {
  if (v === null || v === undefined) return '—'
  if (Math.abs(v) < 0.0005) return '0.000'
  return (v > 0 ? '+' : '') + nf3.format(v)
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
export const dmy = (iso) => {
  if (!iso) return '—'
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}
export const longDate = (iso) => {
  if (!iso) return '—'
  const [y, m, d] = iso.split('-').map(Number)
  return `${d} ${MONTHS[m - 1]} ${y}`
}
export const monthLabel = (ym) => {
  const [y, m] = ym.split('-').map(Number)
  return `${MONTHS[m - 1]} ${String(y).slice(2)}`
}

export const STOCK_COLORS = {
  rm: '#6366f1',
  wip: '#f59e0b',
  fg: '#10b981',
  disp: '#0ea5e9',
  scrap: '#f43f5e',
}

export const PALETTE = ['#1d4f88', '#0ea5e9', '#10b981', '#f59e0b', '#6366f1', '#f43f5e', '#14b8a6', '#a855f7', '#64748b', '#84cc16']
