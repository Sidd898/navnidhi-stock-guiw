import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Md, MdSeg, parseMd } from './Blocks'

const reduceMotion = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

const TICK_MS = 34          // reveal cadence
const TARGET_TICKS = 55     // long answers reveal in bigger chunks, so the full text lands in about 2 s

/** Break light-markdown text into word tokens (trailing whitespace kept), remembering the segment each came from. */
export function tokenize(text) {
  const out = []
  parseMd(text).forEach((seg, si) => {
    for (const w of seg.text.match(/\S+\s*|\s+/g) || []) out.push({ si, seg, text: w })
  })
  return out
}

/**
 * Gemini-style progressive reveal. Returns how many tokens are visible and whether the stream has finished.
 * When `enabled` is false (old message, reduced motion) everything is visible immediately.
 */
export function useTypewriter(text, enabled, onTick) {
  const tokens = useMemo(() => tokenize(text || ''), [text])
  const [n, setN] = useState(() => (enabled && !reduceMotion() ? 0 : tokens.length))
  const done = n >= tokens.length
  const tickRef = useRef(onTick)
  tickRef.current = onTick

  useEffect(() => {
    if (done) return undefined
    const step = Math.max(1, Math.ceil(tokens.length / TARGET_TICKS))
    const id = setInterval(() => setN((v) => Math.min(tokens.length, v + step)), TICK_MS)
    return () => clearInterval(id)
  }, [done, tokens.length])

  useEffect(() => { if (n > 0) tickRef.current?.() }, [n])

  const skip = useCallback(() => setN(tokens.length), [tokens.length])
  return { tokens, n, done, skip }
}

/** Renders the partially revealed text: each new word fades and un-blurs in, and a soft caret trails the stream. */
export function StreamText({ text, tokens, n, done }) {
  if (done) return <Md text={text} />
  const groups = []
  for (let i = 0; i < n; i++) {
    const t = tokens[i]
    let g = groups[groups.length - 1]
    if (!g || g.si !== t.si) groups.push((g = { si: t.si, seg: t.seg, items: [] }))
    g.items.push(<span key={i} className="stream-word">{t.text}</span>)
  }
  return (
    <span>
      {groups.map((g) => <MdSeg key={g.si} seg={g.seg}>{g.items}</MdSeg>)}
      <span className="stream-caret" aria-hidden="true" />
    </span>
  )
}

/** Wrapper that staggers its direct children in (used for answer cards/tables after the text has streamed). */
export function Reveal({ show, animate, children, className = '' }) {
  if (!show) return null
  return <div className={`${animate ? 'stream-reveal' : ''} ${className}`}>{children}</div>
}
