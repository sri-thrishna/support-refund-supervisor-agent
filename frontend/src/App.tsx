import { useState } from 'react'

import { ApiError } from './api/client'
import { supportApi } from './api/support'
import { StatusPill } from './components/StatusPill'
import { ApprovalsPage } from './features/approvals/ApprovalsPage'
import { ChatPage } from './features/chat/ChatPage'
import { usePolling } from './hooks/usePolling'
import { useSessionState } from './hooks/useSessionState'

type View = 'support' | 'approvals'

export default function App() {
  const [view, setView] = useState<View>('support')
  const [token, setToken] = useSessionState('manager_token')

  // Keeps the nav badge fresh when signed in; a 401 here simply hides the badge (the page re-prompts).
  const pending = usePolling((s) => supportApi.approvals('pending', token, s), 10_000, [token], Boolean(token))
  const count = pending.error instanceof ApiError ? 0 : (pending.data?.length ?? 0)

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden>S</span>
          <div>
            <h1>Support Supervisor</h1>
            <p className="muted">AI triage with human approval</p>
          </div>
        </div>
        <nav aria-label="Primary">
          <button type="button" className={`nav ${view === 'support' ? 'active' : ''}`} aria-current={view === 'support' ? 'page' : undefined} onClick={() => setView('support')}>
            Customer support
          </button>
          <button type="button" className={`nav ${view === 'approvals' ? 'active' : ''}`} aria-current={view === 'approvals' ? 'page' : undefined} onClick={() => setView('approvals')}>
            Manager approvals{count > 0 && <span className="count" aria-label={`${count} pending`}>{count}</span>}
          </button>
        </nav>
        <StatusPill />
      </header>
      <main>{view === 'support' ? <ChatPage /> : <ApprovalsPage token={token} onToken={setToken} />}</main>
    </div>
  )
}
