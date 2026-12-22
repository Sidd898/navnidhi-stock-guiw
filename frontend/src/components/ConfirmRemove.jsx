import { Loader2, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Modal } from './rm/fields'
import { Button } from './ui'

/** "Remove this upload?" — a small confirm pop-up for deleting an uploaded file (billing details, invoice PDFs). */
export default function ConfirmRemove({ open, title, message, items = [], confirmLabel = 'Remove', onConfirm, onClose }) {
  const [busy, setBusy] = useState(false)
  const go = async () => {
    setBusy(true)
    try { await onConfirm() } finally { setBusy(false) }
  }
  return (
    <Modal open={open} onClose={() => !busy && onClose()} icon={Trash2} tone="red" title={title}
      footer={<>
        <div className="flex-1" />
        <Button variant="secondary" size="sm" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button variant="destructive" size="sm" onClick={go} disabled={busy} data-testid="confirm-remove">
          {busy ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />} {confirmLabel}
        </Button>
      </>}>
      <div className="space-y-2 text-[13px] text-slate-600">
        {message && <p>{message}</p>}
        {items.length > 0 && (
          <ul className="max-h-40 space-y-1 overflow-auto rounded-lg bg-slate-50 p-2 text-[12px] text-slate-700">
            {items.map((x) => <li key={x} className="truncate font-mono">{x}</li>)}
          </ul>
        )}
        <p className="text-[12px] text-slate-500">Dispatches already posted, the FG sheets and the stock are not changed.</p>
      </div>
    </Modal>
  )
}
