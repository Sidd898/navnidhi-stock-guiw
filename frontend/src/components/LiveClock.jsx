import clsx from 'clsx'
import { useEffect, useState } from 'react'

/** Running clock (local time of the browser), ticking on the second. */
export default function LiveClock({ className, seconds = true, showDate = false }) {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    let t
    const tick = () => {
      setNow(new Date())
      t = setTimeout(tick, 1000 - (Date.now() % 1000) + 5)
    }
    t = setTimeout(tick, 1000 - (Date.now() % 1000) + 5)
    return () => clearTimeout(t)
  }, [])
  const time = now.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', ...(seconds ? { second: '2-digit' } : {}), hour12: true })
  const day = now.toLocaleDateString('en-GB', { weekday: 'short', day: '2-digit', month: 'short' })
  return (
    <time dateTime={now.toISOString()} className={clsx('tabular-nums', className)} title={now.toLocaleString('en-GB', { dateStyle: 'full', timeStyle: 'medium' })}>
      {showDate && <span className="mr-1.5 font-normal opacity-70">{day}</span>}
      {time.toUpperCase()}
    </time>
  )
}
