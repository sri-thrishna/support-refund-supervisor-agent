import { supportApi } from '../api/support'
import { usePolling } from '../hooks/usePolling'

export function StatusPill() {
  const { data, error } = usePolling((s) => supportApi.health(s), 30_000, [])
  if (error) return <span className="pill pill-down" title={error.message}>API offline</span>
  if (!data) return <span className="pill">Connecting…</span>
  const live = data.llm === 'domo-ai'
  return (
    <span className="pill pill-up" title={live ? `Model: ${data.model}` : 'No LLM credentials: keyword heuristics'}>
      {live ? 'Domo AI' : 'Offline mode'}
    </span>
  )
}
