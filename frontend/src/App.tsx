import { useState } from 'react'

import { supportApi } from './api/support'
import { AuthProvider } from './auth/AuthProvider'
import { useAuth, useUser } from './auth/context'
import { SignInPage } from './auth/SignInPage'
import { StatusPill } from './components/StatusPill'
import { Spinner } from './components/ui'
import { ApprovalsPage } from './features/approvals/ApprovalsPage'
import { ChatPage } from './features/chat/ChatPage'
import { usePolling } from './hooks/usePolling'

type View = 'support' | 'approvals'

function Brand() {
  return (
    <div className="brand">
      <span className="logo" aria-hidden>S</span>
      <div>
        <h1>Support Supervisor</h1>
        <p className="muted">AI triage with human approval</p>
      </div>
    </div>
  )
}

function NoAccess() {
  const user = useUser()
  return (
    <section className="card gate" aria-label="No access">
      <h2>No access yet</h2>
      <p>You're signed in as <strong>{user.name || user.username}</strong>, but your account has no role in this app.</p>
      <p className="muted">Ask your administrator to assign you the support agent or support manager role in your identity provider, then sign in again.</p>
    </section>
  )
}

function UserMenu() {
  const user = useUser()
  const { signOut } = useAuth()
  return (
    <div className="user-menu">
      <span className="user-name" title={user.email}>{user.name || user.username}</span>
      <button type="button" className="btn btn-ghost btn-sm" onClick={signOut}>Sign out</button>
    </div>
  )
}

function SignedInApp() {
  const user = useUser()
  const [view, setView] = useState<View>(user.can_handle_support ? 'support' : 'approvals')

  // Nav badge for managers; never polled for users who can't see approvals.
  const pending = usePolling((s) => supportApi.approvals('pending', s), 10_000, [], user.can_approve)
  const count = pending.data?.length ?? 0
  const page = !user.can_handle_support && !user.can_approve ? <NoAccess />
    : view === 'approvals' && user.can_approve ? <ApprovalsPage />
      : user.can_handle_support ? <ChatPage /> : <ApprovalsPage />

  return (
    <>
      <header className="topbar">
        <Brand />
        <nav aria-label="Primary">
          {user.can_handle_support && (
            <button type="button" className={`nav ${view === 'support' ? 'active' : ''}`} aria-current={view === 'support' ? 'page' : undefined} onClick={() => setView('support')}>
              Customer support
            </button>
          )}
          {user.can_approve && (
            <button type="button" className={`nav ${view === 'approvals' ? 'active' : ''}`} aria-current={view === 'approvals' ? 'page' : undefined} onClick={() => setView('approvals')}>
              Manager approvals{count > 0 && <span className="count" aria-label={`${count} pending`}>{count}</span>}
            </button>
          )}
        </nav>
        <StatusPill />
        <UserMenu />
      </header>
      <main>{page}</main>
    </>
  )
}

function Gate() {
  const { state } = useAuth()
  if (state.status === 'signed_in') return <SignedInApp />
  return (
    <>
      <header className="topbar"><Brand /><StatusPill /></header>
      <main>{state.status === 'loading' ? <div className="center"><Spinner label="Signing in" /></div> : <SignInPage message={state.message} />}</main>
    </>
  )
}

export default function App() {
  return (
    <div className="shell">
      <AuthProvider>
        <Gate />
      </AuthProvider>
    </div>
  )
}
