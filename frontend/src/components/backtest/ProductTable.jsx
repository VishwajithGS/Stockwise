import { useMemo, useState } from 'react'

import SortableHeader from '../SortableHeader'
import { STRATEGIES, STRATEGY } from '../../lib/backtests'
import { formatMoney, formatPercent } from '../../lib/format'

function Saving({ value }) {
  if (Math.abs(value) < 0.5) return <span className="text-slate-500">about the same</span>
  return value > 0 ? (
    <span className="text-emerald-700">
      <span aria-hidden="true">▼ </span>
      {formatMoney(value)} less
    </span>
  ) : (
    <span className="text-red-700">
      <span aria-hidden="true">▲ </span>
      {formatMoney(-value)} more
    </span>
  )
}

const SORTS = {
  saving: (r) => r.ml_saving_vs_ma,
  name: (r) => r.name.toLowerCase(),
  ...Object.fromEntries(STRATEGIES.map((s) => [s.key, (r) => Number(r.metrics[s.key].total_cost)])),
}

/** Per-product comparison: where ML helps most and least against the moving average. */
export default function ProductTable({ items, selectedId, onSelect }) {
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState('-saving') // the SortableHeader format: 'field' or '-field'
  const rows = useMemo(() => {
    const q = search.trim().toLowerCase()
    const shown = q ? items.filter((r) => r.name.toLowerCase().includes(q) || r.sku.toLowerCase().includes(q)) : items
    const key = SORTS[sort.replace(/^-/, '')]
    const desc = sort.startsWith('-')
    return [...shown].sort((a, b) => {
      const x = key(a)
      const y = key(b)
      const c = x < y ? -1 : x > y ? 1 : 0
      return desc ? -c : c
    })
  }, [items, search, sort])
  const better = items.filter((r) => r.ml_saving_vs_ma > 0.5).length
  const worse = items.filter((r) => r.ml_saving_vs_ma < -0.5).length

  return (
    <section className="card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div>
          <h2 className="font-semibold text-slate-900">Per product</h2>
          <p className="text-xs text-slate-500">
            ML cost less than the moving average on {better} of {items.length} products and more on {worse}. Sorted by the saving; click a row to chart it.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSort('-saving')}>
            Helps most first
          </button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSort('saving')}>
            Helps least first
          </button>
          <input className="input w-48" placeholder="Search products" aria-label="Search products" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
      </div>
      <div className="max-h-[28rem] overflow-auto">
        <table className="min-w-full divide-y divide-slate-200">
          <thead className="sticky top-0 bg-slate-50">
            <tr>
              <SortableHeader field="name" label="Product" sort={sort} onSort={setSort} />
              {STRATEGIES.map((s) => (
                <SortableHeader key={s.key} field={s.key} label={`${s.short} cost`} sort={sort} onSort={setSort} align="right" />
              ))}
              <SortableHeader field="saving" label="ML vs moving average" sort={sort} onSort={setSort} align="right" />
              <th className="th text-right">Fill rate (ML)</th>
              <th className="th">Cheapest</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((r) => (
              <tr
                key={r.product_id}
                className={`cursor-pointer hover:bg-slate-50 ${selectedId === r.product_id ? 'bg-indigo-50' : ''}`}
                onClick={() => onSelect(r.product_id)}
                aria-selected={selectedId === r.product_id}
              >
                <td className="td">
                  <div className="max-w-xs truncate font-medium text-slate-900">{r.name}</div>
                  <div className="text-xs text-slate-500">{r.sku}</div>
                </td>
                {STRATEGIES.map((s) => (
                  <td key={s.key} className="td text-right tabular-nums">
                    {formatMoney(r.metrics[s.key].total_cost)}
                  </td>
                ))}
                <td className="td text-right tabular-nums">
                  <Saving value={r.ml_saving_vs_ma} />
                </td>
                <td className="td text-right tabular-nums">{formatPercent(r.metrics.ML_ORDER_UP_TO.fill_rate)}</td>
                <td className="td">
                  <span className="flex items-center gap-1.5 text-sm">
                    <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: STRATEGY[r.best_strategy].color }} aria-hidden="true" />
                    {STRATEGY[r.best_strategy].short}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
