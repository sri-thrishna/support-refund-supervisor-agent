import { useState } from 'react'

import { useAuth } from './context'

export function SignInPage({ message }: { message?: string }) {
  const { signIn } = useAuth()
  const [busy, setBusy] = useState(false)
  const go = async () => {
    setBusy(true)
    await signIn() // navigates away on success
    setBusy(false)
  }
  return (
    <section className="card gate" aria-label="Sign in">
      <h2>Sign in</h2>
      <p className="muted">Use your company account. You'll be sent to your organization's sign-in page and brought back here.</p>
      {message && <p className="field-error" role="alert">{message}</p>}
      <button type="button" className="btn btn-primary" onClick={go} disabled={busy}>
        {busy ? 'Redirecting…' : 'Sign in with SSO'}
      </button>
    </section>
  )
}
