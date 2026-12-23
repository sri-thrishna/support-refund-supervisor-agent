import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { ApiError, configureAuth } from '../api/client'
import { supportApi } from '../api/support'
import { AuthContext, type AuthState } from './context'
import { CALLBACK_PATH, completeLogin, LoginError, startLogin, type TokenSet } from './oidc'

const SESSION_KEY = 'oidc_session'

/*
 * Tokens live in memory plus sessionStorage, so a reload keeps you signed in but closing the tab signs you out.
 * Any script on the page could read them (XSS), which is why the app has no third-party scripts and tokens are
 * short-lived. A backend-for-frontend with an HttpOnly cookie is the stricter alternative.
 */
let session: TokenSet | null = null

function loadSession(): TokenSet | null {
  try {
    const s = JSON.parse(sessionStorage.getItem(SESSION_KEY) ?? 'null') as TokenSet | null
    return s && s.expiresAt > Date.now() ? s : null
  } catch {
    return null
  }
}

function saveSession(s: TokenSet | null) {
  session = s
  if (s) sessionStorage.setItem(SESSION_KEY, JSON.stringify(s))
  else sessionStorage.removeItem(SESSION_KEY)
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: 'loading' })

  const signOut = useCallback((message?: string) => {
    saveSession(null)
    setState({ status: 'signed_out', message })
  }, [])

  useEffect(() => {
    configureAuth({
      token: () => (session && session.expiresAt > Date.now() ? session.accessToken : null),
      onUnauthorized: () => signOut('Your session has ended. Please sign in again.'),
    })
  }, [signOut])

  // Bootstrap: finish a redirect from the IdP, or resume a stored session.
  useEffect(() => {
    let cancelled = false
    const run = async () => {
      try {
        if (window.location.pathname === CALLBACK_PATH) {
          const cfg = await supportApi.authConfig()
          try {
            const { tokens, returnTo } = await completeLogin(cfg, window.location.href)
            saveSession(tokens)
            window.history.replaceState(null, '', returnTo.startsWith('/') ? returnTo : '/') // drop ?code= from the URL
          } catch (e) {
            window.history.replaceState(null, '', '/')
            throw e
          }
        } else {
          session = loadSession()
        }
        if (!session) {
          if (!cancelled) setState({ status: 'signed_out' })
          return
        }
        const user = await supportApi.me() // the API, not the browser, decides who you are
        if (!cancelled) setState({ status: 'signed_in', user })
      } catch (e) {
        if (cancelled) return
        saveSession(null)
        const message = e instanceof LoginError || e instanceof ApiError ? e.message : 'Sign-in failed. Please try again.'
        setState({ status: 'signed_out', message })
      }
    }
    void run()
    return () => {
      cancelled = true
    }
  }, [])

  // Access tokens are short-lived: return to the sign-in screen when this one runs out.
  useEffect(() => {
    if (state.status !== 'signed_in' || !session) return
    const t = setTimeout(() => signOut('Your session expired. Please sign in again.'), Math.max(0, session.expiresAt - Date.now()))
    return () => clearTimeout(t)
  }, [state, signOut])

  const signIn = useCallback(async () => {
    try {
      const cfg = await supportApi.authConfig()
      await startLogin(cfg, window.location.pathname + window.location.search)
    } catch (e) {
      setState({ status: 'signed_out', message: e instanceof Error ? e.message : 'Could not start sign-in.' })
    }
  }, [])

  const value = useMemo(() => ({ state, signIn, signOut: () => signOut() }), [state, signIn, signOut])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
