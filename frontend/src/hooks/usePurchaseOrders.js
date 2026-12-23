import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { purchaseOrdersApi } from '../lib/api'

export function usePurchaseOrders(params) {
  return useQuery({
    queryKey: ['purchase-orders', params],
    queryFn: () => purchaseOrdersApi.list(params),
    placeholderData: keepPreviousData,
  })
}

export function usePurchaseOrder(id) {
  return useQuery({
    queryKey: ['purchase-order', String(id)],
    queryFn: () => purchaseOrdersApi.get(id),
    enabled: !!id,
  })
}

/** Orders change on-order quantities (and stock, when delivered). */
function useInvalidatePurchaseOrders() {
  const queryClient = useQueryClient()
  return (po) => {
    if (po?.id) queryClient.setQueryData(['purchase-order', String(po.id)], po)
    queryClient.invalidateQueries({ queryKey: ['purchase-orders'] })
    queryClient.invalidateQueries({ queryKey: ['products'] })
    queryClient.invalidateQueries({ queryKey: ['product'] })
    queryClient.invalidateQueries({ queryKey: ['movements'] })
  }
}

export function useCreatePurchaseOrder() {
  const onSuccess = useInvalidatePurchaseOrders()
  return useMutation({ mutationFn: purchaseOrdersApi.create, onSuccess })
}

export function useUpdatePurchaseOrder(id) {
  const onSuccess = useInvalidatePurchaseOrders()
  return useMutation({ mutationFn: (body) => purchaseOrdersApi.update(id, body), onSuccess })
}

/** action: approve | mark-ordered | mark-delivered | cancel */
export function usePurchaseOrderAction(id) {
  const onSuccess = useInvalidatePurchaseOrders()
  return useMutation({ mutationFn: ({ action, note }) => purchaseOrdersApi.act(id, action, note), onSuccess })
}
