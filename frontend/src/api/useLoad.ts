// Load data when a page or card opens, and again whenever `deps` change, without setting state
// synchronously inside an effect: state is set only once a request settles, and the answer to a
// request that a newer one replaced (or that outlived its component) is ignored. While the answer
// for new `deps` is on its way, `data` is null again (loading), never the previous one's.
// `reload` fetches again for the same deps, after an action; `setData` lets a page update what it
// shows from an action's response.
import { useCallback, useEffect, useRef, useState } from 'react'
import type { DependencyList } from 'react'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

export interface Loaded<T> {
  data: T | null
  setData: (data: T | null | ((prev: T | null) => T | null)) => void
  error: string
  setError: (error: string) => void
  reload: () => Promise<void>
}

interface State<T> { key: string, data: T | null, error: string }

// deps as one string: values by value, functions and objects by identity (as React compares deps).
const identities = new WeakMap<object, number>()
let lastIdentity = 0
function depKey(dep: unknown): string {
  if ((typeof dep !== 'object' || dep === null) && typeof dep !== 'function') return JSON.stringify(dep) ?? 'undefined'
  let id = identities.get(dep as object)
  if (id === undefined) identities.set(dep as object, (id = ++lastIdentity))
  return `#${id}`
}

export function useLoad<T>(fetcher: () => Promise<T>, deps: DependencyList, fallback = 'Could not load'): Loaded<T> {
  const key = deps.map(depKey).join(',')
  const [state, setState] = useState<State<T>>({ key, data: null, error: '' })
  const latest = useRef(fetcher)
  const request = useRef(0)

  useEffect(() => {
    latest.current = fetcher
  })

  const settle = useCallback((id: number, forKey: string, promise: Promise<T>) => promise.then(
    (data) => { if (id === request.current) setState({ key: forKey, data, error: '' }) },
    (e) => {
      if (id === request.current) {
        setState((s) => ({ key: forKey, data: s.key === forKey ? s.data : null, error: message(e, fallback) }))
      }
    },
  ), [fallback])

  useEffect(() => {
    const id = ++request.current
    void settle(id, key, fetcher())
    return () => { request.current += 1 }  // left or replaced: this request's answer is ignored
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the caller's deps decide when to fetch
  }, [key])

  const reload = useCallback(() => settle(++request.current, key, latest.current()), [settle, key])
  const setData = useCallback((data: T | null | ((prev: T | null) => T | null)) => setState((s) => {
    const prev = s.key === key ? s.data : null
    return { key, error: s.key === key ? s.error : '', data: typeof data === 'function' ? (data as (p: T | null) => T | null)(prev) : data }
  }), [key])
  const setError = useCallback((error: string) => setState((s) => ({ key, data: s.key === key ? s.data : null, error })), [key])

  const current = state.key === key ? state : { data: null, error: '' }
  return { data: current.data, setData, error: current.error, setError, reload }
}
