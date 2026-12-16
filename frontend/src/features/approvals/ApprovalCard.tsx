import { useState } from 'react'

import { ApiError } from '../../api/client'
import { supportApi } from '../../api/support'
import type { ApprovalRecord } from '../../api/types'
import { outcomeTone } from '../../components/tone'
import { Badge, ErrorBanner, Spinner } from '../../components/ui'
import { usePolling } from '../../hooks/usePolling'
import { flagLabel, formatDateTime, formatMoney, parseFlags, titleCase } from '../../lib/format'

interface Props {
  approval: ApprovalRecord
  token: string
  managerName: string
  onManagerName: (n: string) => void
  onChanged: () => void
  onUnauthorized: () => void
}

function CustomerContext({ customerId }: { customerId: string }) {
  const { data, error, loading } = usePolling((s) => supportApi.memory(customerId, s), 0, [customerId])
  if (loading) return <Spinner />
  if (error || !data) return <p className="muted">Could not load customer history.</p>
  return (
    <div className="context">
      <p><strong>{data.customer.name}</strong> · {titleCase(data.customer.tier)} · {data.refunds_last_90d} refund(s) in last 90 days</p>
      <ul className="list">
        {data.history.slice(0, 5).map((h, i) => (
          <li key={`${h.created_at}-${i}`}>
            <span>{titleCase(h.intent)}{h.order_id && ` · ${h.order_id}`}: {h.summary}</span>
            <Badge tone={outcomeTone(h.outcome)}>{titleCase(h.outcome || 'n/a')}</Badge>
          </li>
        ))}
        {data.history.length === 0 && <li className="muted">No prior interactions.</li>}
      </ul>
    </div>
  )
}

export function ApprovalCard({ approval: a, token, managerName, onManagerName, onChanged, onUnauthorized }: Props) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showContext, setShowContext] = useState(false)
  const flags = parseFlags(a.flags)
  const pending = a.status === 'pending'

  const decide = async (approved: boolean) => {
    setBusy(true)
    setError(null)
    try {
      await supportApi.decide(a.thread_id, { approved, manager: managerName.trim(), note: note.trim() }, token)
      onChanged()
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return onUnauthorized()
      if (e instanceof ApiError && e.status === 409) onChanged() // someone else decided first
      setError(e instanceof ApiError ? e.message : 'Could not save the decision.')
    } finally {
      setBusy(false)
    }
  }

  const canApprove = managerName.trim().length > 0 && !busy
  const canReject = canApprove && note.trim().length > 0

  return (
    <article className="card approval" aria-label={`${a.action} for ${a.order_id}`}>
      <header className="approval-head">
        <div>
          <h3>{titleCase(a.action)} · {a.order_id}</h3>
          <p className="muted">Customer {a.customer_id} · requested {formatDateTime(a.created_at)}</p>
        </div>
        <div className="amount">{formatMoney(a.amount)}</div>
      </header>

      <div className="flags">
        {flags.length === 0 ? <Badge>No risk flags</Badge> : flags.map((f) => <Badge key={f} tone="warning">{flagLabel(f)}</Badge>)}
      </div>
      <blockquote className="reason">“{a.reason}”</blockquote>

      <button type="button" className="link" aria-expanded={showContext} onClick={() => setShowContext((s) => !s)}>
        {showContext ? 'Hide' : 'Show'} customer history
      </button>
      {showContext && <CustomerContext customerId={a.customer_id} />}

      {pending ? (
        <div className="decision">
          <label className="field">
            <span>Your name</span>
            <input value={managerName} onChange={(e) => onManagerName(e.target.value)} placeholder="e.g. dana" maxLength={60} />
          </label>
          <label className="field">
            <span>Note {` `}<small className="muted">(required to reject, sent to the customer reply)</small></span>
            <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={500} />
          </label>
          {error && <ErrorBanner message={error} />}
          <div className="actions">
            <button type="button" className="btn btn-danger" disabled={!canReject} onClick={() => decide(false)}>Reject</button>
            <button type="button" className="btn btn-primary" disabled={!canApprove} onClick={() => decide(true)}>
              {busy ? 'Saving…' : `Approve ${a.action}`}
            </button>
          </div>
        </div>
      ) : (
        <p className="decided">
          <Badge tone={a.status === 'approved' ? 'success' : 'danger'}>{titleCase(a.status)}</Badge>{' '}
          by <strong>{a.decided_by}</strong> on {formatDateTime(a.decided_at)}{a.note && <> — “{a.note}”</>}
        </p>
      )}
    </article>
  )
}
