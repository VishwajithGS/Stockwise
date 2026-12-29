import { Link } from 'react-router'

import { useProductDecision } from '../hooks/useDecisions'
import { errorMessage } from '../lib/api'
import { HEALTH } from '../lib/charts'
import { DEAD_ACTIONS, RISK, demandSourceLabel, formatProbability, formatUnits } from '../lib/decisions'
import { formatDate, formatMoney } from '../lib/format'
import ReorderBreakdown from './ReorderBreakdown'
import { Badge, ErrorAlert, LoadingState, SyntheticBadge } from './ui'

function Item({ label, children, hint }) {
  return (
    <div>
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-1 text-sm text-slate-900">{children}</dd>
      {hint && <p className="mt-0.5 text-xs text-slate-500">{hint}</p>}
    </div>
  )
}

/**
 * Status, stockout risk and the current recommendation for one product, as of
 * the simulated today (managers). Computed with the same formulas and seeds as the
 * daily run.
 */
export default function ProductDecisionPanel({ productId }) {
  const query = useProductDecision(productId)
  const d = query.data
  const reorderRec = d?.open_recommendations.find((r) => r.type === 'REORDER')

  return (
    <section className="card mb-6">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div>
          <h2 className="font-semibold text-slate-900">Decision support</h2>
          <p className="text-xs text-slate-500">
            {d ? `As of ${formatDate(d.today)} · demand from ${demandSourceLabel(d.demand_source).toLowerCase()}` : 'Status, risk and the current recommendation'}
          </p>
        </div>
        <Link className="btn btn-ghost btn-sm" to={`/what-if?product=${productId}`}>
          Open in what-if simulator
        </Link>
      </div>
      <div className="p-4">
        {query.isLoading ? (
          <LoadingState />
        ) : query.isError ? (
          <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
        ) : !d.is_active ? (
          <p className="text-sm text-slate-500">Inactive products get no recommendations.</p>
        ) : (
          <div className="space-y-4">
            <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Item label="Health">
                {d.health_status ? <Badge tone={HEALTH[d.health_status].tone} title={HEALTH[d.health_status].hint}>{HEALTH[d.health_status].label}</Badge> : '—'}
              </Item>
              <Item label="Stockout risk" hint={d.risk ? `before a new order could arrive (${d.risk.lead_time_days} days)` : 'no supplier, so no lead time'}>
                {d.risk ? (
                  <span className="inline-flex items-center gap-2">
                    <Badge tone={RISK[d.risk.level].tone} title={RISK[d.risk.level].hint}>{RISK[d.risk.level].label}</Badge>
                    <span className="tabular-nums">{formatProbability(d.risk.probability)}</span>
                  </span>
                ) : (
                  '—'
                )}
              </Item>
              <Item label="Days of cover" hint="stock ÷ average forecast demand per day">
                {d.risk?.days_of_cover === null || d.risk?.days_of_cover === undefined ? '—' : `${formatUnits(d.risk.days_of_cover, 1)} days`}
              </Item>
              <Item label="Suggested order">
                {d.reorder ? (
                  d.reorder.breakdown.order_quantity > 0 ? (
                    <span className="inline-flex items-center gap-2">
                      <strong className="tabular-nums">{formatUnits(d.reorder.breakdown.order_quantity)}</strong> units · {formatMoney(d.reorder.order_value)}
                      <SyntheticBadge what="The unit cost" />
                    </span>
                  ) : (
                    'None needed'
                  )
                ) : (
                  '—'
                )}
              </Item>
            </dl>

            {reorderRec ? (
              <div className="rounded-md border border-slate-200 p-3">
                <ReorderBreakdown rec={reorderRec} />
                <Link className="mt-2 inline-block text-sm text-indigo-700 hover:underline" to={`/recommendations/reorder?search=${encodeURIComponent(reorderRec.product.sku)}`}>
                  Order it from the Recommendations page
                </Link>
              </div>
            ) : (
              d.reorder && <p className="text-sm text-slate-700">{d.reorder.explanation}</p>
            )}
            {d.risk && d.risk.level !== 'LOW' && <p className="text-sm text-slate-700">{d.risk.explanation}</p>}
            {d.dead && (
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
                <div className="mb-1 flex items-center gap-2">
                  <Badge tone={DEAD_ACTIONS[d.dead.action]?.tone ?? 'slate'}>{DEAD_ACTIONS[d.dead.action]?.label ?? d.dead.action}</Badge>
                  <span className="text-xs text-slate-500">{formatMoney(d.dead.value_tied_up)} tied up at synthetic cost</span>
                </div>
                {d.dead.explanation}
              </div>
            )}
            {d.open_recommendations.length === 0 && d.reorder?.breakdown.order_quantity > 0 && (
              <p className="text-xs text-slate-500">This suggestion is live; the stored recommendation list was decided or refreshed earlier today.</p>
            )}
          </div>
        )}
      </div>
    </section>
  )
}
