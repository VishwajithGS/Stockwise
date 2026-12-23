import { CartesianGrid, Line, LineChart, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { INK, MONTHS, SERIES } from '../../lib/charts'
import { TooltipBox } from './ChartCard'

/**
 * One line per year across Jan..Dec (at most three years, so each keeps a
 * distinguishable colour), with the pre-Christmas months shaded.
 */
export default function YearLines({ points, years, valueKey, formatY, highlightMonths = [9, 10, 11], height = 280 }) {
  const shown = years.slice(-3)
  const data = MONTHS.map((name, i) => {
    const row = { month: name }
    for (const y of shown) {
      const p = points.find((pt) => pt.year === y && pt.month === i + 1)
      row[y] = p && p[valueKey] !== null ? Number(p[valueKey]) : null
    }
    return row
  })
  const first = MONTHS[highlightMonths[0] - 1]
  const last = MONTHS[highlightMonths[highlightMonths.length - 1] - 1]

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-4 text-xs text-slate-600" aria-label="Legend">
        {shown.map((y, i) => (
          <span key={y} className="flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-4 rounded" style={{ background: SERIES[i] }} aria-hidden="true" />
            {y}
          </span>
        ))}
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-3 w-4 rounded-sm bg-amber-100 ring-1 ring-amber-200" aria-hidden="true" />
          Pre-Christmas ({first}–{last})
        </span>
      </div>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <ReferenceArea x1={first} x2={last} fill="#fef3c7" fillOpacity={0.7} ifOverflow="extendDomain" />
            <CartesianGrid vertical={false} stroke={INK.grid} />
            <XAxis dataKey="month" tick={{ fontSize: 11, fill: INK.secondary }} tickLine={false} axisLine={{ stroke: INK.axis }} />
            <YAxis tickFormatter={formatY} tick={{ fontSize: 11, fill: INK.secondary }} tickLine={false} axisLine={false} width={56} />
            <Tooltip
              cursor={{ stroke: INK.axis, strokeWidth: 1 }}
              content={({ active, payload, label }) =>
                active && payload?.length ? (
                  <TooltipBox
                    title={label}
                    rows={shown.map((y, i) => ({
                      label: String(y),
                      value: payload[0].payload[y] === null ? '—' : formatY(payload[0].payload[y]),
                      color: SERIES[i],
                    }))}
                  />
                ) : null
              }
            />
            {shown.map((y, i) => (
              <Line
                key={y}
                type="monotone"
                dataKey={String(y)}
                name={String(y)}
                stroke={SERIES[i]}
                strokeWidth={2}
                dot={{ r: 3, fill: SERIES[i], stroke: '#ffffff', strokeWidth: 1 }}
                activeDot={{ r: 5, stroke: '#ffffff', strokeWidth: 2 }}
                connectNulls={false}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}
