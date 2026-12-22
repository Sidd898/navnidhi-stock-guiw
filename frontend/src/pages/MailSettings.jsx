import clsx from 'clsx'
import { ArrowLeft, Brain, Check, Inbox, KeyRound, LayoutList, Loader2, PenLine, RotateCcw, Shield, Trash2 } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import MailSetup from '../components/mail/MailSetup'
import { ConnectionPanel } from '../components/mail/shared'
import { useToast } from '../components/Toast'
import { Button, Card, PageHeader, Spinner } from '../components/ui'
import { mailApi } from '../lib/mail'
import { notifyMailChanged, useMailStatus } from '../lib/useMail'

const TAB_ICON = { account: KeyRound, sync: Inbox, display: LayoutList, actions: Trash2, compose: PenLine, access: Shield, brain: Brain }
const VALUE_TEXT = {
  comfortable: 'Comfortable', compact: 'Compact', right: 'Right of the list', none: 'No split (open full width)',
  immediately: 'Immediately', after_3s: 'After 3 seconds', manual: 'Only when I mark it',
  always: 'Always show', ask: 'Ask before showing', trash: 'Move to Trash', forever: 'Delete forever',
  next: 'Next (newer) conversation', previous: 'Previous (older) conversation', list: 'Back to the list',
  reply: 'Reply', reply_all: 'Reply all', admin: 'Admins only', everyone: 'Everyone', off: 'Nobody (switched off)',
}
const HELP = {
  sync_minutes: 'How often the app checks the mailbox in the background. Gmail-style “Refresh” is always available.',
  sync_days: 'Used for the first download and for new folders/labels.',
  sync_spam_trash: 'Show Spam and Trash in the app (Gmail keeps them for 30 days).',
  page_size: 'Gmail’s “Maximum page size”.',
  conversation_view: 'Group an email with its replies, like Gmail.',
  reading_pane: 'Open emails next to the list, or in place of the list.',
  external_images: 'Pictures loaded from the internet can tell the sender you opened the email.',
  keyboard_shortcuts: 'c compose · / search · j/k move · e archive · # delete · s star · r reply …',
  delete_action: 'What the Delete button does. Trash can be restored; delete forever cannot.',
  auto_advance: 'Where to go after you archive or delete the open email.',
  undo_send_seconds: 'Wait this long before sending, so a mistake can be undone.',
  send_and_archive: 'Adds a button to send a reply and archive the conversation in one click.',
  max_attachment_mb: 'Gmail accepts up to 25 MB per email.',
  from_name: 'Shown to people who receive your emails. Empty = the address only.',
  signature: 'Added at the end of new emails, replies and forwards.',
  access: 'Admins always have Email. “Everyone” lets signed-in users open it too, with the rights below.',
  auto_sort: 'File every new email under a customer and a type (work order, billing, dispatch, stock).',
  extract_data: 'Find work order, invoice, vehicle, LR, coil numbers, amounts and weights in each email and its files.',
  ai_summary: 'Adds “Summarise with AI” to emails — uses the AI brain set up under AI brain (costs AI credits).',
  smart_labels: 'Shows Work orders, Billing, Dispatch and Stock folders in the sidebar.',
}

function Toggle({ on, onChange, testid }) {
  return (
    <button role="switch" aria-checked={on} onClick={() => onChange(!on)} data-testid={testid}
      className={clsx('relative h-6 w-11 shrink-0 rounded-full transition-colors', on ? 'bg-brand-600' : 'bg-slate-300')}>
      <span className={clsx('absolute top-0.5 left-0 h-5 w-5 rounded-full bg-white shadow transition-transform', on ? 'translate-x-[22px]' : 'translate-x-0.5')} />
    </button>
  )
}

