import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import ImportStep from '../components/onboarding/ImportStep'
import Pagination from '../components/Pagination'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useEvaluate, useJob, useOnboardingStatus, useReadiness } from '../hooks/useOnboarding'
import { useGoLive } from '../hooks/useWorkspace'
import { errorMessage } from '../lib/api'
import { STRATEGY } from '../lib/backtests'
import { formatDate, formatNumber } from '../lib/format'
import { OWNER_ONLY } from '../lib/roles'

const STATE = {
  done: ['green', 'Done'],
  todo: ['indigo', 'To do'],
  optional: ['slate', 'Optional'],
  warning: ['amber', 'Check'],
  blocked: ['slate', 'Not yet'],
}

const READINESS = {
  none: ['slate', 'No sales'],
  short: ['red', 'Under 90 days'],
  basic: ['amber', '90 days – 1 year'],
  seasonal: ['green', '1 year or more'],
}

const INTROS = {
  suppliers:
    'Start with suppliers, so products can be linked to them. Only the name and average lead time are required; the lead-time spread defaults to 20% of the average.',
  products:
    'Each product needs a SKU, name, selling price and the stock you have now (recorded as opening stock). Add the supplier and unit cost if you can: without a cost, StockWise estimates one (60% of the price) and labels it synthetic.',
  sales:
    'Your past sales teach the forecasts. Each line needs a date, SKU, quantity and price; an invoice/bill number lets StockWise find products bought together. Importing history does not change stock: your stock is what you entered for products.',
}

