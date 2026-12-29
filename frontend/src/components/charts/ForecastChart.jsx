import { Area, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { INK, SERIES } from '../../lib/charts'
import { formatUnits } from '../../lib/forecast'
import { TooltipBox } from './ChartCard'

const ACTUAL = SERIES[0]
const FORECAST = SERIES[1]
const BASELINE = SERIES[2]

/**
 * Actual demand, the p50 forecast and its p10–p90 band on one axis.
 *
 * `points`: [{ x, actual?, p50?, p10?, p90?, baseline?, closed? }]. Closed days
 * carry nulls so the lines break instead of dropping to zero. `todayX` draws
 * a marker where history ends and the forecast begins.
 */
export default function ForecastChart({ points, todayX, formatX, formatTooltipX, baselineLabel, height = 300 }) {
  const data = points.map((p) => ({ ...p, band: p.p10 != null && p.p90 != null ? [p.p10, p.p90] : null }))
  const hasActual = data.some((p) => p.actual != null)
  const hasBaseline = data.some((p) => p.baseline != null)

  return (
    <div>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke={INK.grid} />
            <XAxis
              dataKey="x"
              tickFormatter={formatX}
              tick={{ fontSize: 11, fill: INK.secondary }}
              tickLine={false}
              axisLine={{ stroke: INK.axis }}
              minTickGap={28}
            />
            <YAxis tickFormatter={formatUnits} tick={{ fontSize: 11, fill: INK.secondary }} tickLine={false} axisLine={false} width={52} />
            <Tooltip
              cursor={{ stroke: INK.axis, strokeWidth: 1 }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null
                const p = payload[0].payload
                const title = (formatTooltipX ?? formatX)(p.x)
                if (p.closed) return <TooltipBox title={title} rows={[{ label: 'Shop closed', value: 'no demand expected' }]} />
                const rows = []
                if (p.actual != null) rows.push({ label: 'Actual demand', value: formatUnits(p.actual), color: ACTUAL })
                if (p.p50 != null) rows.push({ label: 'Forecast (p50)', value: formatUnits(p.p50), color: FORECAST })
                if (p.band) rows.push({ label: 'Likely range (p10–p90)', value: `${formatUnits(p.p10)} – ${formatUnits(p.p90)}` })
                if (p.baseline != null) rows.push({ label: baselineLabel ?? 'Baseline', value: formatUnits(p.baseline), color: BASELINE })
                return <TooltipBox title={title} rows={rows} />
              }}
            />
            <Area
              type="linear"
              dataKey="band"
              stroke="none"
              fill={FORECAST}
              fillOpacity={0.18}
              connectNulls={false}
              isAnimationActive={false}
              activeDot={false}
            />
            {hasActual && (
              <Line
                type="linear"
                dataKey="actual"
                stroke={ACTUAL}
                strokeWidth={2}
                dot={false}
                activeDot={{ r: 4, stroke: '#ffffff', strokeWidth: 2 }}
                connectNulls={false}
                isAnimationActive={false}
              />
            )}
            {hasBaseline && (
              <Line
                type="linear"
                dataKey="baseline"
                stroke={BASELINE}
                strokeWidth={2}
                strokeDasharray="4 3"
                dot={false}
                activeDot={{ r: 4, stroke: '#ffffff', strokeWidth: 2 }}
                connectNulls={false}
                isAnimationActive={false}
              />
            )}
            <Line
              type="linear"
              dataKey="p50"
              stroke={FORECAST}
              strokeWidth={2}
              dot={false}
              activeDot={{ r: 4, stroke: '#ffffff', strokeWidth: 2 }}
              connectNulls={false}
              isAnimationActive={false}
            />
            {todayX && <ReferenceLine x={todayX} stroke={INK.secondary} strokeDasharray="3 3" label={{ value: 'Today', position: 'insideTopLeft', fontSize: 11, fill: INK.secondary }} />}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <ul className="mt-2 flex flex-wrap items-center gap-4 text-xs text-slate-600" aria-label="Legend">
        {hasActual && <LegendItem color={ACTUAL} label="Actual demand" />}
        <LegendItem color={FORECAST} label="Forecast (p50)" />
        <li className="flex items-center gap-1.5">
          <span className="inline-block h-3 w-5 rounded-sm" style={{ background: FORECAST, opacity: 0.25 }} aria-hidden="true" />
          Likely range (p10–p90)
        </li>
        {hasBaseline && <LegendItem color={BASELINE} label={baselineLabel ?? 'Baseline'} dashed />}
        <li className="text-slate-400">Gaps are days the shop is closed.</li>
      </ul>
    </div>
  )
}

function LegendItem({ color, label, dashed }) {
  return (
    <li className="flex items-center gap-1.5">
      <span
        className="inline-block w-5"
        style={{ borderTop: `2px ${dashed ? 'dashed' : 'solid'} ${color}` }}
        aria-hidden="true"
      />
      {label}
    </li>
  )
}
