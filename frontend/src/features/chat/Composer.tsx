import { useState, type FormEvent, type KeyboardEvent } from 'react'

const MAX = 4000 // mirrors the backend's SupportRequest.message max_length

export function Composer({ onSend, disabled }: { onSend: (text: string) => void; disabled: boolean }) {
  const [text, setText] = useState('')
  const trimmed = text.trim()

  const submit = (e?: FormEvent) => {
    e?.preventDefault()
    if (!trimmed || disabled) return
    onSend(trimmed)
    setText('')
  }
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) submit(e)
  }

  return (
    <form className="composer" onSubmit={submit}>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKey}
        maxLength={MAX}
        rows={2}
        placeholder="Type a message… (Enter to send, Shift+Enter for a new line)"
        aria-label="Message"
      />
      <button type="submit" className="btn btn-primary" disabled={disabled || !trimmed}>Send</button>
    </form>
  )
}
