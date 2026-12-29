import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { workspaceApi } from '../lib/api'

// The workspace (mode, live setup, business settings). Switching modes replaces all
// business data, so every query is refreshed afterwards.

export function useWorkspace({ enabled = true } = {}) {
  return useQuery({ queryKey: ['workspace'], queryFn: workspaceApi.get, enabled })
}

export function useWorkspaceOptions({ enabled = true } = {}) {
  return useQuery({ queryKey: ['workspace-options'], queryFn: workspaceApi.options, staleTime: Infinity, enabled })
}

function useRefreshingMutation(mutationFn) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn,
    onSettled: () => queryClient.invalidateQueries({ predicate: (q) => q.queryKey[0] !== 'me' }),
  })
}

export function useStartLiveSetup() {
  return useRefreshingMutation(workspaceApi.startLiveSetup)
}

export function useUpdateBusinessSettings() {
  return useRefreshingMutation(workspaceApi.updateSettings)
}

export function useGoLive() {
  return useRefreshingMutation(workspaceApi.goLive)
}

export function useFullReset() {
  return useRefreshingMutation(workspaceApi.reset)
}
