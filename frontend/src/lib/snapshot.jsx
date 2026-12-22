import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api } from './api'

const Ctx = createContext(null)

export function SnapshotProvider({ children }) {
  const [snapshots, setSnapshots] = useState([])
  const [date, setDateState] = useState(() => { try { return localStorage.getItem('nv.date') || null } catch { return null } })
  const [loading, setLoading] = useState(true)
  const [version, setVersion] = useState(0)

  const refresh = useCallback(async (preferDate) => {
    setLoading(true)
    try {
      const list = await api.snapshots()
      setSnapshots(list)
      setDateState((cur) => {
        const want = preferDate || cur
        const next = list.find((s) => s.date === want) ? want : list[0]?.date || null
        if (next) { try { localStorage.setItem('nv.date', next) } catch { /* storage blocked */ } }
        return next
      })
      setVersion((v) => v + 1)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])

  const setDate = (d) => {
    try { localStorage.setItem('nv.date', d) } catch { /* storage blocked */ }
    setDateState(d)
  }

  return (
    <Ctx.Provider value={{ snapshots, date, setDate, refresh, loading, version }}>{children}</Ctx.Provider>
  )
}

export const useSnapshot = () => useContext(Ctx)

/** Fetch helper bound to the selected snapshot. */
export function useSnapshotData(fetcher, deps = []) {
  const { date, version } = useSnapshot()
  const [state, setState] = useState({ data: null, error: null, loading: true })
  useEffect(() => {
    if (!date) {
      setState({ data: null, error: null, loading: false })
      return
    }
    let alive = true
    setState((s) => ({ ...s, loading: true, error: null }))
    fetcher(date)
      .then((data) => alive && setState({ data, error: null, loading: false }))
      .catch((error) => alive && setState({ data: null, error, loading: false }))
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [date, version, ...deps])
  return state
}
