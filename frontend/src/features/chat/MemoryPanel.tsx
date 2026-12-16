import { supportApi } from '../../api/support'
import { outcomeTone } from '../../components/tone'
import { Badge, ErrorBanner, Spinner } from '../../components/ui'
import { usePolling } from '../../hooks/usePolling'
import { formatDateTime, formatMoney, titleCase } from '../../lib/format'

/** Shows the long-term memory the agent draws on: profile, orders and past interactions. */
export function MemoryPanel({ customerId, version }: { customerId: string; version: number }) {
  const { data, error, loading, refresh } = usePolling((s) => supportApi.memory(customerId, s), 0, [customerId, version])

  return (
    <aside className="card memory" aria-label="Customer memory">
      <h3>Customer memory</h3>
      {loading && !data && <Spinner />}
      {error && <ErrorBanner message={error.message} onRetry={refresh} />}
      {data && (
        <>
          <div className="profile">
            <strong>{data.customer.name}</strong>
            <Badge tone={data.customer.tier === 'gold' ? 'warning' : 'neutral'}>{titleCase(data.customer.tier)}</Badge>
          </div>
          <p className="muted">Refunds in last 90 days: <strong>{data.refunds_last_90d}</strong>{data.refunds_last_90d >= 3 && ' (flagged)'}</p>

          <h4>Orders</h4>
          <ul className="list">
            {data.orders.map((o) => (
              <li key={o.id}>
                <span><strong>{o.id}</strong> {o.item}</span>
                <span className="muted">{formatMoney(o.amount)} · {titleCase(o.status)}</span>
              </li>
            ))}
          </ul>

          <h4>Past interactions</h4>
          {data.history.length === 0 ? (
            <p className="muted">No interactions yet.</p>
          ) : (
            <ul className="list">
              {data.history.slice(0, 8).map((h, i) => (
                <li key={`${h.created_at}-${i}`}>
                  <span>{titleCase(h.intent)}{h.order_id && ` · ${h.order_id}`}</span>
                  <span className="muted">{formatDateTime(h.created_at)} <Badge tone={outcomeTone(h.outcome)}>{titleCase(h.outcome || 'n/a')}</Badge></span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </aside>
  )
}
