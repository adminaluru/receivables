import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { api, setUnauthorizedHandler, tokenStore } from '../api/client'
import type { MeOut } from '../api/types'
import { AuthContext } from './useAuth'

/** Who is signed in: null without a token, or when the token no longer works (then it is cleared). */
async function currentUser(): Promise<MeOut | null> {
  if (!tokenStore.get()) return null
  try {
    return await api.me()
  } catch {
    tokenStore.clear()
    return null
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<MeOut | null>(null)
  const [loading, setLoading] = useState(true)

  const logout = useCallback(() => {
    tokenStore.clear()
    setUser(null)
  }, [])

  const refresh = useCallback(async () => {
    setUser(await currentUser())
  }, [])

  useEffect(() => {
    setUnauthorizedHandler(logout)
    void currentUser().then((u) => {
      setUser(u)
      setLoading(false)
    })
  }, [logout])

  const login = useCallback(async (email: string, password: string) => {
    const tok = await api.login(email, password)
    tokenStore.set(tok.access_token)
    const me = await api.me()
    setUser(me)
    return me
  }, [])

  const value = useMemo(() => ({ user, loading, login, logout, refresh }), [user, loading, login, logout, refresh])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
