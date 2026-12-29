import { Bar, BarChart, CartesianGrid, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import ChartCard, { TooltipBox } from '../charts/ChartCard'
import { STRATEGIES } from '../../lib/backtests'
import { INK, formatCompact, formatCompactMoney } from '../../lib/charts'
import { currencyCode, formatMoney, formatNumber, formatPercent } from '../../lib/format'

const METRICS = [
  { key: 'total_cost', label: 'Total inventory cost', axis: formatCompactMoney, value: formatMoney, note: 'lower is better' },
  { key: 'fill_rate', label: 'Fill rate', axis: (v) => `${Math.round(v * 100)}%`, value: formatPercent, note: 'higher is better' },
  { key: 'stockout_days', label: 'Stockout days', axis: formatCompact, value: formatNumber, note: 'lower is better' },
  { key: 'avg_inventory_value', label: 'Average stock at cost', axis: formatCompactMoney, value: formatMoney, note: 'capital tied up' },
]

function MiniBars({ metric, run }) {
  const data = STRATEGIES.map((s) => ({ name: s.short, label: s.label, color: s.color, value: Number(run.summary[s.key].totals[metric.key] ?? 0) }))
  return (
    <figure>
      <figcaption className="mb-1 text-sm font-medium text-slate-800">
        {metric.label} <span className="text-xs font-normal text-slate-500">({metric.note})</span>
      </figcaption>
      <div className="h-44">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 18, right: 8, bottom: 0, left: 0 }} barCategoryGap="30%">
            <CartesianGrid vertical={false} stroke={INK.grid} />
            <XAxis dataKey="name" tick={{ fontSize: 11, fill: INK.secondary }} tickLine={false} axisLine={{ stroke: INK.axis }} />
            <YAxis tickFormatter={metric.axis} tick={{ fontSize: 11, fill: INK.secondary }} tickLine={false} axisLine={false} width={52} />
            <Tooltip
              cursor={{ fill: '#f1f5f9' }}
              content={({ active, payload }) =>
                active && payload?.length ? (
                  <TooltipBox title={payload[0].payload.label} rows={[{ label: metric.label, value: metric.value(payload[0].payload.value), color: payload[0].payload.color }]} />
                ) : null
              }
            />
            <Bar dataKey="value" radius={[4, 4, 0, 0]} isAnimationActive={false}>
              {data.map((d) => (
                <Cell key={d.name} fill={d.color} />
              ))}
              <LabelList dataKey="value" position="top" formatter={metric.axis} style={{ fontSize: 11, fill: INK.primary }} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}

/** Small multiples: one bar chart per key metric, one axis each. */
export default function MetricBars({ run }) {
  const table = {
    columns: [
      { key: 'label', label: 'Strategy' },
      ...METRICS.map((m) => ({ key: m.key, label: m.label, align: 'right', format: m.value })),
      { key: 'holding_cost', label: 'Holding', align: 'right', format: formatMoney },
      { key: 'lost_margin', label: 'Lost margin', align: 'right', format: formatMoney },
      { key: 'ordering_cost', label: 'Ordering', align: 'right', format: formatMoney },
      { key: 'orders', label: 'Orders', align: 'right', format: formatNumber },
    ],
    rows: STRATEGIES.map((s) => ({ label: s.label, ...run.summary[s.key].totals })),
  }
  return (
    <ChartCard title="Key metrics, test period" subtitle={`All products together. Money in ${currencyCode()}; costs as stored (synthetic in simulation).`} table={table}>
      <div className="grid gap-6 sm:grid-cols-2">
        {METRICS.map((m) => (
          <MiniBars key={m.key} metric={m} run={run} />
        ))}
      </div>
    </ChartCard>
  )
}
