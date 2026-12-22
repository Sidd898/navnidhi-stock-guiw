import clsx from 'clsx'
import { CheckCircle2, Copy, Eye, EyeOff, FileCog, KeyRound, Loader2, MailWarning, PlugZap, RefreshCcw, XCircle } from 'lucide-react'
import { useState } from 'react'
import { mailApi } from '../../lib/mail'
import { useToast } from '../Toast'
import { Button, Card } from '../ui'

const PROVIDERS = [
  { id: 'gmail', label: 'Gmail / Google Workspace', imap: 'imap.gmail.com', smtp: 'smtp.gmail.com', note: 'Needs an App Password (Google Account → Security → 2-Step Verification → App passwords). Leave MAIL_SENT_FOLDER empty.' },
  { id: 'zoho', label: 'Zoho Mail (India)', imap: 'imap.zoho.in', smtp: 'smtp.zoho.in', note: 'Enable IMAP access in Zoho Mail settings. MAIL_SENT_FOLDER=Sent' },
  { id: 'hostinger', label: 'Hostinger', imap: 'imap.hostinger.com', smtp: 'smtp.hostinger.com', note: 'Use the mailbox password. MAIL_SENT_FOLDER=INBOX.Sent (check with Test connection).' },
  { id: 'godaddy', label: 'GoDaddy', imap: 'imap.secureserver.net', smtp: 'smtpout.secureserver.net', note: 'MAIL_SENT_FOLDER=Sent Items' },
]

function envText(p, address) {
  return `MAIL_ADDRESS=${address || 'office@yourcompany.com'}
MAIL_PASSWORD=your-app-password
MAIL_FROM_NAME=Navnidhi Steels LLP
MAIL_IMAP_HOST=${p.imap}
MAIL_IMAP_PORT=993
MAIL_IMAP_SECURITY=ssl
MAIL_SMTP_HOST=${p.smtp}
MAIL_SMTP_PORT=465
MAIL_SMTP_SECURITY=ssl`
}

export function TestResult({ result }) {
  if (!result) return null
  return (
    <div className="space-y-1.5">
      {result.steps.map((s, i) => (
        <div key={i} className={clsx('flex items-start gap-2 rounded-lg px-3 py-2 text-[13px] ring-1', s.ok ? 'bg-emerald-50 text-emerald-800 ring-emerald-200' : 'bg-red-50 text-red-800 ring-red-200')}>
          {s.ok ? <CheckCircle2 size={15} className="mt-0.5 shrink-0" /> : <XCircle size={15} className="mt-0.5 shrink-0" />}
          <div><span className="font-semibold">{s.name}</span> — {s.message}</div>
        </div>
      ))}
      {result.folders?.length > 0 && (
        <div className="px-1 pt-1 text-[12px] text-slate-500">Folders on the server: {result.folders.join(' · ')}{result.sent_folder_hint ? ` (sent mail folder: ${result.sent_folder_hint})` : ''}</div>
      )}
    </div>
  )
}


