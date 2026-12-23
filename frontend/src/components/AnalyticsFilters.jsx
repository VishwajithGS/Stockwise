import { useCategories } from '../hooks/useCategories'
import { RANGES } from '../hooks/useAnalyticsFilters'
import { useProduct } from '../hooks/useProducts'
import ProductPicker from './ProductPicker'

/** One row of filters above the charts: date range (optional), category, product. */
export default function AnalyticsFilters({ filters, showDates = true, note }) {
  const categories = useCategories()
  const product = useProduct(filters.product_id)
  const { range, from, to, update, today } = filters

  return (
    <div className="card mb-6 flex flex-wrap items-end gap-3 p-3">
      {showDates && (
        <div>
          <span className="label">Period</span>
          <div className="inline-flex rounded-md border border-slate-300 bg-white p-0.5" role="group" aria-label="Period">
            {RANGES.map((r) => (
              <button
                key={r.value}
                type="button"
                aria-pressed={range === r.value}
                className={`rounded px-2.5 py-1 text-xs font-medium ${range === r.value ? 'bg-indigo-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}
                onClick={() => update(r.value === 'custom' ? { range: 'custom', from: from || '', to: to || today } : { range: r.value, from: '', to: '' })}
              >
                {r.label}
              </button>
            ))}
          </div>
        </div>
      )}
      {showDates && range === 'custom' && (
        <>
          <div>
            <label htmlFor="af-from" className="label">
              From
            </label>
            <input id="af-from" type="date" className="input" value={from} max={to || today} onChange={(e) => update({ from: e.target.value })} />
          </div>
          <div>
            <label htmlFor="af-to" className="label">
              To
            </label>
            <input id="af-to" type="date" className="input" value={to} max={today} onChange={(e) => update({ to: e.target.value })} />
          </div>
        </>
      )}
      <div className="w-48">
        <label htmlFor="af-category" className="label">
          Category
        </label>
        <select id="af-category" className="input" value={filters.category_id} onChange={(e) => update({ category_id: e.target.value })}>
          <option value="">All categories</option>
          {categories.data?.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </div>
      <div className="w-72">
        <label htmlFor="af-product" className="label">
          Product
        </label>
        {filters.product_id ? (
          <div className="flex items-center gap-1">
            <div className="input truncate bg-slate-50">{product.data ? `${product.data.sku} · ${product.data.name}` : `Product #${filters.product_id}`}</div>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => update({ product_id: '' })} aria-label="Clear product filter">
              ✕
            </button>
          </div>
        ) : (
          <ProductPicker id="af-product" onPick={(p) => update({ product_id: p.id })} placeholder="All products" />
        )}
      </div>
      {note && <p className="ml-auto max-w-xs text-xs text-slate-500">{note}</p>}
    </div>
  )
}
