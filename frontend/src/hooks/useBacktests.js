import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { backtestsApi } from '../lib/api'

const running = (status) => status === 'PENDING' || status === 'RUNNING'

export function useBacktestDefaults() {
  return useQuery({ queryKey: ['backtests', 'defaults'], queryFn: backtestsApi.defaults })
}

/** Past runs. Polls while a backtest is running. */
export function useBacktests() {
  return useQuery({
    queryKey: ['backtests', 'list'],
    queryFn: backtestsApi.list,
    refetchInterval: (query) => (query.state.data?.active_job ? 3000 : false),
  })
}

/** One run. Polls every 2 s until its job has finished. */
export function useBacktest(id) {
  return useQuery({
    queryKey: ['backtests', 'run', String(id)],
    queryFn: () => backtestsApi.get(id),
    enabled: !!id,
    refetchInterval: (query) => (running(query.state.data?.status) ? 2000 : false),
  })
}

export function useBacktestProducts(id, enabled) {
  return useQuery({
    queryKey: ['backtests', 'products', String(id)],
    queryFn: () => backtestsApi.products(id),
    enabled: !!id && enabled,
  })
}

export function useBacktestSeries(id, productId, enabled) {
  return useQuery({
    queryKey: ['backtests', 'series', String(id), String(productId)],
    queryFn: () => backtestsApi.series(id, productId),
    enabled: !!id && !!productId && enabled,
    placeholderData: keepPreviousData,
  })
}

export function useStartBacktest() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: backtestsApi.start,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['backtests'] }),
  })
}

export const isRunning = running
