import { authUrl, getToken } from './session'

const BASE = '/api/lodha'

async function request(path, opts = {}) {
  const t = getToken()
  const res = await fetch(BASE + path, { ...opts, headers: { ...(opts.headers || {}), ...(t ? { Authorization: `Bearer ${t}` } : {}) } })
  if (!res.ok) {
    let msg = res.statusText
    try {
      const j = await res.json()
      msg = typeof j.detail === 'string' ? j.detail : msg
    } catch { /* ignore */ }
    const e = new Error(msg)
    e.status = res.status
    throw e
  }
  return res.json()
}

const qs = (params) => {
  const p = new URLSearchParams()
  Object.entries(params || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '' && v !== false && v !== 'all') p.set(k, String(v))
  })
  const s = p.toString()
  return s ? `?${s}` : ''
}

export const lodhaApi = {
  status: () => request('/status'),
  summary: (d, books) => request(`/${d || 'latest'}/summary${qs({ books })}`),
  rm: (d, params) => request(`/${d || 'latest'}/rm${qs(params)}`),
  fg: (d, params) => request(`/${d || 'latest'}/fg${qs(params)}`),
  processing: (d, params) => request(`/${d || 'latest'}/processing${qs(params)}`),
  coil: (d, no) => request(`/${d || 'latest'}/coil${qs({ no })}`),
  search: (d, q, { signal } = {}) => request(`/${d || 'latest'}/search${qs({ q })}`, { signal }),
  checks: (d, books) => request(`/${d || 'latest'}/checks${qs({ books })}`),
  files: () => request('/files'),
  upload: (files, overrideDate) => {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    if (overrideDate) fd.append('override_date', overrideDate)
    return request('/upload', { method: 'POST', body: fd })
  },
  deleteFile: (id) => request(`/files/${id}`, { method: 'DELETE' }),
  downloadUrl: (id) => authUrl(`${BASE}/files/${id}/download`),
  exportUrl: (d, view, params) => authUrl(`${BASE}/${d || 'latest'}/export/${view}${qs(params)}`),
}

export const BOOK_COLORS = {
  'LODHA:LODHA': '#1d4f88', 'LLP:KALAMBOLI': '#0ea5e9', 'LLP:MITA': '#10b981', 'LLP:STEELEX': '#6366f1', 'LLP:HEMNIL': '#94a3b8',
  'PVT:LODHA': '#f59e0b', 'PVT:KALAMBOLI': '#f43f5e', 'PVT:MITA': '#14b8a6', 'PVT:STEELEX': '#a855f7', 'PVT:RAMDEV': '#64748b',
}
export const STAGE_COLORS = { rm: '#1d4f88', wip: '#f59e0b', fg: '#10b981' }
export const KIND_LABEL = { stock: 'In stock', dispatch: 'Dispatched', transfer: 'Transferred', replan: 'Re-planned / returned', scrap: 'Scrap' }
