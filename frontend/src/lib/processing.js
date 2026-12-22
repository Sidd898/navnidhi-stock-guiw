/** Work order → processing entry API client (/api/processing). */
import { ApiError } from './rm'
import { authUrl, getToken } from './session'

async function req(path, { method = 'GET', body, form } = {}) {
  const t = getToken()
  const res = await fetch(`/api/processing${path}`, {
    method,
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
  Object.entries(o || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') p.set(k, v) })
  const s = p.toString()
  return s ? `?${s}` : ''
}

export const wo = {
  preview: (files) => {
    const form = new FormData()
    files.forEach((f) => form.append('files', f))
    return req('/work-orders/preview', { method: 'POST', form })
  },
  post: (token, overrides) => req('/work-orders', { method: 'POST', body: { token, overrides } }),
  list: (params) => req(`/work-orders${qs(params)}`),
  detail: (id) => req(`/work-orders/${id}`),
  reverse: (id, reason) => req(`/work-orders/${id}/reverse`, { method: 'POST', body: { reason } }),
  status: () => req('/status'),
  get workbookUrl() { return authUrl('/api/processing/workbook') },
  fileUrl: (id) => authUrl(`/api/processing/work-orders/${id}/file`),
}
