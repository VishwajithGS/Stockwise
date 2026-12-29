import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { alertsApi, recommendationsApi, whatIfApi } from '../lib/api'

// Recommendations and alerts change when the decisions job finishes (chained after
// every clock advance); the layout's useRefreshWhenClockJobEnds refreshes then.

/** Pass null to skip (for example for roles that can't see recommendations). */
export function useRecommendations(params) {
  return useQuery({
    queryKey: ['recommendations', 'list', params],
    queryFn: () => recommendationsApi.list(params),
    enabled: params !== null,
    placeholderData: keepPreviousData,
  })
}

export function useDecisionStatus() {
  return useQuery({ queryKey: ['recommendations', 'status'], queryFn: recommendationsApi.status })
}

export function useProductDecision(productId, enabled = true) {
  return useQuery({
    queryKey: ['recommendations', 'product', String(productId)],
    queryFn: () => recommendationsApi.productDecision(productId),
    enabled: !!productId && enabled,
  })
}

/** The reorder formula with another service level (nothing is saved). */
export function useRecalculate(recId, serviceLevel, enabled) {
  return useQuery({
    queryKey: ['recommendations', 'recalculate', recId, serviceLevel],
    queryFn: () => recommendationsApi.recalculate(recId, serviceLevel),
    enabled: !!recId && enabled,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })
}

function useInvalidateDecisions() {
  const queryClient = useQueryClient()
  return () => {
    queryClient.invalidateQueries({ queryKey: ['recommendations'] })
    queryClient.invalidateQueries({ queryKey: ['alerts'] })
  }
}

export function useDismissRecommendation() {
  const invalidate = useInvalidateDecisions()
  return useMutation({ mutationFn: recommendationsApi.dismiss, onSuccess: invalidate })
}

export function useCreatePurchaseOrders() {
  const invalidate = useInvalidateDecisions()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: recommendationsApi.createPurchaseOrders,
    onSuccess: () => {
      invalidate()
      queryClient.invalidateQueries({ queryKey: ['purchase-orders'] })
      queryClient.invalidateQueries({ queryKey: ['products'] })
    },
  })
}

/** Queue a decisions run. It holds the clock lock, so the clock is refreshed (and polled). */
export function useRefreshDecisions() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: recommendationsApi.refresh,
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['clock'] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
}

// ---------- alerts ----------

export function useAlerts(params) {
  return useQuery({
    queryKey: ['alerts', 'list', params],
    queryFn: () => alertsApi.list(params),
    placeholderData: keepPreviousData,
  })
}

export function useUnreadAlerts() {
  return useQuery({ queryKey: ['alerts', 'unread'], queryFn: alertsApi.unreadCount, refetchInterval: 60_000 })
}

export function useMarkAlertRead() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: alertsApi.markRead,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['alerts'] }),
  })
}

export function useMarkAllAlertsRead() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: alertsApi.markAllRead,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['alerts'] }),
  })
}

// ---------- what-if ----------

export function useWhatIfDefaults(productId) {
  return useQuery({
    queryKey: ['what-if', 'defaults', String(productId)],
    queryFn: () => whatIfApi.defaults(productId),
    enabled: !!productId,
  })
}

export function useRunWhatIf() {
  return useMutation({ mutationFn: whatIfApi.run })
}
