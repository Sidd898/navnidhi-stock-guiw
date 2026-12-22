import { Badge } from './ui'

/** Status chip for a coil search result / coil detail. */
export function CoilStatus({ r }) {
  if (r.kind === 'processing') return <Badge tone="warning">Processing only</Badge>
  if (r.kind === 'fg') return <Badge tone="warning">FG sheet only</Badge>
  const sev = r.severity
  return (
    <span className="inline-flex items-center gap-1">
      {sev === 'critical' && <span className="h-1.5 w-1.5 rounded-full bg-red-500" title="Has critical exceptions" />}
      {r.status === 'OPEN' ? <Badge tone="open" dot>Open</Badge> : <Badge tone="closed">Closed</Badge>}
    </span>
  )
}

export const KIND_LABEL = { coil: 'Customer coil', processing: 'Processing only', fg: 'FG sheet only' }