/** Connect the mailbox from inside the app: address + App Password → tested first, saved to .env only if sign-in works. */
export function ConnectForm({ status, onConnected, compact }) {
  const toast = useToast()
  const s = status?.settings || {}
  const [address, setAddress] = useState(s.address || '')
  const [password, setPassword] = useState('')
  const [show, setShow] = useState(false)
  const [prov, setProv] = useState(() => (/@(gmail|googlemail)\.com$/i.test(s.address || '') || !s.imap_host || /gmail/.test(s.imap_host) ? 'gmail' : PROVIDERS.find((p) => p.imap === s.imap_host)?.id || 'gmail'))
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const p = PROVIDERS.find((x) => x.id === prov)
  const submit = async (e) => {
    e?.preventDefault()
    setBusy(true); setResult(null)
    try {
      const r = await mailApi.connect({ address: address.trim(), password, provider: prov })
      setResult(r)
      if (r.saved && r.ok) { toast.success('Mailbox connected', `${address.trim()} — the first sync starts now`); setPassword(''); onConnected?.(r) }
      else if (r.saved) { toast.info('Mailbox saved', 'Receiving works; sending did not — see the details'); setPassword(''); onConnected?.(r) }
      else toast.error('Could not sign in', 'Nothing was saved — check the address and App Password')
    } catch (err) { toast.error('Could not connect', err.message) } finally { setBusy(false) }
  }
  return (
    <form onSubmit={submit} className={clsx(!compact && 'mt-6 rounded-xl bg-slate-50 p-4 ring-1 ring-slate-200')} data-testid="mail-connect-form">
      <div className="flex items-center gap-2 text-sm font-semibold text-slate-900"><KeyRound size={15} className="text-brand-600" /> Connect from here</div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="text-[12px] font-medium text-slate-600">Email address
          <input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="office@gmail.com" autoComplete="off" data-testid="mail-address"
            className="mt-1 block h-9 w-full rounded-lg bg-white px-3 text-sm text-slate-800 ring-1 ring-slate-200 outline-none ring-inset focus:ring-brand-400" />
        </label>
        <label className="text-[12px] font-medium text-slate-600">{prov === 'gmail' ? 'App Password (16 letters)' : 'Mailbox password'}
          <div className="relative mt-1">
            <input type="text" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="off" spellCheck={false} data-testid="mail-password"
              placeholder={s.password_set ? 'saved — leave empty to keep it' : prov === 'gmail' ? 'abcd efgh ijkl mnop' : ''}
              style={show ? undefined : { WebkitTextSecurity: 'disc' }}
              className="block h-9 w-full rounded-lg bg-white pr-9 pl-3 font-mono text-sm text-slate-800 ring-1 ring-slate-200 outline-none ring-inset focus:ring-brand-400" />
            <button type="button" onClick={() => setShow((v) => !v)} className="absolute top-1/2 right-2 -translate-y-1/2 text-slate-400 hover:text-slate-600" title={show ? 'Hide' : 'Show'}>{show ? <EyeOff size={15} /> : <Eye size={15} />}</button>
          </div>
        </label>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        <span className="mr-1 text-[12px] text-slate-500">Provider</span>
        {PROVIDERS.map((x) => (
          <button type="button" key={x.id} onClick={() => setProv(x.id)} className={clsx('rounded-md px-2.5 py-1 text-[12px] font-medium ring-1 ring-inset', prov === x.id ? 'bg-brand-900 text-white ring-brand-900' : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50')}>{x.label}</button>
        ))}
      </div>
      <p className="mt-2 text-[12px] text-slate-500">{p.note} {prov === 'gmail' && <>Create one at <b>myaccount.google.com/apppasswords</b> (2-Step Verification must be on). Your normal Gmail password will not work.</>}</p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button type="submit" disabled={busy || !address.includes('@') || (!password.trim() && !s.password_set)} data-testid="mail-connect-btn">
          {busy ? <Loader2 size={15} className="animate-spin" /> : <PlugZap size={15} />} {busy ? 'Signing in…' : 'Test & connect'}
        </Button>
        <span className="text-[12px] text-slate-400">The password is saved only in <code className="rounded bg-white px-1">.env</code> on this computer — never in backups or the zip.</span>
      </div>
      {result && <div className="mt-3"><TestResult result={result} />{!result.saved && <div className="mt-1.5 px-1 text-[12px] text-red-600">Nothing was saved.</div>}</div>}
    </form>
  )
}

export default function MailSetup({ status, onRecheck }) {
  const toast = useToast()
  const [prov, setProv] = useState('gmail')
  const [testing, setTesting] = useState(false)
  const [result, setResult] = useState(null)
  const s = status?.settings || {}
  const p = PROVIDERS.find((x) => x.id === prov)
  const text = envText(p, s.address)
  const test = async () => {
    setTesting(true)
    try { setResult(await mailApi.test()) } catch (e) { toast.error('Test failed', e.message) } finally { setTesting(false) }
  }
  const copy = () => navigator.clipboard?.writeText(text).then(() => toast.success('Copied', 'Paste it into your .env file')).catch(() => {})
  return (
    <div className="grid gap-5 xl:grid-cols-[1.1fr_1fr]">
      <Card className="p-6">
        <div className="flex items-start gap-4">
          <div className="rounded-xl bg-brand-50 p-3 text-brand-600"><MailWarning size={24} /></div>
          <div>
            <h2 className="text-base font-semibold text-slate-900">Connect the company mailbox</h2>
            <p className="mt-1 text-sm text-slate-500">Email settings live in a <b>.env</b> file on this computer — the password never leaves it. Fill it in once and the inbox appears here.</p>
          </div>
        </div>
        <ConnectForm status={status} onConnected={onRecheck} />
        <div className="mt-6 text-[12px] font-semibold tracking-wide text-slate-400 uppercase">Or edit the settings file by hand</div>
        <ol className="mt-3 space-y-4 text-sm text-slate-700">
          <li className="flex gap-3"><span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-900 text-[11px] font-semibold text-white">1</span>
            <div>Open the settings file in Notepad:
              <div className="mt-1.5 flex items-center gap-2 rounded-md bg-slate-900 px-3 py-2 font-mono text-[12px] break-all text-slate-100"><FileCog size={14} className="shrink-0 text-sky-300" />{s.env_file || 'navnidhi-dashboard\\.env'}</div>
              {!s.env_exists && <div className="mt-1 text-[12px] text-amber-700">The file does not exist yet — copy <b>.env.example</b> to <b>.env</b> (setup_windows.bat does this for you).</div>}
            </div>
          </li>
          <li className="flex gap-3"><span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-900 text-[11px] font-semibold text-white">2</span>
            <div>Fill in your address, password and mail server (example on the right), then save the file.
              {s.missing?.length > 0 && <div className="mt-1.5 text-[12px] text-slate-500">Still missing: {s.missing.map((m) => <code key={m} className="mr-1 rounded bg-slate-100 px-1 py-px text-[11px] text-slate-700">{m}</code>)}</div>}
            </div>
          </li>
          <li className="flex gap-3"><span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-900 text-[11px] font-semibold text-white">3</span>
            <div>No restart needed. Press <b>Check again</b>; when everything is filled in, use <b>Test connection</b>.</div>
          </li>
        </ol>
        <div className="mt-6 flex flex-wrap gap-2">
          <Button onClick={onRecheck}><RefreshCcw size={15} /> Check again</Button>
          <Button variant="secondary" onClick={test} disabled={testing || !s.configured}>{testing ? <Loader2 size={15} className="animate-spin" /> : <PlugZap size={15} />} Test connection</Button>
        </div>
        {result && <div className="mt-4"><TestResult result={result} /></div>}
      </Card>
      <Card className="p-6">
        <div className="text-sm font-semibold text-slate-900">Example settings</div>
        <div className="mt-3 flex flex-wrap gap-1.5">
          {PROVIDERS.map((x) => (
            <button key={x.id} onClick={() => setProv(x.id)} className={clsx('rounded-md px-2.5 py-1 text-[12px] font-medium ring-1 ring-inset', prov === x.id ? 'bg-brand-900 text-white ring-brand-900' : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50')}>{x.label}</button>
          ))}
        </div>
        <div className="relative mt-3">
          <pre className="overflow-x-auto rounded-lg bg-slate-900 p-4 font-mono text-[12px] leading-relaxed text-slate-100">{text}</pre>
          <button onClick={copy} className="absolute top-2 right-2 rounded-md bg-white/10 p-1.5 text-slate-200 hover:bg-white/20" title="Copy"><Copy size={14} /></button>
        </div>
        <p className="mt-3 text-[12.5px] text-slate-500">{p.note}</p>
        <p className="mt-3 text-[12.5px] text-slate-500">Microsoft 365 / Outlook.com mailboxes no longer accept passwords for IMAP. Forward company mail to a Gmail or Zoho mailbox to use it here.</p>
        <p className="mt-3 text-[12.5px] text-slate-500">Optional: <code className="rounded bg-slate-100 px-1 text-[11px]">MAIL_CUSTOMER_DOMAINS=NG:ngdomain.com; UB:ubstainless.com</code> files every mail from those domains under the right customer.</p>
      </Card>
    </div>
  )
}
