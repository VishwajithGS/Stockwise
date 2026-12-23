import StatTile from '../../components/StatTile'
import { SyntheticBadge } from '../../components/ui'
import { useFinancialAnalytics } from '../../hooks/useAnalytics'
import { formatDate, formatMoney, formatNumber, formatPercent } from '../../lib/format'
import { EstimateBadge, PeriodNote, QueryState } from './common'

export default function FinancialTab({ filters }) {
  const query = useFinancialAnalytics(filters.apiParams, { enabled: filters.ready })
  return (
    <QueryState query={query}>
      {(d) => (
        <>
          <PeriodNote period={d.period} />
          <h3 className="mb-3 text-sm font-semibold text-slate-900">Sales and profit</h3>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile label="Revenue" value={formatMoney(d.revenue)} hint={`${formatNumber(d.units)} units sold`} />
            <StatTile label="Cost of goods sold" value={formatMoney(d.cogs)} badge={<SyntheticBadge what="Unit cost" />} hint="Units sold × unit cost" />
            <StatTile label="Gross profit" value={formatMoney(d.gross_profit)} badge={<SyntheticBadge what="Gross profit (from synthetic costs)" />} />
            <StatTile label="Gross margin" value={formatPercent(d.gross_margin)} badge={<SyntheticBadge what="Gross margin (from synthetic costs)" />} />
          </div>

          <h3 className="mb-3 text-sm font-semibold text-slate-900">Stock and holding cost</h3>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile
              label="Inventory value at cost"
              value={formatMoney(d.inventory_value)}
              badge={<SyntheticBadge what="Inventory value (synthetic costs)" />}
              hint={d.inventory_value_date ? `At the end of ${formatDate(d.inventory_value_date)}` : 'The period ends before the timeline started.'}
            />
            <StatTile
              label="Average inventory value"
              value={formatMoney(d.avg_inventory_value)}
              badge={<SyntheticBadge what="Inventory value (synthetic costs)" />}
              hint={`Over ${d.stock_days_covered} day(s) of the timeline in this period`}
            />
            <StatTile
              label="Holding cost (period)"
              value={formatMoney(d.holding_cost_period)}
              badge={<SyntheticBadge what="Holding cost (synthetic rate and costs)" />}
              hint={`${formatPercent(Number(d.holding_cost_rate))} a year of the daily inventory value`}
            />
            <StatTile
              label="Holding cost (annual rate)"
              value={formatMoney(d.holding_cost_annual)}
              badge={<SyntheticBadge what="Holding cost (synthetic rate and costs)" />}
              hint="A full year at the period-end inventory value"
            />
          </div>

          <h3 className="mb-3 text-sm font-semibold text-slate-900">Risk</h3>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile
              label="Capital in slow-moving stock"
              value={formatMoney(d.slow_moving.value)}
              badge={<SyntheticBadge what="Stock value (synthetic costs)" />}
              hint={`${formatNumber(d.slow_moving.products)} dead or overstocked products, as of ${formatDate(d.slow_moving.as_of)}`}
              to="/analytics/health?status=OVERSTOCKED"
            />
            <StatTile label="Of which dead stock" value={formatMoney(d.slow_moving.dead_value)} hint="No demand in 90 open days" to="/analytics/health?status=DEAD" />
            <StatTile label="Of which overstocked" value={formatMoney(d.slow_moving.overstocked_value)} hint="Over 90 open days of cover" to="/analytics/health?status=OVERSTOCKED" />
            <StatTile
              label="Lost revenue"
              value={formatMoney(d.lost_revenue)}
              badge={<EstimateBadge />}
              hint={`${formatNumber(d.lost_units)} units of demand not filled (out of stock)`}
            />
          </div>
          <p className="mt-6 text-xs text-slate-500">
            Unit costs, the holding cost rate and supplier data are synthetic (generated with a fixed seed, see the cleaning report). Lost revenue is an estimate,
            and sales stand in for demand: the dataset itself hides demand during its own stockouts.
          </p>
        </>
      )}
    </QueryState>
  )
}
