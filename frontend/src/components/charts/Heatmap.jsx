import { useState } from 'react'

import { BLUE_RAMP, MONTHS, WEEKDAYS, inkOn, rampColor } from '../../lib/charts'

/**
 * Weekday x month grid shaded by a value (one-hue ramp, light = low). Cells where
 * the shop never opened are hatched and labelled "Closed".
 */
export default function Heatmap({ cells, valueKey, format, describe }) {
  const [hover, setHover] = useState(null)
  const max = Math.max(...cells.map((c) => Number(c[valueKey] ?? 0)), 0)
  const at = (weekday, month) => cells.find((c) => c.weekday === weekday && c.month === month)

  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full border-separate" style={{ borderSpacing: 2 }}>
          <thead>
            <tr>
              <th className="w-10" />
              {MONTHS.map((m) => (
                <th key={m} scope="col" className="pb-1 text-center text-[11px] font-medium text-slate-500">
                  {m}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {WEEKDAYS.map((wd, wi) => (
              <tr key={wd}>
                <th scope="row" className="pr-2 text-right text-[11px] font-medium text-slate-500">
                  {wd}
                </th>
                {MONTHS.map((m, mi) => {
                  const c = at(wi + 1, mi + 1)
                  const value = c?.[valueKey]
                  const closed = !c || c.open_days === 0
                  const bg = closed ? undefined : rampColor(Number(value ?? 0), max)
                  return (
                    <td
                      key={m}
                      className="h-9 min-w-12 rounded text-center text-[11px] tabular-nums"
                      style={
                        closed
                          ? { backgroundImage: 'repeating-linear-gradient(45deg, #f1f5f9 0 4px, #e2e8f0 4px 6px)', color: '#64748b' }
                          : { background: bg, color: inkOn(bg) }
                      }
                      onMouseEnter={() => setHover(c ? { ...c, wd, m } : null)}
                      onMouseLeave={() => setHover(null)}
                      title={closed ? `${wd} in ${m}: closed` : `${wd} in ${m}: ${format(value)} (${c.open_days} open days)`}
                    >
                      {closed ? 'Closed' : format(value, true)}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-500">
        <div className="flex items-center gap-2" aria-label="Colour scale">
          <span>Low</span>
          <span className="flex h-2.5 w-40 overflow-hidden rounded">
            {BLUE_RAMP.map((c) => (
              <span key={c} className="flex-1" style={{ background: c }} />
            ))}
          </span>
          <span>High ({format(max)})</span>
        </div>
        <div className="min-h-4 text-slate-600" aria-live="polite">
          {hover && (hover.open_days ? describe(hover) : `${hover.wd} in ${hover.m}: shop closed`)}
        </div>
      </div>
    </div>
  )
}
