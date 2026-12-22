import clsx from 'clsx'
import { CalendarCheck2, Copy, Download, FolderClock, LogOut, Sunrise, Trash2, Users } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Modal } from '../components/rm/fields'
import { useToast } from '../components/Toast'
import { Badge, Button, Card, EmptyState, PageHeader, Segmented, Spinner } from '../components/ui'
import { useAuth } from '../lib/auth'
import { sessionApi, sessionDay, sessionWeekday, statsLine, useWorkSession } from '../lib/worksession'

const ORIGIN = { fresh: 'Started fresh', copy: 'Copied', import: 'Imported' }
const STATUS_TONE = { open: 'open', closed: 'closed', archived: 'expected', discarded: 'expected' }
const hhmm = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—')

export default function Sessions() {
  const { user, can } = useAuth()
  const { session: current, copyFrom, startFresh, openEndDay, busy } = useWorkSession()
  const toast = useToast()
  const [scope, setScope] = useState('mine')
  const [res, setRes] = useState(null)
  const [ask, setAsk] = useState(null)
  const everyone = scope === 'all'

  const load = useCallback(() => {
    setRes(null)
    sessionApi.list(everyone).then(setRes).catch((e) => toast.error('Sessions unavailable', e.message))
  }, [everyone, toast])
  useEffect(() => { load() }, [load])

  const copyable = new Set((current?.copy_sources || []).map((s) => s.id))
  const run = async () => {
    const a = ask
    setAsk(null)
    try {
      if (a.kind === 'copy') {
        const s = await copyFrom(a.s.id)
        toast.success('Session copied into today', statsLine(s.stats))
      } else if (a.kind === 'fresh') {
        await startFresh()
        toast.success('Fresh session started', 'Upload today’s files to begin.')
      } else if (a.kind === 'delete') {
        await sessionApi.remove(a.s.id)
        toast.success('Session deleted', `${a.s.username} · ${sessionDay(a.s.day)}`)
        load()
      }
    } catch (e) { toast.error('Not done', e.message) }
  }

  return (
    <div>
      <PageHeader eyebrow="Tools" title="Work Sessions"
        subtitle={`Each login day is a private session with its own files, entries and edits. Sessions are kept for ${res?.keep_days ?? current?.keep_days ?? 30} days.`}
        actions={<>
          {can('sessions.all') && <Segmented value={scope} onChange={setScope} options={[{ id: 'mine', label: 'My sessions' }, { id: 'all', label: 'All users' }]} />}
          <Button variant="secondary" onClick={() => setAsk({ kind: 'fresh' })}><Sunrise size={15} /> New session</Button>
          <Button onClick={openEndDay}><LogOut size={15} /> End day</Button>
        </>} />

      {current && (
        <Card className="mb-5 overflow-hidden">
          <div className="flex flex-wrap items-center gap-4 bg-gradient-to-r from-brand-900 to-brand-700 px-5 py-4 text-white">
            <div className="rounded-xl bg-white/10 p-2.5"><CalendarCheck2 size={22} /></div>
            <div className="min-w-0 flex-1">
              <div className="text-[11px] font-semibold tracking-wider text-brand-100/80 uppercase">Current session {current.is_today ? '· today' : '· earlier day'}</div>
              <div className="text-lg font-semibold">{sessionWeekday(current.day)}, {sessionDay(current.day)}</div>
              <div className="text-xs text-brand-100/80">{current.note || ORIGIN[current.origin]} · {statsLine(current.stats)}</div>
            </div>
            <Button as="a" variant="inverse" href={sessionApi.zipUrl()}><Download size={15} /> Download all files</Button>
          </div>
        </Card>
      )}

      {!res ? <Spinner /> : !res.sessions.length ? <EmptyState icon={FolderClock} title="No sessions yet" /> : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-2.5">Day</th>
                  {everyone && <th className="px-4 py-2.5">User</th>}
                  <th className="px-4 py-2.5">Started</th>
                  <th className="px-4 py-2.5">Work done</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {res.sessions.map((s) => {
                  const isCur = s.id === res.current
                  const gone = s.status === 'archived' || s.status === 'discarded'
                  return (
                    <tr key={s.id} className={clsx(isCur && 'bg-brand-50/40')}>
                      <td className="px-4 py-3">
                        <div className="font-medium text-slate-900">{sessionDay(s.day)}</div>
                        <div className="text-[11px] text-slate-500">{sessionWeekday(s.day)}</div>
                      </td>
                      {everyone && <td className="px-4 py-3"><div className="flex items-center gap-1.5 text-slate-700"><Users size={13} className="text-slate-400" />{s.full_name || s.username}</div></td>}
                      <td className="px-4 py-3 text-slate-600">
                        <div>{hhmm(s.created_at)}</div>
                        <div className="text-[11px] text-slate-400">{s.origin === 'copy' ? (s.note || 'Copied') : ORIGIN[s.origin]}</div>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-600">{statsLine(s.stats)}</td>
                      <td className="px-4 py-3">
                        <Badge tone={STATUS_TONE[s.status]}>{isCur ? 'current' : s.status}</Badge>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                          {!gone && s.stats?.files > 0 && (
                            <Button size="sm" variant="ghost" as="a" href={isCur ? sessionApi.zipUrl() : sessionApi.sessionZipUrl(s.id)} title="Download the workbooks of this session"><Download size={14} /> <span className="max-md:hidden">Files</span></Button>
                          )}
                          {!isCur && copyable.has(s.id) && (
                            <Button size="sm" variant="ghost" onClick={() => setAsk({ kind: 'copy', s })} disabled={busy}><Copy size={14} /> <span className="max-md:hidden">Copy to today</span></Button>
                          )}
                          {can('sessions.all') && !isCur && s.status !== 'open' && (
                            <Button size="sm" variant="danger" onClick={() => setAsk({ kind: 'delete', s })} title="Delete this session"><Trash2 size={14} /></Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <Modal open={!!ask} onClose={() => setAsk(null)} tone={ask?.kind === 'delete' ? 'red' : 'brand'}
        icon={ask?.kind === 'delete' ? Trash2 : ask?.kind === 'copy' ? Copy : Sunrise}
        title={ask?.kind === 'copy' ? 'Copy this session into today?' : ask?.kind === 'fresh' ? 'Start a fresh session?' : 'Delete this session?'}
        footer={<>
          <Button variant="ghost" onClick={() => setAsk(null)}>Cancel</Button>
          <Button onClick={run} variant={ask?.kind === 'delete' ? 'destructive' : 'primary'}>{ask?.kind === 'copy' ? 'Copy & start' : ask?.kind === 'fresh' ? 'Start fresh' : 'Delete'}</Button>
        </>}>
        {ask?.kind === 'copy' && <p className="text-sm text-slate-600">Today’s session will continue from <b>{sessionDay(ask.s.day)}</b>{ask.s.user_id !== user.id ? ` of ${ask.s.full_name || ask.s.username}` : ''}: {statsLine(ask.s.stats)}. {current?.stats?.changes || current?.stats?.files ? 'Your current session is closed and stays available here.' : ''}</p>}
        {ask?.kind === 'fresh' && <p className="text-sm text-slate-600">An empty session begins. The current session is closed{current?.stats?.files ? ' — download its files first if you need them' : ''}; you can copy it back later.</p>}
        {ask?.kind === 'delete' && <p className="text-sm text-slate-600">The files and entries of <b>{ask.s.username}</b>’s session of <b>{sessionDay(ask.s.day)}</b> are removed permanently.</p>}
      </Modal>
    </div>
  )
}
