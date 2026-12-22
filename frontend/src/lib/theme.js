/**
 * Light / dark theme of this browser, applied as <html class="dark"> (index.html applies it before the first paint).
 */
import { useSyncExternalStore } from 'react'

const KEY = 'nv.theme'
const subs = new Set()

const read = () => {
  try { return localStorage.getItem(KEY) === 'dark' ? 'dark' : 'light' } catch { return 'light' }
}

let mode = read()

export function applyTheme() {
  const r = document.documentElement
  r.classList.toggle('dark', mode === 'dark')
  r.style.colorScheme = mode
  subs.forEach((f) => f())
}

export function toggleTheme() {
  mode = mode === 'dark' ? 'light' : 'dark'
  try { localStorage.setItem(KEY, mode) } catch { /* storage blocked */ }
  applyTheme()
}

if (typeof window !== 'undefined') {
  window.addEventListener('storage', (e) => { if (e.key === KEY) { mode = read(); applyTheme() } })
}

export function useTheme() {
  return useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f) }, () => mode)
}
