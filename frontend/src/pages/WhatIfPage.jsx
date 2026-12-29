import { useEffect, useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useSearchParams } from 'react-router'

import ChartCard, { TooltipBox } from '../components/charts/ChartCard'
import ProductPicker from '../components/ProductPicker'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader, Spinner, SyntheticBadge } from '../components/ui'
import { useRunWhatIf, useWhatIfDefaults } from '../hooks/useDecisions'
import { errorMessage } from '../lib/api'
import { INK, SERIES, formatCompactMoney } from '../lib/charts'
import { demandSourceLabel, formatProbability, formatUnits } from '../lib/decisions'
import { currencyCode, currencySymbol, formatDate, formatMoney } from '../lib/format'
import { DemandNote } from './ForecastsPage'

const SCENARIOS = [
  { value: 'pessimistic', label: 'Pessimistic' },
  { value: 'expected', label: 'Expected' },
  { value: 'optimistic', label: 'Optimistic' },
  { value: 'custom', label: 'Custom %' },
]

function formFromDefaults(d) {
  return {
    quantities: d.quantities.slice(0, 4).map(String),
    period_days: String(d.period_days),
    scenario: 'expected',
    custom_pct: '10',
    lead_time_days: String(d.lead_time_days),
    unit_cost: String(d.unit_cost),
    unit_price: String(d.unit_price),
    holding_pct: String(Math.round(d.holding_cost_rate * 1000) / 10),
  }
}

function Field({ label, htmlFor, children, hint }) {
  return (
    <div>
      <label htmlFor={htmlFor} className="label">
        {label}
      </label>
      {children}
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
    </div>
  )
}

