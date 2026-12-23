import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { INK, SERIES } from '../../lib/charts'
import { TooltipBox } from './ChartCard'

/**
 * One series over time. Points with `value: null` (closed days) leave a gap
 * instead of dropping to zero. `tooltipRows(point)` adds extra tooltip lines.
 */
export default function TrendChart({ data, formatX, formatY, formatTooltipX, label, tooltipRows, height = 260 }) {
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke={INK.grid} />
          <XAxis
            dataKey="x"
            tickFormatter={formatX}
            tick={{ fontSize: 11, fill: INK.secondary }}
            tickLine={false}
            axisLine={{ stroke: INK.axis }}
            minTickGap={24}
          />
          <YAxis tickFormatter={formatY} tick={{ fontSize: 11, fill: INK.secondary }} tickLine={false} axisLine={false} width={56} />
          <Tooltip
            cursor={{ stroke: INK.axis, strokeWidth: 1 }}
            content={({ active, payload }) => {
              if (!active || !payload?.length) return null
              const p = payload[0].payload
              return (
                <TooltipBox
                  title={(formatTooltipX ?? formatX)(p.x)}
                  rows={[
                    { label, value: p.value === null ? 'Shop closed' : formatY(p.value), color: SERIES[0] },
                    ...(tooltipRows ? tooltipRows(p) : []),
                  ]}
                />
              )
            }}
          />
          <Line
            type="monotone"
            dataKey="value"
            stroke={SERIES[0]}
            strokeWidth={2}
            dot={false}
            activeDot={{ r: 4, stroke: '#ffffff', strokeWidth: 2 }}
            connectNulls={false}
            isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}
