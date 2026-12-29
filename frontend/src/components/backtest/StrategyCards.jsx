import { Badge } from '../ui'
import { STRATEGIES, settingLabel } from '../../lib/backtests'
import { formatMoney, formatNumber, formatPercent } from '../../lib/format'

function Row({ label, value }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="text-sm font-medium tabular-nums text-slate-900">{value}</dd>
    </div>
  )
}

/** One summary card per strategy (test period), in the fixed strategy order. */
export default function StrategyCards({ run }) {
  const best = run.best_strategy
  return (
    <div className="grid gap-4 md:grid-cols-3">
      {STRATEGIES.map((s) => {
        const r = run.summary[s.key]
        const t = r.totals
        const tuned = run.tuning?.[s.key]
        return (
          <section key={s.key} className={`card p-4 ${best === s.key ? 'border-emerald-300 ring-1 ring-emerald-200' : ''}`}>
            <div className="flex items-start justify-between gap-2">
              <h3 className="flex items-center gap-2 font-semibold text-slate-900">
                <span className="inline-block h-3 w-3 rounded-sm" style={{ background: s.color }} aria-hidden="true" />
                {s.label}
              </h3>
              {best === s.key && <Badge tone="green">Lowest cost</Badge>}
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Tuned setting: {settingLabel(r.params)}
              {tuned?.at_grid_edge && (
                <span title="The best setting was at the edge of the values tried, so an even higher or lower one might be better."> (edge of the range tried)</span>
              )}
            </p>
            <div className="mt-3 text-2xl font-semibold tabular-nums text-slate-900">{formatMoney(t.total_cost)}</div>
            <div className="text-xs text-slate-500">total inventory cost</div>
            <dl className="mt-3 space-y-1.5">
              <Row label="Holding cost" value={formatMoney(t.holding_cost)} />
              <Row label="Lost margin" value={formatMoney(t.lost_margin)} />
              <Row label={`Ordering (${formatNumber(t.orders)} orders)`} value={formatMoney(t.ordering_cost)} />
              <div className="my-2 border-t border-slate-100" />
              <Row label="Fill rate" value={formatPercent(t.fill_rate)} />
              <Row label="Stockout days" value={formatNumber(t.stockout_days)} />
              <Row label="Review cycles without a stockout" value={formatPercent(t.service_level_achieved)} />
              <Row label="Lost sales" value={`${formatNumber(t.units_lost)} units · ${formatMoney(t.lost_revenue)}`} />
              <Row label="Average stock at cost" value={formatMoney(t.avg_inventory_value)} />
            </dl>
            {r.notes?.fallback_reviews > 0 && (
              <p className="mt-2 text-xs text-slate-500">
                {formatNumber(r.notes.fallback_reviews)} of {formatNumber(r.notes.fallback_reviews + r.notes.ml_reviews)} reviews had no forecast yet and used the moving average.
              </p>
            )}
          </section>
        )
      })}
    </div>
  )
}
