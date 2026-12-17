import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { authApi, setUnauthorizedHandler, tokenStore } from '../lib/api'
import { hasRole } from '../lib/roles'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const queryClient = useQueryClient()
  const [token, setToken] = useState(() => tokenStore.get())

  const meQuery = useQuery({
    queryKey: ['me'],
    queryFn: authApi.me,
    enabled: !!token,
    staleTime: 5 * 60_000,
  })

  const logout = useCallback(() => {
    tokenStore.clear()
    setToken(null)
    queryClient.clear()
  }, [queryClient])

  // The Axios interceptor calls this when a request comes back 401.
  useEffect(() => {
    setUnauthorizedHandler(logout)
    return () => setUnauthorizedHandler(null)
  }, [logout])

  const login = useCallback(
    async (email, password) => {
      const result = await authApi.login(email, password)
      tokenStore.set(result.access_token)
      queryClient.setQueryData(['me'], result.user)
      setToken(result.access_token)
      return result.user
    },
    [queryClient],
  )

  const value = useMemo(() => {
    const user = token ? meQuery.data ?? null : null
    return {
      user,
      isLoading: !!token && meQuery.isPending,
      login,
      logout,
      can: (roles) => hasRole(user, roles),
    }
  }, [token, meQuery.data, meQuery.isPending, login, logout])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>')
  return ctx
}
