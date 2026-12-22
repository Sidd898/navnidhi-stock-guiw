/** Pieces shared by the Email pages (connection panel, sync button, customer list). */
import { KeyRound, Loader2, PlugZap, RefreshCcw, Shuffle, Unplug, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { ConnectForm, TestResult } from './MailSetup'
import { useToast } from '../Toast'
import { Button, Card } from '../ui'
import { mailApi } from '../../lib/mail'
import { ago } from '../../lib/useMail'

export function useCustomers() {
  const [customers, setCustomers] = useState([])
  useEffect(() => { fetch('/api/config').then((r) => r.json()).then((c) => setCustomers(c.customers || [])).catch(() => {}) }, [])
  return customers
}

export function SyncButton({ mail }) {
  const toast = useToast()
  const s = mail.status?.sync || {}
  const run = async () => {
    try {
      const r = await mail.sync()
      if (r?.errors?.length) toast.error('Some folders could not be read', r.errors.join('\n'))
      else if (r?.started === false) toast.info('A sync is already running')
      else toast.success(r.new ? `${r.new} new email${r.new > 1 ? 's' : ''}` : 'Mailbox is up to date', r.updated ? `${r.updated} read / star change(s) picked up` : undefined)
    } catch (e) { toast.error('Sync failed', e.message) }
  }
  return (
    <div className="flex items-center gap-2">
      <span className="hidden text-[12px] text-slate-500 md:inline" title={s.last_error || ''}>
        {mail.syncing ? (s.progress || 'Syncing…') : s.last_error ? <span className="text-red-600">Last sync failed</span> : `Synced ${ago(s.last_ok)}`}
      </span>
      <Button variant="secondary" onClick={run} disabled={mail.syncing}>
        {mail.syncing ? <Loader2 size={15} className="animate-spin" /> : <RefreshCcw size={15} />} Sync
      </Button>
    </div>
  )
}

export function ConnectionPanel({ status, onClose, onResorted }) {
  const toast = useToast()
  const s = status.settings
  const [busy, setBusy] = useState(null)
  const [result, setResult] = useState(null)
  const [change, setChange] = useState(false)
  const disconnect = async () => {
    if (!window.confirm('Remove the mailbox password from this computer? Mail already downloaded stays; syncing stops until you connect again.')) return
    setBusy('disc')
    try { await mailApi.disconnect(); toast.success('Mailbox disconnected'); onResorted?.(true) } catch (e) { toast.error('Could not disconnect', e.message) } finally { setBusy(null) }
  }
  const test = async () => { setBusy('test'); try { setResult(await mailApi.test()) } catch (e) { toast.error('Test failed', e.message) } finally { setBusy(null) } }
  const resort = async () => {
    setBusy('resort')
    try {
      const r = await mailApi.reclassify()
      toast.success('Emails re-sorted', `${r.checked} checked · ${r.changed} moved to a different customer or type`)
      onResorted?.()
    } catch (e) { toast.error('Could not re-sort', e.message) } finally { setBusy(null) }
  }
  const row = (k, v) => <><dt className="text-slate-400">{k}</dt><dd className="truncate text-slate-700">{v || '—'}</dd></>
  return (
    <Card className={onClose ? "mb-5 p-5" : "p-5"}>
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="text-sm font-semibold text-slate-900">Mailbox connection</div>
          <div className="mt-0.5 text-[12px] text-slate-500">Change the mailbox below, or edit <code className="rounded bg-slate-100 px-1">{s.env_file}</code> — the app picks up changes automatically.</div>
        </div>
        {onClose && <button onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"><X size={16} /></button>}
      </div>
      <dl className="mt-4 grid grid-cols-[110px_1fr] gap-x-3 gap-y-1 text-[12.5px] sm:grid-cols-[110px_1fr_110px_1fr]">
        {row('Address', s.address)}{row('Name', s.from_name)}
        {row('IMAP', `${s.imap_host}:${s.imap_port} (${s.imap_security})`)}{row('SMTP', `${s.smtp_host}:${s.smtp_port} (${s.smtp_security})`)}
        {row('Folders', s.folders?.join(', '))}{row('Sent copy', s.sent_folder || 'not saved by the app')}
        {row('Auto sync', s.sync_minutes ? `every ${s.sync_minutes} min` : 'off (manual)')}{row('First sync', `last ${s.sync_days} days, max ${s.sync_limit}`)}
        {row('Domains', Object.entries(s.customer_domains || {}).map(([d, c]) => `${c}: ${d}`).join(', ') || 'none mapped')}
      </dl>
      <div className="mt-4 flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" onClick={test} disabled={!!busy}>{busy === 'test' ? <Loader2 size={13} className="animate-spin" /> : <PlugZap size={13} />} Test connection</Button>
        <Button size="sm" variant="secondary" onClick={resort} disabled={!!busy} title="Run customer / type sorting again for every email (after changing MAIL_CUSTOMER_* in .env)">
          {busy === 'resort' ? <Loader2 size={13} className="animate-spin" /> : <Shuffle size={13} />} Re-sort by customer
        </Button>
        <Button size="sm" variant="secondary" onClick={() => setChange((v) => !v)} disabled={!!busy}><KeyRound size={13} /> Change mailbox / password</Button>
        <Button size="sm" variant="ghost" onClick={disconnect} disabled={!!busy} className="text-red-600 hover:bg-red-50"><Unplug size={13} /> Disconnect</Button>
      </div>
      {change && <div className="mt-4 rounded-xl bg-slate-50 p-4 ring-1 ring-slate-200"><ConnectForm compact status={status} onConnected={() => { setChange(false); onResorted?.(true) }} /></div>}
      {result && <div className="mt-3"><TestResult result={result} /></div>}
      {status.sync?.last_error && <div className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-[12.5px] text-red-700 ring-1 ring-red-200">{status.sync.last_error}</div>}
    </Card>
  )
}

