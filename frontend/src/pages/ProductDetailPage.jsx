import { useState } from 'react'
import { Link, useParams } from 'react-router'

import AdjustStockModal from '../components/AdjustStockModal'
import Money from '../components/Money'
import Pagination from '../components/Pagination'
import ProductDecisionPanel from '../components/ProductDecisionPanel'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader, StatusBadge, SyntheticBadge } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useProduct, useProductMovements, useSetProductActive } from '../hooks/useProducts'
import { useFrequentlyBoughtWith } from '../hooks/useAnalytics'
import { useLostSales } from '../hooks/useSales'
import { errorCode, errorMessage } from '../lib/api'
import { formatDate, formatDateTime, formatNumber, formatPercent } from '../lib/format'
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

const LOST_PAGE_SIZE = 10

/** Market basket rules starting from this product (latest run for this timeline). */
function FrequentlyBoughtWith({ productId, sku }) {
  const query = useFrequentlyBoughtWith(productId)
  const items = query.data?.items ?? []
  return (
    <div className="card mb-6">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div>
          <h2 className="font-semibold text-slate-900">Frequently bought with</h2>
          <p className="text-xs text-slate-500">
            {query.data?.computed_for
              ? `From invoices up to ${formatDate(query.data.computed_for)} (market basket analysis).`
              : 'From the market basket analysis of past invoices.'}
          </p>
        </div>
        <Link to={`/analytics/basket?rsearch=${encodeURIComponent(sku)}`} className="text-xs text-indigo-600 hover:underline">
          All rules
        </Link>
      </div>
      {query.isError ? (
        <div className="p-4">
          <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
        </div>
      ) : query.isPending ? (
        <LoadingState />
      ) : !query.data.computed_for ? (
        <EmptyState title="No basket analysis yet">Run it from Analytics → Market basket.</EmptyState>
      ) : items.length === 0 ? (
        <EmptyState title="No strong pairings for this product" />
      ) : (
        <ul className="divide-y divide-slate-100">
          {items.map((rule) => (
            <li key={rule.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-sm">
              <span className="min-w-0">
                {rule.consequents.map((c, i) => (
                  <span key={c.id}>
                    {i > 0 && ' + '}
                    <Link to={`/products/${c.id}`} className="text-slate-900 hover:text-indigo-600">
                      {c.name}
                    </Link>
                  </span>
                ))}
              </span>
              <span className="shrink-0 text-xs text-slate-500">
                {formatPercent(rule.confidence)} of baskets with this product · lift {rule.lift.toFixed(1)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** Demand that could not be filled because the product was out of stock (estimated). */
function LostSales({ productId }) {
  const [page, setPage] = useState(1)
  const query = useLostSales({ product_id: productId, page, page_size: LOST_PAGE_SIZE })
  const totals = query.data?.totals

  return (
    <div className="card mb-6 overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div>
          <h2 className="flex items-center gap-2 font-semibold text-slate-900">
            Lost sales <Badge tone="amber">Estimated</Badge>
          </h2>
          <p className="max-w-2xl text-xs text-slate-500">{query.data?.note ?? 'Demand not filled because the product was out of stock.'}</p>
        </div>
        {totals && totals.lines > 0 && (
          <div className="text-right text-sm">
            <div className="font-semibold text-red-700">
              <Money value={totals.lost_revenue} currency={totals.currency} />
            </div>
            <div className="text-xs text-slate-500">{formatNumber(totals.units)} units on {formatNumber(totals.lines)} lines</div>
          </div>
        )}
      </div>
      {query.isError ? (
        <div className="p-4">
          <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
        </div>
      ) : query.isPending ? (
        <LoadingState />
      ) : query.data.items.length === 0 ? (
        <EmptyState title="No lost sales so far" />
      ) : (
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200">
            <thead className="bg-slate-50">
              <tr>
                <th className="th">Date</th>
                <th className="th">Invoice</th>
                <th className="th text-right">Units not sold</th>
                <th className="th text-right">Price</th>
                <th className="th text-right">Lost revenue</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {query.data.items.map((l) => (
                <tr key={l.id}>
                  <td className="td whitespace-nowrap">{formatDateTime(l.demand_at)}</td>
                  <td className="td font-mono text-xs">{l.invoice_no || '—'}</td>
                  <td className="td text-right tabular-nums">{formatNumber(l.quantity)}</td>
                  <td className="td text-right">
                    <Money value={l.unit_price} currency={query.data.currency} />
                  </td>
                  <td className="td text-right font-medium text-red-700">
                    <Money value={l.lost_revenue} currency={query.data.currency} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {query.data && query.data.total > LOST_PAGE_SIZE && (
        <Pagination page={page} pageSize={LOST_PAGE_SIZE} total={query.data.total} onPageChange={setPage} />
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
          <div className="mt-3 border-t border-slate-100 pt-3 text-sm">
            <span className="text-slate-500">On order: </span>
            <span className="font-medium tabular-nums text-slate-900">{formatNumber(p.on_order)}</span>
            {isManager && p.on_order > 0 && (
              <Link to={`/purchase-orders?supplier_id=${p.supplier?.id ?? ''}`} className="ml-2 text-xs text-indigo-600 hover:underline">
                View orders
              </Link>
            )}
            <div className="text-xs text-slate-500">Approved and ordered purchase orders</div>
          </div>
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

      {isManager && <ProductDecisionPanel productId={p.id} />}
      {isManager && <LostSales productId={p.id} />}
      {isManager && <FrequentlyBoughtWith productId={p.id} sku={p.sku} />}
      <MovementHistory productId={p.id} />
      {isManager && <AdjustStockModal product={p} open={adjustOpen} onClose={() => setAdjustOpen(false)} />}
    </>
  )
}
