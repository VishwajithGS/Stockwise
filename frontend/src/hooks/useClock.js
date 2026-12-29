import { useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { authApi, clockApi } from '../lib/api'
import { setDefaultCurrency } from '../lib/format'

/**
 * The simulated "today" from the backend's simulation clock. While a clock job
 * (advance or reset) runs, it is polled every second for progress.
 */
export function useClock() {
  return useQuery({
    queryKey: ['clock'],
    queryFn: clockApi.get,
    refetchInterval: (query) => (query.state.data?.is_running ? 1000 : false),
  })
}

/**
 * Mount once (in the layout): when a clock job finishes, every query is
 * refreshed, because sales, stock, lost sales and purchase orders all change.
 */
/**
 * Mount once (in the layout): money is formatted in the business currency (GBP in
 * simulation, the business's own when live). Returns the clock's mode.
 */
export function useBusinessCurrency() {
  const { data } = useClock()
  setDefaultCurrency(data?.currency)
  return data?.mode
}

export function useRefreshWhenClockJobEnds() {
  const queryClient = useQueryClient()
  const { data } = useClock()
  // "<job id>:<status>" of the latest clock job and of the job chained after it
  // (forecasts). A change while nothing runs means the data moved, even if the
  // jobs ran between two polls.
  const lastSeen = useRef(undefined)

  useEffect(() => {
    if (!data) return
    const job = data.last_job
    const next = data.followup_job
    const key = job ? `${job.id}:${job.status}|${next ? `${next.id}:${next.status}` : '-'}` : null
    if (lastSeen.current !== undefined && key !== lastSeen.current && job?.is_finished && !data.is_running) {
      queryClient.invalidateQueries({ predicate: (q) => q.queryKey[0] !== 'me' })
    }
    lastSeen.current = key
  }, [data, queryClient])
}

function useClockJob(mutationFn) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn,
    // The job has been queued: fetch the clock so polling starts at once. Not
    // awaited, so the caller's onSuccess sees the job before the clock refetch.
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['clock'] })
    },
    onError: () => {
      queryClient.invalidateQueries({ queryKey: ['clock'] })
    },
  })
}

export function useAdvanceClock() {
  return useClockJob(clockApi.advance)
}

export function useSetStartDate() {
  return useClockJob(clockApi.setStartDate)
}

export function useSetupStatus() {
  return useQuery({ queryKey: ['setup-status'], queryFn: authApi.setupStatus, staleTime: 0 })
}
