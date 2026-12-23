/**
 * OpenID Connect sign-in for a browser app: authorization code flow with PKCE (no client secret).
 *
 * 1. startLogin: make a random PKCE verifier, state and nonce, remember them in sessionStorage,
 *    and send the browser to the IdP's authorization endpoint with sha256(verifier).
 * 2. The user signs in at the IdP (the app never sees the password); the IdP redirects back to
 *    /auth/callback?code=...&state=...
 * 3. completeLogin: check state (CSRF), exchange code + verifier for tokens, check the id_token nonce.
 * The access token is then sent to the API as `Authorization: Bearer ...`; the API verifies it.
 */
import type { AuthConfig } from '../api/types'

export const CALLBACK_PATH = '/auth/callback'
const TX_KEY = 'oidc_tx'

interface Discovery {
  issuer: string
  authorization_endpoint: string
  token_endpoint: string
}

interface LoginTx {
  state: string
  nonce: string
  verifier: string
  returnTo: string
}

export interface IdClaims {
  iss: string
  aud: string | string[]
  nonce?: string
  name?: string
  preferred_username?: string
  email?: string
}

export interface TokenSet {
  accessToken: string
  /** epoch ms */
  expiresAt: number
  idClaims: IdClaims
}

export class LoginError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'LoginError'
  }
}

export const redirectUri = () => `${window.location.origin}${CALLBACK_PATH}`

function b64url(bytes: Uint8Array): string {
  let s = ''
  for (const b of bytes) s += String.fromCharCode(b)
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

const random = (n = 32) => b64url(crypto.getRandomValues(new Uint8Array(n)))

export async function pkceChallenge(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))
  return b64url(new Uint8Array(digest))
}

/** Reads the payload. No signature check is needed here: the id_token came straight from the token endpoint over TLS (OIDC Core 3.1.3.7). */
export function decodeJwt<T>(jwt: string): T {
  const part = jwt.split('.')[1]
  if (!part) throw new LoginError('Malformed token from the identity provider.')
  const b64 = part.replace(/-/g, '+').replace(/_/g, '/').padEnd(Math.ceil(part.length / 4) * 4, '=')
  const json = new TextDecoder().decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)))
  return JSON.parse(json) as T
}

async function discover(issuer: string): Promise<Discovery> {
  let res: Response
  try {
    res = await fetch(`${issuer.replace(/\/$/, '')}/.well-known/openid-configuration`)
  } catch {
    throw new LoginError('Cannot reach the identity provider.')
  }
  if (!res.ok) throw new LoginError(`Identity provider discovery failed (${res.status}).`)
  const doc = (await res.json()) as Discovery
  if (doc.issuer !== issuer) throw new LoginError('Identity provider issuer does not match the configuration.')
  return doc
}

export async function startLogin(cfg: AuthConfig, returnTo = '/'): Promise<never> {
  const d = await discover(cfg.issuer)
  const tx: LoginTx = { state: random(), nonce: random(), verifier: random(), returnTo }
  sessionStorage.setItem(TX_KEY, JSON.stringify(tx))
  const url = new URL(d.authorization_endpoint)
  url.search = new URLSearchParams({
    response_type: 'code',
    client_id: cfg.client_id,
    redirect_uri: redirectUri(),
    scope: cfg.scope,
    state: tx.state,
    nonce: tx.nonce,
    code_challenge: await pkceChallenge(tx.verifier),
    code_challenge_method: 'S256',
    audience: cfg.audience, // needed by some IdPs (Auth0) to issue an API access token; ignored by others
  }).toString()
  window.location.assign(url.toString())
  return new Promise<never>(() => {}) // the page is navigating away
}

let pending: { url: string; result: Promise<{ tokens: TokenSet; returnTo: string }> } | null = null

/** Handles /auth/callback. Memoised per URL, so React StrictMode's double effect can't redeem the code twice. */
export function completeLogin(cfg: AuthConfig, href: string): Promise<{ tokens: TokenSet; returnTo: string }> {
  if (pending?.url !== href) pending = { url: href, result: exchange(cfg, href) }
  return pending.result
}

async function exchange(cfg: AuthConfig, href: string): Promise<{ tokens: TokenSet; returnTo: string }> {
  const params = new URL(href).searchParams
  const raw = sessionStorage.getItem(TX_KEY)
  sessionStorage.removeItem(TX_KEY) // one attempt per transaction
  const tx = raw ? (JSON.parse(raw) as LoginTx) : null
  if (!tx || params.get('state') !== tx.state) throw new LoginError('Sign-in response did not match a sign-in started here. Please try again.')
  const error = params.get('error')
  if (error) throw new LoginError(error === 'access_denied' ? 'Sign-in was cancelled.' : params.get('error_description') || error)
  const code = params.get('code')
  if (!code) throw new LoginError('The identity provider did not return a code.')

  const d = await discover(cfg.issuer)
  const res = await fetch(d.token_endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      grant_type: 'authorization_code', code, redirect_uri: redirectUri(), client_id: cfg.client_id, code_verifier: tx.verifier,
    }),
  })
  const body = (await res.json().catch(() => ({}))) as {
    access_token?: string; id_token?: string; expires_in?: number; error_description?: string
  }
  if (!res.ok || !body.access_token || !body.id_token) throw new LoginError(body.error_description || 'Token exchange failed.')

  const id = decodeJwt<IdClaims>(body.id_token)
  const aud = Array.isArray(id.aud) ? id.aud : [id.aud]
  if (id.iss !== cfg.issuer || !aud.includes(cfg.client_id)) throw new LoginError('The id_token was not issued for this app.')
  if (id.nonce !== tx.nonce) throw new LoginError('The id_token nonce does not match (possible replay).')

  return {
    tokens: { accessToken: body.access_token, expiresAt: Date.now() + (body.expires_in ?? 300) * 1000, idClaims: id },
    returnTo: tx.returnTo,
  }
}
