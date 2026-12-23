import type { ReactNode } from 'react'

import { useAuth } from '../auth/context'

/** Renders children only once the AuthProvider has a signed-in user. */
export function WhenSignedIn({ children }: { children: ReactNode }) {
  return useAuth().state.status === 'signed_in' ? children : null
}
