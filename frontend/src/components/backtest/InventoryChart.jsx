import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import ChartCard, { TooltipBox } from '../charts/ChartCard'
import { ErrorAlert, LoadingState } from '../ui'
import { STRATEGIES } from '../../lib/backtests'
import { INK, formatCompact } from '../../lib/charts'
import { formatDate, formatNumber } from '../../lib/format'

const short = (d) => new Date(`${d}T00:00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })

/** Stockout days of one strategy as marks along the period. */
function StockoutStrip({ strategy, lost, days }) {
  const n = lost.length
  const count = lost.filter((x) => x > 0).length
  return (
    <div className="flex items-center gap-3 text-xs">
      <span className="w-44 shrink-0 text-slate-600">
        {strategy.short}: {formatNumber(count)} stockout day{count === 1 ? '' : 's'}
      </span>
      <div className="relative h-3 flex-1 rounded bg-slate-100" role="img" aria-label={`${strategy.label}: ${count} stockout days`}>
        {lost.map((x, i) =>
          x > 0 ? (
            <span
              key={i}
              className="absolute top-0 h-3 rounded-sm"
              style={{ left: `${(i / n) * 100}%`, width: `max(${100 / n}%, 2px)`, background: strategy.color }}
              title={`${formatDate(days[i])}: ${formatNumber(x)} units lost`}
            />
          ) : null,
        )}
      </div>
    </div>
  )
}

export default function InventoryChart({ series, isLoading, error, onRetry, picker }) {
  let body
  if (error) body = <ErrorAlert onRetry={onRetry}>Could not load this product’s series.</ErrorAlert>
  else if (isLoading || !series) body = <LoadingState />
  else {
    const data = series.days.map((d, i) => {
      const row = { day: d }
      for (const s of STRATEGIES) {
        const v = series.strategies[s.key]
        row[s.key] = v.stock[i]
        row[`${s.key}_lost`] = v.lost[i]
        row[`${s.key}_ordered`] = v.ordered[i]
      }
      return row
    })
    body = (
      <div>
        <div className="h-72">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke={INK.grid} />
              <XAxis dataKey="day" tickFormatter={short} tick={{ fontSize: 11, fill: INK.secondary }} tickLine={false} axisLine={{ stroke: INK.axis }} minTickGap={32} />
              <YAxis tickFormatter={formatCompact} tick={{ fontSize: 11, fill: INK.secondary }} tickLine={false} axisLine={false} width={48} />
              <Tooltip
                cursor={{ stroke: INK.axis, strokeWidth: 1 }}
                content={({ active, payload }) => {
                  if (!active || !payload?.length) return null
                  const p = payload[0].payload
                  return (
                    <TooltipBox
                      title={formatDate(p.day)}
                      rows={STRATEGIES.map((s) => ({
                        label: s.short,
                        color: s.color,
                        value: `${formatNumber(p[s.key])} in stock${p[`${s.key}_lost`] ? ` · ${formatNumber(p[`${s.key}_lost`])} lost` : ''}${p[`${s.key}_ordered`] ? ` · ordered ${formatNumber(p[`${s.key}_ordered`])}` : ''}`,
                      }))}
                    />
                  )
                }}
              />
              {STRATEGIES.map((s) => (
                <Line key={s.key} type="stepAfter" dataKey={s.key} stroke={s.color} strokeWidth={2} dot={false} activeDot={{ r: 4, stroke: '#ffffff', strokeWidth: 2 }} isAnimationActive={false} />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
        <ul className="mt-2 flex flex-wrap items-center gap-4 text-xs text-slate-600" aria-label="Legend">
          {STRATEGIES.map((s) => (
            <li key={s.key} className="flex items-center gap-1.5">
              <span className="inline-block h-0.5 w-5" style={{ background: s.color }} aria-hidden="true" />
              {s.label}
            </li>
          ))}
        </ul>
        <div className="mt-4 space-y-1.5">
          <div className="text-xs font-medium text-slate-700">Days with lost sales</div>
          {STRATEGIES.map((s) => (
            <StockoutStrip key={s.key} strategy={s} lost={series.strategies[s.key].lost} days={series.days} />
          ))}
        </div>
      </div>
    )
  }

  const table =
    series && !isLoading
      ? {
          columns: [
            { key: 'day', label: 'Day', format: formatDate },
            ...STRATEGIES.flatMap((s) => [
              { key: s.key, label: `${s.short} stock`, align: 'right', format: formatNumber },
              { key: `${s.key}_lost`, label: `${s.short} lost`, align: 'right', format: formatNumber },
            ]),
          ],
          rows: series.days.map((d, i) => ({
            day: d,
            ...Object.fromEntries(STRATEGIES.flatMap((s) => [[s.key, series.strategies[s.key].stock[i]], [`${s.key}_lost`, series.strategies[s.key].lost[i]]])),
          })),
        }
      : null

  return (
    <ChartCard
      title={series ? `Stock over the test period: ${series.name}` : 'Stock over the test period'}
      subtitle="End-of-day stock under each strategy, from the same starting stock and the same real demand."
      actions={picker}
      table={table}
    >
      {body}
    </ChartCard>
  )
}
