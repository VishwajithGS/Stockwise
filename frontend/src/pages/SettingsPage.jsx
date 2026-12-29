import { useEffect, useState } from 'react'
import { useLocation } from 'react-router'

import CleaningReport from '../components/CleaningReport'
import Modal from '../components/Modal'
import WorkspaceSection from '../components/workspace/WorkspaceSection'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader, SyntheticBadge } from '../components/ui'
import { useClock, useSetStartDate } from '../hooks/useClock'
import { useRunBasket } from '../hooks/useAnalytics'
import { useJobs } from '../hooks/useJobs'
import { useSettings } from '../hooks/useSettings'
import { errorMessage } from '../lib/api'
import { formatDate, formatDateTime, formatNumber, formatPercent } from '../lib/format'

const JOB_LABELS = {
  'simulation.advance': 'Advance clock',
  'simulation.set_start_date': 'New timeline',
  'analytics.market_basket': 'Market basket analysis',
  'forecast.generate': 'Forecast update',
  'forecast.train': 'Model retraining',
  'decisions.generate': 'Recommendations update',
  'backtest.run': 'Strategy backtest',
  'live.nightly': 'Nightly refresh',
  'workspace.reload_dataset': 'Reload simulation dataset',
}
const JOB_TONES = { PENDING: 'slate', RUNNING: 'blue', SUCCEEDED: 'green', FAILED: 'red' }

function Section({ title, subtitle, actions, children }) {
  return (
    <section className="card mb-6">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div>
          <h2 className="font-semibold text-slate-900">{title}</h2>
          {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
        </div>
        {actions}
      </div>
      <div className="p-4">{children}</div>
    </section>
  )
}

function Stat({ label, children }) {
  return (
    <div>
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-1 text-sm text-slate-900">{children}</dd>
    </div>
  )
}

// ---------- clock ----------

function ResetDialog({ open, startDate, onClose }) {
  const [typed, setTyped] = useState('')
  const setStart = useSetStartDate()

  function close() {
    setTyped('')
    setStart.reset()
    onClose()
  }

  function submit(e) {
    e.preventDefault()
    setStart.mutate(startDate, { onSuccess: close })
  }

  return (
    <Modal
      open={open}
      title="Start a new timeline"
      onClose={close}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={close}>
            Cancel
          </button>
          <button type="submit" form="reset-form" className="btn btn-danger" disabled={typed !== 'RESET' || setStart.isPending}>
            {setStart.isPending ? 'Starting…' : 'Reset and start'}
          </button>
        </>
      }
    >
      <form id="reset-form" onSubmit={submit} className="space-y-3 text-sm">
        <p>
          The simulation restarts on <strong>{formatDate(startDate)}</strong>. This <strong>permanently deletes</strong> every sale, lost sale,
          purchase order and stock movement of the current timeline, including manual sales and CSV imports.
        </p>
        <ul className="list-disc space-y-1 pl-5 text-slate-600">
          <li>Dataset sales before that date are imported as history.</li>
          <li>Starting stock is set to about 14 days of each product&apos;s average demand.</li>
          <li>The sales of the start date itself are then replayed.</li>
        </ul>
        <p>Products, suppliers, users and settings are kept.</p>
        <div>
          <label htmlFor="reset-confirm" className="label">
            Type RESET to confirm
          </label>
          <input id="reset-confirm" className="input" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" autoFocus />
        </div>
        <ErrorAlert>{setStart.isError && errorMessage(setStart.error)}</ErrorAlert>
      </form>
    </Modal>
  )
}

function ClockSection() {
  const clock = useClock()
  const [picked, setPicked] = useState('')
  const [dialogOpen, setDialogOpen] = useState(false)

  if (clock.isPending) return <Section title="Simulation clock"><LoadingState /></Section>
  if (clock.isError)
    return (
      <Section title="Simulation clock">
        <ErrorAlert onRetry={clock.refetch}>{errorMessage(clock.error)}</ErrorAlert>
      </Section>
    )

  const c = clock.data
  const startDate = picked || c.start_date || c.default_start_date
  const outOfRange = (c.earliest_start && startDate < c.earliest_start) || (c.latest_start && startDate > c.latest_start)

  return (
    <Section
      title="Simulation clock"
      subtitle="The app treats a historical date as today and replays the real Online Retail II sales day by day."
    >
      <dl className="mb-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Simulated today">{formatDate(c.today)}</Stat>
        <Stat label="Timeline started">{c.start_date ? formatDate(c.start_date) : <span className="text-slate-500">Not set</span>}</Stat>
        <Stat label="Days of data left">{c.days_remaining ?? '—'}</Stat>
        <Stat label="Dataset covers">
          {formatDate(c.data_first_day)} – {formatDate(c.data_last_day)}
        </Stat>
      </dl>

      <div className="flex flex-wrap items-end gap-3">
        <div>
          <label htmlFor="start-date" className="label">
            New start date
          </label>
          <input
            id="start-date"
            type="date"
            className="input w-48"
            value={startDate}
            min={c.earliest_start ?? undefined}
            max={c.latest_start ?? undefined}
            onChange={(e) => setPicked(e.target.value)}
          />
        </div>
        <button type="button" className="btn btn-danger" disabled={c.is_running || outOfRange || !startDate} onClick={() => setDialogOpen(true)}>
          Start new timeline…
        </button>
        {picked && picked !== c.default_start_date && (
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setPicked(c.default_start_date)}>
            Use default ({formatDate(c.default_start_date)})
          </button>
        )}
      </div>
      <p className="mt-2 text-xs text-slate-500">
        Allowed: {formatDate(c.earliest_start)} to {formatDate(c.latest_start)} (90 days of history are needed for the starting stock).
        {c.is_running && ' A clock job is running; wait for it to finish.'}
      </p>
      {outOfRange && <p className="mt-1 text-xs text-red-600">Choose a date inside the allowed range.</p>}

      <ResetDialog open={dialogOpen} startDate={startDate} onClose={() => setDialogOpen(false)} />
    </Section>
  )
}

