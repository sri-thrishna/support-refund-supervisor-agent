export const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '/api').replace(/\/$/, '')

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

interface RequestOptions {
  method?: 'GET' | 'POST'
  body?: unknown
  signal?: AbortSignal
}

interface AuthHooks {
  /** Current access token, or null when signed out. */
  token: () => string | null
  /** Called when the API rejects the token (expired / revoked): the app returns to the sign-in screen. */
  onUnauthorized: () => void
}

let auth: AuthHooks = { token: () => null, onUnauthorized: () => {} }

/** Wired up once by AuthProvider; keeps the token out of every call site. */
export function configureAuth(hooks: AuthHooks) {
  auth = hooks
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const data = (await res.json()) as { detail?: unknown }
    if (typeof data.detail === 'string') return data.detail
    if (Array.isArray(data.detail)) return 'Please check the values you entered.'
  } catch {
    /* body was not JSON */
  }
  return `Request failed (${res.status})`
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  const token = auth.token()
  if (token) headers.Authorization = `Bearer ${token}`

  let res: Response
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: opts.method ?? 'GET',
      headers,
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
      signal: opts.signal,
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError(0, 'Cannot reach the support service. Check your connection and try again.')
  }
  if (res.status === 401 && token) auth.onUnauthorized()
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res))
  return (await res.json()) as T
}
