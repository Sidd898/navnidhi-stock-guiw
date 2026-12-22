/** FG entry (/api/fg) and dispatch (/api/dispatch) API clients. */
import { ApiError } from './rm'
import { getToken } from './session'

function client(base) {
  return async function req(path, { method = 'GET', body, form, signal } = {}) {
    const t = getToken()
    const res = await fetch(`${base}${path}`, {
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
}

const qs = (o) => {
  const p = new URLSearchParams()
  Object.entries(o || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') p.set(k, v) })
  const s = p.toString()
  return s ? `?${s}` : ''
}

const fgReq = client('/api/fg')
const dReq = client('/api/dispatch')

export const fgApi = {
  queue: (params) => fgReq(`/queue${qs(params)}`),
  coil: (id) => fgReq(`/coils/${id}`),
  preview: (payload, signal) => fgReq('/preview', { method: 'POST', body: payload, signal }),
  post: (payload) => fgReq('/entries', { method: 'POST', body: payload }),
  list: (params) => fgReq(`/entries${qs(params)}`),
  detail: (id) => fgReq(`/entries/${id}`),
  reverse: (id, reason) => fgReq(`/entries/${id}/reverse`, { method: 'POST', body: { reason } }),
}

export const dispatchApi = {
  pending: (customer) => dReq(`/pending${qs({ customer })}`),
  preview: (payload, signal) => dReq('/preview', { method: 'POST', body: payload, signal }),
  post: (payload) => dReq('/invoices', { method: 'POST', body: payload }),
  list: (params) => dReq(`/invoices${qs(params)}`),
  detail: (id) => dReq(`/invoices/${id}`),
  reverse: (id, reason) => dReq(`/invoices/${id}/reverse`, { method: 'POST', body: { reason } }),
  rules: () => dReq('/rules'),
  saveRules: (tolerance) => dReq('/rules', { method: 'PUT', body: { tolerance } }),
  billing: (params) => dReq(`/billing${qs(params)}`),
  block: (id) => dReq(`/billing/blocks/${encodeURIComponent(id)}`),
  uploadBilling: (file) => {
    const form = new FormData()
    form.append('file', file)
    return dReq('/billing/upload', { method: 'POST', form })
  },
  removeBilling: () => dReq('/billing', { method: 'DELETE' }),
}

const iReq = client('/api/invoices')

/** Invoice PDFs → billing details (emails / billing tables) → dispatch. */
export const invoiceApi = {
  batches: () => iReq(''),
  get: (bid) => iReq(`/${bid}`),
  upload: (files) => {
    const form = new FormData()
    files.forEach((f) => form.append('files', f))
    return iReq('/upload', { method: 'POST', form })
  },
  search: (bid, idx) => iReq(`/${bid}/search/${idx}`, { method: 'POST' }),
  removeBatch: (bid) => iReq(`/${bid}`, { method: 'DELETE' }),
  removeInvoice: (bid, idx) => iReq(`/${bid}/${idx}`, { method: 'DELETE' }),
  dispatch: (bid, idx, source) => iReq(`/${bid}/dispatch/${idx}${qs({ source })}`),
  pdfUrl: (bid, idx) => `/api/invoices/${bid}/pdf/${idx}`,
  excelUrl: (bid) => `/api/invoices/${bid}/excel`,
}
