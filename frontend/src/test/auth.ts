import { supportApi } from '../api/support'
import type { Principal } from '../api/types'

export const AGENT: Principal = {
  sub: 'u-1', username: 'sam', name: 'Sam Agent', email: 'sam@example.test', roles: ['support.agent'],
  can_handle_support: true, can_approve: false,
}
export const MANAGER: Principal = {
  sub: 'u-2', username: 'dana', name: 'Dana Manager', email: 'dana@example.test', roles: ['support.agent', 'support.manager'],
  can_handle_support: true, can_approve: true,
}
export const NO_ROLES: Principal = {
  sub: 'u-3', username: 'riley', name: 'Riley NoAccess', email: 'riley@example.test', roles: [],
  can_handle_support: false, can_approve: false,
}

/** Pretend a sign-in already happened in this tab: a stored (fake) token, and /me answering as `user`. */
export function signedInAs(user: Principal) {
  sessionStorage.setItem('oidc_session', JSON.stringify({
    accessToken: 'test-token', expiresAt: Date.now() + 3_600_000, idClaims: { iss: 'http://idp.test', aud: 'support-web' },
  }))
  return vi.spyOn(supportApi, 'me').mockResolvedValue(user)
}
