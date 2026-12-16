import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError } from '../../api/client'
import { supportApi } from '../../api/support'
import type { SupportResult } from '../../api/types'
import { ErrorBanner, Spinner } from '../../components/ui'
import { usePolling } from '../../hooks/usePolling'
import { Composer } from './Composer'
import { MemoryPanel } from './MemoryPanel'
import { MessageList, type ChatMessage } from './MessageList'

const STATUS_POLL_MS = 4000
let seq = 0
const nextId = () => `m${++seq}`

const SUGGESTIONS = [
  'Where is my order ORD-1003?',
  'I want a refund for ORD-1001, the left earcup crackles',
  'Following up on my earlier complaint',
]

export function ChatPage() {
  const customers = usePolling((s) => supportApi.customers(s), 0, [])
  const [selectedId, setSelectedId] = useState('')
  const customerId = selectedId || customers.data?.[0]?.id || ''
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [memoryVersion, setMemoryVersion] = useState(0)

  const applyResult = useCallback((id: string, r: SupportResult) => {
    setMessages((ms) =>
      ms.map((m) =>
        m.id === id
          ? { ...m, text: r.status === 'completed' ? (r.response ?? '') : (r.message ?? ''), outcome: r.outcome, pendingThread: r.status === 'awaiting_approval' ? r.thread_id : undefined }
          : m,
      ),
    )
    if (r.status === 'completed') setMemoryVersion((v) => v + 1)
  }, [])

  // Poll any requests that are waiting on a manager so the customer sees the final answer.
  const messagesRef = useRef(messages)
  useEffect(() => {
    messagesRef.current = messages
  })
  const hasPending = messages.some((m) => m.pendingThread)
  useEffect(() => {
    if (!hasPending) return
    const timer = setInterval(() => {
      for (const m of messagesRef.current) {
        if (!m.pendingThread) continue
        supportApi
          .status(m.pendingThread)
          .then((r) => r.status === 'completed' && applyResult(m.id, r))
          .catch(() => undefined) // transient; retry on next tick
      }
    }, STATUS_POLL_MS)
    return () => clearInterval(timer)
  }, [hasPending, applyResult])

  const send = async (text: string) => {
    if (!customerId || sending) return
    setError(null)
    setSending(true)
    const agentId = nextId()
    setMessages((ms) => [
      ...ms,
      { id: nextId(), role: 'customer', text },
      { id: agentId, role: 'agent', text: '', outcome: null, typing: true },
    ])
    try {
      const r = await supportApi.submit(customerId, text)
      applyResult(agentId, r)
      setMessages((ms) => ms.map((m) => (m.id === agentId ? { ...m, typing: false, intent: r.intent } : m)))
    } catch (e) {
      setMessages((ms) => ms.filter((m) => m.id !== agentId))
      setError(e instanceof ApiError ? e.message : 'Something went wrong. Please try again.')
    } finally {
      setSending(false)
    }
  }

  const switchCustomer = (id: string) => {
    setSelectedId(id)
    setMessages([])
    setError(null)
  }

  if (customers.loading && !customers.data) return <div className="center"><Spinner /></div>
  if (customers.error && !customers.data) return <ErrorBanner message={customers.error.message} onRetry={customers.refresh} />

  return (
    <div className="chat-layout">
      <section className="card chat" aria-label="Support conversation">
        <header className="chat-head">
          <div>
            <h2>Customer support</h2>
            <p className="muted">Simulate a customer contacting support. Refunds that need review are held for a manager.</p>
          </div>
          <label className="field-inline">
            <span>Customer</span>
            <select value={customerId} onChange={(e) => switchCustomer(e.target.value)} aria-label="Customer">
              {customers.data?.map((c) => (
                <option key={c.id} value={c.id}>{c.name} ({c.id})</option>
              ))}
            </select>
          </label>
        </header>
        <MessageList messages={messages} suggestions={SUGGESTIONS} onPick={send} disabled={sending} />
        {error && <ErrorBanner message={error} />}
        <Composer onSend={send} disabled={sending || !customerId} />
      </section>
      {customerId && <MemoryPanel customerId={customerId} version={memoryVersion} />}
    </div>
  )
}
