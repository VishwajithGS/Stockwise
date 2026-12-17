import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { suppliersApi } from '../lib/api'

export function useSuppliers(params) {
  return useQuery({
    queryKey: ['suppliers', params],
    queryFn: () => suppliersApi.list(params),
    placeholderData: keepPreviousData,
  })
}

/** Suppliers for dropdowns (first 100, alphabetical). */
export function useSupplierOptions({ enabled = true } = {}) {
  return useQuery({
    queryKey: ['suppliers', { page_size: 100 }],
    queryFn: () => suppliersApi.list({ page_size: 100 }),
    select: (data) => data.items,
    enabled,
  })
}

function useInvalidateSuppliers() {
  const queryClient = useQueryClient()
  return () => {
    queryClient.invalidateQueries({ queryKey: ['suppliers'] })
    // Product rows show supplier names.
    queryClient.invalidateQueries({ queryKey: ['products'] })
    queryClient.invalidateQueries({ queryKey: ['product'] })
  }
}

export function useCreateSupplier() {
  const onSuccess = useInvalidateSuppliers()
  return useMutation({ mutationFn: suppliersApi.create, onSuccess })
}

export function useUpdateSupplier() {
  const onSuccess = useInvalidateSuppliers()
  return useMutation({ mutationFn: ({ id, body }) => suppliersApi.update(id, body), onSuccess })
}

export function useDeleteSupplier() {
  const onSuccess = useInvalidateSuppliers()
  return useMutation({ mutationFn: suppliersApi.remove, onSuccess })
}
