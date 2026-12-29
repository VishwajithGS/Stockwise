import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import Money from '../components/Money'
import Pagination from '../components/Pagination'
import SortableHeader from '../components/SortableHeader'
import { EmptyState, ErrorAlert, LoadingState, PageHeader, StatusBadge, SyntheticBadge } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useCategories } from '../hooks/useCategories'
import { useDebounce } from '../hooks/useDebounce'
import { useProducts } from '../hooks/useProducts'
import { useSupplierOptions } from '../hooks/useSuppliers'
import { errorMessage } from '../lib/api'
import { currencyCode, formatNumber } from '../lib/format'
import { MANAGERS } from '../lib/roles'

const PAGE_SIZE = 20

export default function ProductsPage() {
  const { can } = useAuth()
  const isManager = can(MANAGERS)
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()

  // Filters live in the URL so they survive reloads and back/forward.
  const filters = {
    search: params.get('search') || '',
    category_id: params.get('category_id') || '',
    supplier_id: params.get('supplier_id') || '',
    status: params.get('status') || 'active',
    sort: params.get('sort') || 'name',
    page: Number(params.get('page')) || 1,
  }

  const update = (changes, { resetPage = true } = {}) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v === '' || v === null ? next.delete(k) : next.set(k, String(v))))
    if (resetPage) next.delete('page')
    setParams(next, { replace: true })
  }

  const [searchInput, setSearchInput] = useState(filters.search)
  const debouncedSearch = useDebounce(searchInput)
  useEffect(() => {
    if (debouncedSearch !== filters.search) update({ search: debouncedSearch })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedSearch])

  const query = useProducts({ ...filters, page_size: PAGE_SIZE })
  const categories = useCategories()
  const suppliers = useSupplierOptions({ enabled: isManager })

  return (
    <>
      <PageHeader
        title="Products"
        subtitle={`Prices and costs in ${currencyCode()}.`}
        actions={
          isManager && (
            <Link to="/products/new" className="btn btn-primary">
              New product
            </Link>
          )
        }
      />

      <div className="card mb-4 grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <input
          className="input"
          type="search"
          placeholder="Search SKU or name…"
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
          aria-label="Search products"
        />
        <select className="input" value={filters.category_id} onChange={(e) => update({ category_id: e.target.value })} aria-label="Category">
          <option value="">All categories</option>
          {categories.data?.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        {isManager ? (
          <select className="input" value={filters.supplier_id} onChange={(e) => update({ supplier_id: e.target.value })} aria-label="Supplier">
            <option value="">All suppliers</option>
            {suppliers.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        ) : (
          <div className="hidden lg:block" />
        )}
        <select className="input" value={filters.status} onChange={(e) => update({ status: e.target.value })} aria-label="Status">
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
          <option value="all">All statuses</option>
        </select>
      </div>

      <div className="card overflow-hidden">
        {query.isError ? (
          <div className="p-4">
            <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
          </div>
        ) : query.isPending ? (
          <LoadingState />
        ) : query.data.items.length === 0 ? (
          <EmptyState title="No products found">
            {filters.search || filters.category_id || filters.supplier_id ? 'Try clearing the filters.' : isManager ? 'Add your first product to get started.' : null}
          </EmptyState>
        ) : (
          <div className={`overflow-x-auto ${query.isPlaceholderData ? 'opacity-60' : ''}`}>
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <SortableHeader field="sku" label="SKU" sort={filters.sort} onSort={(sort) => update({ sort })} />
                  <SortableHeader field="name" label="Name" sort={filters.sort} onSort={(sort) => update({ sort })} />
                  <th className="th">Category</th>
                  <th className="th">Supplier</th>
                  <SortableHeader field="unit_price" label="Price" align="right" sort={filters.sort} onSort={(sort) => update({ sort })} />
                  <SortableHeader field="unit_cost" label="Cost" align="right" sort={filters.sort} onSort={(sort) => update({ sort })} />
                  <SortableHeader field="current_stock" label="Stock" align="right" sort={filters.sort} onSort={(sort) => update({ sort })} />
                  <th className="th">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {query.data.items.map((p) => (
                  <tr key={p.id} className="cursor-pointer hover:bg-slate-50" onClick={() => navigate(`/products/${p.id}`)}>
                    <td className="td font-mono text-xs">{p.sku}</td>
                    <td className="td font-medium text-slate-900">
                      <Link to={`/products/${p.id}`} onClick={(e) => e.stopPropagation()} className="hover:text-indigo-600">
                        {p.name}
                      </Link>
                    </td>
                    <td className="td">{p.category?.name ?? <span className="text-slate-400">—</span>}</td>
                    <td className="td">{p.supplier?.name ?? <span className="text-slate-400">—</span>}</td>
                    <td className="td text-right">
                      <Money value={p.unit_price} currency={p.currency} />
                    </td>
                    <td className="td text-right">
                      <span className="inline-flex items-center gap-1.5">
                        {p.is_synthetic_cost && <SyntheticBadge what="This cost" />}
                        <Money value={p.unit_cost} currency={p.currency} />
                      </span>
                    </td>
                    <td className={`td text-right tabular-nums font-medium ${p.current_stock === 0 ? 'text-red-600' : ''}`}>
                      {formatNumber(p.current_stock)}
                    </td>
                    <td className="td">
                      <StatusBadge active={p.is_active} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {query.data && query.data.total > 0 && (
          <Pagination page={filters.page} pageSize={PAGE_SIZE} total={query.data.total} onPageChange={(page) => update({ page }, { resetPage: false })} />
        )}
      </div>
    </>
  )
}
