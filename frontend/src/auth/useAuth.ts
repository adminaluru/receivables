// The signed-in user, as AuthProvider (AuthContext.tsx) shares it. Kept apart from the provider
// component so that file exports only components (fast refresh).
import { createContext, useContext } from 'react'
import type { MeOut } from '../api/types'

export interface AuthState {
  user: MeOut | null
  loading: boolean
  login: (email: string, password: string) => Promise<MeOut>
  logout: () => void
  refresh: () => Promise<void>
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>')
  return ctx
}
