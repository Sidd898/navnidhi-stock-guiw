/** RM module API client (PostgreSQL-backed /api/rm). */
import { authUrl, getToken, TOKEN_KEY } from './session'

export { TOKEN_KEY }

export class ApiError extends Error {
  constructor(status, message, detail) {
    super(message)
    this.status = status
    this.errors = detail?.errors || null
    this.warnings = detail?.warnings || null
    this.pendingAck = detail?.pending_ack || null
  }
}

async function req(path, { method = 'GET', body, headers = {}, signal } = {}) {
  const t = getToken()
  const res = await fetch(`/api/rm${path}`, {
    method,
    signal,
    headers: {
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(t ? { Authorization: `Bearer ${t}` } : {}),
      ...headers,
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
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
  Object.entries(o || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') p.set(k, v) })
  const s = p.toString()
  return s ? `?${s}` : ''
}

export const rm = {
  status: () => req('/status'),
  customers: () => req('/customers'),
  template: (code) => req(`/templates/${encodeURIComponent(code)}`),
  nextNumber: (params) => req(`/next-number${qs(params)}`),
  defaults: (customer, party) => req(`/defaults${qs({ customer, party })}`),
  validate: (payload, signal) => req('/validate', { method: 'POST', body: payload, signal }),
  create: (payload, key) => req('/entries', { method: 'POST', body: payload, headers: { 'Idempotency-Key': key } }),
  entries: (params, signal) => req(`/entries${qs(params)}`, { signal }),
  entry: (id) => req(`/entries/${id}`),
  update: (id, payload) => req(`/entries/${id}`, { method: 'PATCH', body: payload }),
  reverse: (id, reason) => req(`/entries/${id}/reverse`, { method: 'POST', body: { reason } }),
  recent: (limit = 8) => req(`/recent${qs({ limit })}`),
  autocomplete: (q, customer, signal) => req(`/autocomplete${qs({ q, customer })}`, { signal }),
  suggest: (customer, field, q) => req(`/suggest${qs({ customer, field, q })}`),
  audit: (limit = 150, entity) => req(`/audit${qs({ limit, entity })}`),
  sync: () => req('/admin/sync', { method: 'POST' }),
  workbookUrl: (code) => authUrl(`/api/rm/customers/${encodeURIComponent(code)}/workbook`),
}

export const uid = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`)
export const todayIso = () => {
  const d = new Date()
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}
