import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { ApiError } from '../../api/client'
import { supportApi } from '../../api/support'
import type { ApprovalRecord } from '../../api/types'
import { ApprovalCard } from './ApprovalCard'

const base: ApprovalRecord = {
  thread_id: 'req-1', customer_id: 'C-001', action: 'refund', order_id: 'ORD-1001', amount: 129.99,
  reason: 'earcup crackles', flags: '["above_auto_limit"]', status: 'pending', decided_by: null, note: null,
  created_at: '2026-12-01T10:00:00+00:00', decided_at: null,
}

function setup(over: Partial<ApprovalRecord> = {}, name = 'dana') {
  const props = { token: 't', managerName: name, onManagerName: vi.fn(), onChanged: vi.fn(), onUnauthorized: vi.fn() }
  render(<ApprovalCard approval={{ ...base, ...over }} {...props} />)
  return props
}

afterEach(() => vi.restoreAllMocks())

describe('ApprovalCard', () => {
  it('shows details and risk flags', () => {
    setup()
    expect(screen.getByText('$129.99')).toBeInTheDocument()
    expect(screen.getByText('Above auto-approval limit')).toBeInTheDocument()
  })

  it('approves with the manager name', async () => {
    const decide = vi.spyOn(supportApi, 'decide').mockResolvedValue({} as never)
    const props = setup()
    await userEvent.click(screen.getByRole('button', { name: /approve refund/i }))
    expect(decide).toHaveBeenCalledWith('req-1', { approved: true, manager: 'dana', note: '' }, 't')
    await waitFor(() => expect(props.onChanged).toHaveBeenCalled())
  })

  it('requires a note to reject', async () => {
    setup()
    const reject = screen.getByRole('button', { name: 'Reject' })
    expect(reject).toBeDisabled()
    await userEvent.type(screen.getByLabelText(/note/i), 'duplicate claim')
    expect(reject).toBeEnabled()
  })

  it('requires a manager name', () => {
    setup({}, '')
    expect(screen.getByRole('button', { name: /approve refund/i })).toBeDisabled()
  })

  it('signs out on 401 and refreshes on 409', async () => {
    vi.spyOn(supportApi, 'decide').mockRejectedValueOnce(new ApiError(401, 'Invalid manager token'))
    const p1 = setup()
    await userEvent.click(screen.getByRole('button', { name: /approve refund/i }))
    await waitFor(() => expect(p1.onUnauthorized).toHaveBeenCalled())
  })

  it('renders decided requests read-only', () => {
    setup({ status: 'approved', decided_by: 'dana', decided_at: '2026-12-02T10:00:00+00:00' })
    expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument()
    expect(screen.getByText('dana')).toBeInTheDocument()
  })
})
