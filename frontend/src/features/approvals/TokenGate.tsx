import { useState, type FormEvent } from 'react'

export function TokenGate({ onSubmit, error }: { onSubmit: (token: string) => void; error?: string }) {
  const [value, setValue] = useState('')
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (value.trim()) onSubmit(value.trim())
  }
  return (
    <form className="card gate" onSubmit={submit}>
      <h2>Manager sign-in</h2>
      <p className="muted">Enter the manager token to review pending refund and replacement requests. It is kept for this browser tab only.</p>
      <label className="field">
        <span>Manager token</span>
        <input type="password" value={value} onChange={(e) => setValue(e.target.value)} autoComplete="off" />
      </label>
      {error && <p className="field-error" role="alert">{error}</p>}
      <button type="submit" className="btn btn-primary" disabled={!value.trim()}>Continue</button>
    </form>
  )
}
