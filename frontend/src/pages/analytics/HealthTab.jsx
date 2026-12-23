import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import ChartCard from '../../components/charts/ChartCard'
import StatusBar from '../../components/charts/StatusBar'
import Money from '../../components/Money'
import Pagination from '../../components/Pagination'
import SortableHeader from '../../components/SortableHeader'
import { Badge, EmptyState, SyntheticBadge } from '../../components/ui'
import { useInventoryHealth } from '../../hooks/useAnalytics'
import { useDebounce } from '../../hooks/useDebounce'
import { HEALTH, HEALTH_ORDER } from '../../lib/charts'
import { formatDate, formatMoney, formatNumber, formatPercent } from '../../lib/format'
import { QueryState } from './common'

const PAGE_SIZE = 25

export function HealthBadge({ status }) {
  const h = HEALTH[status]
  return (
    <Badge tone={h?.tone} title={h?.hint}>
      {h?.label ?? status}
    </Badge>
  )
}

const num = (v, digits = 1) => (v === null || v === undefined ? '—' : Number(v).toLocaleString('en-GB', { maximumFractionDigits: digits }))

export default function HealthTab({ filters }) {
  const [params, setParams] = useSearchParams()
  const status = params.get('status') || ''
  const sort = params.get('sort') || 'status'
  const page = Number(params.get('page')) || 1
  const [searchInput, setSearchInput] = useState(params.get('search') || '')
  const search = useDebounce(searchInput)

  const set = (changes, resetPage = true) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, String(v)) : next.delete(k)))
    if (resetPage) next.delete('page')
    setParams(next, { replace: true })
  }
  useEffect(() => {
    if (search !== (params.get('search') || '')) set({ search })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search])

  const query = useInventoryHealth({ ...filters.filterParams, status, search, sort, page, page_size: PAGE_SIZE }, { enabled: filters.ready })

  return (
    <QueryState query={query}>
      {(d) => (
        <>
          <p className="mb-4 text-xs text-slate-500">
            As of {formatDate(d.windows.as_of)} (date ranges don&apos;t apply). Recent window: the last {d.windows.recent_open_days} open days from{' '}
            {formatDate(d.windows.recent_start)}. Stock levels are known from the timeline start, {formatDate(d.windows.timeline_start)}.
          </p>
          <div className="mb-6 grid gap-6 lg:grid-cols-3">
            <ChartCard title="Products by status" subtitle="Active products; click a status to filter">
              <StatusBar summary={d.summary} linkTo={(s) => `?${new URLSearchParams({ ...Object.fromEntries(params), status: s, page: '1' })}`} />
            </ChartCard>
            <ChartCard
              className="lg:col-span-2"
              title="How statuses are decided"
              subtitle="First match wins. Days of cover = stock ÷ average units sold per open day (last 28 open days)."
            >
              <dl className="grid gap-3 text-sm sm:grid-cols-2">
                {HEALTH_ORDER.map((s) => {
                  const sum = d.summary.find((x) => x.status === s)
                  return (
                    <div key={s}>
                      <dt className="flex items-center gap-2">
                        <HealthBadge status={s} />
                        <span className="text-xs text-slate-500">
                          {formatNumber(sum?.units ?? 0)} units · {formatMoney(sum?.stock_value ?? 0)} at cost
                        </span>
                      </dt>
                      <dd className="mt-1 text-xs text-slate-600">{d.thresholds.rules[s]}</dd>
                    </div>
                  )
                })}
              </dl>
            </ChartCard>
          </div>

          <div className="card overflow-hidden">
            <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 p-3">
              <input
                className="input w-64"
                type="search"
                placeholder="Search SKU or name…"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                aria-label="Search products"
              />
              <select className="input w-44" value={status} onChange={(e) => set({ status: e.target.value })} aria-label="Status">
                <option value="">All statuses</option>
                {HEALTH_ORDER.map((s) => (
                  <option key={s} value={s}>
                    {HEALTH[s].label}
                  </option>
                ))}
              </select>
              <span className="ml-auto inline-flex items-center gap-2 text-xs text-slate-500">
                Stock values at cost <SyntheticBadge what="Unit cost" />
              </span>
            </div>
            {d.items.length === 0 ? (
              <EmptyState title="No products match" />
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200">
                  <thead className="bg-slate-50">
                    <tr>
                      <SortableHeader field="name" label="Product" sort={sort} onSort={(v) => set({ sort: v })} />
                      <SortableHeader field="status" label="Status" sort={sort} onSort={(v) => set({ sort: v })} />
                      <SortableHeader field="current_stock" label="Stock" align="right" sort={sort} onSort={(v) => set({ sort: v })} />
                      <SortableHeader field="stock_value" label="Value" align="right" sort={sort} onSort={(v) => set({ sort: v })} />
                      <SortableHeader field="avg_daily_sales" label="Sold / day" align="right" sort={sort} onSort={(v) => set({ sort: v })} />
                      <SortableHeader field="days_of_cover" label="Cover (days)" align="right" sort={sort} onSort={(v) => set({ sort: v })} />
                      <SortableHeader field="sell_through" label="Sell-through" align="right" sort={sort} onSort={(v) => set({ sort: v })} />
                      <SortableHeader field="turnover" label="Turnover" align="right" sort={sort} onSort={(v) => set({ sort: v })} />
                      <SortableHeader field="stockout_days" label="Stockout days" align="right" sort={sort} onSort={(v) => set({ sort: v })} />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {d.items.map((r) => (
                      <tr key={r.product_id} className="hover:bg-slate-50">
                        <td className="td">
                          <Link to={`/products/${r.product_id}`} className="hover:text-indigo-600">
                            <span className="mr-2 font-mono text-xs text-slate-500">{r.sku}</span>
                            {r.name}
                          </Link>
                          {r.category_name && <div className="text-xs text-slate-400">{r.category_name}</div>}
                        </td>
                        <td className="td">
                          <HealthBadge status={r.status} />
                        </td>
                        <td className={`td text-right tabular-nums ${r.current_stock === 0 ? 'text-red-600' : ''}`}>{formatNumber(r.current_stock)}</td>
                        <td className="td text-right">
                          <Money value={r.stock_value} />
                        </td>
                        <td className="td text-right tabular-nums">{num(r.avg_daily_sales, 2)}</td>
                        <td className="td text-right tabular-nums" title={`Reorder horizon: ${r.reorder_horizon_days} days (lead time + review period)`}>
                          {num(r.days_of_cover)}
                        </td>
                        <td className="td text-right tabular-nums">{r.sell_through === null ? '—' : formatPercent(r.sell_through)}</td>
                        <td className="td text-right tabular-nums">{r.turnover === null ? '—' : `${num(r.turnover)}×`}</td>
                        <td className="td text-right tabular-nums">{r.stockout_days}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {d.total > 0 && <Pagination page={page} pageSize={PAGE_SIZE} total={d.total} onPageChange={(p) => set({ page: p }, false)} />}
          </div>
          <p className="mt-3 text-xs text-slate-500">
            Turnover is annualised (units sold ÷ average units on hand over up to {d.thresholds.turnover_days} timeline days) and shown once
            there are {d.thresholds.min_turnover_days} days of stock history. Stockout days: open days in the recent window that ended with no stock.
          </p>
        </>
      )}
    </QueryState>
  )
}
