import { useState } from 'react'

import { ApiError } from '../../api/client'
import { supportApi } from '../../api/support'
import type { ApprovalStatus } from '../../api/types'
import { EmptyState, ErrorBanner, Spinner } from '../../components/ui'
import { usePolling } from '../../hooks/usePolling'
import { useSessionState } from '../../hooks/useSessionState'
import { ApprovalCard } from './ApprovalCard'
import { TokenGate } from './TokenGate'

const TABS: { id: ApprovalStatus; label: string }[] = [
  { id: 'pending', label: 'Pending' },
  { id: 'approved', label: 'Approved' },
  { id: 'rejected', label: 'Rejected' },
]
const POLL_MS = 8000

interface Props {
  token: string
  onToken: (t: string) => void
}

export function ApprovalsPage({ token, onToken }: Props) {
  const [tab, setTab] = useState<ApprovalStatus>('pending')
  const [managerName, setManagerName] = useSessionState('manager_name')
  const { data, error, loading, refresh } = usePolling(
    (s) => supportApi.approvals(tab, token, s), POLL_MS, [tab, token], Boolean(token),
  )

  const unauthorized = error instanceof ApiError && error.status === 401
  if (!token || unauthorized) {
    return <TokenGate onSubmit={onToken} error={unauthorized ? 'That token was not accepted. Please try again.' : undefined} />
  }

  return (
    <section aria-label="Manager approvals">
      <header className="page-head">
        <div>
          <h2>Approval queue</h2>
          <p className="muted">Requests that tripped a policy flag wait here. Approving resumes the agent and issues the action.</p>
        </div>
        <button type="button" className="btn btn-ghost" onClick={() => onToken('')}>Sign out</button>
      </header>

      <div className="tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} className={`tab ${tab === t.id ? 'active' : ''}`} onClick={() => setTab(t.id)}>
            {t.label}
          </button>
        ))}
      </div>

      {error && !unauthorized && <ErrorBanner message={error.message} onRetry={refresh} />}
      {loading && !data && <div className="center"><Spinner /></div>}
      {data && data.length === 0 && (
        <EmptyState title={tab === 'pending' ? 'Nothing waiting for review' : `No ${tab} requests`} hint={tab === 'pending' ? 'New flagged requests appear here automatically.' : undefined} />
      )}
      <div className="stack">
        {data?.map((a) => (
          <ApprovalCard key={a.thread_id} approval={a} token={token} managerName={managerName} onManagerName={setManagerName}
            onChanged={refresh} onUnauthorized={() => onToken('')} />
        ))}
      </div>
    </section>
  )
}
