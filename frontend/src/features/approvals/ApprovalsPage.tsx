import { useState } from 'react'

import { supportApi } from '../../api/support'
import type { ApprovalStatus } from '../../api/types'
import { EmptyState, ErrorBanner, Spinner } from '../../components/ui'
import { usePolling } from '../../hooks/usePolling'
import { ApprovalCard } from './ApprovalCard'

const TABS: { id: ApprovalStatus; label: string }[] = [
  { id: 'pending', label: 'Pending' },
  { id: 'approved', label: 'Approved' },
  { id: 'rejected', label: 'Rejected' },
]
const POLL_MS = 8000

export function ApprovalsPage() {
  const [tab, setTab] = useState<ApprovalStatus>('pending')
  const { data, error, loading, refresh } = usePolling((s) => supportApi.approvals(tab, s), POLL_MS, [tab])

  return (
    <section aria-label="Manager approvals">
      <header className="page-head">
        <div>
          <h2>Approval queue</h2>
          <p className="muted">Requests that tripped a policy flag wait here. Approving resumes the agent and issues the action.</p>
        </div>
      </header>

      <div className="tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} className={`tab ${tab === t.id ? 'active' : ''}`} onClick={() => setTab(t.id)}>
            {t.label}
          </button>
        ))}
      </div>

      {error && <ErrorBanner message={error.message} onRetry={refresh} />}
      {loading && !data && <div className="center"><Spinner /></div>}
      {data && data.length === 0 && (
        <EmptyState title={tab === 'pending' ? 'Nothing waiting for review' : `No ${tab} requests`} hint={tab === 'pending' ? 'New flagged requests appear here automatically.' : undefined} />
      )}
      <div className="stack">
        {data?.map((a) => (
          <ApprovalCard key={a.thread_id} approval={a} onChanged={refresh} />
        ))}
      </div>
    </section>
  )
}
