import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import ChartCard from '../../components/charts/ChartCard'
import Pagination from '../../components/Pagination'
import { Badge, EmptyState, ErrorAlert, Spinner } from '../../components/ui'
import { useBasketRules, useBasketStatus, useRunBasket } from '../../hooks/useAnalytics'
import { useClock } from '../../hooks/useClock'
import { useDebounce } from '../../hooks/useDebounce'
import { errorMessage } from '../../lib/api'
import { formatDate, formatNumber, formatPercent } from '../../lib/format'
import { QueryState } from './common'

const PAGE_SIZE = 25

function Products({ items }) {
  return (
    <span className="flex flex-col gap-0.5">
      {items.map((p) => (
        <Link key={p.id} to={`/products/${p.id}`} className="hover:text-indigo-600" title={p.sku}>
          {p.name}
          {!p.is_active && <span className="ml-1 text-xs text-slate-400">(inactive)</span>}
        </Link>
      ))}
    </span>
  )
}

function RunPanel() {
  const status = useBasketStatus()
  const run = useRunBasket()
  const { data: clock } = useClock()

  return (
    <QueryState query={status}>
      {(s) => {
        const active = s.active_job
        const summary = s.summary
        return (
          <div className="card mb-6 p-4">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="text-sm">
                {summary ? (
                  <>
                    <p className="flex flex-wrap items-center gap-2 font-medium text-slate-900">
                      Rules computed for {formatDate(s.computed_for)}
                      {s.is_stale ? <Badge tone="amber">Older than today</Badge> : <Badge tone="green">Up to date</Badge>}
                    </p>
                    <p className="mt-1 text-slate-600">
                      {formatNumber(summary.rules)} rules from {formatNumber(summary.baskets)} invoices ({formatDate(summary.window_from)} –{' '}
                      {formatDate(summary.window_to)}), {formatNumber(summary.products_used)} of {formatNumber(summary.products_seen)} products (those in at
                      least {summary.params.min_product_invoices} invoices).
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Thresholds: support ≥ {formatPercent(summary.params.min_support)}, confidence ≥ {formatPercent(summary.params.min_confidence)}, lift ≥{' '}
                      {summary.params.min_lift}, up to {summary.params.max_len} products per rule.
                    </p>
                  </>
                ) : (
                  <p className="text-slate-600">No basket analysis for this timeline yet. Run one to find products that are bought together.</p>
                )}
                {s.last_job?.status === 'FAILED' && !active && <p className="mt-2 text-xs text-red-600">Last run failed: {s.last_job.error}</p>}
              </div>
              <div className="flex flex-col items-end gap-1">
                {active ? (
                  <span className="flex items-center gap-2 text-sm text-slate-600" role="status">
                    <Spinner className="text-indigo-600" /> {active.message || 'Queued…'}
                  </span>
                ) : (
                  <button type="button" className="btn btn-primary" disabled={run.isPending || clock?.is_running} onClick={() => run.mutate()}>
                    {run.isPending ? 'Queuing…' : summary ? 'Run again for today' : 'Run basket analysis'}
                  </button>
                )}
                {clock?.is_running && !active && <span className="text-xs text-slate-500">Waiting for the clock job to finish.</span>}
              </div>
            </div>
            <div className="mt-2">
              <ErrorAlert>{run.isError && errorMessage(run.error)}</ErrorAlert>
            </div>
          </div>
        )
      }}
    </QueryState>
  )
}

export default function BasketTab() {
  const [params, setParams] = useSearchParams()
  const sort = params.get('rsort') || '-lift'
  const minLift = params.get('min_lift') || ''
  const page = Number(params.get('page')) || 1
  const [searchInput, setSearchInput] = useState(params.get('rsearch') || '')
  const search = useDebounce(searchInput)

  const set = (changes, resetPage = true) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, String(v)) : next.delete(k)))
    if (resetPage) next.delete('page')
    setParams(next, { replace: true })
  }
  useEffect(() => {
    if (search !== (params.get('rsearch') || '')) set({ rsearch: search })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search])

  const rules = useBasketRules({ search, sort, min_lift: minLift, page, page_size: PAGE_SIZE })

  return (
    <>
      <p className="mb-4 max-w-3xl text-xs text-slate-500">
        Baskets are invoices from the dataset up to simulated today: what customers ordered, including items we were out of stock of. Nothing after today
        is used. <strong>Support</strong>: share of all invoices with every product of the rule. <strong>Confidence</strong>: share of invoices with the
        first products that also have the others. <strong>Lift</strong>: how much more often they go together than by chance (1 = no link).
      </p>
      <RunPanel />
      <ChartCard
        title="Association rules"
        subtitle="Customers who buy the products on the left often also buy the ones on the right."
        actions={
          <>
            <input
              className="input w-56 py-1 text-xs"
              type="search"
              placeholder="Search a product…"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              aria-label="Search rules by product"
            />
            <select className="input w-36 py-1 text-xs" value={sort} onChange={(e) => set({ rsort: e.target.value })} aria-label="Sort rules">
              <option value="-lift">Highest lift</option>
              <option value="-confidence">Highest confidence</option>
              <option value="-support">Highest support</option>
            </select>
            <select className="input w-28 py-1 text-xs" value={minLift} onChange={(e) => set({ min_lift: e.target.value })} aria-label="Minimum lift">
              <option value="">Any lift</option>
              <option value="2">Lift ≥ 2</option>
              <option value="5">Lift ≥ 5</option>
              <option value="10">Lift ≥ 10</option>
            </select>
          </>
        }
      >
        <QueryState query={rules}>
          {(r) =>
            r.items.length === 0 ? (
              <EmptyState title={r.job_id ? 'No rules match' : 'No rules yet'}>
                {r.job_id ? 'Try another search or a lower lift.' : 'Run the basket analysis above.'}
              </EmptyState>
            ) : (
              <div className="-m-4">
                <div className="overflow-x-auto">
                  <table className="min-w-full divide-y divide-slate-200">
                    <thead className="bg-slate-50">
                      <tr>
                        <th className="th">If a basket has</th>
                        <th className="th">It often also has</th>
                        <th className="th text-right">Support</th>
                        <th className="th text-right">Confidence</th>
                        <th className="th text-right">Lift</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {r.items.map((rule) => (
                        <tr key={rule.id} className="align-top">
                          <td className="td">
                            <Products items={rule.antecedents} />
                          </td>
                          <td className="td">
                            <Products items={rule.consequents} />
                          </td>
                          <td className="td text-right tabular-nums">{formatPercent(rule.support)}</td>
                          <td className="td text-right tabular-nums">{formatPercent(rule.confidence)}</td>
                          <td className="td text-right font-medium tabular-nums">{rule.lift.toFixed(1)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Pagination page={page} pageSize={PAGE_SIZE} total={r.total} onPageChange={(p) => set({ page: p }, false)} />
              </div>
            )
          }
        </QueryState>
      </ChartCard>
    </>
  )
}
