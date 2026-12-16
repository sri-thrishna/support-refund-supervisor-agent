import { useEffect, useRef } from 'react'

import { Badge } from '../../components/ui'
import { outcomeTone } from '../../components/tone'
import { titleCase } from '../../lib/format'

export interface ChatMessage {
  id: string
  role: 'customer' | 'agent'
  text: string
  outcome?: string | null
  intent?: string | null
  typing?: boolean
  /** Set while the request is paused awaiting manager approval. */
  pendingThread?: string
}

interface Props {
  messages: ChatMessage[]
  suggestions: string[]
  onPick: (text: string) => void
  disabled: boolean
}

export function MessageList({ messages, suggestions, onPick, disabled }: Props) {
  const endRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' })
  }, [messages])

  if (messages.length === 0) {
    return (
      <div className="messages messages-empty">
        <p className="muted">Try one of these to see the agent in action:</p>
        <div className="chips">
          {suggestions.map((s) => (
            <button key={s} type="button" className="chip" disabled={disabled} onClick={() => onPick(s)}>{s}</button>
          ))}
        </div>
      </div>
    )
  }

  return (
    <div className="messages" role="log" aria-live="polite">
      {messages.map((m) => (
        <div key={m.id} className={`msg msg-${m.role}`}>
          <div className="bubble">
            {m.typing ? <span className="typing" aria-label="Agent is typing"><i /><i /><i /></span> : m.text}
          </div>
          {m.role === 'agent' && !m.typing && (
            <div className="meta">
              {m.pendingThread ? (
                <Badge tone="warning">Awaiting manager approval</Badge>
              ) : (
                m.outcome && <Badge tone={outcomeTone(m.outcome)}>{titleCase(m.outcome)}</Badge>
              )}
              {m.intent && <span className="muted">Detected: {titleCase(m.intent)}</span>}
            </div>
          )}
        </div>
      ))}
      <div ref={endRef} />
    </div>
  )
}
