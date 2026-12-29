import { useState } from 'react'

import ChartCard from '../components/charts/ChartCard'
import ForecastChart from '../components/charts/ForecastChart'
import StatTile from '../components/StatTile'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader } from '../components/ui'
import { useClock } from '../hooks/useClock'
import { useForecastAccuracy, useForecastEvaluation, useModelPerformance, useRetrainForecasts } from '../hooks/useForecasts'
import { errorMessage } from '../lib/api'
import { formatDate, formatNumber, formatPercent } from '../lib/format'
import { GROUP_ORDER, LEADS, MODEL_ORDER, formatBias, formatUnits, formatWape, groupLabel, modelLabel } from '../lib/forecast'
import { axisDate } from './analytics/common'
import { DemandNote } from './ForecastsPage'

const orderedGroups = (obj) => [...GROUP_ORDER, 'all'].filter((g) => obj?.[g])
const orderedModels = (obj) => MODEL_ORDER.filter((m) => obj?.[m])

function MetricsGuide() {
  return (
    <details className="card mb-6 p-4 text-sm text-slate-600">
      <summary className="cursor-pointer font-medium text-slate-900">How to read these numbers</summary>
      <ul className="mt-3 list-disc space-y-1 pl-5">
        <li>
          <span className="font-medium">Weekly WAPE</span> (the main metric): for each product, add up forecast and actual demand per week ahead, then
          total absolute error ÷ total actual demand. Lower is better. Orders are placed for a week or more, so weekly error matters most.
        </li>
        <li>
          <span className="font-medium">Daily WAPE</span>: the same on single days. Daily demand here is very lumpy, so this is always much higher.
        </li>
        <li>
          <span className="font-medium">MAE</span>: average absolute error, in units per day.
        </li>
        <li>
          <span className="font-medium">Bias</span>: (total forecast − total actual) ÷ total actual. Negative means the model forecasts too little.
        </li>
        <li>
          <span className="font-medium">Coverage</span>: how often actual demand fell inside the p10–p90 range. The target is about 80%.
        </li>
      </ul>
    </details>
  )
}

/** One table: a block of model rows per group, the model in use marked. */
function GroupMetricsTable({ groups, selectedOf, metricOf, extraHeader }) {
  return (
    <div className="overflow-x-auto rounded-md border border-slate-200">
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-50">
          <tr>
            <th className="th">Group</th>
            <th className="th">Model</th>
            <th className="th text-right">Weekly WAPE</th>
            <th className="th text-right">Daily WAPE</th>
            <th className="th text-right">MAE</th>
            <th className="th text-right">Bias</th>
            {extraHeader}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {groups.map(({ group, models, note }) =>
            orderedModels(models).map((m, i) => {
              const mt = metricOf(models[m])
              const used = selectedOf(group)?.includes(m)
              return (
                <tr key={`${group}-${m}`} className={used ? 'bg-indigo-50/60' : i === 0 ? 'border-t-2 border-slate-200' : ''}>
                  <td className="td align-top">
                    {i === 0 && (
                      <>
                        <div className="font-medium text-slate-900">{groupLabel(group)}</div>
                        {note && <div className="text-xs text-slate-500">{note}</div>}
                      </>
                    )}
                  </td>
                  <td className="td">
                    <span className="flex items-center gap-2">
                      {modelLabel(m)}
                      {used && <Badge tone="indigo">In use</Badge>}
                    </span>
                  </td>
                  <td className="td text-right font-medium tabular-nums">{formatWape(mt.weekly?.wape ?? mt.weekly_wape)}</td>
                  <td className="td text-right tabular-nums">{formatWape(mt.daily?.wape ?? mt.wape)}</td>
                  <td className="td text-right tabular-nums">{formatUnits(mt.daily?.mae ?? mt.mae)}</td>
                  <td className="td text-right tabular-nums">{formatBias(mt.daily?.bias ?? mt.bias)}</td>
                </tr>
              )
            }),
          )}
        </tbody>
      </table>
    </div>
  )
}

