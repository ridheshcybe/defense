import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { ApiClient } from '../api/client'
import type { Role, User } from '../api/types'

const TOKEN_KEY = 'sf.token'

interface AuthState {
  user: User | null
  client: ApiClient
  loading: boolean
  login: (username: string, password: string) => Promise<void>
  logout: () => void
}

const Ctx = createContext<AuthState | null>(null)

export function AuthProvider({ children, client: injected }: { children: ReactNode; client?: ApiClient }) {
  const client = useMemo(
    () => injected ?? new ApiClient({ token: sessionStorage.getItem(TOKEN_KEY) }),
    [injected],
  )
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(Boolean(client.token))

  useEffect(() => {
    if (!client.token) return
    client.me()
      .then(setUser)
      .catch(() => { client.setToken(null); sessionStorage.removeItem(TOKEN_KEY) })
      .finally(() => setLoading(false))
  }, [client])

  const login = useCallback(async (username: string, password: string) => {
    const r = await client.login(username, password)
    client.setToken(r.token)
    sessionStorage.setItem(TOKEN_KEY, r.token)
    setUser(r.user)
  }, [client])

  const logout = useCallback(() => {
    client.setToken(null)
    sessionStorage.removeItem(TOKEN_KEY)
    setUser(null)
  }, [client])

  return <Ctx.Provider value={{ user, client, loading, login, logout }}>{children}</Ctx.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthState {
  const v = useContext(Ctx)
  if (!v) throw new Error('useAuth must be used inside <AuthProvider>')
  return v
}

/** What each role may do in the UI. Mirrors backend RBAC (docs/API_CONTRACT.md). */
// eslint-disable-next-line react-refresh/only-export-components
export const can = {
  createAoi: (r: Role) => r === 'analyst' || r === 'admin',
  predict: (r: Role) => r === 'analyst' || r === 'admin',
  changeStatus: (r: Role) => r !== 'decision_maker',
  switchView: (r: Role) => r === 'admin',
}
