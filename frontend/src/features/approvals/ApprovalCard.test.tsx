import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { ApiError } from '../../api/client'
import { supportApi } from '../../api/support'
import type { ApprovalRecord } from '../../api/types'
import { renderSignedIn } from '../../test/renderSignedIn'
import { ApprovalCard } from './ApprovalCard'

const base: ApprovalRecord = {
  thread_id: 'req-1', customer_id: 'C-001', action: 'refund', order_id: 'ORD-1001', amount: 129.99,
  reason: 'earcup crackles', flags: '["above_auto_limit"]', status: 'pending', decided_by: null, note: null,
  created_at: '2026-12-01T10:00:00+00:00', decided_at: null,
}

async function setup(over: Partial<ApprovalRecord> = {}) {
  const props = { onChanged: vi.fn() }
  renderSignedIn(<ApprovalCard approval={{ ...base, ...over }} {...props} />)
  await screen.findByText('$129.99')
  return props
}

afterEach(() => vi.restoreAllMocks())

describe('ApprovalCard', () => {
  it('shows details and risk flags', async () => {
    await setup()
    expect(screen.getByText('$129.99')).toBeInTheDocument()
    expect(screen.getByText('Above auto-approval limit')).toBeInTheDocument()
  })

  it('approves as the signed-in manager without sending a name', async () => {
    const decide = vi.spyOn(supportApi, 'decide').mockResolvedValue({} as never)
    const props = await setup()
    expect(screen.getByText('Dana Manager')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /approve refund/i }))
    expect(decide).toHaveBeenCalledWith('req-1', { approved: true, note: '' })
    await waitFor(() => expect(props.onChanged).toHaveBeenCalled())
  })

  it('requires a note to reject', async () => {
    await setup()
    const reject = screen.getByRole('button', { name: 'Reject' })
    expect(reject).toBeDisabled()
    await userEvent.type(screen.getByLabelText(/note/i), 'duplicate claim')
    expect(reject).toBeEnabled()
  })

  it('refreshes the queue when someone else decided first (409)', async () => {
    vi.spyOn(supportApi, 'decide').mockRejectedValueOnce(new ApiError(409, 'Approval already decided'))
    const props = await setup()
    await userEvent.click(screen.getByRole('button', { name: /approve refund/i }))
    await waitFor(() => expect(props.onChanged).toHaveBeenCalled())
    expect(screen.getByRole('alert')).toHaveTextContent('Approval already decided')
  })

  it('renders decided requests read-only', async () => {
    await setup({ status: 'approved', decided_by: 'dana', decided_at: '2026-12-02T10:00:00+00:00' })
    expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument()
    expect(screen.getByText('dana')).toBeInTheDocument()
  })
})
