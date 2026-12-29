import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import ChartCard from '../components/charts/ChartCard'
import ForecastChart from '../components/charts/ForecastChart'
import StatTile from '../components/StatTile'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader } from '../components/ui'
import { useForecastExplanation, useForecastOverview, useProductForecast } from '../hooks/useForecasts'
import { errorMessage } from '../lib/api'
import { formatDate } from '../lib/format'
import { GROUP_HINTS, HORIZONS, formatUnits, formatWape, groupLabel, modelLabel } from '../lib/forecast'
import { axisDate } from './analytics/common'

/** The demand-proxy limitation, shown wherever forecasts appear. */
export function DemandNote({ text }) {
  return (
    <p className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
      <span className="font-medium">Sales are used as a proxy for demand.</span> {text}
    </p>
  )
}

function ProductList({ items, selectedId, onSelect }) {
  const [search, setSearch] = useState('')
  const q = search.trim().toLowerCase()
  const shown = q ? items.filter((p) => p.sku.toLowerCase().includes(q) || p.name.toLowerCase().includes(q)) : items
  return (
    <section className="card flex max-h-[44rem] flex-col">
      <div className="border-b border-slate-200 p-3">
        <label htmlFor="forecast-search" className="sr-only">
          Search forecast products
        </label>
        <input
          id="forecast-search"
          className="input"
          type="search"
          placeholder={`Search ${items.length} forecast products…`}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>
      <ul className="flex-1 divide-y divide-slate-100 overflow-y-auto" aria-label="Forecast products">
        {shown.map((p) => {
          const active = p.product_id === selectedId
          return (
            <li key={p.product_id}>
              <button
                type="button"
                onClick={() => onSelect(p.product_id)}
                aria-current={active ? 'true' : undefined}
                className={`w-full px-3 py-2 text-left text-sm transition-colors ${active ? 'bg-indigo-50' : 'hover:bg-slate-50'}`}
              >
                <div className="flex items-baseline justify-between gap-2">
                  <span className={`truncate ${active ? 'font-medium text-indigo-700' : 'text-slate-800'}`} title={p.name}>
                    {p.name}
                  </span>
                  <span className="shrink-0 text-xs tabular-nums text-slate-600" title="Forecast units over the next 7 days (p50)">
                    {formatUnits(p.next_7_p50)}
                  </span>
                </div>
                <div className="text-xs text-slate-500">
                  {p.sku} · {groupLabel(p.group)}
                </div>
              </button>
            </li>
          )
        })}
        {shown.length === 0 && <li className="p-3 text-sm text-slate-500">No product matches “{search}”.</li>}
      </ul>
      <p className="border-t border-slate-200 px-3 py-2 text-xs text-slate-500">Number on the right: forecast units for the next 7 days.</p>
    </section>
  )
}

function Explanation({ productId, horizon }) {
  const query = useForecastExplanation(productId, horizon)
  if (query.isError) return <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
  if (query.isPending) return <LoadingState />
  const e = query.data
  if (!e.available) return <p className="text-sm text-slate-500">No explanation yet: forecasts haven’t been generated for today.</p>
  const body = e.explanation
  return (
    <div className="space-y-3 text-sm">
      <p className="text-slate-700">{body.summary}</p>
      {body.drivers.length > 0 && (
        <ol className="space-y-2">
          {body.drivers.map((d, i) => (
            <li key={d.driver} className="flex gap-3">
              <span
                className={`mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-xs font-medium ${
                  d.effect >= 0 ? 'bg-emerald-50 text-emerald-700' : 'bg-red-50 text-red-700'
                }`}
                aria-label={d.effect >= 0 ? 'pushes the forecast up' : 'pushes the forecast down'}
              >
                {d.effect >= 0 ? '▲' : '▼'}
              </span>
              <span>
                <span className="font-medium text-slate-900">{d.label}.</span> <span className="text-slate-600">{d.text}</span>
                <span className="sr-only"> (rank {i + 1})</span>
              </span>
            </li>
          ))}
        </ol>
      )}
      <p className="text-xs text-slate-500">
        {body.model === 'lightgbm'
          ? `Computed with SHAP over the next ${horizon} days, compared with the model’s average forecast. ${
              body.unit === 'percent' ? 'Effects are in percent because this model works on a log scale.' : 'Effects are in units per day.'
            }`
          : 'This product’s group uses a baseline, so the forecast follows a simple rule rather than a learned model.'}
      </p>
    </div>
  )
}

