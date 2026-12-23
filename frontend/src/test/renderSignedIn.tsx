import { render } from '@testing-library/react'
import type { ReactNode } from 'react'

import type { Principal } from '../api/types'
import { AuthProvider } from '../auth/AuthProvider'
import { MANAGER, signedInAs } from './auth'
import { WhenSignedIn } from './WhenSignedIn'

/** Render a component that needs a signed-in user (useUser). Await something it shows before asserting. */
export function renderSignedIn(ui: ReactNode, user: Principal = MANAGER) {
  signedInAs(user)
  return render(<AuthProvider><WhenSignedIn>{ui}</WhenSignedIn></AuthProvider>)
}
