import { useEffect, useMemo, useState } from 'react'

import { Spinner, SyntheticBadge } from '../ui'
import { currencySymbol, formatDate } from '../../lib/format'

function fromDefaults(d) {
  const p = d.periods || {}
  return {
    tuning_start: p.tuning_start || '',
    tuning_end: p.tuning_end || '',
    test_start: p.test_start || '',
    test_end: p.test_end || '',
    ordering_cost: String(d.ordering_cost),
    holding_pct: String(Math.round(Number(d.holding_cost_rate) * 1000) / 10),
    retrain: d.default_retrain_every_days,
    mode: 'all',
    selected: [],
  }
}

function DateField({ id, label, value, onChange, min, max }) {
  return (
    <div>
      <label htmlFor={id} className="label">
        {label}
      </label>
      <input id={id} type="date" className="input" value={value} min={min} max={max} onChange={(e) => onChange(e.target.value)} required />
    </div>
  )
}

/** Backtest settings. Calls onRun with the POST /backtests body. */
export default function BacktestForm({ defaults, onRun, running, busy }) {
  const [form, setForm] = useState(() => fromDefaults(defaults))
  const [search, setSearch] = useState('')
  useEffect(() => setForm(fromDefaults(defaults)), [defaults])
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))
  const lo = defaults.earliest_start || undefined
  const hi = defaults.latest_end || undefined

  const shown = useMemo(() => {
    const q = search.trim().toLowerCase()
    return q ? defaults.products.filter((p) => p.sku.toLowerCase().includes(q) || p.name.toLowerCase().includes(q)) : defaults.products
  }, [defaults.products, search])

  function toggle(id) {
    set('selected', form.selected.includes(id) ? form.selected.filter((x) => x !== id) : [...form.selected, id])
  }

  function submit(e) {
    e.preventDefault()
    onRun({
      tuning_start: form.tuning_start,
      tuning_end: form.tuning_end,
      test_start: form.test_start,
      test_end: form.test_end,
      ordering_cost: Number(form.ordering_cost).toFixed(2),
      holding_cost_rate: Number(form.holding_pct) / 100,
      retrain_every_days: Number(form.retrain),
      product_ids: form.mode === 'some' ? form.selected : null,
    })
  }

  const noneChosen = form.mode === 'some' && form.selected.length === 0

  return (
    <form onSubmit={submit} className="card space-y-4 p-4" aria-label="Backtest settings">
      <h2 className="font-semibold text-slate-900">New backtest</h2>

      <fieldset>
        <legend className="label">Products</legend>
        <div className="flex flex-wrap gap-4 text-sm">
          <label className="flex items-center gap-2">
            <input type="radio" name="bt-mode" checked={form.mode === 'all'} onChange={() => set('mode', 'all')} />
            All {defaults.products.length} forecast products
          </label>
          <label className="flex items-center gap-2">
            <input type="radio" name="bt-mode" checked={form.mode === 'some'} onChange={() => set('mode', 'some')} />
            Choose{form.mode === 'some' && form.selected.length ? ` (${form.selected.length})` : ''}
          </label>
        </div>
        {form.mode === 'some' && (
          <div className="mt-2 rounded-md border border-slate-200">
            <input className="input rounded-b-none border-0 border-b" placeholder="Search SKU or name" aria-label="Search products" value={search} onChange={(e) => setSearch(e.target.value)} />
            <ul className="max-h-48 overflow-auto p-1 text-sm">
              {shown.map((p) => (
                <li key={p.id}>
                  <label className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 hover:bg-slate-50">
                    <input type="checkbox" checked={form.selected.includes(p.id)} onChange={() => toggle(p.id)} />
                    <span className="truncate">{p.name}</span>
                    <span className="ml-auto shrink-0 text-xs text-slate-500">{p.sku}</span>
                  </label>
                </li>
              ))}
            </ul>
          </div>
        )}
        <p className="mt-1 text-xs text-slate-500">Backtests use forecast products only, so the ML strategy has a model for each one.</p>
      </fieldset>

      <div>
        <div className="label">Tuning period</div>
        <div className="grid grid-cols-2 gap-2">
          <DateField id="bt-tune-start" label="From" value={form.tuning_start} onChange={(v) => set('tuning_start', v)} min={lo} max={hi} />
          <DateField id="bt-tune-end" label="To" value={form.tuning_end} onChange={(v) => set('tuning_end', v)} min={lo} max={hi} />
        </div>
        <p className="mt-1 text-xs text-slate-500">Each strategy’s setting is chosen here (at least {defaults.min_tuning_days} days).</p>
      </div>
      <div>
        <div className="label">Test period</div>
        <div className="grid grid-cols-2 gap-2">
          <DateField id="bt-test-start" label="From" value={form.test_start} onChange={(v) => set('test_start', v)} min={lo} max={hi} />
          <DateField id="bt-test-end" label="To" value={form.test_end} onChange={(v) => set('test_end', v)} min={lo} max={hi} />
        </div>
        <p className="mt-1 text-xs text-slate-500">
          Results are compared here (at least {defaults.min_test_days} days). Latest end: {formatDate(hi)}, simulated today or the last data day.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div>
          <label htmlFor="bt-order-cost" className="label">
            Ordering cost ({currencySymbol()} per order)
          </label>
          <input id="bt-order-cost" className="input" type="number" min={0} max={10000} step="0.01" value={form.ordering_cost} onChange={(e) => set('ordering_cost', e.target.value)} required />
          {defaults.ordering_cost_is_synthetic && <div className="mt-1"><SyntheticBadge what="The ordering cost" /></div>}
        </div>
        <div>
          <label htmlFor="bt-holding" className="label">
            Holding cost (% a year)
          </label>
          <input id="bt-holding" className="input" type="number" min={0} max={100} step="0.5" value={form.holding_pct} onChange={(e) => set('holding_pct', e.target.value)} required />
          {defaults.holding_cost_is_synthetic && <div className="mt-1"><SyntheticBadge what="The holding cost rate" /></div>}
        </div>
      </div>

      <div>
        <label htmlFor="bt-retrain" className="label">
          Retrain the ML model
        </label>
        <select id="bt-retrain" className="input" value={form.retrain} onChange={(e) => set('retrain', Number(e.target.value))}>
          <option value={7}>Weekly (as the app does; slow the first time)</option>
          <option value={28}>Every 4 weeks (quicker)</option>
        </select>
        <p className="mt-1 text-xs text-slate-500">Trained forecasts are cached, so later runs with other costs or periods are fast.</p>
      </div>

      <div className="flex items-center justify-between gap-2">
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setForm(fromDefaults(defaults))}>
          Reset
        </button>
        <button type="submit" className="btn btn-primary" disabled={running || busy || noneChosen}>
          {running ? <Spinner /> : null} Run backtest
        </button>
      </div>
      {busy && <p className="text-xs text-slate-500">A backtest is already running. You can start another when it finishes.</p>}
    </form>
  )
}
