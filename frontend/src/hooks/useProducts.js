import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { productsApi } from '../lib/api'

export function useProducts(params, { enabled = true } = {}) {
  return useQuery({
    queryKey: ['products', params],
    queryFn: () => productsApi.list(params),
    placeholderData: keepPreviousData,
    enabled,
  })
}

export function useProduct(id) {
  return useQuery({
    queryKey: ['product', String(id)],
    queryFn: () => productsApi.get(id),
    enabled: !!id,
  })
}

export function useProductMovements(id, params) {
  return useQuery({
    queryKey: ['movements', String(id), params],
    queryFn: () => productsApi.movements(id, params),
    enabled: !!id,
    placeholderData: keepPreviousData,
  })
}

/** After any product change, refresh the list, the product and its movement history. */
function useInvalidateProduct() {
  const queryClient = useQueryClient()
  return (product) => {
    queryClient.invalidateQueries({ queryKey: ['products'] })
    if (product?.id) {
      queryClient.setQueryData(['product', String(product.id)], product)
      queryClient.invalidateQueries({ queryKey: ['movements', String(product.id)] })
    }
    // Supplier product counts can change too.
    queryClient.invalidateQueries({ queryKey: ['suppliers'] })
  }
}

export function useCreateProduct() {
  const invalidate = useInvalidateProduct()
  return useMutation({ mutationFn: productsApi.create, onSuccess: invalidate })
}

export function useUpdateProduct(id) {
  const invalidate = useInvalidateProduct()
  return useMutation({ mutationFn: (body) => productsApi.update(id, body), onSuccess: invalidate })
}

export function useSetProductActive(id) {
  const invalidate = useInvalidateProduct()
  return useMutation({
    mutationFn: (active) => (active ? productsApi.activate(id) : productsApi.deactivate(id)),
    onSuccess: invalidate,
  })
}

export function useAdjustStock(id) {
  const invalidate = useInvalidateProduct()
  return useMutation({
    mutationFn: (body) => productsApi.adjust(id, body),
    onSuccess: (result) => invalidate(result.product),
  })
}
