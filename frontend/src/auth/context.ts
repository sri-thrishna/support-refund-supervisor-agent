import { createContext, useContext } from 'react'

import type { Principal } from '../api/types'

export type AuthState =
  | { status: 'loading' }
  | { status: 'signed_out'; message?: string }
  | { status: 'signed_in'; user: Principal }

export interface AuthContextValue {
  state: AuthState
  signIn: () => Promise<void>
  signOut: () => void
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>')
  return ctx
}

/** The signed-in user. Only call below a signed-in gate. */
export function useUser(): Principal {
  const { state } = useAuth()
  if (state.status !== 'signed_in') throw new Error('useUser called while signed out')
  return state.user
}
