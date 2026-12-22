/** Company mailbox API client (/api/mail). */
import { ApiError } from './rm'
import { authUrl, getToken } from './session'

async function req(path, { method = 'GET', body, form, signal } = {}) {
  const t = getToken()
  const res = await fetch(`/api/mail${path}`, {
    method,
    signal,
    headers: {
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(t ? { Authorization: `Bearer ${t}` } : {}),
    },
    body: form || (body !== undefined ? JSON.stringify(body) : undefined),
  })
  let data = null
  try { data = await res.json() } catch { /* empty body */ }
  if (!res.ok) {
    const d = data?.detail
    const msg = typeof d === 'string' ? d : d?.message || res.statusText || 'Request failed'
    throw new ApiError(res.status, msg, typeof d === 'object' ? d : null)
  }
  return data
}

const qs = (o) => {
  const p = new URLSearchParams()
  Object.entries(o || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '' && v !== false) p.set(k, v) })
  const s = p.toString()
  return s ? `?${s}` : ''
}

export const mailApi = {
  status: () => req('/status'),
  test: () => req('/test', { method: 'POST' }),
  connect: (body) => req('/connect', { method: 'POST', body }),
  disconnect: () => req('/disconnect', { method: 'POST' }),
  sync: () => req('/sync', { method: 'POST' }),
  reclassify: () => req('/reclassify', { method: 'POST' }),
  list: (params, signal) => req(`/messages${qs(params)}`, { signal }),
  get: (id, markRead = true) => req(`/messages/${id}?mark_read=${markRead}`),
  update: (id, body) => req(`/messages/${id}`, { method: 'PATCH', body }),
  draft: (id, mode) => req(`/messages/${id}/draft?mode=${mode}`),
  send: (payload, files = []) => {
    const form = new FormData()
    form.append('payload', JSON.stringify(payload))
    files.forEach((f) => form.append('files', f))
    return req('/send', { method: 'POST', form })
  },
  customers: () => req('/customers'),
  workOrder: (attId) => req(`/attachments/${attId}/work-order`, { method: 'POST' }),
  billing: (attId) => req(`/attachments/${attId}/billing`, { method: 'POST' }),
  woSheet: (attId) => req(`/attachments/${attId}/sheet`),
  woQueue: (params) => req(`/wo-queue${qs(params)}`),
  woQueueCheck: (attIds) => req('/wo-queue/check', { method: 'POST', body: { att_ids: attIds } }),
  woQueueAdd: (attIds, confirmWarnings = false) => req('/wo-queue/add', { method: 'POST', body: { att_ids: attIds, confirm_warnings: confirmWarnings } }),
  woQueueDismiss: (attId, on = true) => req(`/wo-queue/${attId}/dismiss`, { method: 'POST', body: { on } }),
  billQueue: (params) => req(`/bill-queue${qs(params)}`),
  billView: (mid) => req(`/messages/${mid}/billing-dispatch`),
  billDismiss: (mid, on = true) => req(`/bill-queue/${mid}/dismiss`, { method: 'POST', body: { on } }),
  addToProcessing: (attId, confirm = false) => req(`/attachments/${attId}/add-to-processing`, { method: 'POST', body: { confirm } }),
  attachmentUrl: (attId) => authUrl(`/api/mail/attachments/${attId}`),
  // Gmail-style
  counts: () => req('/counts'),
  setStock: (id, stock) => req(`/messages/${id}/stock`, { method: 'POST', body: { stock } }),
  act: (ids, action, extra = {}) => req('/messages/actions', { method: 'POST', body: { ids, action, ...extra } }),
  empty: (box) => req(`/empty/${box}`, { method: 'POST' }),
  prefs: () => req('/prefs'),
  savePrefs: (prefs) => req('/prefs', { method: 'PUT', body: { prefs } }),
  drafts: () => req('/drafts'),
  draftGet: (id) => req(`/drafts/${id}`),
  draftSave: (body, id) => (id ? req(`/drafts/${id}`, { method: 'PUT', body }) : req('/drafts', { method: 'POST', body })),
  draftDelete: (id) => req(`/drafts/${id}`, { method: 'DELETE' }),
  insights: (params) => req(`/insights${qs(params)}`),
  summary: (id, refresh) => req(`/messages/${id}/summary${refresh ? '?refresh=true' : ''}`, { method: 'POST' }),
}

