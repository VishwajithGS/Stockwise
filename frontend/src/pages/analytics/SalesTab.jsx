import { useState } from 'react'

import ChartCard from '../../components/charts/ChartCard'
import RankedBars from '../../components/charts/RankedBars'
import TrendChart from '../../components/charts/TrendChart'
import StatTile from '../../components/StatTile'
import { EmptyState } from '../../components/ui'
import { useSalesAnalytics } from '../../hooks/useAnalytics'
import { formatCompact, formatCompactMoney } from '../../lib/charts'
import { formatDate, formatMoney, formatNumber, formatPercent } from '../../lib/format'
import { PeriodNote, QueryState, axisDate } from './common'

const GRANULARITIES = [
  { value: 'day', label: 'Daily' },
  { value: 'week', label: 'Weekly' },
  { value: 'month', label: 'Monthly' },
]

export default function SalesTab({ filters }) {
  const [granularity, setGranularity] = useState('day')
  const [metric, setMetric] = useState('revenue')
  const query = useSalesAnalytics({ ...filters.apiParams, granularity }, { enabled: filters.ready })

  return (
    <QueryState query={query}>
      {(d) => {
        const isRevenue = metric === 'revenue'
        const points = d.series.map((p) => ({
          x: p.period_start,
          // A closed day with no sales is a gap, not a drop to zero.
          value: granularity === 'day' && p.open_days === 0 && p.units === 0 ? null : Number(isRevenue ? p.revenue : p.units),
          raw: p,
        }))
        return (
          <>
            <PeriodNote period={d.period} />
            <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <StatTile label="Revenue" value={formatMoney(d.totals.revenue)} growth={d.growth.revenue} />
              <StatTile label="Units sold" value={formatNumber(d.totals.units)} growth={d.growth.units} />
              <StatTile label="Invoices" value={formatNumber(d.totals.invoices)} growth={d.growth.invoices} />
              <StatTile
                label="Revenue per open day"
                value={formatMoney(d.totals.avg_revenue_per_open_day)}
                hint={`${d.period.open_days} open days; closed days (Saturdays, holidays) are left out.`}
              />
            </div>

            <ChartCard
              className="mb-6"
              title={isRevenue ? 'Revenue over time' : 'Units sold over time'}
              subtitle={`${GRANULARITIES.find((g) => g.value === granularity).label}. Previous period for growth: ${formatDate(d.previous_period.date_from)} – ${formatDate(d.previous_period.date_to)}.`}
              actions={
                <>
                  <select className="input w-28 py-1 text-xs" value={metric} onChange={(e) => setMetric(e.target.value)} aria-label="Measure">
                    <option value="revenue">Revenue</option>
                    <option value="units">Units</option>
                  </select>
                  <select className="input w-28 py-1 text-xs" value={granularity} onChange={(e) => setGranularity(e.target.value)} aria-label="Granularity">
                    {GRANULARITIES.map((g) => (
                      <option key={g.value} value={g.value}>
                        {g.label}
                      </option>
                    ))}
                  </select>
                </>
              }
              table={{
                columns: [
                  { key: 'period_start', label: granularity === 'day' ? 'Day' : 'Period from', format: (v) => formatDate(v) },
                  { key: 'revenue', label: 'Revenue', align: 'right', format: (v) => formatMoney(v) },
                  { key: 'units', label: 'Units', align: 'right', format: formatNumber },
                  { key: 'invoices', label: 'Invoices', align: 'right', format: formatNumber },
                  { key: 'open_days', label: 'Open days', align: 'right' },
                ],
                rows: d.series,
              }}
            >
              {d.totals.lines === 0 ? (
                <EmptyState title="No sales in this period" />
              ) : (
                <TrendChart
                  data={points}
                  label={isRevenue ? 'Revenue' : 'Units'}
                  formatX={(x) => axisDate(x, granularity)}
                  formatTooltipX={(x) => (granularity === 'day' ? formatDate(x) : `${granularity === 'week' ? 'Week of' : ''} ${formatDate(x)}`)}
                  formatY={(v) => (isRevenue ? formatCompactMoney(v) : formatCompact(v))}
                  tooltipRows={(p) => [
                    { label: isRevenue ? 'Units' : 'Revenue', value: isRevenue ? formatNumber(p.raw.units) : formatMoney(p.raw.revenue) },
                    { label: 'Open days', value: `${p.raw.open_days} of ${p.raw.days}` },
                  ]}
                />
              )}
              <p className="mt-2 text-xs text-slate-500">Gaps are days the shop was closed.</p>
            </ChartCard>

            <div className="grid gap-6 lg:grid-cols-2">
              <ChartCard title="Top products" subtitle="By revenue in the period">
                {d.top_products.length === 0 ? (
                  <EmptyState title="No sales" />
                ) : (
                  <RankedBars
                    items={d.top_products.map((p) => ({ key: p.id, id: p.id, label: p.name, title: `${p.sku} · ${p.name}`, value: p.revenue, units: p.units, share: p.share }))}
                    format={(v) => formatMoney(v)}
                    detail={(i) => `${formatPercent(i.share)} · ${formatNumber(i.units)} units`}
                    linkTo={(i) => `/products/${i.id}`}
                  />
                )}
              </ChartCard>
              <ChartCard title="Top categories" subtitle="By revenue in the period (keyword categories)">
                {d.top_categories.length === 0 ? (
                  <EmptyState title="No sales" />
                ) : (
                  <RankedBars
                    items={d.top_categories.map((c) => ({ key: c.id ?? 'none', label: c.name, value: c.revenue, units: c.units, share: c.share }))}
                    format={(v) => formatMoney(v)}
                    detail={(i) => `${formatPercent(i.share)} · ${formatNumber(i.units)} units`}
                  />
                )}
              </ChartCard>
            </div>
          </>
        )
      }}
    </QueryState>
  )
}
