import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { lodhaApi } from './lodha'

/** Lodha stock: uploaded files, the chosen stock date and the chosen stock books (all / Lodha / LLP / PVT). */
const Ctx = createContext(null)
const BOOKS_KEY = 'nv.lodha.books'

export function LodhaProvider({ children }) {
  const [status, setStatus] = useState(null)
  const [error, setError] = useState(null)
  const [date, setDateState] = useState(null)          // null = newest
  const [books, setBooksState] = useState(() => { try { return sessionStorage.getItem(BOOKS_KEY) || 'all' } catch { return 'all' } })
  const [version, setVersion] = useState(0)

  const refresh = useCallback(() => lodhaApi.status()
    .then((s) => { setStatus(s); setError(null); setVersion((v) => v + 1); return s })
    .catch((e) => { setError(e.message); return null }), [])
  useEffect(() => { refresh() }, [refresh])

  const setBooks = useCallback((b) => { setBooksState(b); try { sessionStorage.setItem(BOOKS_KEY, b) } catch { /* blocked */ } }, [])
  const setDate = useCallback((d) => setDateState(d && status?.dates?.[0] === d ? null : d), [status])
  const effective = date || status?.dates?.[0] || null

  const value = useMemo(() => ({
    status, error, refresh, version, date: effective, isLatest: !date, setDate, books, setBooks,
    hasData: !!status?.dates?.length,
  }), [status, error, refresh, version, effective, date, setDate, books, setBooks])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const useLodha = () => useContext(Ctx)

/** Load something for the chosen date/books; re-loads when they change or after an upload. */
export function useLodhaData(fetcher, deps = []) {
  const { date, books, version, hasData } = useLodha()
  const [state, setState] = useState({ data: null, loading: true, error: null })
  const seq = useRef(0)
  useEffect(() => {
    if (!hasData) { setState({ data: null, loading: false, error: null }); return }
    const my = ++seq.current
    setState((s) => ({ ...s, loading: true, error: null }))
    fetcher(date, books)
      .then((data) => { if (my === seq.current) setState({ data, loading: false, error: null }) })
      .catch((e) => { if (my === seq.current) setState({ data: null, loading: false, error: e.message }) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [date, books, version, hasData, ...deps])
  return state
}
