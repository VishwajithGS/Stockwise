import { useState } from 'react'

import ChartCard from '../../components/charts/ChartCard'
import Heatmap from '../../components/charts/Heatmap'
import YearLines from '../../components/charts/YearLines'
import StatTile from '../../components/StatTile'
import { useSeasonality } from '../../hooks/useAnalytics'
import { MONTHS, WEEKDAYS, formatCompactMoney } from '../../lib/charts'
import { formatDate, formatMoney, formatNumber, formatPercent } from '../../lib/format'
import { QueryState } from './common'

export default function SeasonalityTab({ filters }) {
  const [measure, setMeasure] = useState('revenue_per_open_day')
  // Seasonality always covers all history up to today; category/product apply.
  const query = useSeasonality(filters.filterParams, { enabled: filters.ready })

  return (
    <QueryState query={query}>
      {(d) => {
        const years = [...new Set(d.monthly.map((m) => m.year))]
        const complete = d.years.filter((y) => y.complete)
        const perDay = measure === 'revenue_per_open_day'
        return (
          <>
            <p className="mb-4 text-xs text-slate-500">
              All sales from {formatDate(d.period.date_from)} to {formatDate(d.period.date_to)} (simulated today). Averages divide by days the shop was open.
            </p>
            <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <StatTile
                label="Busiest month"
                value={d.peak_month ? MONTHS[d.peak_month - 1] : '—'}
                hint="Highest revenue per open day over the period"
              />
              {complete.map((y) => (
                <StatTile
                  key={y.year}
                  label={`${y.year}: share in Sep–Nov`}
                  value={formatPercent(y.pre_christmas_share)}
                  hint={`${formatMoney(y.pre_christmas_revenue)} of ${formatMoney(y.revenue)}; 25% if flat`}
                />
              ))}
              {complete.length === 0 && <StatTile label="Pre-Christmas share" value="—" hint="Needs a complete calendar year of sales before today." />}
            </div>

            <ChartCard
              className="mb-6"
              title="Monthly trend by year"
              subtitle="The pre-Christmas months (Sep–Nov) are shaded. Partial years show the months reached so far."
              actions={
                <select className="input w-44 py-1 text-xs" value={measure} onChange={(e) => setMeasure(e.target.value)} aria-label="Measure">
                  <option value="revenue_per_open_day">Revenue per open day</option>
                  <option value="revenue">Total revenue</option>
                </select>
              }
              table={{
                columns: [
                  { key: 'year', label: 'Year' },
                  { key: 'month', label: 'Month', format: (m) => MONTHS[m - 1] },
                  { key: 'revenue', label: 'Revenue', align: 'right', format: (v) => formatMoney(v) },
                  { key: 'open_days', label: 'Open days', align: 'right' },
                  { key: 'revenue_per_open_day', label: 'Per open day', align: 'right', format: (v) => formatMoney(v) },
                ],
                rows: d.monthly,
              }}
            >
              <YearLines points={d.monthly} years={years} valueKey={measure} formatY={formatCompactMoney} highlightMonths={d.pre_christmas_months} />
              {years.length > 3 && <p className="mt-2 text-xs text-slate-500">Showing the last three years.</p>}
            </ChartCard>

            <ChartCard
              title="Weekday × month"
              subtitle="Average revenue per open day. Hatched cells: the shop never opened (Saturdays, holiday closures)."
              table={{
                columns: [
                  { key: 'month', label: 'Month', format: (m) => MONTHS[m - 1] },
                  { key: 'weekday', label: 'Weekday', format: (w) => WEEKDAYS[w - 1] },
                  { key: 'revenue_per_open_day', label: 'Per open day', align: 'right', format: (v) => (v === null ? 'Closed' : formatMoney(v)) },
                  { key: 'open_days', label: 'Open days', align: 'right' },
                  { key: 'revenue', label: 'Revenue', align: 'right', format: (v) => formatMoney(v) },
                ],
                rows: d.heatmap,
              }}
            >
              <Heatmap
                cells={d.heatmap}
                valueKey="revenue_per_open_day"
                format={(v, short) => (v === null || v === undefined ? '—' : short ? formatCompactMoney(v) : formatMoney(v))}
                describe={(c) =>
                  `${c.wd} in ${c.m}: ${formatMoney(c.revenue_per_open_day)} per open day over ${c.open_days} day(s), ${formatNumber(c.units)} units`
                }
              />
            </ChartCard>
          </>
        )
      }}
    </QueryState>
  )
}
