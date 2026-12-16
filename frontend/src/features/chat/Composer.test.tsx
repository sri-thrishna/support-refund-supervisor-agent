import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { Composer } from './Composer'

describe('Composer', () => {
  it('sends trimmed text on Enter and clears the box', async () => {
    const onSend = vi.fn()
    render(<Composer onSend={onSend} disabled={false} />)
    await userEvent.type(screen.getByLabelText('Message'), '  hello  {Enter}')
    expect(onSend).toHaveBeenCalledWith('hello')
    expect(screen.getByLabelText('Message')).toHaveValue('')
  })

  it('does not send empty or while disabled', async () => {
    const onSend = vi.fn()
    const { rerender } = render(<Composer onSend={onSend} disabled={false} />)
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
    rerender(<Composer onSend={onSend} disabled />)
    await userEvent.type(screen.getByLabelText('Message'), 'x{Enter}')
    expect(onSend).not.toHaveBeenCalled()
  })
})
