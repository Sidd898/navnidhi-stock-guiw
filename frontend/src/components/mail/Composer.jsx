import clsx from 'clsx'
import { Archive, Check, Loader2, Maximize2, Minimize2, Minus, Paperclip, Send, Trash2, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { fileSize, mailApi } from '../../lib/mail'
import { notifyMailChanged } from '../../lib/useMail'
import { useToast } from '../Toast'
import { Button } from '../ui'
import { useTabActiveRef } from '../../lib/tabs'

const TITLES = { new: 'New message', reply: 'Reply', reply_all: 'Reply all', forward: 'Forward' }
const list = (v) => (Array.isArray(v) ? v.join(', ') : v || '')

/** Send after the "undo send" period (Gmail-style). Lives outside the window, which closes at once. */
function scheduleSend({ payload, files, seconds, toast, onUndo, onSent }) {
  let cancelled = false
  let tid = null
  const fire = async () => {
    if (tid) toast.dismiss(tid)
    if (cancelled) return
    try {
      const r = await mailApi.send(payload, files)
      toast.success('Message sent', r.archived ? 'The conversation was archived.' : r.saved_to_server ? 'A copy is in your Sent folder.' : `To ${payload.to || payload.cc || payload.bcc}`)
      notifyMailChanged()
      onSent?.(r)
    } catch (e) {
      toast.error('Message not sent', e.message, { action: { label: 'Open it again', onClick: onUndo } })
    }
  }
  if (!seconds) { fire(); return }
  tid = toast.info('Sending…', `You can undo for ${seconds} seconds.`, {
    duration: seconds * 1000,
    action: { label: 'Undo', onClick: () => { cancelled = true; onUndo() } },
  })
  setTimeout(fire, seconds * 1000)
}

/**
 * Compose / reply / forward window (bottom-right, like Gmail).
 * start: { mode, id? (message to reply to / forward), draft_id?, to?, cc?, subject?, body?, forward_attachments?, restore? }
 */
export default function Composer({ start, onClose, onSent, onReopen, prefs = {}, rights = {} }) {
  const toast = useToast()
  const [d, setD] = useState(null)
  const [files, setFiles] = useState([])
  const [showCc, setShowCc] = useState(false)
  const [size, setSize] = useState('normal') // normal | min | max
  const [draftId, setDraftId] = useState(start.draft_id || null)
  const [saved, setSaved] = useState(null) // null | 'saving' | 'saved'
  const fileRef = useRef(null)
  const bodyRef = useRef(null)
  const dirty = useRef(false)
  const maxMb = prefs.max_attachment_mb || 20

  useEffect(() => {
    let off = false
    const init = (x) => {
      if (off) return
      setD({ mode: x.mode || 'new', reply_to_id: x.reply_to_id || null, to: list(x.to ?? x.to_addrs), cc: list(x.cc ?? x.cc_addrs), bcc: list(x.bcc ?? x.bcc_addrs), subject: x.subject || '', body: x.body || '', fwd: x.fwd || (x.forward_attachments || []).filter((a) => typeof a === 'object') })
      setShowCc(!!((x.cc ?? x.cc_addrs) && list(x.cc ?? x.cc_addrs)) || !!list(x.bcc ?? x.bcc_addrs))
      if (x.files) setFiles(x.files)
      setTimeout(() => { if (bodyRef.current && x.mode && x.mode !== 'new') { bodyRef.current.focus(); bodyRef.current.setSelectionRange(0, 0); bodyRef.current.scrollTop = 0 } }, 60)
    }
    if (start.restore) init(start.restore)
    else if (start.draft_id) mailApi.draftGet(start.draft_id).then(init).catch((e) => { toast.error('Could not open the draft', e.message); onClose() })
    else if (start.id && start.mode !== 'new') mailApi.draft(start.id, start.mode).then(init).catch((e) => { toast.error('Could not prepare the message', e.message); onClose() })
    else init({ ...start, body: start.body ?? (prefs.signature ? `\n\n${prefs.signature}` : '') })
    return () => { off = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // autosave as a draft (kept in the app until sent or discarded)
  const save = useCallback(async (x) => {
    if (!x || !(x.to || x.subject || x.body.trim())) return null
    setSaved('saving')
    try {
      const r = await mailApi.draftSave({ mode: x.mode, reply_to_id: x.reply_to_id, to: x.to, cc: x.cc, bcc: x.bcc, subject: x.subject, body: x.body, forward_attachments: x.fwd.map((a) => a.id) }, draftId)
      setDraftId(r.id)
      setSaved('saved')
      dirty.current = false
      return r.id
    } catch { setSaved(null); return null }
  }, [draftId])
  useEffect(() => {
    if (!d || !dirty.current) return undefined
    const t = setTimeout(() => save(d), 2500)
    return () => clearTimeout(t)
  }, [d, save])

  const close = useCallback(async () => {
    if (d && dirty.current) {
      const id = await save(d)
      if (id) toast.info('Draft saved', 'Find it under Drafts.')
      notifyMailChanged()
    }
    onClose()
  }, [d, save, onClose, toast])

  const tabOn = useTabActiveRef()      // hidden app tab: ignore keys
  useEffect(() => {
    const k = (e) => { if (!tabOn.current) return; if (e.key === 'Escape' && size !== 'min') { e.stopPropagation(); close() } }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [close, size])

  const discard = async () => {
    if (draftId) { try { await mailApi.draftDelete(draftId) } catch { /* already gone */ } }
    dirty.current = false
    notifyMailChanged()
    toast.info('Draft discarded')
    onClose()
  }

  const send = (archive = false) => {
    if (!d.to.trim() && !d.cc.trim() && !d.bcc.trim()) { toast.error('Add a recipient', 'Type at least one email address in To.'); return }
    if (!d.subject.trim() && !window.confirm('Send this message without a subject?')) return
    const total = files.reduce((n, f) => n + f.size, 0)
    if (total > maxMb * 1024 * 1024) { toast.error('Attachments are too large', `Together they are ${fileSize(total)} — the limit is ${maxMb} MB.`); return }
    const payload = { mode: d.mode, reply_to_id: d.reply_to_id, to: d.to, cc: d.cc, bcc: d.bcc, subject: d.subject, body: d.body, forward_attachments: d.fwd.map((a) => a.id), draft_id: draftId, archive }
    const snapshot = { ...d, files, draftId }
    dirty.current = false
    onClose()
    scheduleSend({
      payload, files, toast, seconds: prefs.undo_send_seconds ?? 5,
      onUndo: () => onReopen?.({ mode: d.mode, draft_id: draftId, restore: snapshot }),
      onSent,
    })
  }

  const set = (k) => (e) => { dirty.current = true; setSaved(null); setD((x) => ({ ...x, [k]: e.target.value })) }
  const title = d?.subject?.trim() || TITLES[d?.mode || start.mode] || 'Message'
  const inputCls = 'w-full bg-transparent py-2 text-[13.5px] text-slate-900 outline-none placeholder:text-slate-400'
  const canArchive = prefs.send_and_archive && rights.archive && d && d.mode !== 'new' && d.mode !== 'forward' && d.reply_to_id

  return (
    <div className={clsx('fixed z-[70] flex flex-col overflow-hidden bg-white shadow-2xl ring-1 ring-slate-300/70',
      size === 'max' ? 'inset-4 rounded-xl sm:inset-10' : 'right-2 bottom-0 w-[calc(100vw-1rem)] rounded-t-xl sm:right-6 sm:w-[560px]',
      size === 'min' && 'h-auto')} data-testid="mail-compose">
      <div className="flex cursor-pointer items-center gap-2 bg-slate-800 px-3.5 py-2 text-white" onClick={() => size === 'min' && setSize('normal')}>
        <div className="min-w-0 flex-1 truncate text-[13px] font-medium">{title}</div>
        <button onClick={(e) => { e.stopPropagation(); setSize(size === 'min' ? 'normal' : 'min') }} className="rounded p-1 text-white/70 hover:bg-white/10 hover:text-white" title={size === 'min' ? 'Open' : 'Minimise'}><Minus size={15} /></button>
        <button onClick={(e) => { e.stopPropagation(); setSize(size === 'max' ? 'normal' : 'max') }} className="rounded p-1 text-white/70 hover:bg-white/10 hover:text-white max-sm:hidden" title={size === 'max' ? 'Exit full screen' : 'Full screen'}>{size === 'max' ? <Minimize2 size={14} /> : <Maximize2 size={14} />}</button>
        <button onClick={(e) => { e.stopPropagation(); close() }} className="rounded p-1 text-white/70 hover:bg-white/10 hover:text-white" title="Save & close (Esc)"><X size={15} /></button>
      </div>
      {size !== 'min' && (!d ? (
        <div className="flex items-center justify-center gap-2 py-20 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Preparing…</div>
      ) : (
        <div className={clsx('flex min-h-0 flex-col', size === 'max' ? 'flex-1' : 'max-h-[min(78vh,640px)]')}>
          <div className="flex items-center gap-2 border-b border-slate-100 px-4">
            <span className="w-12 shrink-0 text-[12.5px] text-slate-500">To</span>
            <input autoFocus={d.mode === 'new' || d.mode === 'forward'} value={d.to} onChange={set('to')} className={inputCls} placeholder="name@company.com, …" data-testid="compose-to" />
            {!showCc && <button onClick={() => setShowCc(true)} className="text-[12px] font-medium text-slate-500 hover:text-slate-800">Cc Bcc</button>}
          </div>
          {showCc && (
            <>
              <div className="flex items-center gap-2 border-b border-slate-100 px-4"><span className="w-12 shrink-0 text-[12.5px] text-slate-500">Cc</span><input value={d.cc} onChange={set('cc')} className={inputCls} /></div>
              <div className="flex items-center gap-2 border-b border-slate-100 px-4"><span className="w-12 shrink-0 text-[12.5px] text-slate-500">Bcc</span><input value={d.bcc} onChange={set('bcc')} className={inputCls} /></div>
            </>
          )}
          <div className="flex items-center gap-2 border-b border-slate-100 px-4"><input value={d.subject} onChange={set('subject')} className={clsx(inputCls, 'font-medium')} placeholder="Subject" data-testid="compose-subject" /></div>
          <textarea ref={bodyRef} value={d.body} onChange={set('body')} data-testid="compose-body"
            className={clsx('w-full flex-1 resize-none px-4 py-3 text-[13.5px] leading-relaxed text-slate-800 outline-none', size === 'max' ? 'min-h-0' : 'min-h-[240px]')} />
          {(d.fwd.length > 0 || files.length > 0) && (
            <div className="flex max-h-28 flex-wrap gap-1.5 overflow-y-auto border-t border-slate-100 px-4 py-2">
              {d.fwd.map((a) => (
                <span key={`f${a.id}`} className="inline-flex items-center gap-1.5 rounded-md bg-slate-100 py-1 pr-1 pl-2 text-[12px] text-slate-700">
                  <Paperclip size={12} /> {a.filename} {a.size ? <span className="text-slate-400">{fileSize(a.size)}</span> : null}
                  <button onClick={() => { dirty.current = true; setD((x) => ({ ...x, fwd: x.fwd.filter((y) => y.id !== a.id) })) }} className="rounded p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700"><X size={12} /></button>
                </span>
              ))}
              {files.map((f, i) => (
                <span key={`u${i}`} className="inline-flex items-center gap-1.5 rounded-md bg-brand-50 py-1 pr-1 pl-2 text-[12px] text-brand-800">
                  <Paperclip size={12} /> {f.name} <span className="text-brand-400">{fileSize(f.size)}</span>
                  <button onClick={() => setFiles((xs) => xs.filter((_, j) => j !== i))} className="rounded p-0.5 text-brand-400 hover:bg-brand-100 hover:text-brand-800"><X size={12} /></button>
                </span>
              ))}
            </div>
          )}
          <div className="flex items-center gap-1.5 border-t border-slate-100 px-3 py-2.5">
            <Button onClick={() => send(false)} className="rounded-full px-5" data-testid="compose-send"><Send size={14} /> Send</Button>
            {canArchive && <Button variant="secondary" onClick={() => send(true)} className="rounded-full" title="Send and archive the conversation"><Archive size={14} /> Send & archive</Button>}
            <button onClick={() => fileRef.current?.click()} className="rounded-full p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-800" title={`Attach files (up to ${maxMb} MB)`}><Paperclip size={17} /></button>
            <input ref={fileRef} type="file" multiple className="hidden" onChange={(e) => { setFiles((xs) => [...xs, ...Array.from(e.target.files || [])]); e.target.value = '' }} />
            <span className="ml-auto flex items-center gap-1 text-[11.5px] text-slate-400">
              {saved === 'saving' && <><Loader2 size={11} className="animate-spin" /> Saving…</>}
              {saved === 'saved' && <><Check size={12} /> Draft saved</>}
            </span>
            <button onClick={discard} className="rounded-full p-2 text-slate-500 hover:bg-slate-100 hover:text-red-600" title="Discard draft" data-testid="compose-discard"><Trash2 size={16} /></button>
          </div>
        </div>
      ))}
    </div>
  )
}
