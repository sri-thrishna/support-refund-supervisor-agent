import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { supportApi } from './api/support'
import App from './App'

beforeEach(() => {
  vi.spyOn(supportApi, 'health').mockResolvedValue({ status: 'ok', llm: 'offline-heuristics', model: 'domo-default' })
  vi.spyOn(supportApi, 'customers').mockResolvedValue([{ id: 'C-001', name: 'Alice Johnson', tier: 'gold' }])
  vi.spyOn(supportApi, 'memory').mockResolvedValue({
    customer: { id: 'C-001', name: 'Alice Johnson', tier: 'gold', email: 'a@x.com', notes: '' },
    orders: [], history: [], refunds_last_90d: 0,
  })
})
afterEach(() => vi.restoreAllMocks())

describe('App', () => {
  it('lets a customer send a message and shows the agent reply', async () => {
    vi.spyOn(supportApi, 'submit').mockResolvedValue({
      thread_id: 't1', status: 'completed', intent: 'order_status', order_id: 'ORD-1003', outcome: 'answered', response: 'Order ORD-1003 is shipped.',
    })
    render(<App />)
    await screen.findByText('Alice Johnson (C-001)')
    await userEvent.type(screen.getByLabelText('Message'), 'Where is ORD-1003?{Enter}')
    expect(await screen.findByText('Order ORD-1003 is shipped.')).toBeInTheDocument()
    expect(screen.getByText('Answered')).toBeInTheDocument()
  })

  it('shows the held state when approval is required', async () => {
    vi.spyOn(supportApi, 'submit').mockResolvedValue({
      thread_id: 't2', status: 'awaiting_approval', intent: 'refund', order_id: 'ORD-1001', outcome: null, response: null,
      message: 'Your request needs manager approval.',
    })
    render(<App />)
    await screen.findByText('Alice Johnson (C-001)')
    await userEvent.type(screen.getByLabelText('Message'), 'refund ORD-1001{Enter}')
    expect(await screen.findByText('Awaiting manager approval')).toBeInTheDocument()
  })

  it('asks for the manager token before showing approvals', async () => {
    render(<App />)
    await userEvent.click(screen.getByRole('button', { name: /manager approvals/i }))
    await waitFor(() => expect(screen.getByText('Manager sign-in')).toBeInTheDocument())
  })
})
