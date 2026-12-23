import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { analyticsApi } from '../lib/api'

const opts = (enabled) => ({ placeholderData: keepPreviousData, enabled })

export function useSalesAnalytics(params, { enabled = true } = {}) {
  return useQuery({ queryKey: ['analytics', 'sales', params], queryFn: () => analyticsApi.sales(params), ...opts(enabled) })
}

export function useFinancialAnalytics(params, { enabled = true } = {}) {
  return useQuery({ queryKey: ['analytics', 'financial', params], queryFn: () => analyticsApi.financial(params), ...opts(enabled) })
}

export function useInventoryHealth(params, { enabled = true } = {}) {
  return useQuery({ queryKey: ['analytics', 'health', params], queryFn: () => analyticsApi.health(params), ...opts(enabled) })
}

export function useSeasonality(params, { enabled = true } = {}) {
  return useQuery({ queryKey: ['analytics', 'seasonality', params], queryFn: () => analyticsApi.seasonality(params), ...opts(enabled) })
}

/** Latest market basket run; polls while a run is queued or running. */
export function useBasketStatus({ enabled = true } = {}) {
  return useQuery({
    queryKey: ['basket', 'status'],
    queryFn: analyticsApi.basketStatus,
    enabled,
    refetchInterval: (query) => (query.state.data?.active_job ? 1500 : false),
  })
}

export function useBasketRules(params, { enabled = true } = {}) {
  return useQuery({ queryKey: ['basket', 'rules', params], queryFn: () => analyticsApi.basketRules(params), ...opts(enabled) })
}

export function useFrequentlyBoughtWith(productId, { enabled = true } = {}) {
  return useQuery({
    queryKey: ['basket', 'fbw', String(productId)],
    queryFn: () => analyticsApi.frequentlyBoughtWith(productId),
    enabled: enabled && !!productId,
  })
}

/** Queue a basket run. The job holds the clock lock, so the clock is refreshed too. */
export function useRunBasket() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: analyticsApi.basketRun,
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['basket'] })
      queryClient.invalidateQueries({ queryKey: ['clock'] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
}