function JobsSection() {
  const jobs = useJobs({ limit: 10 })
  const { data: clock } = useClock()
  const runBasket = useRunBasket()
  return (
    <Section
      title="Recent background jobs"
      subtitle="Clock advances, resets and analyses run in the background, one at a time. Times are real (wall-clock) times."
      actions={
        <div className="flex flex-col items-end gap-1">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={runBasket.isPending || clock?.is_running}
            onClick={() => runBasket.mutate()}
            title="Mine association rules from invoices up to simulated today, with the default thresholds."
          >
            {runBasket.isPending ? 'Queuing…' : 'Run basket analysis now'}
          </button>
          {runBasket.isError && <span className="text-xs text-red-600">{errorMessage(runBasket.error)}</span>}
        </div>
      }
    >
      {jobs.isError ? (
        <ErrorAlert onRetry={jobs.refetch}>{errorMessage(jobs.error)}</ErrorAlert>
      ) : jobs.isPending ? (
        <LoadingState />
      ) : jobs.data.length === 0 ? (
        <EmptyState title="No jobs yet" />
      ) : (
        <div className="-m-4 overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200">
            <thead className="bg-slate-50">
              <tr>
                <th className="th">Job</th>
                <th className="th">Status</th>
                <th className="th">Started</th>
                <th className="th">Finished</th>
                <th className="th">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {jobs.data.map((j) => (
                <tr key={j.id}>
                  <td className="td">
                    <div className="font-medium text-slate-900">{JOB_LABELS[j.type] ?? j.type}</div>
                    <div className="text-xs text-slate-500">
                      #{j.id}
                      {j.params?.days ? ` · ${j.params.days} day(s)` : ''}
                      {j.params?.start_date ? ` · ${formatDate(j.params.start_date)}` : ''}
                      {j.result?.computed_for ? ` · for ${formatDate(j.result.computed_for)}` : ''}
                    </div>
                  </td>
                  <td className="td">
                    <Badge tone={JOB_TONES[j.status]}>{j.status}</Badge>
                    {j.status === 'RUNNING' && j.percent !== null && <span className="ml-2 text-xs text-slate-500">{j.percent}%</span>}
                  </td>
                  <td className="td whitespace-nowrap">{formatDateTime(j.started_at ?? j.created_at)}</td>
                  <td className="td whitespace-nowrap">{formatDateTime(j.finished_at)}</td>
                  <td className={`td max-w-md text-xs ${j.error ? 'text-red-600' : ''}`}>
                    {j.error || (j.type === 'analytics.market_basket' && j.result ? `${formatNumber(j.result.rules)} rules from ${formatNumber(j.result.baskets)} invoices` : j.message) || '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  )
}

// ---------- assumptions ----------

function AssumptionsSection() {
  const settings = useSettings()
  return (
    <Section title="Business assumptions" subtitle="Values used by costs, analytics and the simulation. Money is in GBP (the dataset's currency).">
      {settings.isError ? (
        <ErrorAlert onRetry={settings.refetch}>{errorMessage(settings.error)}</ErrorAlert>
      ) : settings.isPending ? (
        <LoadingState />
      ) : (
        <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Holding cost rate">
            <span className="inline-flex items-center gap-2">
              {formatPercent(Number(settings.data.holding_cost_rate))} per year
              {settings.data.holding_cost_is_synthetic && <SyntheticBadge what="The holding cost rate" />}
            </span>
          </Stat>
          <Stat label="Currency">{settings.data.currency}</Stat>
          <Stat label="Starting stock rule">
            {settings.data.starting_stock_days} days of average demand over the {settings.data.starting_stock_window_days} days before the start date
          </Stat>
          <Stat label="Synthetic data seed">
            <span className="inline-flex items-center gap-2">
              {settings.data.synthetic_seed} <SyntheticBadge what="Suppliers, lead times and unit costs" />
            </span>
          </Stat>
        </dl>
      )}
    </Section>
  )
}

export default function SettingsPage() {
  const { hash } = useLocation()
  const { data: clock } = useClock()
  const live = clock?.mode === 'LIVE'
  // Links such as /settings#cleaning-report land on that section.
  useEffect(() => {
    if (!hash) return
    const id = setTimeout(() => document.getElementById(hash.slice(1))?.scrollIntoView({ behavior: 'smooth' }), 300)
    return () => clearTimeout(id)
  }, [hash])

  return (
    <>
      <PageHeader
        title="Settings"
        subtitle={live ? 'Data mode, business settings and background jobs.' : 'Data mode, simulation clock, business assumptions and the data cleaning report.'}
      />
      <WorkspaceSection Section={Section} />
      {!live && <ClockSection />}
      <JobsSection />
      {!live && (
        <>
          <AssumptionsSection />
          <div id="cleaning-report">
            <CleaningReport />
          </div>
        </>
      )}
    </>
  )
}
