import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError } from '../api/client'

interface PollingState<T> {
  data: T | null
  error: ApiError | Error | null
  loading: boolean
  refresh: () => void
}

interface Snapshot<T> {
  key: string
  data: T | null
  error: Error | null
}

/**
 * Runs `fetcher` immediately and then every `intervalMs` (0 = once). Aborts in-flight
 * requests on unmount or when `deps` change. Pass `enabled=false` to pause.
 * Results are tagged with the deps they were fetched for, so stale data from a previous
 * customer/tab is never shown while the new request is loading.
 */
export function usePolling<T>(
  fetcher: (signal: AbortSignal) => Promise<T>,
  intervalMs: number,
  deps: readonly unknown[],
  enabled = true,
): PollingState<T> {
  const key = JSON.stringify(deps)
  const [snap, setSnap] = useState<Snapshot<T> | null>(null)
  const [tick, setTick] = useState(0)
  const fetcherRef = useRef(fetcher)
  useEffect(() => {
    fetcherRef.current = fetcher
  })

  useEffect(() => {
    if (!enabled) return
    const ctrl = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    const run = async () => {
      let next: Snapshot<T>
      try {
        next = { key, data: await fetcherRef.current(ctrl.signal), error: null }
      } catch (e) {
        next = { key, data: null, error: e instanceof Error ? e : new Error('Unknown error') }
      }
      if (ctrl.signal.aborted) return
      // Keep the last good data on a transient poll failure for the same deps.
      setSnap((prev) => (next.error && prev?.key === key ? { ...prev, error: next.error } : next))
      if (intervalMs > 0) timer = setTimeout(run, intervalMs)
    }
    void run()
    return () => {
      ctrl.abort()
      if (timer) clearTimeout(timer)
    }
  }, [enabled, intervalMs, tick, key])

  const refresh = useCallback(() => setTick((t) => t + 1), [])
  const current = snap?.key === key ? snap : null
  return {
    data: current?.data ?? null,
    error: current?.error ?? null,
    loading: enabled && current === null,
    refresh,
  }
}
