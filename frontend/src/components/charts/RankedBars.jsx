import { Link } from 'react-router'

import { SERIES } from '../../lib/charts'

/** A ranked list with a bar per row, scaled to the largest value. Doubles as its own table. */
export default function RankedBars({ items, format, detail, linkTo }) {
  const max = Math.max(...items.map((i) => Number(i.value)), 0)
  return (
    <ol className="space-y-2.5">
      {items.map((item, idx) => {
        const width = max ? Math.max(2, (Number(item.value) / max) * 100) : 0
        const label = linkTo?.(item) ? (
          <Link to={linkTo(item)} className="hover:text-indigo-600">
            {item.label}
          </Link>
        ) : (
          item.label
        )
        return (
          <li key={item.key ?? idx} className="text-sm">
            <div className="mb-1 flex items-baseline justify-between gap-3">
              <span className="min-w-0 truncate text-slate-800" title={item.title ?? item.label}>
                <span className="mr-2 text-xs tabular-nums text-slate-400">{idx + 1}</span>
                {label}
              </span>
              <span className="shrink-0 tabular-nums font-medium text-slate-900">
                {format(item.value)}
                {detail && <span className="ml-2 text-xs font-normal text-slate-500">{detail(item)}</span>}
              </span>
            </div>
            <div className="h-1.5 rounded-full bg-slate-100" aria-hidden="true">
              <div className="h-1.5 rounded-full" style={{ width: `${width}%`, background: SERIES[0] }} />
            </div>
          </li>
        )
      })}
    </ol>
  )
}
