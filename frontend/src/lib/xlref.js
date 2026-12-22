/**
 * A1-reference helpers for the workbook editor — the same rules Excel uses.
 *  shiftFormula: fill (Ctrl+D / Ctrl+R / Ctrl+Enter) and copy-paste move relative references, keep $-absolute ones.
 *  cycleAbs:     F4 while editing a formula — A1 → $A$1 → A$1 → $A1 → A1 for the reference at the caret.
 */
const colIndex = (name) => [...name.toUpperCase()].reduce((a, ch) => a * 26 + (ch.charCodeAt(0) - 64), 0) - 1
const colName = (i) => {
  let s = ''
  let n = i + 1
  while (n > 0) {
    const m = (n - 1) % 26
    s = String.fromCharCode(65 + m) + s
    n = Math.floor((n - 1) / 26)
  }
  return s
}

// (lead)(sheet!)?($)(COL)($)(ROW) — not part of a longer name and not a function call like LOG10(
const REF = /(^|[^A-Za-z0-9_.$'"])((?:'[^']*'|[A-Za-z0-9_.]+)!)?(\$?)([A-Za-z]{1,3})(\$?)(\d{1,7})(?![A-Za-z0-9_(])/g

function mapOutsideStrings(f, fn) {
  // formulas keep text in "double quotes" — never touch those parts
  return f.split(/("(?:[^"]|"")*")/).map((part, i) => (i % 2 ? part : fn(part))).join('')
}

export function shiftFormula(f, dr, dc) {
  if (typeof f !== 'string' || f[0] !== '=' || (!dr && !dc)) return f
  return mapOutsideStrings(f, (part) => part.replace(REF, (m, lead, sheet, ca, col, ra, row) => {
    const ci = colIndex(col)
    if (ci > 16383) return m                      // beyond XFD: not a reference (a name)
    const nc = ca ? ci : ci + dc
    const nr = ra ? Number(row) : Number(row) + dr
    if (nc < 0 || nr < 1) return `${lead}${sheet || ''}#REF!`
    return `${lead}${sheet || ''}${ca}${colName(nc)}${ra}${nr}`
  }))
}

export function cycleAbs(value, caret) {
  if (typeof value !== 'string') return null
  const rx = /(\$?)([A-Za-z]{1,3})(\$?)(\d{1,7})(?![A-Za-z0-9_(])/g
  let m
  while ((m = rx.exec(value))) {
    const start = m.index
    const end = start + m[0].length
    const before = value[start - 1]
    if (before && /[A-Za-z0-9_.]/.test(before)) continue
    if (caret < start || caret > end) continue
    const [, ca, col, ra, row] = m
    const next = !ca && !ra ? `$${col}$${row}` : ca && ra ? `${col}$${row}` : !ca && ra ? `$${col}${row}` : `${col}${row}`
    return { value: value.slice(0, start) + next + value.slice(end), caret: start + next.length }
  }
  return null
}

export const todayText = () => {
  const d = new Date()
  return `${String(d.getDate()).padStart(2, '0')}-${String(d.getMonth() + 1).padStart(2, '0')}-${d.getFullYear()}`
}
export const nowText = () => {
  const d = new Date()
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}