export const BOX_LABEL = { inbox: 'Inbox', starred: 'Starred', important: 'Important', sent: 'Sent', drafts: 'Drafts', all: 'All mail', spam: 'Spam', trash: 'Trash', anywhere: 'Search results' }

export const CATEGORY = {
  plan: { label: 'Plans & work orders', short: 'Plan / WO', tone: 'bg-blue-50 text-blue-700 ring-blue-600/15', dot: 'bg-blue-500' },
  billing: { label: 'Billing', short: 'Billing', tone: 'bg-orange-50 text-orange-700 ring-orange-600/15', dot: 'bg-orange-500' },
  dispatch: { label: 'Dispatch', short: 'Dispatch', tone: 'bg-violet-50 text-violet-700 ring-violet-600/15', dot: 'bg-violet-500' },
  stock: { label: 'Stock & RM', short: 'Stock', tone: 'bg-emerald-50 text-emerald-700 ring-emerald-600/15', dot: 'bg-emerald-500' },
  other: { label: 'Other', short: 'Other', tone: 'bg-slate-100 text-slate-600 ring-slate-500/10', dot: 'bg-slate-400' },
}
export const CATEGORY_IDS = ['plan', 'billing', 'dispatch', 'stock', 'other']
/** Which stock a work-order / billing email is about (sorted by the server, see backend/app/mail/stock.py). */
export const STOCK = {
  lodha: { label: 'Lodha stock', short: 'Lodha', tone: 'bg-indigo-50 text-indigo-700 ring-indigo-600/20', dot: 'bg-indigo-600' },
  jobwork: { label: 'Job work stock', short: 'Job work', tone: 'bg-teal-50 text-teal-700 ring-teal-600/20', dot: 'bg-teal-600' },
}

const TZ = 'Asia/Kolkata'
export function mailTime(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  const now = new Date()
  const day = (x) => x.toLocaleDateString('en-CA', { timeZone: TZ })
  if (day(d) === day(now)) return d.toLocaleTimeString('en-IN', { timeZone: TZ, hour: 'numeric', minute: '2-digit' })
  const sameYear = d.toLocaleDateString('en-IN', { timeZone: TZ, year: 'numeric' }) === now.toLocaleDateString('en-IN', { timeZone: TZ, year: 'numeric' })
  return d.toLocaleDateString('en-IN', { timeZone: TZ, day: 'numeric', month: 'short', ...(sameYear ? {} : { year: 'numeric' }) })
}
export function mailFullTime(iso) {
  if (!iso) return ''
  return new Date(iso).toLocaleString('en-IN', { timeZone: TZ, weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' })
}
export function fileSize(n) {
  if (!n && n !== 0) return ''
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}
export function initials(name, addr) {
  const s = (name || addr || '?').replace(/[<>"]/g, '').trim()
  const parts = s.split(/[\s.@_-]+/).filter(Boolean)
  return ((parts[0]?.[0] || '?') + (parts[1]?.[0] || '')).toUpperCase()
}
const AV = ['bg-sky-100 text-sky-700', 'bg-emerald-100 text-emerald-700', 'bg-amber-100 text-amber-800', 'bg-violet-100 text-violet-700', 'bg-rose-100 text-rose-700', 'bg-teal-100 text-teal-700', 'bg-indigo-100 text-indigo-700']
export function avatarTone(key) {
  let h = 0
  for (const ch of key || '') h = (h * 31 + ch.charCodeAt(0)) >>> 0
  return AV[h % AV.length]
}
