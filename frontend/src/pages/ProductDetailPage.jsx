import { useState } from 'react'
import { Link, useParams } from 'react-router'

import AdjustStockModal from '../components/AdjustStockModal'
import Money from '../components/Money'
import Pagination from '../components/Pagination'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader, StatusBadge, SyntheticBadge } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useProduct, useProductMovements, useSetProductActive } from '../hooks/useProducts'
import { errorCode, errorMessage } from '../lib/api'
import { formatDateTime, formatNumber, formatPercent } from '../lib/format'
import { MANAGERS } from '../lib/roles'
import NotFoundPage from './NotFoundPage'

const REASON_TONES = { SALE: 'blue', DELIVERY: 'green', ADJUSTMENT: 'amber', INITIAL: 'slate' }
const MOVEMENTS_PAGE_SIZE = 15

function Detail({ label, children }) {
  return (
    <div>
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-1 text-sm text-slate-900">{children}</dd>
    </div>
  )
}

function MovementHistory({ productId }) {
  const [page, setPage] = useState(1)
  const query = useProductMovements(productId, { page, page_size: MOVEMENTS_PAGE_SIZE })

  return (
    <div className="card overflow-hidden">
      <div className="border-b border-slate-200 px-4 py-3">
        <h2 className="font-semibold text-slate-900">Stock movement history</h2>
        <p className="text-xs text-slate-500">Every stock change, newest first. Dates come from the simulation clock.</p>
      </div>
      {query.isError ? (
        <div className="p-4">
          <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
        </div>
      ) : query.isPending ? (
        <LoadingState />
      ) : query.data.items.length === 0 ? (
        <EmptyState title="No stock movements yet" />
      ) : (
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200">
            <thead className="bg-slate-50">
              <tr>
                <th className="th">When</th>
                <th className="th">Type</th>
                <th className="th text-right">Change</th>
                <th className="th text-right">Balance</th>
                <th className="th">Reason / note</th>
                <th className="th">Reference</th>
                <th className="th">By</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {query.data.items.map((m) => (
                <tr key={m.id}>
                  <td className="td whitespace-nowrap">{formatDateTime(m.occurred_at)}</td>
                  <td className="td">
                    <Badge tone={REASON_TONES[m.reason]}>{m.reason}</Badge>
                  </td>
                  <td className={`td text-right font-medium tabular-nums ${m.change > 0 ? 'text-emerald-700' : 'text-red-600'}`}>
                    {m.change > 0 ? `+${formatNumber(m.change)}` : formatNumber(m.change)}
                  </td>
                  <td className="td text-right tabular-nums">{formatNumber(m.balance_after)}</td>
                  <td className="td max-w-xs">{m.note || <span className="text-slate-400">—</span>}</td>
                  <td className="td font-mono text-xs">{m.reference_id || <span className="text-slate-400">—</span>}</td>
                  <td className="td">{m.user?.name || <span className="text-slate-400">System</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {query.data && query.data.total > MOVEMENTS_PAGE_SIZE && (
        <Pagination page={page} pageSize={MOVEMENTS_PAGE_SIZE} total={query.data.total} onPageChange={setPage} />
      )}
    </div>
  )
}

export default function ProductDetailPage() {
  const { id } = useParams()
  const { can } = useAuth()
  const isManager = can(MANAGERS)
  const query = useProduct(id)
  const setActive = useSetProductActive(id)
  const [adjustOpen, setAdjustOpen] = useState(false)

  if (query.isPending) return <LoadingState />
  if (query.isError) {
    if (errorCode(query.error) === 'not_found') return <NotFoundPage />
    return <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
  }
  const p = query.data

  function toggleActive() {
    if (p.is_active && !window.confirm(`Deactivate "${p.name}"? It will be hidden from the active product list.`)) return
    setActive.mutate(!p.is_active)
  }

  return (
    <>
      <div className="mb-2 text-sm">
        <Link to="/products" className="text-slate-500 hover:text-slate-800">
          ← Products
        </Link>
      </div>
      <PageHeader
        title={
          <span className="flex items-center gap-3">
            {p.name} <StatusBadge active={p.is_active} />
          </span>
        }
        subtitle={<span className="font-mono">{p.sku}</span>}
        actions={
          isManager && (
            <>
              <button type="button" className="btn btn-primary" onClick={() => setAdjustOpen(true)}>
                Adjust stock
              </button>
              <Link to={`/products/${p.id}/edit`} className="btn btn-secondary">
                Edit
              </Link>
              <button type="button" className="btn btn-secondary" onClick={toggleActive} disabled={setActive.isPending}>
                {p.is_active ? 'Deactivate' : 'Activate'}
              </button>
            </>
          )
        }
      />
      {setActive.isError && (
        <div className="mb-4">
          <ErrorAlert>{errorMessage(setActive.error)}</ErrorAlert>
        </div>
      )}

      <div className="mb-6 grid gap-4 lg:grid-cols-4">
        <div className="card p-5">
          <div className="text-sm text-slate-500">Current stock</div>
          <div className={`mt-1 text-3xl font-semibold tabular-nums ${p.current_stock === 0 ? 'text-red-600' : 'text-slate-900'}`}>
            {formatNumber(p.current_stock)}
          </div>
          <div className="mt-1 text-xs text-slate-500">units</div>
        </div>
        <dl className="card grid grid-cols-2 gap-x-6 gap-y-4 p-5 sm:grid-cols-3 lg:col-span-3">
          <Detail label="Unit price">
            <Money value={p.unit_price} currency={p.currency} />
          </Detail>
          <Detail label="Unit cost">
            <span className="inline-flex items-center gap-2">
              <Money value={p.unit_cost} currency={p.currency} />
              {p.is_synthetic_cost && <SyntheticBadge what="This cost" />}
            </span>
          </Detail>
          <Detail label="Category">{p.category?.name ?? '—'}</Detail>
          <Detail label="Supplier">
            {p.supplier ? (
              <span className="inline-flex items-center gap-2">
                {p.supplier.name}
                {p.supplier.is_synthetic && <SyntheticBadge what="This supplier" />}
              </span>
            ) : (
              '—'
            )}
          </Detail>
          <Detail label="Service level">{formatPercent(p.service_level)}</Detail>
          <Detail label="Review period">{p.review_period_days} days</Detail>
          <Detail label="Forecasting">
            {p.is_forecast_product ? (
              <Badge tone="indigo" title="One of the top 100 products by units sold before 2011-01-01; demand forecasts are built for these.">
                Forecast product
              </Badge>
            ) : (
              <span className="text-slate-500">Not selected</span>
            )}
          </Detail>
        </dl>
      </div>

      <MovementHistory productId={p.id} />
      {isManager && <AdjustStockModal product={p} open={adjustOpen} onClose={() => setAdjustOpen(false)} />}
    </>
  )
}
