import { Link } from 'react-router'

import { HEALTH, HEALTH_ORDER } from '../../lib/charts'
import { formatNumber } from '../../lib/format'

/**
 * Products per health status: one segmented bar (2px gaps) plus a labelled
 * legend with counts, so the status never depends on colour alone.
 */
export default function StatusBar({ summary, linkTo }) {
  const byStatus = Object.fromEntries(summary.map((s) => [s.status, s]))
  const total = summary.reduce((n, s) => n + s.products, 0)
  return (
    <div>
      <div className="flex h-3 gap-0.5 overflow-hidden rounded-full" role="img" aria-label="Products by health status">
        {HEALTH_ORDER.map((status) => {
          const n = byStatus[status]?.products ?? 0
          return n > 0 ? (
            <div key={status} style={{ flexGrow: n, background: HEALTH[status].color }} title={`${HEALTH[status].label}: ${formatNumber(n)}`} />
          ) : null
        })}
        {total === 0 && <div className="flex-1 bg-slate-100" />}
      </div>
      <ul className="mt-3 grid grid-cols-2 gap-2 text-sm">
        {HEALTH_ORDER.map((status) => {
          const s = byStatus[status]
          const body = (
            <>
              <span className="flex items-center gap-2 text-slate-700">
                <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: HEALTH[status].color }} aria-hidden="true" />
                {HEALTH[status].label}
              </span>
              <span className="tabular-nums font-medium text-slate-900">
                {formatNumber(s?.products ?? 0)}
                {total > 0 && <span className="ml-1 text-xs font-normal text-slate-500">({Math.round(((s?.products ?? 0) / total) * 100)}%)</span>}
              </span>
            </>
          )
          return (
            <li key={status}>
              {linkTo ? (
                <Link to={linkTo(status)} className="flex items-center justify-between rounded px-2 py-1 hover:bg-slate-50" title={HEALTH[status].hint}>
                  {body}
                </Link>
              ) : (
                <div className="flex items-center justify-between px-2 py-1" title={HEALTH[status].hint}>
                  {body}
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
