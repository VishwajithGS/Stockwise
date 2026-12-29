import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import BacktestForm from '../components/backtest/BacktestForm'
import InventoryChart from '../components/backtest/InventoryChart'
import MetricBars from '../components/backtest/MetricBars'
import ProductTable from '../components/backtest/ProductTable'
import StrategyCards from '../components/backtest/StrategyCards'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader, SyntheticBadge } from '../components/ui'
import { isRunning, useBacktest, useBacktestDefaults, useBacktestProducts, useBacktestSeries, useBacktests, useStartBacktest } from '../hooks/useBacktests'
import { errorMessage } from '../lib/api'
import { STRATEGIES, STRATEGY, retrainLabel, settingLabel } from '../lib/backtests'
import { formatDate, formatDateTime, formatMoney, formatPercent } from '../lib/format'
import { DemandNote } from './ForecastsPage'

const STATUS_TONE = { SUCCEEDED: 'green', FAILED: 'red', RUNNING: 'indigo', PENDING: 'slate' }

function period(a, b) {
  return `${formatDate(a)} – ${formatDate(b)}`
}

function RunList({ list, selectedId }) {
  if (!list.items.length) {
    return (
      <p className="px-4 py-3 text-sm text-slate-500">
        No backtests yet.
        {list.hidden_future_runs > 0 && ` ${list.hidden_future_runs} earlier run(s) test days after simulated today and are hidden.`}
      </p>
    )
  }
  return (
    <ul className="divide-y divide-slate-100">
      {list.items.map((r) => (
        <li key={r.id}>
          <Link to={`/backtesting/${r.id}`} className={`block px-4 py-2.5 text-sm hover:bg-slate-50 ${String(r.id) === String(selectedId) ? 'bg-indigo-50' : ''}`}>
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-slate-900">Run #{r.id}</span>
              <Badge tone={STATUS_TONE[r.status] ?? 'slate'}>{r.status.toLowerCase()}</Badge>
            </div>
            <div className="text-xs text-slate-500">
              Test {period(r.test_start, r.test_end)} · {r.product_count} products · {formatMoney(r.ordering_cost)}/order
            </div>
            {r.best_strategy && <div className="text-xs text-slate-600">Cheapest: {STRATEGY[r.best_strategy].label}</div>}
          </Link>
        </li>
      ))}
      {list.hidden_future_runs > 0 && (
        <li className="px-4 py-2 text-xs text-slate-500">{list.hidden_future_runs} run(s) test days after simulated today and are hidden.</li>
      )}
    </ul>
  )
}

function Progress({ job }) {
  const pct = job?.percent ?? 0
  return (
    <section className="card p-4" aria-live="polite">
      <div className="flex items-center justify-between text-sm">
        <span className="font-medium text-slate-900">Backtest running…</span>
        <span className="tabular-nums text-slate-600">{job?.total ? `${pct}%` : ''}</span>
      </div>
      <div className="mt-2 h-2 overflow-hidden rounded bg-slate-100" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-2 rounded bg-indigo-500 transition-all" style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-2 text-xs text-slate-500">{job?.message || 'Starting…'}</p>
      <p className="mt-1 text-xs text-slate-500">
        Training the model for each week of the replay takes a while the first time (about 30 minutes for a year of weekly retraining). Forecasts are cached, so later runs are fast. You can leave this page.
      </p>
    </section>
  )
}

