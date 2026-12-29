import { ErrorAlert, LoadingState } from '../../components/ui'
import { errorMessage } from '../../lib/api'
import { currencyCode, formatDate } from '../../lib/format'

/** Loading / error wrapper for a query; renders children(data) when ready. */
export function QueryState({ query, children }) {
  if (query.isError) return <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
  if (query.isPending) return <LoadingState />
  return <div className={query.isPlaceholderData ? 'opacity-60 transition-opacity' : ''}>{children(query.data)}</div>
}

export function PeriodNote({ period }) {
  return (
    <p className="mb-4 text-xs text-slate-500">
      {formatDate(period.date_from)} – {formatDate(period.date_to)} · {period.days} days
      {period.open_days != null && ` (${period.open_days} open)`} · amounts in {currencyCode()}
    </p>
  )
}

export function EstimateBadge() {
  return (
    <span
      className="inline-flex items-center rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800 ring-1 ring-inset ring-amber-200"
      title="Estimated: unfilled quantity x the dataset price. Sales are a proxy for demand."
    >
      Estimated
    </span>
  )
}

/** "Mar 2011", "7 Mar" style labels for chart axes. */
export function axisDate(iso, granularity) {
  const d = new Date(`${iso}T00:00:00`)
  if (granularity === 'month') return d.toLocaleDateString('en-GB', { month: 'short', year: '2-digit' })
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
}
