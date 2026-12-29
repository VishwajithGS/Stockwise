import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import Money from '../components/Money'
import Pagination from '../components/Pagination'
import ProductPicker from '../components/ProductPicker'
import RecordSaleModal from '../components/RecordSaleModal'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useClock } from '../hooks/useClock'
import { useProduct } from '../hooks/useProducts'
import { useSales } from '../hooks/useSales'
import { errorMessage } from '../lib/api'
import { currencyCode, formatDate, formatDateTime, formatNumber } from '../lib/format'
import { MANAGERS } from '../lib/roles'
import { SALE_SOURCES } from '../lib/sales'

const PAGE_SIZE = 25

function Tile({ label, children }) {
  return (
    <div className="card px-4 py-3">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-xl font-semibold text-slate-900">{children}</div>
    </div>
  )
}

export default function SalesPage() {
  const { can } = useAuth()
  const isManager = can(MANAGERS)
  const [params, setParams] = useSearchParams()
  const [recordOpen, setRecordOpen] = useState(false)
  const { data: clock } = useClock()

  const filters = {
    date_from: params.get('date_from') || '',
    date_to: params.get('date_to') || '',
    product_id: params.get('product_id') || '',
    source: params.get('source') || '',
    page: Number(params.get('page')) || 1,
  }
  const update = (changes, { resetPage = true } = {}) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v === '' || v === null ? next.delete(k) : next.set(k, String(v))))
    if (resetPage) next.delete('page')
    setParams(next, { replace: true })
  }

  const query = useSales({ ...filters, page_size: PAGE_SIZE })
  const product = useProduct(filters.product_id)
  const hasFilters = filters.date_from || filters.date_to || filters.product_id || filters.source
  const totals = query.data?.totals

  return (
    <>
      <PageHeader
        title="Sales"
        subtitle={
          <>
            {clock?.mode === 'LIVE'
              ? `Sales up to today (${formatDate(clock.today)}), newest first.`
              : <>Sales up to the end of simulated today{clock ? ` (${formatDate(clock.today)})` : ''}, newest first. Dataset sales after today appear as the clock
                advances.</>}{' '}
            Amounts in {currencyCode()}.
          </>
        }
        actions={
          <>
            {isManager && (
              <Link to="/sales/import" className="btn btn-secondary">
                Import CSV
              </Link>
            )}
            <button type="button" className="btn btn-primary" onClick={() => setRecordOpen(true)}>
              Record sale
            </button>
          </>
        }
      />

      <div className="card mb-4 grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-5">
        <div>
          <label htmlFor="date-from" className="label">
            From
          </label>
          <input id="date-from" type="date" className="input" value={filters.date_from} max={clock?.today} onChange={(e) => update({ date_from: e.target.value })} />
        </div>
        <div>
          <label htmlFor="date-to" className="label">
            To
          </label>
          <input id="date-to" type="date" className="input" value={filters.date_to} max={clock?.today} onChange={(e) => update({ date_to: e.target.value })} />
        </div>
        <div className="lg:col-span-2">
          <label htmlFor="sales-product" className="label">
            Product
          </label>
          {filters.product_id ? (
            <div className="flex items-center gap-2">
              <div className="input truncate bg-slate-50">
                {product.data ? (
                  <>
                    <span className="mr-2 font-mono text-xs text-slate-500">{product.data.sku}</span>
                    {product.data.name}
                  </>
                ) : (
                  `Product #${filters.product_id}`
                )}
              </div>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => update({ product_id: '' })} aria-label="Clear product filter">
                ✕
              </button>
            </div>
          ) : (
            <ProductPicker id="sales-product" onPick={(p) => update({ product_id: p.id })} placeholder="Any product" />
          )}
        </div>
        <div>
          <label htmlFor="sales-source" className="label">
            Source
          </label>
          <select id="sales-source" className="input" value={filters.source} onChange={(e) => update({ source: e.target.value })}>
            <option value="">All sources</option>
            {Object.entries(SALE_SOURCES).map(([value, s]) => (
              <option key={value} value={value}>
                {s.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <Tile label="Sale lines">{totals ? formatNumber(totals.lines) : '…'}</Tile>
        <Tile label="Units sold">{totals ? formatNumber(totals.units) : '…'}</Tile>
        <Tile label={`Revenue (${currencyCode()})`}>{totals ? <Money value={totals.revenue} currency={totals.currency} /> : '…'}</Tile>
      </div>

      <div className="card overflow-hidden">
        {query.isError ? (
          <div className="p-4">
            <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
          </div>
        ) : query.isPending ? (
          <LoadingState />
        ) : query.data.items.length === 0 ? (
          <EmptyState title="No sales found">{hasFilters ? 'Try clearing the filters.' : null}</EmptyState>
        ) : (
          <div className={`overflow-x-auto ${query.isPlaceholderData ? 'opacity-60' : ''}`}>
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">When</th>
                  <th className="th">Invoice</th>
                  <th className="th">Product</th>
                  <th className="th text-right">Qty</th>
                  <th className="th text-right">Unit price</th>
                  <th className="th text-right">Total</th>
                  <th className="th">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {query.data.items.map((s) => {
                  const src = SALE_SOURCES[s.source]
                  return (
                    <tr key={s.id}>
                      <td className="td whitespace-nowrap">{formatDateTime(s.sold_at)}</td>
                      <td className="td font-mono text-xs">{s.invoice_no || '—'}</td>
                      <td className="td">
                        <Link to={`/products/${s.product.id}`} className="hover:text-indigo-600">
                          <span className="mr-2 font-mono text-xs text-slate-500">{s.product.sku}</span>
                          {s.product.name}
                        </Link>
                      </td>
                      <td className="td text-right tabular-nums">{formatNumber(s.quantity)}</td>
                      <td className="td text-right">
                        <Money value={s.unit_price} currency={query.data.currency} />
                      </td>
                      <td className="td text-right font-medium">
                        <Money value={s.line_total} currency={query.data.currency} />
                      </td>
                      <td className="td">
                        <Badge tone={src?.tone} title={src?.hint}>
                          {src?.label ?? s.source}
                        </Badge>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {query.data && query.data.total > 0 && (
          <Pagination page={filters.page} pageSize={PAGE_SIZE} total={query.data.total} onPageChange={(page) => update({ page }, { resetPage: false })} />
        )}
      </div>

      <RecordSaleModal open={recordOpen} onClose={() => setRecordOpen(false)} />
    </>
  )
}