function WhatIfForm({ defaults, onRun, running }) {
  const [form, setForm] = useState(() => formFromDefaults(defaults))
  useEffect(() => setForm(formFromDefaults(defaults)), [defaults])
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))
  const setQty = (i, v) => set('quantities', form.quantities.map((q, j) => (j === i ? v : q)))
  const costChanged = Number(form.unit_cost) !== defaults.unit_cost

  function submit(e) {
    e.preventDefault()
    const quantities = form.quantities.map((q) => Math.max(0, Math.round(Number(q) || 0)))
    onRun({
      product_id: defaults.product.id,
      quantities,
      period_days: Number(form.period_days),
      scenario: form.scenario,
      custom_pct: form.scenario === 'custom' ? Number(form.custom_pct) : null,
      lead_time_days: Number(form.lead_time_days),
      unit_cost: costChanged ? Number(form.unit_cost) : null,
      unit_price: Number(form.unit_price),
      holding_cost_rate: Number(form.holding_pct) / 100,
    })
  }

  return (
    <form onSubmit={submit} className="card space-y-4 p-4">
      <div>
        <span className="label">Order quantities to compare</span>
        <div className="grid grid-cols-2 gap-2">
          {form.quantities.map((q, i) => (
            <div key={i} className="flex gap-1">
              <input
                className="input"
                type="number"
                min={0}
                max={1000000}
                aria-label={`Option ${i + 1} quantity`}
                value={q}
                onChange={(e) => setQty(i, e.target.value)}
              />
              {form.quantities.length > 1 && (
                <button type="button" className="btn btn-ghost btn-sm" aria-label={`Remove option ${i + 1}`} onClick={() => set('quantities', form.quantities.filter((_, j) => j !== i))}>
                  ✕
                </button>
              )}
            </div>
          ))}
        </div>
        {form.quantities.length < 4 && (
          <button type="button" className="btn btn-ghost btn-sm mt-1" onClick={() => set('quantities', [...form.quantities, ''])}>
            + Add option
          </button>
        )}
        <p className="mt-1 text-xs text-slate-500">
          The newsvendor quantity is added automatically.{defaults.reorder_quantity ? ` The reorder engine suggests ${formatUnits(defaults.reorder_quantity)}.` : ''}
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3">
        <Field label="Planning period (days)" htmlFor="wi-period">
          <input id="wi-period" className="input" type="number" min={defaults.min_period_days} max={defaults.max_period_days} value={form.period_days} onChange={(e) => set('period_days', e.target.value)} />
        </Field>
        <Field label="Lead time (days)" htmlFor="wi-lead" hint={defaults.lead_time_from_supplier ? `${defaults.supplier_name}'s average (synthetic)` : 'No supplier: 7 days assumed'}>
          <input id="wi-lead" className="input" type="number" min={0} max={60} value={form.lead_time_days} onChange={(e) => set('lead_time_days', e.target.value)} />
        </Field>
      </div>

      <Field label="Demand scenario" htmlFor="wi-scenario">
        <div className="flex gap-2">
          <select id="wi-scenario" className="input" value={form.scenario} onChange={(e) => set('scenario', e.target.value)}>
            {SCENARIOS.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
                {defaults.scenarios[s.value] !== undefined && s.value !== 'expected' ? ` (${defaults.scenarios[s.value] > 0 ? '+' : ''}${defaults.scenarios[s.value]}%)` : ''}
              </option>
            ))}
          </select>
          {form.scenario === 'custom' && (
            <input className="input w-24" type="number" min={-90} max={300} aria-label="Custom demand change in %" value={form.custom_pct} onChange={(e) => set('custom_pct', e.target.value)} />
          )}
        </div>
      </Field>

      <div className="grid grid-cols-3 gap-3">
        <Field label={`Unit cost (${currencySymbol()})`} htmlFor="wi-cost">
          <input id="wi-cost" className="input" type="number" min={0} step="0.01" value={form.unit_cost} onChange={(e) => set('unit_cost', e.target.value)} />
          {!costChanged && defaults.unit_cost_is_synthetic && <div className="mt-1"><SyntheticBadge what="The unit cost" /></div>}
        </Field>
        <Field label={`Price (${currencySymbol()})`} htmlFor="wi-price">
          <input id="wi-price" className="input" type="number" min={0.01} step="0.01" value={form.unit_price} onChange={(e) => set('unit_price', e.target.value)} />
        </Field>
        <Field label="Holding % / year" htmlFor="wi-hold">
          <input id="wi-hold" className="input" type="number" min={0} max={200} step="0.5" value={form.holding_pct} onChange={(e) => set('holding_pct', e.target.value)} />
        </Field>
      </div>

      <div className="flex items-center justify-between gap-2">
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setForm(formFromDefaults(defaults))}>
          Reset to today's values
        </button>
        <button type="submit" className="btn btn-primary" disabled={running}>
          {running ? <Spinner /> : null} Run {formatUnits(defaults.samples)} simulations
        </button>
      </div>
    </form>
  )
}

function Stat({ label, value, sub }) {
  return (
    <div>
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="text-sm font-medium tabular-nums text-slate-900">
        {value}
        {sub && <span className="ml-1 text-xs font-normal text-slate-500">{sub}</span>}
      </dd>
    </div>
  )
}

function StrategyCard({ option, best, selected, onSelect }) {
  const p = option.gross_profit
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={`card w-full p-4 text-left transition-colors ${selected ? 'border-indigo-400 ring-1 ring-indigo-300' : 'hover:border-indigo-200'}`}
    >
      <div className="flex items-start justify-between gap-2">
        <h3 className="font-semibold text-slate-900">{option.label}</h3>
        <div className="flex flex-col items-end gap-1">
          {option.is_newsvendor && <Badge tone="indigo" title="Orders up to the critical-ratio quantile of demand">Recommended</Badge>}
          {best && <Badge tone="green">Highest expected profit</Badge>}
        </div>
      </div>
      <div className="mt-2 text-2xl font-semibold tabular-nums text-slate-900">{formatMoney(p.mean)}</div>
      <div className="text-xs text-slate-500">
        expected gross profit · 80% between {formatMoney(p.p10)} and {formatMoney(p.p90)}
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2">
        <Stat label="Revenue" value={formatMoney(option.revenue.mean)} />
        <Stat label="Stockout chance" value={formatProbability(option.stockout_probability)} />
        <Stat label="Lost sales" value={formatUnits(option.expected_lost_units, 1)} sub="units" />
        <Stat label="Fill rate" value={`${Math.round(option.fill_rate * 100)}%`} />
        <Stat label="Left over" value={formatUnits(option.expected_leftover_units, 1)} sub="units" />
        <Stat label="Holding cost" value={formatMoney(option.holding_cost)} />
        <Stat label="Capital invested" value={formatMoney(option.capital_invested)} />
        <Stat label="Arrives in period" value={option.arrives_in_period ? 'Yes' : 'No'} />
      </dl>
    </button>
  )
}