function ProductDetail({ productId, horizon, setHorizon }) {
  const query = useProductForecast(productId, horizon)
  if (query.isError) return <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
  if (query.isPending) return <LoadingState />
  const f = query.data

  const historyDays = Math.max(28, horizon * 2)
  const history = f.history.slice(-historyDays)
  const points = [
    ...history.map((h) => ({ x: h.day, actual: h.is_open ? h.actual : null, closed: !h.is_open })),
    ...f.forecast.map((p) =>
      p.is_closed ? { x: p.day, closed: true, p50: null } : { x: p.day, p50: p.p50, p10: p.p10, p90: p.p90 },
    ),
  ]
  const table = {
    columns: [
      { key: 'day', label: 'Day', format: (v) => formatDate(v) },
      { key: 'p10', label: 'p10', align: 'right', format: formatUnits },
      { key: 'p50', label: 'p50', align: 'right', format: formatUnits },
      { key: 'p90', label: 'p90', align: 'right', format: formatUnits },
      { key: 'is_closed', label: 'Shop', format: (v) => (v ? 'Closed' : 'Open') },
    ],
    rows: f.forecast,
  }

  return (
    <div className={`space-y-6 ${query.isPlaceholderData ? 'opacity-60 transition-opacity' : ''}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            <Link to={`/products/${f.product.id}`} className="hover:text-indigo-600">
              {f.product.name}
            </Link>
          </h2>
          <p className="text-sm text-slate-500">
            {f.product.sku} · forecast made on {formatDate(f.forecast_date)}
          </p>
        </div>
        <div className="flex items-center gap-1" role="group" aria-label="Forecast horizon">
          {HORIZONS.map((h) => (
            <button
              key={h}
              type="button"
              className={`btn btn-sm ${h === horizon ? 'btn-primary' : 'btn-secondary'}`}
              aria-pressed={h === horizon}
              onClick={() => setHorizon(h)}
            >
              {h} days
            </button>
          ))}
        </div>
      </div>

      {f.forecast.length === 0 ? (
        <EmptyState title="No forecast for today yet">
          Forecasts are generated after every clock advance or reset. A manager can also retrain from Model performance.
        </EmptyState>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile label={`Next ${horizon} days (p50)`} value={`${formatUnits(f.total_p50)} units`} hint="Sum of the daily middle forecast." />
            <StatTile
              label="Product group"
              value={groupLabel(f.group)}
              hint={GROUP_HINTS[f.group]}
            />
            <StatTile label="Model used" value={<span className="text-lg">{modelLabel(f.model_name)}</span>} hint="Chosen per group on validation." />
            <StatTile
              label="Validation error"
              value={formatWape(f.validation_wape)}
              hint={`WAPE for this product. Daily error spread ±${formatUnits(f.daily_error_std)} units.`}
            />
          </div>

          <ChartCard
            title="Demand and forecast"
            subtitle={`Last ${historyDays} days of actual demand, then the next ${horizon} days. Units per day.`}
            table={table}
          >
            <ForecastChart points={points} todayX={f.today} formatX={(v) => axisDate(v, 'day')} formatTooltipX={formatDate} />
          </ChartCard>

          <section className="card p-4">
            <h3 className="mb-3 font-semibold text-slate-900">Why this forecast?</h3>
            <Explanation productId={productId} horizon={horizon} />
          </section>
        </>
      )}
      <DemandNote text={f.demand_note} />
    </div>
  )
}

export default function ForecastsPage() {
  const [params, setParams] = useSearchParams()
  const overview = useForecastOverview()
  const items = useMemo(() => overview.data?.items ?? [], [overview.data])

  const horizon = HORIZONS.includes(Number(params.get('horizon'))) ? Number(params.get('horizon')) : 30
  const requested = Number(params.get('product'))
  const selectedId = items.some((p) => p.product_id === requested) ? requested : items[0]?.product_id

  function update(next) {
    const merged = { product: selectedId, horizon, ...next }
    setParams({ product: String(merged.product), horizon: String(merged.horizon) }, { replace: true })
  }

  const run = overview.data?.model_run
  return (
    <div>
      <PageHeader
        title="Forecasts"
        subtitle="Daily demand forecasts for the forecast products, with a likely range."
        actions={
          run && (
            <div className="flex items-center gap-2 text-xs text-slate-500">
              <Badge tone={run.retrain_due_in_days === 0 ? 'amber' : 'slate'}>Model trained to {formatDate(run.trained_until)}</Badge>
              <Link to="/model-performance" className="text-indigo-600 hover:underline">
                Model performance
              </Link>
            </div>
          )
        }
      />
      {overview.isError ? (
        <ErrorAlert onRetry={overview.refetch}>{errorMessage(overview.error)}</ErrorAlert>
      ) : overview.isPending ? (
        <LoadingState />
      ) : items.length === 0 ? (
        <EmptyState title="No forecast products">Run the seed to mark the top 100 products as forecast products.</EmptyState>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
          <ProductList items={items} selectedId={selectedId} onSelect={(id) => update({ product: id })} />
          {selectedId && <ProductDetail productId={selectedId} horizon={horizon} setHorizon={(h) => update({ horizon: h })} />}
        </div>
      )}
    </div>
  )
}
