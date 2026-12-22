import { authUrl } from './session'

const BASE = '/api'

const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

async function request(path, opts = {}) {
  const res = await fetch(BASE + path, opts)
  if (!res.ok) {
    let msg = res.statusText
    try {
      const j = await res.json()
      const d = j.detail
      msg = typeof d === 'string' ? d : Array.isArray(d) ? d.map((x) => x.msg || JSON.stringify(x)).join('; ') : d?.message || msg
    } catch { /* ignore */ }
    throw new Error(msg)
  }
  return res.json()
}

/** Like request() but keeps the HTTP status and JSON body on the error (409 conflicts …). */
async function requestRaw(path, opts = {}) {
  const res = await fetch(BASE + path, opts)
  let data = null
  try { data = await res.json() } catch { /* empty */ }
  if (!res.ok) {
    const d = data?.detail
    const err = new Error(typeof d === 'string' ? d : d?.message || res.statusText)
    err.status = res.status
    err.data = d && typeof d === 'object' ? d : data
    throw err
  }
  return data
}

export const api = {
  snapshots: () => request('/snapshots'),
  files: () => request('/files'),
  summary: (d) => request(`/snapshots/${d}/summary`),
  customer: (d, code) => request(`/snapshots/${d}/customers/${encodeURIComponent(code)}`),
  customerAnalysis: (d, code) => request(`/snapshots/${d}/customers/${encodeURIComponent(code)}/analysis`),
  issues: (d) => request(`/snapshots/${d}/issues`),
  processing: (d) => request(`/snapshots/${d}/processing`),
  deleteFile: (id) => request(`/files/${id}`, { method: 'DELETE' }),
  upload: (files, overrideDate) => {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    if (overrideDate) fd.append('override_date', overrideDate)
    return request('/upload', { method: 'POST', body: fd })
  },
  coilSearch: (d, q, { limit = 20, customer, status, signal } = {}) => {
    const p = new URLSearchParams({ q, limit: String(limit) })
    if (customer) p.set('customer', customer)
    if (status && status !== 'all') p.set('status', status)
    return request(`/snapshots/${d}/coils/search?${p}`, { signal })
  },
  market: (d) => request(`/snapshots/${d}/market`),
  marketParty: (d, name) => request(`/snapshots/${d}/market/party?name=${encodeURIComponent(name)}`),
  coil: (d, key) => request(`/snapshots/${d}/coil?key=${encodeURIComponent(key)}`),
  // ---- Navnidhi Assist (intent engine)
  ask: (d, q, context) => request(`/snapshots/${d}/assistant/ask`, json('POST', { q, context })),
  suggest: (d, q, { signal } = {}) => request(`/snapshots/${d}/assistant/suggest?q=${encodeURIComponent(q)}`, { signal }),
  prompts: () => request('/assistant/prompts'),
  intents: () => request('/admin/intents'),
  createIntent: (it) => request('/admin/intents', json('POST', it)),
  updateIntent: (id, it) => request(`/admin/intents/${encodeURIComponent(id)}`, json('PUT', it)),
  deleteIntent: (id) => request(`/admin/intents/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  resetIntents: () => request('/admin/intents/reset', { method: 'POST' }),
  testIntent: (date, q, context) => request('/admin/intents/test', json('POST', { date, q, context })),
  clearAssistantLog: () => request('/admin/assistant/log', { method: 'DELETE' }),
  reportUrl: (d) => authUrl(`${BASE}/snapshots/${d}/report.xlsx`),
  fileUrl: (id) => authUrl(`${BASE}/files/${id}/download`),
  liveWorkbookUrl: (code) => authUrl(`${BASE}/rm/customers/${encodeURIComponent(code)}/workbook`),
  activity: (params = {}, signal) => {
    const p = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '' && v !== false).map(([k, v]) => [k, String(v)]))
    return request(`/activity?${p}`, { signal })
  },
  activityLive: (afterId) => request(`/activity/live?after_id=${afterId}`),
  activitySince: (afterId, views) => request(`/activity/since?after_id=${afterId}${views ? '&views=true' : ''}`),
  activityExportUrl: (params = {}) => authUrl(`${BASE}/activity/export.csv?${new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '' && v !== false).map(([k, v]) => [k, String(v)]))}`),
  // ---- Customer statement (FG / RM / WIP / scrap, letterhead)
  statementOptions: () => request('/statement/options'),
  statementPreview: (body) => request('/statement/preview', json('POST', body)),
  statementUrl: (params) => authUrl(`${BASE}/statement/download?${new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''))}`),
  letterhead: () => request('/statement/letterhead'),
  saveLetterhead: (lh) => request('/statement/letterhead', json('PUT', lh)),
  // ---- AI brain (personal assistant: operations, memory, suggestions)
  brainAsk: (d, q, context, page, extra = {}) => request(`/snapshots/${d}/brain/ask`, json('POST', { q, context, page, ...extra })),
  adminKeys: () => request('/admin/brain/keys'),
  addKey: (body) => request('/admin/brain/keys', json('POST', body)),
  removeKey: (id) => request(`/admin/brain/keys/${id}`, { method: 'DELETE' }),
  editKey: (id, body) => request(`/admin/brain/keys/${id}`, json('PUT', body)),
  checkKey: (id) => request(`/admin/brain/keys/${id}/check`, { method: 'POST' }),
  orderKeys: (ids) => request('/admin/brain/keys/order', json('PUT', { ids })),
  keyModels: (body) => request('/admin/brain/models', json('POST', body)),
  saveKeyAlerts: (body) => request('/admin/brain/alerts', json('PUT', body)),
  testKeyAlerts: () => request('/admin/brain/alerts/test', { method: 'POST' }),
  brainUnderstand: (d, text) => request(`/snapshots/${d}/brain/understand`, json('POST', { text })),
  adminCorrections: () => request('/admin/brain/corrections'),
  saveCorrections: (items) => request('/admin/brain/corrections', json('PUT', { items })),
  brainSuggestions: (d) => request(`/brain/suggestions?d=${encodeURIComponent(d)}`),
  brainStatus: () => request('/brain/status'),
  brainMe: () => request('/brain/me'),
  brainPrefs: (prefs) => request('/brain/me/prefs', json('PUT', prefs)),
  brainRemember: (text) => request('/brain/me/memory', json('POST', { text })),
  brainForget: (id) => request(`/brain/me/memory/${id}`, { method: 'DELETE' }),
  brainForgetAll: () => request('/brain/me/memory', { method: 'DELETE' }),
  brainClearHistory: () => request('/brain/me/history', { method: 'DELETE' }),
  adminBrain: () => request('/admin/brain'),
  adminBrainPrompt: (d) => request(`/snapshots/${d}/admin/brain/prompt`),
  saveAdminBrain: (settings) => request('/admin/brain', json('PUT', { settings })),
  testAdminBrain: (settings) => request('/admin/brain/test', json('POST', { settings })),
  detectAdminBrain: (api_key, base_url) => request('/admin/brain/detect', json('POST', { api_key, base_url })),
  // ---- Voice assistant & sounds
  voiceSettings: () => request('/voice/settings'),
  saveVoice: (settings) => request('/admin/voice', json('PUT', { settings })),
  previewVoice: (settings, sampleName) => request('/admin/voice/preview', json('POST', { settings, sample_name: sampleName })),
  resetVoice: () => request('/admin/voice/reset', { method: 'POST' }),
  // ---- Coil-name fix (Reconciliation)
  coilNames: () => request('/coil-names'),
  coilNamesPreview: (code) => request(`/coil-names/${encodeURIComponent(code)}/preview`),
  coilNamesApply: (code, keys) => request(`/coil-names/${encodeURIComponent(code)}/apply`, json('POST', { keys })),
  // ---- Workbook editor
  sheets: () => request('/sheets'),
  sheetMeta: (code, sheet) => request(`/sheets/${encodeURIComponent(code)}/meta${sheet ? `?sheet=${encodeURIComponent(sheet)}` : ''}`),
  sheetRows: (code, sheet, start, count, signal) => request(`/sheets/${encodeURIComponent(code)}/rows?${new URLSearchParams({ sheet, start: String(start), count: String(count) })}`, { signal }),
  sheetFind: (code, q, sheet) => request(`/sheets/${encodeURIComponent(code)}/find?${new URLSearchParams({ q, ...(sheet ? { sheet } : {}) })}`),
  sheetHistory: (code) => request(`/sheets/${encodeURIComponent(code)}/history`),
  sheetCells: (code, body) => requestRaw(`/sheets/${encodeURIComponent(code)}/cells`, json('POST', body)),
  sheetFilter: (code, body) => request(`/sheets/${encodeURIComponent(code)}/filter`, json('POST', body)),
  sheetDeleteRows: (code, sheet, rows) => request(`/sheets/${encodeURIComponent(code)}/delete-rows`, json('POST', { sheet, rows })),
  sheetDownloadUrl: (code) => authUrl(`${BASE}/sheets/${encodeURIComponent(code)}/download`),
  sheetCoil: (key) => request(`/sheets/coil/${encodeURIComponent(key)}`),
  heartbeat: (active, page) => fetch(`${BASE}/activity/heartbeat`, { ...json('POST', { active, page }), keepalive: true }).catch(() => {}),
  presence: (day, days = 7) => request(`/activity/presence?${new URLSearchParams({ ...(day ? { day } : {}), days: String(days) })}`),
  pageView: (path, title) => fetch(`${BASE}/activity/view`, { ...json('POST', { path, title }), keepalive: true }).catch(() => {}),
}

/** Front-end route of the coil deep view. */
export const coilHref = (key) => `/coils/${encodeURIComponent(key)}`
/** Route of the coil search page pre-filled with a query. */
export const coilSearchHref = (q) => `/coils?q=${encodeURIComponent(q)}`
