import { Link, useNavigate, useSearchParams } from 'react-router'

import Money from '../components/Money'
import Pagination from '../components/Pagination'
import PurchaseOrderStatusBadge from '../components/PurchaseOrderStatusBadge'
import { EmptyState, ErrorAlert, LoadingState, PageHeader, SyntheticBadge } from '../components/ui'
import { useClock } from '../hooks/useClock'
import { usePurchaseOrders } from '../hooks/usePurchaseOrders'
import { useSupplierOptions } from '../hooks/useSuppliers'
import { errorMessage } from '../lib/api'
import { currencyCode, formatDate, formatNumber } from '../lib/format'
import { PO_STATUS_ORDER, PO_STATUSES } from '../lib/purchaseOrders'

const PAGE_SIZE = 20

export default function PurchaseOrdersPage() {
  const navigate = useNavigate()
  const { data: clock } = useClock()
  const live = clock?.mode === 'LIVE'
  const [params, setParams] = useSearchParams()
  const filters = {
    status: params.get('status') || '',
    supplier_id: params.get('supplier_id') || '',
    page: Number(params.get('page')) || 1,
  }
  const update = (changes, { resetPage = true } = {}) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v === '' || v === null ? next.delete(k) : next.set(k, String(v))))
    if (resetPage) next.delete('page')
    setParams(next, { replace: true })
  }

  const query = usePurchaseOrders({ ...filters, page_size: PAGE_SIZE })
  const suppliers = useSupplierOptions()

  return (
    <>
      <PageHeader
        title="Purchase orders"
        subtitle={`Draft → approved (owner) → ordered → delivered. Costs in ${currencyCode()}${live ? '.' : '; supplier lead times are synthetic.'}`}
        actions={
          <Link to="/purchase-orders/new" className="btn btn-primary">
            New purchase order
          </Link>
        }
      />

      <div className="card mb-4 grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <select className="input" value={filters.status} onChange={(e) => update({ status: e.target.value })} aria-label="Status">
          <option value="">All statuses</option>
          {PO_STATUS_ORDER.map((s) => (
            <option key={s} value={s}>
              {PO_STATUSES[s].label}
            </option>
          ))}
        </select>
        <select className="input" value={filters.supplier_id} onChange={(e) => update({ supplier_id: e.target.value })} aria-label="Supplier">
          <option value="">All suppliers</option>
          {suppliers.data?.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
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
          <EmptyState title="No purchase orders">{filters.status || filters.supplier_id ? 'Try clearing the filters.' : 'Create a draft to order stock from a supplier.'}</EmptyState>
        ) : (
          <div className={`overflow-x-auto ${query.isPlaceholderData ? 'opacity-60' : ''}`}>
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">Order</th>
                  <th className="th">Supplier</th>
                  <th className="th">Status</th>
                  <th className="th text-right">Items</th>
                  <th className="th text-right">Units</th>
                  <th className="th text-right">Total cost</th>
                  <th className="th">Expected</th>
                  <th className="th">Ordered</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {query.data.items.map((po) => (
                  <tr key={po.id} className="cursor-pointer hover:bg-slate-50" onClick={() => navigate(`/purchase-orders/${po.id}`)}>
                    <td className="td font-mono text-xs font-medium text-slate-900">
                      <Link to={`/purchase-orders/${po.id}`} onClick={(e) => e.stopPropagation()} className="hover:text-indigo-600">
                        {po.number}
                      </Link>
                    </td>
                    <td className="td">
                      <span className="inline-flex items-center gap-1.5">
                        {po.supplier.name} {po.supplier.is_synthetic && <SyntheticBadge what="This supplier" />}
                      </span>
                    </td>
                    <td className="td">
                      <PurchaseOrderStatusBadge status={po.status} />
                    </td>
                    <td className="td text-right tabular-nums">{formatNumber(po.item_count)}</td>
                    <td className="td text-right tabular-nums">{formatNumber(po.total_units)}</td>
                    <td className="td text-right">
                      <Money value={po.total_cost} currency={po.currency} />
                    </td>
                    <td className="td whitespace-nowrap">{po.status === 'DELIVERED' ? `Arrived ${formatDate(po.delivered_at)}` : formatDate(po.expected_arrival)}</td>
                    <td className="td whitespace-nowrap">{formatDate(po.ordered_at)}</td>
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
