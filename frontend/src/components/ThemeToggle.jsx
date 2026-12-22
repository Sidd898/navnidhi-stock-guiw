import { Moon, Sun } from 'lucide-react'
import { toggleTheme, useTheme } from '../lib/theme'

/** Header button: light ⇄ dark theme. */
export function ThemeToggle() {
  const dark = useTheme() === 'dark'
  return (
    <button onClick={toggleTheme} data-testid="theme-toggle" aria-pressed={dark}
      aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'} title={dark ? 'Light theme' : 'Dark theme'}
      className="flex h-9 w-9 items-center justify-center rounded-lg bg-white text-brand-700 ring-1 ring-slate-200 transition hover:bg-slate-50 shrink-0">
      {dark ? <Moon size={16} className="text-sky-300" /> : <Sun size={16} />}
    </button>
  )
}
