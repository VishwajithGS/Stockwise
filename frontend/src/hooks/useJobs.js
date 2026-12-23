import { useQuery } from '@tanstack/react-query'

import { jobsApi } from '../lib/api'

/** Recent background job runs (managers). Polls while one of them is unfinished. */
export function useJobs(params = {}) {
  return useQuery({
    queryKey: ['jobs', params],
    queryFn: () => jobsApi.list(params),
    refetchInterval: (query) => (query.state.data?.some((j) => !j.is_finished) ? 2000 : false),
  })
}