function CurrentModel() {
  const perf = useModelPerformance()
  const retrain = useRetrainForecasts()
  const { data: clock } = useClock()

  if (perf.isError) return <ErrorAlert onRetry={perf.refetch}>{errorMessage(perf.error)}</ErrorAlert>
  if (perf.isPending) return <LoadingState />
  const p = perf.data
  const run = p.model_run
  const busy = clock?.is_running

  const button = (
    <button type="button" className="btn btn-primary" disabled={retrain.isPending || busy} onClick={() => retrain.mutate()}>
      {busy ? 'Clock busy…' : retrain.isPending ? 'Queuing…' : 'Retrain now'}
    </button>
  )

  if (!run) {
    return (
      <section className="mb-8">
        <EmptyState title="No model trained for this timeline yet">
          A model is trained automatically after the clock is reset or advanced.
          <div className="mt-3">{button}</div>
        </EmptyState>
        <ErrorAlert>{retrain.isError && errorMessage(retrain.error)}</ErrorAlert>
      </section>
    )
  }

  const groups = orderedGroups(p.groups).map((g) => ({
    group: g,
    models: p.groups[g].validation,
    note: `${p.groups[g].products} products`,
  }))
  if (Object.keys(p.overall_validation).length) groups.push({ group: 'all', models: p.overall_validation, note: 'Every group together' })

  return (
    <section className="mb-10 space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Current model</h2>
          <p className="text-sm text-slate-500">
            Trained on demand up to {formatDate(run.trained_until)} ({run.age_days} simulated days ago). Validation used only days before that.
          </p>
        </div>
        <div className="flex flex-col items-end gap-1">
          {button}
          <span className="text-xs text-slate-500">
            {run.retrain_due_in_days === 0 ? 'Retrains at the next clock advance.' : `Retrains automatically in ${run.retrain_due_in_days} simulated day(s).`}
          </span>
        </div>
      </div>
      <ErrorAlert>{retrain.isError && errorMessage(retrain.error)}</ErrorAlert>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile label="StockWise weekly WAPE" value={formatWape(p.overall_validation.stockwise?.weekly_wape)} hint="Validation, all products." />
        <StatTile
          label="Best baseline weekly WAPE"
          value={formatWape(
            Math.min(...['moving_average', 'seasonal_naive', 'sba'].map((m) => p.overall_validation[m]?.weekly_wape ?? Infinity)),
          )}
          hint="Lowest of the three baselines."
        />
        <StatTile label="p10–p90 coverage" value={formatPercent(p.validation_coverage_p10_p90)} hint="Target about 80%." />
        <StatTile
          label="LightGBM loss"
          value={<span className="text-lg">{run.objective ?? '—'}</span>}
          hint="The one setting chosen on validation (l1 or tweedie)."
        />
      </div>

      <GroupMetricsTable groups={groups} selectedOf={(g) => (g === 'all' ? ['stockwise'] : [p.groups[g]?.selected])} metricOf={(m) => m} />

      <ul className="space-y-1 text-xs text-slate-500">
        {orderedGroups(p.groups).map((g) => (
          <li key={g}>
            <span className="font-medium text-slate-700">{groupLabel(g)}:</span> {p.groups[g].reason}.
          </li>
        ))}
        {p.details?.validation_rows != null && (
          <li>
            Validation: {formatNumber(p.details.validation_rows)} product-days over {p.details.inner_folds} folds; training: {formatNumber(p.details.training_rows)} rows,{' '}
            {p.details.lightgbm_trainings} LightGBM fits in {formatNumber(Math.round(p.details.seconds))} s.
          </li>
        )}
      </ul>
    </section>
  )
}

