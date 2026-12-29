import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { forecastApi } from '../lib/api'

// Forecasts change only when a clock or forecast job finishes; the layout's
// useRefreshWhenClockJobEnds refreshes every query then.

export function useForecastOverview() {
  return useQuery({ queryKey: ['forecasts', 'overview'], queryFn: forecastApi.overview })
}

export function useProductForecast(productId, horizon) {
  return useQuery({
    queryKey: ['forecasts', 'product', String(productId), horizon],
    queryFn: () => forecastApi.product(productId, horizon),
    enabled: !!productId,
    placeholderData: keepPreviousData,
  })
}

export function useForecastExplanation(productId, horizon) {
  return useQuery({
    queryKey: ['forecasts', 'explanation', String(productId), horizon],
    queryFn: () => forecastApi.explanation(productId, horizon),
    enabled: !!productId,
    placeholderData: keepPreviousData,
  })
}

export function useModelPerformance() {
  return useQuery({ queryKey: ['forecasts', 'performance'], queryFn: forecastApi.performance })
}

export function useForecastAccuracy(params) {
  return useQuery({
    queryKey: ['forecasts', 'accuracy', params],
    queryFn: () => forecastApi.accuracy(params),
    placeholderData: keepPreviousData,
  })
}

export function useForecastEvaluation() {
  return useQuery({ queryKey: ['forecasts', 'evaluation'], queryFn: forecastApi.evaluation })
}

/** Queue a retrain. It holds the clock lock, so the clock is refreshed (and polled). */
export function useRetrainForecasts() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: forecastApi.train,
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['clock'] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
}