function ProfitHistogram({ result, option }) {
  const edges = result.histogram_edges
  const data = option.profit_histogram.map((share, i) => ({
    x: (edges[i] + edges[i + 1]) / 2,
    from: edges[i],
    to: edges[i + 1],
    share,
  }))
  return (
    <ChartCard
      title={`Profit distribution: ${option.label}`}
      subtitle={`Share of the ${formatUnits(result.samples)} simulated periods by gross profit. Pick a card to compare.`}
      table={{
        columns: [
          { key: 'range', label: 'Gross profit' },
          { key: 'pct', label: 'Share of runs', align: 'right' },
        ],
        rows: data.map((d) => ({ range: `${formatMoney(d.from)} – ${formatMoney(d.to)}`, pct: `${(d.share * 100).toFixed(1)}%` })),
      }}
    >
      <div style={{ height: 240 }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }} barCategoryGap={2}>
            <CartesianGrid vertical={false} stroke={INK.grid} />
            <XAxis dataKey="x" tickFormatter={formatCompactMoney} tick={{ fontSize: 11, fill: INK.secondary }} tickLine={false} axisLine={{ stroke: INK.axis }} minTickGap={24} />
            <YAxis tickFormatter={(v) => `${Math.round(v * 100)}%`} tick={{ fontSize: 11, fill: INK.secondary }} tickLine={false} axisLine={false} width={44} />
            <Tooltip
              cursor={{ fill: '#f1f5f9' }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null
                const d = payload[0].payload
                return <TooltipBox title={`${formatMoney(d.from)} – ${formatMoney(d.to)}`} rows={[{ label: 'Share of runs', value: `${(d.share * 100).toFixed(1)}%`, color: SERIES[0] }]} />
              }}
            />
            <Bar dataKey="share" fill={SERIES[0]} radius={[4, 4, 0, 0]} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartCard>
  )
}

function StockoutBars({ options }) {
  return (
    <ChartCard
      title="Chance of running out"
      subtitle="Share of simulated periods with at least one day of unmet demand"
      table={{
        columns: [
          { key: 'label', label: 'Option' },
          { key: 'p', label: 'Stockout chance', align: 'right' },
          { key: 'lost', label: 'Lost units', align: 'right' },
        ],
        rows: options.map((o) => ({ label: o.label, p: formatProbability(o.stockout_probability), lost: formatUnits(o.expected_lost_units, 1) })),
      }}
    >
      <ul className="space-y-3">
        {options.map((o) => (
          <li key={o.label} className="text-sm">
            <div className="mb-1 flex items-baseline justify-between gap-3">
              <span className="truncate text-slate-800">{o.label}</span>
              <span className="shrink-0 font-medium tabular-nums text-slate-900">
                {formatProbability(o.stockout_probability)}
                <span className="ml-2 text-xs font-normal text-slate-500">{formatUnits(o.expected_lost_units, 1)} units lost</span>
              </span>
            </div>
            <div className="h-1.5 rounded-full bg-slate-100" aria-hidden="true">
              <div className="h-1.5 rounded-full" style={{ width: `${Math.max(o.stockout_probability > 0 ? 2 : 0, o.stockout_probability * 100)}%`, background: SERIES[0] }} />
            </div>
          </li>
        ))}
      </ul>
    </ChartCard>
  )
}

