/** The app's pages: sidebar groups, titles (tabs, history, heartbeat) and the new-tab launcher share this list. */
import {
  Activity, Clock3, Bot, Building2, FileText, FolderClock, Sheet, CalendarDays, UserCog, Inbox, Mails, Cog, PackageCheck, Truck, History, ClipboardList, PackagePlus, SlidersHorizontal, ChevronDown, Download, Factory, FileSpreadsheet, LayoutDashboard, Menu, ScanSearch, ShieldCheck, Store, Upload, Users, X, AudioLines, Volume2, VolumeX, Brain, Sparkles, BarChart3,
} from 'lucide-react'

export const NAV = [
  { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/customers', label: 'Customers', icon: Users },
  { to: '/market', label: 'Market Job Work', icon: Store },
  { to: '/coils', label: 'Coil Search', icon: ScanSearch },
  { to: '/reconciliation', label: 'Reconciliation', icon: ShieldCheck },
  { to: '/processing', label: 'Processing', icon: Factory },
  { to: '/uploads', label: 'Data Uploads', icon: Upload },
]
export const TOOLS_NAV = [
  { to: '/sheets', label: 'Workbook Editor', icon: Sheet },
  { to: '/statement', label: 'Customer Statement', icon: FileText, end: true },
  { to: '/sessions', label: 'Work Sessions', icon: FolderClock, end: true },
  { to: '/assistant/me', label: 'My assistant', icon: Sparkles, end: true, badge: 'New' },
]
const PAGE_TITLES = [
  [/^\/$/, () => 'Overview'], [/^\/customers$/, () => 'Customers'], [/^\/customers\/(.+)$/, (m) => `customer ${decodeURIComponent(m[1])}`],
  [/^\/market$/, () => 'Market Job Work'], [/^\/market\/(.+)$/, (m) => `market party ${decodeURIComponent(m[1])}`],
  [/^\/coils$/, () => 'Coil Search'], [/^\/coils\/(.+)$/, (m) => `coil detail ${decodeURIComponent(m[1]).replace(/^c:/, '')}`],
  [/^\/reconciliation$/, () => 'Reconciliation'], [/^\/processing$/, () => 'Processing'], [/^\/uploads$/, () => 'Data Uploads'],
  [/^\/history$/, () => 'History'], [/^\/rm\/new$/, () => 'RM Entry'], [/^\/rm$/, () => 'RM Register'],
  [/^\/rm\/admin$/, () => 'Templates & Control'], [/^\/work-orders$/, () => 'Processing Entry'], [/^\/fg$/, () => 'FG Entry'], [/^\/dispatch$/, () => 'Dispatch'], [/^\/mail$/, () => 'Email'], [/^\/mail\/customers$/, () => 'Customer Mail'], [/^\/mail\/insights$/, () => 'Mail insights'], [/^\/mail\/settings$/, () => 'Email settings'], [/^\/assistant$/, () => 'AI Assistant admin'], [/^\/assistant\/voice$/, () => 'Voice & sounds'], [/^\/assistant\/brain$/, () => 'AI brain'], [/^\/assistant\/me$/, () => 'My assistant'], [/^\/admin\/users$/, () => 'Users'], [/^\/admin\/customers$/, () => 'Customer setup'],
  [/^\/sheets(\/.*)?$/, () => 'Workbook Editor'], [/^\/statement$/, () => 'Customer Statement'], [/^\/sessions$/, () => 'Work Sessions'], [/^\/admin\/activity$/, () => 'Team Activity'],
]
export const pageTitle = (path) => {
  for (const [rx, f] of PAGE_TITLES) { const m = path.match(rx); if (m) return f(m) }
  return path
}
export const RM_NAV = [
  { to: '/rm/new', label: 'RM Entry', icon: PackagePlus, end: true, badge: 'New' },
  { to: '/rm', label: 'RM Register', icon: ClipboardList, end: true },
  { to: '/rm/admin', label: 'Templates & Control', icon: SlidersHorizontal, end: true, admin: true },
]
export const PROD_NAV = [
  { to: '/work-orders', label: 'Processing Entry', icon: Cog, end: true },
  { to: '/fg', label: 'FG Entry', icon: PackageCheck, end: true },
  { to: '/dispatch', label: 'Dispatch', icon: Truck, end: true, badge: 'New' },
]
export const MAIL_NAV = [
  { to: '/mail', label: 'Email', icon: Inbox, end: true, count: 'unread' },
  { to: '/mail/customers', label: 'Customer Mail', icon: Mails, end: true, count: 'customer_unread' },
  { to: '/mail/insights', label: 'Mail insights', icon: BarChart3, end: true },
]
export const ADMIN_NAV = [
  { to: '/admin/users', label: 'Users', icon: UserCog, end: true },
  { to: '/admin/customers', label: 'Customer setup', icon: Building2, end: true },
  { to: '/assistant', label: 'AI Assistant', icon: Bot, end: true },
  { to: '/assistant/brain', label: 'AI brain', icon: Brain, end: true },
  { to: '/assistant/voice', label: 'Voice & sounds', icon: AudioLines, end: true },
  { to: '/admin/activity', label: 'Team activity', icon: Activity, end: true },
  { to: '/history', label: 'History', icon: History, end: true },
]


const ALL_NAV = () => [...NAV, ...TOOLS_NAV, ...RM_NAV, ...PROD_NAV, ...MAIL_NAV, ...ADMIN_NAV]

/** Short title + icon of a page for its tab: "FG Entry", "NG · RM", "Coil NG-1328" … */
export function tabInfo(loc) {
  const path = loc?.pathname || '/'
  if (path === '/new-tab') return { title: 'New tab', icon: LayoutDashboard }
  const sp = new URLSearchParams(loc?.search || '')
  let m = path.match(/^\/sheets\/([^/]+)/)
  if (m) {
    const code = decodeURIComponent(m[1])
    const sheet = (sp.get('sheet') || '').trim()
    return { title: sheet ? `${code} · ${sheet}` : `${code} workbook`, icon: Sheet, sub: 'Workbook Editor' }
  }
  m = path.match(/^\/coils\/(.+)$/)
  if (m) return { title: decodeURIComponent(m[1]).replace(/^c:/, ''), icon: ScanSearch, sub: 'Coil' }
  m = path.match(/^\/customers\/([^/]+)/)
  if (m) return { title: decodeURIComponent(m[1]), icon: Users, sub: path.endsWith('/analysis') ? 'Customer analysis' : 'Customer' }
  m = path.match(/^\/market\/(.+)$/)
  if (m) return { title: decodeURIComponent(m[1]), icon: Store, sub: 'Market party' }
  // the longest sidebar entry that matches
  const hit = ALL_NAV().filter((n) => (n.end || n.to === '/' ? path === n.to : path === n.to || path.startsWith(`${n.to}/`)))
    .sort((a, b) => b.to.length - a.to.length)[0]
  if (hit) return { title: hit.label, icon: hit.icon }
  const t = pageTitle(path)
  return { title: t.charAt(0).toUpperCase() + t.slice(1), icon: LayoutDashboard }
}
