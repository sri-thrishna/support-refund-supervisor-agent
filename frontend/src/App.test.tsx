import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { ApiError } from './api/client'
import { supportApi } from './api/support'
import App from './App'
import { AGENT, MANAGER, NO_ROLES, signedInAs } from './test/auth'

beforeEach(() => {
  vi.spyOn(supportApi, 'health').mockResolvedValue({ status: 'ok', llm: 'offline-heuristics', model: 'domo-default' })
  vi.spyOn(supportApi, 'customers').mockResolvedValue([{ id: 'C-001', name: 'Alice Johnson', tier: 'gold' }])
  vi.spyOn(supportApi, 'memory').mockResolvedValue({
    customer: { id: 'C-001', name: 'Alice Johnson', tier: 'gold', email: 'a@x.com', notes: '' },
    orders: [], history: [], refunds_last_90d: 0,
  })
  vi.spyOn(supportApi, 'approvals').mockResolvedValue([])
})
afterEach(() => vi.restoreAllMocks())

describe('App sign-in', () => {
  it('shows the SSO sign-in screen when there is no session', async () => {
    const me = vi.spyOn(supportApi, 'me')
    render(<App />)
    expect(await screen.findByRole('button', { name: 'Sign in with SSO' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Message')).not.toBeInTheDocument()
    expect(me).not.toHaveBeenCalled()
  })

  it('returns to sign-in when the API rejects the stored token', async () => {
    signedInAs(AGENT).mockRejectedValue(new ApiError(401, 'Invalid credentials: token expired'))
    render(<App />)
    expect(await screen.findByRole('button', { name: 'Sign in with SSO' })).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('token expired')
    expect(sessionStorage.getItem('oidc_session')).toBeNull()
  })

  it('signs out', async () => {
    signedInAs(AGENT)
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(screen.getByRole('button', { name: 'Sign in with SSO' })).toBeInTheDocument()
    expect(sessionStorage.getItem('oidc_session')).toBeNull()
  })
})

describe('App roles', () => {
  it('lets an agent chat but hides approvals', async () => {
    signedInAs(AGENT)
    vi.spyOn(supportApi, 'submit').mockResolvedValue({
      thread_id: 't1', status: 'completed', intent: 'order_status', order_id: 'ORD-1003', outcome: 'answered', response: 'Order ORD-1003 is shipped.',
    })
    render(<App />)
    await screen.findByText('Alice Johnson (C-001)')
    expect(screen.getByText('Sam Agent')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /manager approvals/i })).not.toBeInTheDocument()
    expect(supportApi.approvals).not.toHaveBeenCalled()
    await userEvent.type(screen.getByLabelText('Message'), 'Where is ORD-1003?{Enter}')
    expect(await screen.findByText('Order ORD-1003 is shipped.')).toBeInTheDocument()
  })

  it('shows the held state when approval is required', async () => {
    signedInAs(AGENT)
    vi.spyOn(supportApi, 'submit').mockResolvedValue({
      thread_id: 't2', status: 'awaiting_approval', intent: 'refund', order_id: 'ORD-1001', outcome: null, response: null,
      message: 'Your request needs manager approval.',
    })
    render(<App />)
    await screen.findByText('Alice Johnson (C-001)')
    await userEvent.type(screen.getByLabelText('Message'), 'refund ORD-1001{Enter}')
    expect(await screen.findByText('Awaiting manager approval')).toBeInTheDocument()
  })

  it('lets a manager open the approval queue', async () => {
    signedInAs(MANAGER)
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: /manager approvals/i }))
    await waitFor(() => expect(screen.getByText('Approval queue')).toBeInTheDocument())
    expect(supportApi.approvals).toHaveBeenCalledWith('pending', expect.anything())
  })

  it('explains when a signed-in user has no role', async () => {
    signedInAs(NO_ROLES)
    render(<App />)
    expect(await screen.findByText('No access yet')).toBeInTheDocument()
    expect(screen.queryByLabelText('Message')).not.toBeInTheDocument()
  })
})