function Results({ result }) {
  const [selected, setSelected] = useState(result.options.length - 1)
  useEffect(() => setSelected(result.options.length - 1), [result])
  const best = useMemo(
    () => result.options.reduce((b, o, i) => (o.gross_profit.mean > result.options[b].gross_profit.mean ? i : b), 0),
    [result],
  )
  const nv = result.newsvendor
  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {result.options.map((o, i) => (
          <StrategyCard key={`${o.label}-${i}`} option={o} best={i === best} selected={i === selected} onSelect={() => setSelected(i)} />
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <ProfitHistogram result={result} option={result.options[selected]} />
        <StockoutBars options={result.options} />
      </div>
      <section className="card p-4">
        <h2 className="font-semibold text-slate-900">Assumptions</h2>
        <p className="mt-1 text-sm text-slate-600">
          Demand over {result.days} days: {formatUnits(result.demand_total.mean, 0)} units expected (80% between {formatUnits(result.demand_total.p10)} and{' '}
          {formatUnits(result.demand_total.p90)}), from {demandSourceLabel(result.demand.source).toLowerCase()}
          {result.demand.forecast_date ? ` made on ${formatDate(result.demand.forecast_date)}` : ''}. Newsvendor: critical ratio{' '}
          {nv.critical_ratio.toFixed(2)} = {formatMoney(nv.underage_cost)} / ({formatMoney(nv.underage_cost)} + {formatMoney(nv.overage_cost)}), so stock up to{' '}
          {formatUnits(nv.target_stock)} with {formatUnits(nv.available_stock)} already available or arriving.
        </p>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">
          {result.assumptions.map((a) => (
            <li key={a}>{a}</li>
          ))}
        </ul>
        <p className="mt-2 text-xs text-slate-500">
          Seed {result.seed}: the same inputs always give the same results. Money in {result.currency}.
        </p>
      </section>
    </div>
  )
}

export default function WhatIfPage() {
  const [params, setParams] = useSearchParams()
  const productId = params.get('product') || ''
  const defaults = useWhatIfDefaults(productId)
  const run = useRunWhatIf()

  function pick(p) {
    run.reset()
    setParams({ product: String(p.id) }, { replace: true })
  }

  const d = defaults.data
  return (
    <>
      <PageHeader
        title="What-if simulator"
        subtitle={`Compare order quantities for one product: 2,000 simulated demand paths per option, plus the newsvendor quantity. Money in ${currencyCode()}.`}
      />
      <div className="mb-4 max-w-xl">
        <ProductPicker onPick={pick} placeholder="Pick a product to simulate…" id="whatif-product" />
      </div>

      {!productId ? (
        <div className="card">
          <EmptyState title="Pick a product">Its stock, costs and demand forecast fill in the form; change anything and run.</EmptyState>
        </div>
      ) : defaults.isLoading ? (
        <LoadingState />
      ) : defaults.isError ? (
        <ErrorAlert onRetry={defaults.refetch}>{errorMessage(defaults.error)}</ErrorAlert>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[22rem_1fr]">
          <div className="space-y-3">
            <div className="card p-4 text-sm">
              <div className="font-medium text-slate-900">{d.product.name}</div>
              <div className="font-mono text-xs text-slate-500">{d.product.sku}</div>
              <dl className="mt-2 grid grid-cols-2 gap-2">
                <Stat label="In stock" value={formatUnits(d.current_stock)} />
                <Stat label="On order" value={formatUnits(d.on_order)} />
                <Stat label="Demand / day" value={formatUnits(d.demand.avg_daily, 1)} sub={demandSourceLabel(d.demand.source).toLowerCase()} />
                <Stat label="Today" value={formatDate(d.today)} />
              </dl>
            </div>
            <WhatIfForm defaults={d} onRun={(body) => run.mutate(body)} running={run.isPending} />
          </div>
          <div className="min-w-0">
            {run.isError && <ErrorAlert>{errorMessage(run.error)}</ErrorAlert>}
            {run.data ? (
              <Results result={run.data} />
            ) : (
              <div className="card">
                <EmptyState title="Ready to simulate">Set the options on the left and press Run.</EmptyState>
              </div>
            )}
            <div className="mt-4">
              <DemandNote text="Simulated demand is built from recorded sales, which understate demand where the shop ran out." />
            </div>
          </div>
        </div>
      )}
    </>
  )
}
