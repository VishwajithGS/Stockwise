import { useEffect, useRef, useState } from 'react'

import { useAuth } from '../hooks/useAuth'
import { useAdvanceClock, useClock } from '../hooks/useClock'
import { errorMessage } from '../lib/api'
import { formatDate, formatMoney, formatNumber } from '../lib/format'
import { MANAGERS } from '../lib/roles'
import { Spinner } from './ui'

const STEPS = [1, 7, 30]

const JOB_LABELS = {
  'simulation.set_start_date': 'Starting new timeline',
  'simulation.advance': 'Advancing',
  'analytics.market_basket': 'Running basket analysis',
  'forecast.generate': 'Updating forecasts',
  'forecast.train': 'Retraining forecasts',
  'decisions.generate': 'Updating recommendations',
  'live.nightly': 'Nightly refresh',
  'workspace.reload_dataset': 'Loading the simulation dataset',
}

function jobLabel(job) {
  return JOB_LABELS[job?.type] ?? 'Working'
}

/** One job chained after a clock job (forecasts, then recommendations): its outcome for the notice. */
function followupText(job) {
  if (!job || !job.is_finished) return null
  const what = job.type === 'decisions.generate' ? 'Recommendation update' : 'Forecast update'
  if (job.status === 'FAILED') return `${what} failed: ${job.error || 'unknown error'}`
  if (job.result?.skipped) return null
  if (job.type === 'decisions.generate') return job.result ? 'recommendations updated' : null
  return job.result ? `forecasts updated${job.result.trained ? ' (model retrained)' : ''}` : null
}

function summary(job) {
  const r = job?.result
  if (!r) return null
  if (job.type === 'simulation.advance') {
    const parts = [
      `Advanced ${r.advanced_days} day(s) to ${formatDate(r.to_date)}`,
      `${formatNumber(r.units_sold)} units sold`,
      `${formatNumber(r.units_lost)} lost (est. ${formatMoney(r.lost_revenue)})`,
    ]
    if (r.purchase_orders_delivered) parts.push(`${r.purchase_orders_delivered} PO(s) delivered`)
    if (r.stopped_at_end_of_data) parts.push('reached the end of the data')
    return parts.join(' · ')
  }
  if (job.type === 'forecast.generate' || job.type === 'forecast.train') {
    if (r.skipped) return r.skipped
    return `Forecasts for ${formatNumber(r.products)} products${r.trained ? ' (model retrained)' : ''}`
  }
  if (job.type === 'decisions.generate') {
    const n = Object.values(r.recommendations || {}).reduce((a, b) => a + b, 0)
    return `Recommendations updated: ${formatNumber(n)} open, ${formatNumber(r.alerts?.active ?? 0)} active alerts`
  }
  if (job.type === 'live.nightly') {
    return r.skipped || `Nightly refresh for ${formatDate(r.for_date)}`
  }
  if (job.type === 'workspace.reload_dataset') {
    return `Simulation dataset loaded: ${formatNumber(r.products)} products`
  }
  if (job.type === 'analytics.market_basket') {
    return `Basket analysis: ${formatNumber(r.rules)} rules from ${formatNumber(r.baskets)} invoices`
  }
  return `New timeline started on ${formatDate(r.start_date)}`
}

/**
 * Top bar clock: the simulated date, Advance buttons for managers, and the
 * progress of a running clock job. The result or error of a job that finished
 * while this tab was watching is shown until dismissed.
 */
export default function ClockWidget() {
  const { can } = useAuth()
  const isManager = can(MANAGERS)
  const { data: clock } = useClock()
  const advance = useAdvanceClock()

  // Jobs seen running in this tab; only their outcome is reported here.
  const watched = useRef(new Set())
  const [notice, setNotice] = useState(null)

  useEffect(() => {
    if (!clock) return
    if (clock.active_job) watched.current.add(clock.active_job.id)
    const last = clock.last_job
    if (!clock.is_running && last?.is_finished && watched.current.has(last.id)) {
      watched.current.delete(last.id)
      const chain = clock.followup_jobs ?? (clock.followup_job ? [clock.followup_job] : [])
      const next = chain.map(followupText).filter(Boolean)
      if (last.status === 'FAILED') setNotice({ tone: 'error', text: last.error || 'The clock job failed.' })
      else if (chain.some((j) => j.status === 'FAILED')) setNotice({ tone: 'error', text: [summary(last) || 'Done', ...next].join(' · ') })
      else setNotice({ tone: 'ok', text: [summary(last) || 'Done.', ...next].join(' · ') })
    }
  }, [clock])

  const running = clock?.is_running
  const job = clock?.active_job
  const atEnd = clock?.days_remaining === 0
  const live = clock?.mode === 'LIVE'

  function onAdvance(days) {
    setNotice(null)
    advance.reset()
    advance.mutate(days, { onSuccess: (queued) => watched.current.add(queued.id) })
  }

  return (
    <div className="flex min-w-0 items-center gap-3">
      {live ? (
        <div
          className="flex shrink-0 items-center gap-2 rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-800 ring-1 ring-emerald-200"
          title={`Live business data. Today is the real date in ${clock.timezone}; amounts in ${clock.currency}.${clock.setup_complete ? '' : ' Live setup is not finished yet.'}`}
        >
          <span className="h-2 w-2 rounded-full bg-emerald-500" aria-hidden="true" />
          Live: {formatDate(clock.today)}
          {!clock.setup_complete && <span className="font-normal text-emerald-700">· setting up</span>}
        </div>
      ) : (
        <div
          className="flex shrink-0 items-center gap-2 rounded-full bg-amber-50 px-3 py-1 text-xs font-medium text-amber-800 ring-1 ring-amber-200"
          title="The app treats this historical date as today. Each advance replays the real sales of the following days."
        >
          <span aria-hidden="true">◷</span>
          Simulation: {clock ? formatDate(clock.today) : '…'}
        </div>
      )}

      {running ? (
        <div className="flex min-w-0 items-center gap-2 text-xs text-slate-600" role="status" aria-live="polite">
          <Spinner className="text-indigo-600" />
          <span className="shrink-0 font-medium">{jobLabel(job)}</span>
          <div className="h-1.5 w-32 overflow-hidden rounded-full bg-slate-200" aria-hidden="true">
            <div className="h-full bg-indigo-600 transition-all" style={{ width: `${job?.percent ?? 5}%` }} />
          </div>
          <span className="truncate">{job?.message || 'Queued…'}</span>
        </div>
      ) : (
        isManager &&
        clock &&
        !live && (
          <div className="flex items-center gap-1" role="group" aria-label="Advance the simulation clock">
            <span className="mr-1 text-xs text-slate-500">Advance</span>
            {STEPS.map((d) => (
              <button
                key={d}
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={advance.isPending || atEnd}
                onClick={() => onAdvance(d)}
                title={atEnd ? 'The simulation has reached the last day of the data.' : `Replay the next ${d} day(s) of sales`}
              >
                +{d}d
              </button>
            ))}
          </div>
        )
      )}

      {advance.isError && !running && (
        <span className="truncate text-xs text-red-600" role="alert">
          {errorMessage(advance.error)}
        </span>
      )}
      {notice && !running && (
        <span className={`flex min-w-0 items-center gap-1 text-xs ${notice.tone === 'error' ? 'text-red-600' : 'text-emerald-700'}`} role="status">
          <span className="truncate" title={notice.text}>
            {notice.text}
          </span>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setNotice(null)} aria-label="Dismiss">
            ✕
          </button>
        </span>
      )}
    </div>
  )
}