function Field({ item, value, onChange }) {
  const k = item.key
  const label = (v) => VALUE_TEXT[v] || (k === 'sync_minutes' ? (v === 0 ? 'Manual only' : `${v} min`) : k === 'undo_send_seconds' ? (v === 0 ? 'Off' : `${v} seconds`) : String(v))
  const inputCls = 'h-9 rounded-lg bg-white px-3 text-[13px] text-slate-800 ring-1 ring-slate-200 outline-none ring-inset focus:ring-2 focus:ring-brand-500'
  let control
  if (item.kind === 'bool') control = <Toggle on={!!value} onChange={onChange} testid={`pref-${k}`} />
  else if (item.kind === 'role' || (item.kind === 'choice' && item.choices.length <= 3)) {
    control = (
      <div className="inline-flex flex-wrap rounded-lg bg-slate-100 p-0.5" data-testid={`pref-${k}`}>
        {item.choices.map((c) => (
          <button key={c} onClick={() => onChange(c)} className={clsx('rounded-md px-3 py-1.5 text-[12.5px] font-medium transition', value === c ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-800')}>{label(c)}</button>
        ))}
      </div>
    )
  } else if (item.choices) {
    control = (
      <select value={value} onChange={(e) => onChange(item.kind === 'int' ? Number(e.target.value) : e.target.value)} className={inputCls} data-testid={`pref-${k}`}>
        {item.choices.map((c) => <option key={c} value={c}>{label(c)}</option>)}
      </select>
    )
  } else if (item.kind === 'int') {
    control = <input type="number" min={item.min} max={item.max} value={value} onChange={(e) => onChange(e.target.value === '' ? '' : Number(e.target.value))} className={clsx(inputCls, 'w-32')} data-testid={`pref-${k}`} />
  } else if (k === 'signature') {
    control = <textarea value={value} onChange={(e) => onChange(e.target.value)} rows={4} maxLength={item.max_length} placeholder={'Regards,\nNavnidhi Steels LLP'} className="w-full max-w-lg rounded-lg bg-white px-3 py-2 font-mono text-[13px] text-slate-800 ring-1 ring-slate-200 outline-none ring-inset focus:ring-2 focus:ring-brand-500" data-testid={`pref-${k}`} />
  } else {
    control = <input value={value} onChange={(e) => onChange(e.target.value)} maxLength={item.max_length} className={clsx(inputCls, 'w-full max-w-sm')} data-testid={`pref-${k}`} />
  }
  return (
    <div className="grid gap-x-8 gap-y-2 border-b border-slate-100 py-4 last:border-0 md:grid-cols-[280px_1fr]">
      <div>
        <div className="text-[13.5px] font-medium text-slate-800">{item.label}</div>
        {HELP[k] && <div className="mt-0.5 text-[12px] leading-snug text-slate-500">{HELP[k]}</div>}
      </div>
      <div className="flex min-w-0 flex-col items-start justify-center gap-1">
        {control}
        <code className="text-[10.5px] text-slate-300" title="Name in the .env file">{item.env}</code>
      </div>
    </div>
  )
}

export default function MailSettings() {
  const toast = useToast()
  const mail = useMailStatus(60000)
  const [sp, setSp] = useSearchParams()
  const [data, setData] = useState(null)
  const [draft, setDraft] = useState({})
  const [saving, setSaving] = useState(false)
  const [err, setErr] = useState(null)
  useEffect(() => { mailApi.prefs().then((r) => { setData(r); setDraft(r.prefs) }).catch((e) => setErr(e.message)) }, [])
  const groups = data?.schema.groups || []
  const tab = sp.get('tab') || 'account'
  const setTab = (t) => setSp((p) => { const n = new URLSearchParams(p); n.set('tab', t); return n }, { replace: true })
  const changed = useMemo(() => (data ? Object.keys(draft).filter((k) => String(draft[k]) !== String(data.prefs[k])) : []), [draft, data])

  if (err) return <Card className="mt-6 p-6 text-sm text-red-600">{err}</Card>
  if (!data || !mail.status) return <Spinner />
  const items = data.schema.items
  const save = async () => {
    setSaving(true)
    try {
      const body = Object.fromEntries(changed.map((k) => [k, draft[k]]))
      const r = await mailApi.savePrefs(body)
      setData((d) => ({ ...d, prefs: r.prefs }))
      setDraft(r.prefs)
      notifyMailChanged()
      toast.success('Settings saved', `${Object.keys(r.changed).length} setting(s) changed`)
    } catch (e) { toast.error('Could not save', e.message) } finally { setSaving(false) }
  }
  const group = groups.find((g) => g.id === tab)
  const st = mail.status

  return (
    <div className="pb-20">
      <PageHeader eyebrow="Email" title="Settings"
        subtitle="Choose how the company mailbox works for everyone — saved in the .env file on this computer."
        actions={<Button variant="secondary" as={Link} to="/mail"><ArrowLeft size={15} /> Back to Email</Button>} />
      <div className="no-scrollbar flex gap-1 overflow-x-auto border-b border-slate-200" data-testid="mail-settings-tabs">
        {[{ id: 'account', label: 'Account' }, ...groups].map((g) => {
          const Icon = TAB_ICON[g.id] || Inbox
          const dirty = g.keys?.some((k) => changed.includes(k))
          return (
            <button key={g.id} onClick={() => setTab(g.id)} data-testid={`mail-settings-tab-${g.id}`}
              className={clsx('-mb-px flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-sm font-medium whitespace-nowrap transition', tab === g.id ? 'border-brand-600 text-brand-700' : 'border-transparent text-slate-500 hover:text-slate-800')}>
              <Icon size={15} /> {g.label}{dirty && <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />}
            </button>
          )
        })}
      </div>
      <div className="mt-5">
        {tab === 'account' && (st.settings?.configured
          ? <ConnectionPanel status={st} onResorted={(c) => { if (c) mail.refresh() }} />
          : <MailSetup status={st} onRecheck={mail.refresh} />)}
        {group && (
          <Card className="px-6 py-2">
            {group.keys.map((k) => items[k] && <Field key={k} item={items[k]} value={draft[k] ?? ''} onChange={(v) => setDraft((d) => ({ ...d, [k]: v }))} />)}
          </Card>
        )}
        {tab === 'access' && (
          <p className="mt-3 text-[12px] text-slate-500">Connecting the mailbox, these settings and “Re-sort” are always admin-only. Every action is recorded in History.</p>
        )}
      </div>
      {changed.length > 0 && (
        <div className="fixed right-0 bottom-0 left-0 z-40 border-t border-slate-200 bg-white/95 px-6 py-3 shadow-[0_-4px_12px_rgba(0,0,0,0.06)] backdrop-blur lg:left-64" data-testid="mail-settings-savebar">
          <div className="mx-auto flex max-w-[1440px] items-center gap-3">
            <span className="text-[13px] text-slate-600">{changed.length} unsaved change{changed.length > 1 ? 's' : ''}</span>
            <Button variant="ghost" className="ml-auto" onClick={() => setDraft(data.prefs)}><RotateCcw size={15} /> Cancel</Button>
            <Button onClick={save} disabled={saving} data-testid="mail-settings-save">{saving ? <Loader2 size={15} className="animate-spin" /> : <Check size={15} />} Save changes</Button>
          </div>
        </div>
      )}
    </div>
  )
}
