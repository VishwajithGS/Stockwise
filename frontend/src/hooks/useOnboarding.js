import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { jobsApi, onboardingApi } from '../lib/api'

// Onboarding (live mode): wizard status, templates, readiness, the import steps and
// "Evaluate on my data". Imports change business data, so a confirmed import
// refreshes every query (except the signed-in user).

export function useOnboardingStatus({ enabled = true } = {}) {
  return useQuery({ queryKey: ['onboarding', 'status'], queryFn: onboardingApi.status, enabled })
}

export function useTemplates() {
  return useQuery({ queryKey: ['onboarding', 'templates'], queryFn: onboardingApi.templates, staleTime: Infinity })
}

export function useReadiness(params, { enabled = true } = {}) {
  return useQuery({
    queryKey: ['onboarding', 'readiness', params],
    queryFn: () => onboardingApi.readiness(params),
    placeholderData: (previous) => previous,
    enabled,
  })
}

export function useInspect() {
  return useMutation({ mutationFn: ({ kind, file, sheet }) => onboardingApi.inspect(kind, file, sheet) })
}

export function usePreview() {
  return useMutation({ mutationFn: ({ kind, file, options }) => onboardingApi.preview(kind, file, options) })
}

function useRefreshAll() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ predicate: (q) => q.queryKey[0] !== 'me' })
}

export function useConfirmImport() {
  const refresh = useRefreshAll()
  return useMutation({
    mutationFn: ({ kind, file, options }) => onboardingApi.confirm(kind, file, options),
    onSuccess: refresh,
  })
}

export function useEvaluate() {
  const refresh = useRefreshAll()
  return useMutation({ mutationFn: onboardingApi.evaluate, onSuccess: refresh })
}

/** One job, polled every second until it finishes; then every query is refreshed. */
export function useJob(jobId) {
  const queryClient = useQueryClient()
  return useQuery({
    queryKey: ['jobs', 'one', jobId],
    queryFn: async () => {
      const job = await jobsApi.get(jobId)
      if (job.is_finished) queryClient.invalidateQueries({ predicate: (q) => !['me', 'jobs'].includes(q.queryKey[0]) })
      return job
    },
    enabled: jobId != null,
    refetchInterval: (query) => (query.state.data?.is_finished ? false : 1000),
  })
}
