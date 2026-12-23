import type { AuthConfig } from '../api/types'
import { completeLogin, decodeJwt, LoginError, pkceChallenge, redirectUri } from './oidc'

const CFG: AuthConfig = { issuer: 'http://idp.test', client_id: 'support-web', scope: 'openid profile email', audience: 'support-api' }
const DISCOVERY = { issuer: 'http://idp.test', authorization_endpoint: 'http://idp.test/authorize', token_endpoint: 'http://idp.test/token' }

const b64url = (o: object) => {
  const bytes = new TextEncoder().encode(JSON.stringify(o))
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}
const fakeJwt = (claims: object) => `${b64url({ alg: 'RS256' })}.${b64url(claims)}.sig`

let n = 0
function callback(params: Record<string, string>) {
  // a unique URL per test: completeLogin memoises by URL
  return `${window.location.origin}/auth/callback?${new URLSearchParams({ ...params, t: String(++n) })}`
}

function startTx(tx = { state: 'st', nonce: 'no', verifier: 'ver', returnTo: '/after' }) {
  sessionStorage.setItem('oidc_tx', JSON.stringify(tx))
}

function mockIdp(idClaims: object, tokenStatus = 200) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    if (url.endsWith('/.well-known/openid-configuration')) return Response.json(DISCOVERY)
    if (url === DISCOVERY.token_endpoint) {
      return tokenStatus === 200
        ? Response.json({ access_token: 'at', id_token: fakeJwt(idClaims), expires_in: 60, token_type: 'Bearer' })
        : Response.json({ error: 'invalid_grant', error_description: 'PKCE verification failed.' }, { status: tokenStatus })
    }
    throw new Error(`unexpected fetch ${url}`)
  })
}

const goodId = { iss: 'http://idp.test', aud: 'support-web', nonce: 'no', name: 'Dana Manager' }

afterEach(() => vi.restoreAllMocks())

describe('oidc', () => {
  it('computes the S256 PKCE challenge', async () => {
    // expected = base64url(sha256(v)), computed independently with Node's crypto
    expect(await pkceChallenge('a-random-verifier-of-at-least-43-characters-xyz')).toBe('WaZovAJzCLnphYasHg2y2Q8a637K3nS_dsNvgnXEVDI')
  })

  it('decodes base64url JWT payloads, including non-ASCII', () => {
    expect(decodeJwt<{ name: string }>(fakeJwt({ name: 'Zoë' })).name).toBe('Zoë')
  })

  it('exchanges the code with the PKCE verifier and checks the nonce', async () => {
    startTx()
    const fetchMock = mockIdp(goodId)
    const { tokens, returnTo } = await completeLogin(CFG, callback({ code: 'c1', state: 'st' }))
    expect(tokens.accessToken).toBe('at')
    expect(tokens.idClaims.name).toBe('Dana Manager')
    expect(returnTo).toBe('/after')
    const body = new URLSearchParams(String(fetchMock.mock.calls[1][1]?.body))
    expect(Object.fromEntries(body)).toEqual({
      grant_type: 'authorization_code', code: 'c1', redirect_uri: redirectUri(), client_id: 'support-web', code_verifier: 'ver',
    })
    expect(sessionStorage.getItem('oidc_tx')).toBeNull() // the transaction can't be reused
  })

  it('rejects a callback whose state was not issued here (login CSRF)', async () => {
    startTx()
    const fetchMock = mockIdp(goodId)
    await expect(completeLogin(CFG, callback({ code: 'c1', state: 'attacker' }))).rejects.toThrow(LoginError)
    expect(fetchMock).not.toHaveBeenCalled() // the code is never redeemed
  })

  it('rejects an id_token with the wrong nonce', async () => {
    startTx()
    mockIdp({ ...goodId, nonce: 'other' })
    await expect(completeLogin(CFG, callback({ code: 'c1', state: 'st' }))).rejects.toThrow(/nonce/)
  })

  it('rejects an id_token issued for another client', async () => {
    startTx()
    mockIdp({ ...goodId, aud: 'some-other-app' })
    await expect(completeLogin(CFG, callback({ code: 'c1', state: 'st' }))).rejects.toThrow(/not issued for this app/)
  })

  it('reports a cancelled sign-in', async () => {
    startTx()
    await expect(completeLogin(CFG, callback({ error: 'access_denied', state: 'st' }))).rejects.toThrow('Sign-in was cancelled.')
  })

  it('surfaces token endpoint errors', async () => {
    startTx()
    mockIdp(goodId, 400)
    await expect(completeLogin(CFG, callback({ code: 'c1', state: 'st' }))).rejects.toThrow('PKCE verification failed.')
  })

  it('redeems a callback only once, even if called twice (React StrictMode)', async () => {
    startTx()
    const fetchMock = mockIdp(goodId)
    const url = callback({ code: 'c1', state: 'st' })
    const [a, b] = await Promise.all([completeLogin(CFG, url), completeLogin(CFG, url)])
    expect(a).toBe(b)
    expect(fetchMock.mock.calls.filter(([u]) => String(u) === DISCOVERY.token_endpoint)).toHaveLength(1)
  })
})
