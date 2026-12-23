import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { lostSalesApi, salesApi } from '../lib/api'

export function useSales(params) {
  return useQuery({
    queryKey: ['sales', params],
    queryFn: () => salesApi.list(params),
    placeholderData: keepPreviousData,
  })
}

export function useLostSales(params, { enabled = true } = {}) {
  return useQuery({
    queryKey: ['lost-sales', params],
    queryFn: () => lostSalesApi.list(params),
    placeholderData: keepPreviousData,
    enabled,
  })
}

/** Sales change stock, so product queries are refreshed too. */
function useInvalidateAfterSale() {
  const queryClient = useQueryClient()
  return () => {
    queryClient.invalidateQueries({ queryKey: ['sales'] })
    queryClient.invalidateQueries({ queryKey: ['products'] })
    queryClient.invalidateQueries({ queryKey: ['product'] })
    queryClient.invalidateQueries({ queryKey: ['movements'] })
  }
}

export function useRecordSale() {
  const onSuccess = useInvalidateAfterSale()
  return useMutation({ mutationFn: salesApi.create, onSuccess })
}

export function useImportPreview() {
  return useMutation({ mutationFn: salesApi.importPreview })
}

export function useImportConfirm() {
  const onSuccess = useInvalidateAfterSale()
  return useMutation({ mutationFn: salesApi.importConfirm, onSuccess })
}
