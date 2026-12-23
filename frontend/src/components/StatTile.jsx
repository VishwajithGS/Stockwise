import { Link } from 'react-router'

import { formatGrowth } from '../lib/charts'

/** A headline number with an optional badge, change vs the previous period and hint. */
export default function StatTile({ label, value, badge, growth, growthLabel = 'vs previous period', hint, to }) {
  const body = (
    <div className={`card h-full p-4 ${to ? 'transition-colors hover:border-indigo-200' : ''}`}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm text-slate-500">{label}</span>
        {badge}
      </div>
      <div className="mt-1 text-2xl font-semibold text-slate-900">{value}</div>
      {growth !== undefined && (
        <div className="mt-1 text-xs">
          <span className={growth === null ? 'text-slate-400' : growth >= 0 ? 'text-emerald-700' : 'text-red-600'}>
            {growth === null ? '—' : `${growth >= 0 ? '▲' : '▼'} ${formatGrowth(growth)}`}
          </span>{' '}
          <span className="text-slate-500">{growthLabel}</span>
        </div>
      )}
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  )
  return to ? <Link to={to}>{body}</Link> : body
}
