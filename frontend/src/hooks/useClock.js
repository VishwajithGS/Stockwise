import { useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { authApi, clockApi } from '../lib/api'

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
export function useRefreshWhenClockJobEnds() {
  const queryClient = useQueryClient()
  const { data } = useClock()
  // "<job id>:<status>" of the latest clock job. A change to a finished job
  // means the timeline moved, even if the job ran between two polls.
  const lastSeen = useRef(undefined)

  useEffect(() => {
    if (!data) return
    const job = data.last_job
    const key = job ? `${job.id}:${job.status}` : null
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