function TuningDetails({ run }) {
  return (
    <details className="card p-4">
      <summary className="cursor-pointer font-semibold text-slate-900">How each strategy was tuned</summary>
      <p className="mt-2 text-sm text-slate-600">
        Every setting was replayed on the tuning period ({period(run.tuning_start, run.tuning_end)}); the one with the lowest total inventory cost was then run once on the test period. The test period never influenced the choice.
      </p>
      <div className="mt-3 grid gap-4 lg:grid-cols-3">
        {STRATEGIES.map((s) => {
          const t = run.tuning[s.key]
          return (
            <div key={s.key}>
              <h3 className="mb-1 text-sm font-medium text-slate-800">{s.label}</h3>
              <p className="mb-2 text-xs text-slate-500">{s.how}</p>
              <div className="max-h-64 overflow-auto rounded-md border border-slate-200">
                <table className="min-w-full text-xs">
                  <thead className="sticky top-0 bg-slate-50">
                    <tr>
                      <th className="th">Setting</th>
                      <th className="th text-right">Total cost</th>
                      <th className="th text-right">Fill rate</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {t.grid.map((g) => {
                      const chosen = JSON.stringify(g.params) === JSON.stringify(t.chosen)
                      return (
                        <tr key={JSON.stringify(g.params)} className={chosen ? 'bg-emerald-50 font-medium' : ''}>
                          <td className="td">
                            {settingLabel(g.params)}
                            {chosen && ' (chosen)'}
                          </td>
                          <td className="td text-right tabular-nums">{formatMoney(g.totals.total_cost)}</td>
                          <td className="td text-right tabular-nums">{formatPercent(g.totals.fill_rate)}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              {t.at_grid_edge && <p className="mt-1 text-xs text-amber-700">The chosen setting is at the edge of the range tried.</p>}
            </div>
          )
        })}
      </div>
    </details>
  )
}

function Assumptions({ run }) {
  return (
    <section className="card space-y-3 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold text-slate-900">Assumptions and limitations</h2>
        <Badge tone="indigo">Simulated results</Badge>
        <SyntheticBadge what="Costs and lead times" />
      </div>
      <DemandNote text={run.demand_note} />
      <ul className="list-disc space-y-1 pl-5 text-sm text-slate-600">
        {run.assumptions.map((a) => (
          <li key={a}>{a}</li>
        ))}
        <li>
          Ordering cost {formatMoney(run.config.ordering_cost)} per product order, holding cost {formatPercent(Number(run.config.holding_cost_rate))} a year, model retrained {retrainLabel(run.config.retrain_every_days)}, lead-time seed {run.config.seed}.
        </li>
      </ul>
    </section>
  )
}

function Results({ run }) {
  const products = useBacktestProducts(run.id, true)
  const [productId, setProductId] = useState(null)
  const items = products.data?.items ?? []
  useEffect(() => {
    if (!productId && items.length) setProductId(items[0].product_id)
  }, [items, productId])
  const series = useBacktestSeries(run.id, productId, !!productId)

  const picker = items.length ? (
    <select className="input w-56" aria-label="Product to chart" value={productId ?? ''} onChange={(e) => setProductId(Number(e.target.value))}>
      {items.map((r) => (
        <option key={r.product_id} value={r.product_id}>
          {r.name}
        </option>
      ))}
    </select>
  ) : null

  return (
    <div className="space-y-6">
      <section className="card p-4">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-semibold text-slate-900">Summary</h2>
          <Badge tone="slate">
            Test {period(run.test_start, run.test_end)} · {run.product_count} products
          </Badge>
        </div>
        <p className="mt-2 text-sm leading-relaxed text-slate-700">{run.summary_text}</p>
        <p className="mt-2 text-xs text-slate-500">
          Finished {formatDateTime(run.finished_at)} in {run.details?.seconds ?? '—'} s · forecasts: {run.details?.forecasts?.cached ?? 0} cached, {run.details?.forecasts?.computed ?? 0} trained now.
        </p>
      </section>

      <StrategyCards run={run} />
      <MetricBars run={run} />

      {products.isError ? (
        <ErrorAlert onRetry={products.refetch}>{errorMessage(products.error, 'Could not load the per-product results.')}</ErrorAlert>
      ) : products.isLoading ? (
        <LoadingState />
      ) : (
        <>
          <InventoryChart series={series.data} isLoading={series.isLoading} error={series.isError} onRetry={series.refetch} picker={picker} />
          <ProductTable items={items} selectedId={productId} onSelect={setProductId} />
        </>
      )}

      <TuningDetails run={run} />
      <Assumptions run={run} />
    </div>
  )
}

function RunView({ runId }) {
  const run = useBacktest(runId)
  if (run.isLoading) return <LoadingState />
  if (run.isError) return <ErrorAlert onRetry={run.refetch}>{errorMessage(run.error, 'Could not load this backtest.')}</ErrorAlert>
  const r = run.data
  if (isRunning(r.status)) return <Progress job={r.job} />
  if (r.status === 'FAILED') return <ErrorAlert>{r.error || 'The backtest failed.'}</ErrorAlert>
  if (!r.summary) return <EmptyState title="No results">This run has no results.</EmptyState>
  return <Results run={r} />
}

export default function BacktestingPage() {
  const { runId } = useParams()
  const navigate = useNavigate()
  const defaults = useBacktestDefaults()
  const list = useBacktests()
  const start = useStartBacktest()

  // With no run chosen, show the latest one.
  useEffect(() => {
    if (!runId && list.data?.items?.length) navigate(`/backtesting/${list.data.items[0].id}`, { replace: true })
  }, [runId, list.data, navigate])

  const busy = !!list.data?.active_job
  const run = (body) => start.mutate(body, { onSuccess: (res) => navigate(`/backtesting/${res.run.id}`) })

  return (
    <div className="space-y-6">
      <PageHeader
        title="Backtesting Lab"
        subtitle="Replay real past demand with three ordering strategies and compare what each would have cost."
      />
      <div className="grid gap-6 xl:grid-cols-[22rem_minmax(0,1fr)]">
        <div className="space-y-6">
          {defaults.isLoading ? (
            <LoadingState />
          ) : defaults.isError ? (
            <ErrorAlert onRetry={defaults.refetch}>{errorMessage(defaults.error, 'Could not load the backtest settings.')}</ErrorAlert>
          ) : !defaults.data.available ? (
            <EmptyState title="Not available yet">{defaults.data.reason}</EmptyState>
          ) : (
            <BacktestForm defaults={defaults.data} onRun={run} running={start.isPending} busy={busy} />
          )}
          {start.isError && <ErrorAlert>{errorMessage(start.error, 'Could not start the backtest.')}</ErrorAlert>}
          <section className="card">
            <h2 className="border-b border-slate-200 px-4 py-3 font-semibold text-slate-900">Past runs</h2>
            {list.isLoading ? <LoadingState /> : list.isError ? <ErrorAlert onRetry={list.refetch}>Could not load past runs.</ErrorAlert> : <RunList list={list.data} selectedId={runId} />}
          </section>
          <section className="card space-y-2 p-4 text-sm text-slate-600">
            <h2 className="font-semibold text-slate-900">The strategies</h2>
            {STRATEGIES.map((s) => (
              <p key={s.key}>
                <span className="mr-1.5 inline-block h-2.5 w-2.5 rounded-sm align-middle" style={{ background: s.color }} aria-hidden="true" />
                <span className="font-medium text-slate-800">{s.label}.</span> {s.how}
              </p>
            ))}
            <p className="text-xs text-slate-500">
              All three start from the same stock, face the same real demand, get the same random lead times and pay the same costs. Total inventory cost = holding cost + lost margin + ordering cost.
            </p>
          </section>
        </div>
        <div className="min-w-0">
          {runId ? (
            <RunView runId={runId} />
          ) : list.isLoading ? (
            <LoadingState />
          ) : (
            <EmptyState title="No backtest yet">Choose the periods and costs, then run a backtest. Results appear here.</EmptyState>
          )}
        </div>
      </div>
    </div>
  )
}
