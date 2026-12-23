import { useQuery } from '@tanstack/react-query'

import { settingsApi } from '../lib/api'

export function useSettings() {
  return useQuery({ queryKey: ['settings'], queryFn: settingsApi.get, staleTime: 5 * 60_000 })
}

export function useCleaningReport({ enabled = true } = {}) {
  return useQuery({ queryKey: ['cleaning-report'], queryFn: settingsApi.cleaningReport, staleTime: Infinity, enabled })
}