function Steps({ steps, current, onSelect }) {
  return (
    <ol className="space-y-1">
      {steps.map((s, i) => {
        const [tone, label] = STATE[s.state]
        const active = s.key === current
        return (
          <li key={s.key}>
            <button
              type="button"
              onClick={() => onSelect(s.key)}
              className={`w-full rounded-md px-3 py-2 text-left ${active ? 'bg-indigo-50 ring-1 ring-indigo-200' : 'hover:bg-slate-50'}`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className={`text-sm font-medium ${active ? 'text-indigo-700' : 'text-slate-800'}`}>
                  {i + 1}. {s.title}
                </span>
                <Badge tone={tone}>{label}</Badge>
              </div>
              <div className="mt-0.5 text-xs text-slate-500">{s.summary}</div>
            </button>
          </li>
        )
      })}
    </ol>
  )
}

function ReadinessStep({ onNext }) {
  const [filter, setFilter] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const { data, isLoading, error, refetch } = useReadiness({ readiness: filter || undefined, search: search || undefined, page, page_size: 20 })
  if (isLoading) return <LoadingState />
  if (error) return <ErrorAlert onRetry={refetch}>{errorMessage(error)}</ErrorAlert>
  const s = data.summary
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">
        Forecasts learn from each product&apos;s sales history. With under {s.thresholds.forecast_min_days} days a product uses the 28-day moving
        average (the average daily sales over its last 28 open days); with under a year the model can&apos;t learn yearly patterns such as festive
        seasons. Sales are used as a proxy for demand: days when you were out of stock understate what customers wanted.
      </p>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {Object.entries(READINESS).map(([key, [tone, label]]) => (
          <button
            key={key}
            type="button"
            onClick={() => {
              setFilter(filter === key ? '' : key)
              setPage(1)
            }}
            className={`rounded-md border px-3 py-2 text-left ${filter === key ? 'border-indigo-400 bg-indigo-50' : 'border-slate-200 hover:bg-slate-50'}`}
          >
            <Badge tone={tone}>{label}</Badge>
            <div className="mt-1 text-lg font-semibold text-slate-900">{formatNumber(s.by_readiness[key] ?? 0)}</div>
          </button>
        ))}
      </div>
      <div className="text-sm text-slate-600">
        History: {s.history_first_day ? `${formatDate(s.history_first_day)} – ${formatDate(s.history_last_day)} (${formatNumber(s.history_days)} days)` : 'none yet'} ·{' '}
        {formatNumber(s.sales_lines)} sale lines
      </div>
      {s.messages.length > 0 && (
        <ul className="space-y-1 rounded-md bg-amber-50 px-4 py-3 text-sm text-amber-900">
          {s.messages.map((m) => (
            <li key={m}>• {m}</li>
          ))}
        </ul>
      )}
      <input
        className="input max-w-xs"
        placeholder="Search SKU or name"
        value={search}
        onChange={(e) => {
          setSearch(e.target.value)
          setPage(1)
        }}
      />
      {data.products.items.length === 0 ? (
        <EmptyState title="No products match." />
      ) : (
        <div className="card overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200">
            <thead className="bg-slate-50">
              <tr>
                <th className="th">Product</th>
                <th className="th">History</th>
                <th className="th text-right">Days</th>
                <th className="th text-right">Days with sales</th>
                <th className="th text-right">Units</th>
                <th className="th">Forecast uses</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.products.items.map((p) => {
                const [tone, label] = READINESS[p.readiness]
                return (
                  <tr key={p.id}>
                    <td className="td">
                      <Link to={`/products/${p.id}`} className="font-medium text-indigo-700 hover:underline">
                        {p.name}
                      </Link>
                      <div className="text-xs text-slate-500">{p.sku}</div>
                    </td>
                    <td className="td">
                      <Badge tone={tone}>{label}</Badge>
                      {p.first_sale && (
                        <div className="mt-0.5 text-xs text-slate-500">
                          {formatDate(p.first_sale)} – {formatDate(p.last_sale)}
                        </div>
                      )}
                    </td>
                    <td className="td text-right tabular-nums">{formatNumber(p.history_days)}</td>
                    <td className="td text-right tabular-nums">{formatNumber(p.sale_days)}</td>
                    <td className="td text-right tabular-nums">{formatNumber(p.units)}</td>
                    <td className="td text-sm">{p.forecast_method}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <Pagination page={data.products.page} pageSize={data.products.page_size} total={data.products.total} onPageChange={setPage} />
        </div>
      )}
      <button type="button" className="btn btn-secondary btn-sm" onClick={onNext}>
        Next step
      </button>
    </div>
  )
}

function EvaluateStep({ status, isOwner, onNext }) {
  const [retrain, setRetrain] = useState(28)
  const evaluate = useEvaluate()
  const started = evaluate.data
  const { data: job } = useJob(started?.job?.id)
  const step = status.steps.find((s) => s.key === 'evaluate')
  const latest = status.latest_backtest
  const blocked = step.state === 'blocked'
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">
        Before you rely on recommendations, replay your own history: StockWise compares a fixed reorder threshold, a moving-average order-up-to policy
        and the forecast-based (ML) policy on the same demand, tuning each on the first 60% of your history and testing it on the rest. It's a
        simulation of the past, using the costs you entered (estimated costs are synthetic).
      </p>
      {blocked && <div className="rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-700">{step.summary}</div>}
      {!blocked && isOwner && !started && (
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="label" htmlFor="retrain">
              Retrain the model every
            </label>
            <select id="retrain" className="input" value={retrain} onChange={(e) => setRetrain(Number(e.target.value))}>
              <option value={28}>28 days (quicker)</option>
              <option value={7}>7 days (as live, slower)</option>
            </select>
          </div>
          <button type="button" className="btn btn-primary" disabled={evaluate.isPending} onClick={() => evaluate.mutate({ retrain_every_days: retrain })}>
            {evaluate.isPending ? 'Starting…' : 'Evaluate on my data'}
          </button>
        </div>
      )}
      {!blocked && !isOwner && <p className="text-sm text-slate-500">Only the owner can start an evaluation.</p>}
      {evaluate.isError && <ErrorAlert>{errorMessage(evaluate.error)}</ErrorAlert>}
      {started && (
        <div className="rounded-md border border-slate-200 px-3 py-2 text-sm">
          Run #{started.run.id} on {formatNumber(started.forecast_products)} product(s):{' '}
          {job && !job.is_finished ? `${job.message ?? 'running'}${job.percent != null ? ` (${job.percent}%)` : ''}` : job?.status?.toLowerCase()}
          {job?.status === 'FAILED' && <span className="text-red-700"> — {job.error}</span>}{' '}
          <Link className="font-medium text-indigo-700 underline" to={`/backtesting/${started.run.id}`}>
            Open in the Backtesting Lab
          </Link>
        </div>
      )}
      {!started && latest && (
        <div className="rounded-md border border-slate-200 px-3 py-2 text-sm">
          Latest run #{latest.id}: {latest.status.toLowerCase()}.{' '}
          <Link className="font-medium text-indigo-700 underline" to={`/backtesting/${latest.id}`}>
            Open in the Backtesting Lab
          </Link>
          {latest.best_strategy && (
            <p className="mt-1 text-slate-600">Lowest total cost on the test period: {STRATEGY[latest.best_strategy]?.label ?? latest.best_strategy}.</p>
          )}
          {latest.error && <p className="mt-1 text-red-700">{latest.error}</p>}
        </div>
      )}
      <button type="button" className="btn btn-secondary btn-sm" onClick={onNext}>
        Next step
      </button>
    </div>
  )
}

function GoLiveStep({ status, isOwner }) {
  const goLive = useGoLive()
  const products = status.counts.products ?? 0
  if (status.setup_complete)
    return (
      <div className="space-y-2 text-sm text-slate-700">
        <p>
          You&apos;re live. Every night after 2 AM StockWise records the day&apos;s closing stock and refreshes forecasts (retraining weekly), recommendations
          and alerts.
        </p>
        <p>
          Next: <Link className="font-medium text-indigo-700 underline" to="/recommendations">Recommendations</Link> and{' '}
          <Link className="font-medium text-indigo-700 underline" to="/alerts">Alerts</Link>. Record new sales on the{' '}
          <Link className="font-medium text-indigo-700 underline" to="/sales">Sales</Link> page.
        </p>
      </div>
    )
  return (
    <div className="space-y-3 text-sm text-slate-700">
      <p>
        Going live selects the products that get model forecasts (those with 90+ days of history), runs the first refresh of forecasts,
        recommendations and alerts, and starts the nightly refresh. You can keep importing and adding data afterwards.
      </p>
      {isOwner ? (
        <button type="button" className="btn btn-primary" disabled={goLive.isPending || products === 0} onClick={() => goLive.mutate()}>
          {goLive.isPending ? 'Going live…' : 'Go live'}
        </button>
      ) : (
        <p className="text-slate-500">Only the owner can go live.</p>
      )}
      {products === 0 && <p className="text-slate-500">Import or add products first.</p>}
      {goLive.isError && <ErrorAlert>{errorMessage(goLive.error)}</ErrorAlert>}
    </div>
  )
}

export default function OnboardingPage() {
  const { step } = useParams()
  const navigate = useNavigate()
  const { can } = useAuth()
  const isOwner = can(OWNER_ONLY)
  const { data: status, isLoading, error, refetch } = useOnboardingStatus()

  if (isLoading) return <LoadingState />
  if (error) return <ErrorAlert onRetry={refetch}>{errorMessage(error)}</ErrorAlert>

  const header = <PageHeader title="Onboarding" subtitle="Bring your own suppliers, products and sales history into StockWise, then go live." />
  if (status.mode !== 'LIVE')
    return (
      <div className="space-y-4">
        {header}
        <EmptyState title="Onboarding is for live mode">
          StockWise is running on the simulation dataset. {isOwner ? 'Switch to live mode in ' : 'The owner can switch to live mode in '}
          {isOwner ? <Link className="font-medium text-indigo-700 underline" to="/settings">Settings</Link> : 'Settings'} to import your own data.
        </EmptyState>
      </div>
    )

  const keys = status.steps.map((s) => s.key)
  const current = keys.includes(step) ? step : (status.steps.find((s) => s.state === 'todo')?.key ?? 'suppliers')
  const select = (key) => navigate(`/onboarding/${key}`)
  const next = () => select(keys[Math.min(keys.indexOf(current) + 1, keys.length - 1)])
  const currentStep = status.steps.find((s) => s.key === current)

  return (
    <div className="space-y-6">
      {header}
      <div className="grid gap-6 lg:grid-cols-[18rem_1fr]">
        <div className="card self-start p-2">
          <Steps steps={status.steps} current={current} onSelect={select} />
          <p className="px-3 pb-2 pt-3 text-xs text-slate-500">
            Today: {formatDate(status.today)} · currency {status.currency}. Imported data is your real data; anything StockWise estimates is labelled
            synthetic.
          </p>
        </div>
        <section className="card p-5">
          <h2 className="mb-4 text-lg font-semibold text-slate-900">{currentStep.title}</h2>
          {['suppliers', 'products', 'sales'].includes(current) && (
            <ImportStep key={current} kind={current} intro={INTROS[current]} onDone={next} />
          )}
          {current === 'readiness' && <ReadinessStep onNext={next} />}
          {current === 'evaluate' && <EvaluateStep status={status} isOwner={isOwner} onNext={next} />}
          {current === 'go_live' && <GoLiveStep status={status} isOwner={isOwner} />}
        </section>
      </div>
    </div>
  )
}
