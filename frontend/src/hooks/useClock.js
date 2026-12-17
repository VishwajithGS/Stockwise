import { useQuery } from '@tanstack/react-query'

import { authApi, clockApi } from '../lib/api'

/** The simulated "today" from the backend's simulation clock. */
export function useClock() {
  return useQuery({ queryKey: ['clock'], queryFn: clockApi.get })
}

export function useSetupStatus() {
  return useQuery({ queryKey: ['setup-status'], queryFn: authApi.setupStatus, staleTime: 0 })
}