function LiveAccuracy() {
  const [lead, setLead] = useState('1-7')
  const query = useForecastAccuracy({ lead })

  const selector = (
    <select className="input w-auto py-1 text-xs" value={lead} onChange={(e) => setLead(e.target.value)} aria-label="Forecast lead time">
      {LEADS.map((l) => (
        <option key={l.value} value={l.value}>
          {l.label}
        </option>
      ))}
    </select>
  )

  return (
    <section className="mb-10 space-y-4">
      <div>
        <h2 className="text-lg font-semibold text-slate-900">Live accuracy</h2>
        <p className="text-sm text-slate-500">
          Forecasts the app stored in this timeline, against the demand that has happened since. Each past day uses the latest forecast made the chosen
          number of days before it.
        </p>
      </div>
      {query.isError ? (
        <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
      ) : query.isPending ? (
        <LoadingState />
      ) : query.data.days === 0 ? (
        <div className="card flex flex-wrap items-center justify-between gap-3 p-4 text-sm text-slate-600">
          <span>No past forecasts to check yet for this lead time. Advance the clock and come back.</span>
          {selector}
        </div>
      ) : (
        <div className={`space-y-4 ${query.isPlaceholderData ? 'opacity-60 transition-opacity' : ''}`}>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile label="Daily WAPE" value={formatWape(query.data.overall.wape)} hint={`${query.data.days} past days checked.`} />
            <StatTile label="MAE" value={`${formatUnits(query.data.overall.mae)} units`} hint="Per product per day." />
            <StatTile label="Bias" value={formatBias(query.data.overall.bias)} hint="Negative = forecast too low." />
            <StatTile label="p10–p90 coverage" value={formatPercent(query.data.coverage_p10_p90)} hint="Target about 80%." />
          </div>
          <ChartCard
            title="Forecast vs actual, all forecast products"
            subtitle="Units per day, summed over products."
            actions={selector}
            table={{
              columns: [
                { key: 'day', label: 'Day', format: (v) => formatDate(v) },
                { key: 'actual', label: 'Actual', align: 'right', format: formatUnits },
                { key: 'p50', label: 'Forecast p50', align: 'right', format: formatUnits },
                { key: 'p10', label: 'p10', align: 'right', format: formatUnits },
                { key: 'p90', label: 'p90', align: 'right', format: formatUnits },
              ],
              rows: query.data.series,
            }}
          >
            <ForecastChart
              points={query.data.series.map((s) => ({ x: s.day, actual: s.actual, p50: s.p50, p10: s.p10, p90: s.p90 }))}
              formatX={(v) => axisDate(v, 'day')}
              formatTooltipX={formatDate}
            />
            <p className="mt-2 text-xs text-slate-500">The summed range is wider than any single product’s range, so read coverage from the tile, not the band.</p>
          </ChartCard>
          <div className="overflow-x-auto rounded-md border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200 text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">Group</th>
                  <th className="th text-right">Product-days</th>
                  <th className="th text-right">Daily WAPE</th>
                  <th className="th text-right">MAE</th>
                  <th className="th text-right">Bias</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {GROUP_ORDER.filter((g) => query.data.by_group[g]).map((g) => {
                  const m = query.data.by_group[g]
                  return (
                    <tr key={g}>
                      <td className="td">{groupLabel(g)}</td>
                      <td className="td text-right tabular-nums">{formatNumber(m.n)}</td>
                      <td className="td text-right tabular-nums">{formatWape(m.wape)}</td>
                      <td className="td text-right tabular-nums">{formatUnits(m.mae)}</td>
                      <td className="td text-right tabular-nums">{formatBias(m.bias)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  )
}

function Evaluation() {
  const query = useForecastEvaluation()
  const [foldName, setFoldName] = useState(null)

  if (query.isError) return <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
  if (query.isPending) return <LoadingState />
  const e = query.data

  const header = (
    <div>
      <h2 className="text-lg font-semibold text-slate-900">Offline evaluation</h2>
      <p className="text-sm text-slate-500">
        The pipeline re-run at fixed past dates (rolling origin): train on data up to each date, forecast the next 30 days, compare with what happened.
      </p>
    </div>
  )
  if (!e.available) {
    return (
      <section className="space-y-4">
        {header}
        <EmptyState title="No evaluation report yet">
          Run <code className="rounded bg-slate-100 px-1">python -m app.ml.evaluate</code> in the backend to create one.
        </EmptyState>
      </section>
    )
  }

  const fold = e.folds.find((f) => f.name === foldName) ?? e.folds[e.folds.length - 1]
  const splits = ['test', 'validation'].filter((s) => e.summary?.[s] && Object.keys(e.summary[s]).length)

  return (
    <section className="space-y-4">
      {header}
      <p className="text-sm text-slate-600">
        Report from {formatDate(e.generated_at)} (data to {formatDate(e.data_end)}).{' '}
        <span className="font-medium">
          Showing {e.folds_visible} of {e.folds_total} folds
        </span>
        : only folds whose 30 test days ended by simulated today ({formatDate(e.today)}), so this page never shows results from the simulated future.
      </p>

      {e.folds_visible === 0 ? (
        <EmptyState title="No fold has finished yet">Advance the clock past the end of the first evaluation fold to see results.</EmptyState>
      ) : (
        <>
          {splits.map((split) => {
            const s = e.summary[split]
            return (
              <div key={split} className="space-y-2">
                <h3 className="font-semibold text-slate-900">
                  {split === 'test' ? 'Test folds' : 'Validation folds'}{' '}
                  <span className="text-sm font-normal text-slate-500">
                    {split === 'test' ? '(never used to choose anything)' : '(used while designing the method)'}
                  </span>
                </h3>
                <GroupMetricsTable
                  groups={orderedGroups(s).map((g) => ({
                    group: g,
                    models: s[g].models,
                    note: s[g].coverage_p10_p90 != null ? `coverage ${formatPercent(s[g].coverage_p10_p90)}` : null,
                  }))}
                  selectedOf={(g) => (g === 'all' ? ['stockwise'] : s[g].selected)}
                  metricOf={(m) => m}
                />
              </div>
            )
          })}

          <ChartCard
            title="Forecast vs actual in one fold"
            subtitle={`Origin ${formatDate(fold.origin)}: summed over products. The dashed line is the 28-day moving average baseline.`}
            actions={
              <select className="input w-auto py-1 text-xs" value={fold.name} onChange={(ev) => setFoldName(ev.target.value)} aria-label="Evaluation fold">
                {e.folds.map((f) => (
                  <option key={f.name} value={f.name}>
                    {f.name} ({formatDate(f.origin)})
                  </option>
                ))}
              </select>
            }
            table={{
              columns: [
                { key: 'day', label: 'Day', format: (v) => formatDate(v) },
                { key: 'actual', label: 'Actual', align: 'right', format: formatUnits },
                { key: 'p50', label: 'StockWise p50', align: 'right', format: formatUnits },
                { key: 'moving_average', label: 'Moving average', align: 'right', format: formatUnits },
              ],
              rows: fold.series,
            }}
          >
            <ForecastChart
              points={fold.series.map((s) => ({ x: s.day, actual: s.actual, p50: s.p50, p10: s.p10, p90: s.p90, baseline: s.moving_average }))}
              formatX={(v) => axisDate(v, 'day')}
              formatTooltipX={formatDate}
              baselineLabel="28-day moving average"
            />
            <p className="mt-2 text-xs text-slate-500">
              Loss: {fold.objective}. Models used: {Object.entries(fold.selection).map(([g, m]) => `${groupLabel(g)} → ${modelLabel(m)}`).join(', ')}.
            </p>
          </ChartCard>
        </>
      )}

      {e.notes.length > 0 && (
        <details className="card p-4 text-sm text-slate-600">
          <summary className="cursor-pointer font-medium text-slate-900">Evaluation notes</summary>
          <ul className="mt-3 list-disc space-y-1 pl-5">
            {e.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}

export default function ModelPerformancePage() {
  const perf = useModelPerformance()
  return (
    <div>
      <PageHeader title="Model performance" subtitle="How accurate the forecasts are, against simple baselines, per product group." />
      <MetricsGuide />
      <CurrentModel />
      <LiveAccuracy />
      <Evaluation />
      <div className="mt-8">
        <DemandNote text={perf.data?.demand_note ?? ''} />
      </div>
    </div>
  )
}
