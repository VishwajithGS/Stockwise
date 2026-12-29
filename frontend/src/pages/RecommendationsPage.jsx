import { Fragment, useState } from 'react'
import { Link, NavLink, useParams, useSearchParams } from 'react-router'

import Modal from '../components/Modal'
import Pagination from '../components/Pagination'
import ReorderBreakdown from '../components/ReorderBreakdown'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader, SyntheticBadge } from '../components/ui'
import { useDebounce } from '../hooks/useDebounce'
import {
  useCreatePurchaseOrders,
  useDismissRecommendation,
  useRecommendations,
  useRefreshDecisions,
} from '../hooks/useDecisions'
import { useClock } from '../hooks/useClock'
import { errorMessage } from '../lib/api'
import { DEAD_ACTIONS, REC_TABS, RISK, SORTS, formatProbability, formatUnits } from '../lib/decisions'
import { currencyCode, formatDate, formatMoney } from '../lib/format'
import { DemandNote } from './ForecastsPage'

const PAGE_SIZE = 25

function RiskBadge({ level }) {
  const r = RISK[level]
  return r ? <Badge tone={r.tone} title={r.hint}>{r.label}</Badge> : <span className="text-slate-400">—</span>
}

function ActionBadge({ action }) {
  const a = DEAD_ACTIONS[action]
  return a ? <Badge tone={a.tone} title={a.hint}>{a.label}</Badge> : null
}

function ProductCell({ rec }) {
  return (
    <div className="min-w-0">
      <Link to={`/products/${rec.product.id}`} className="font-medium text-slate-900 hover:text-indigo-700">
        {rec.product.name}
      </Link>
      <div className="font-mono text-xs text-slate-500">{rec.product.sku}</div>
    </div>
  )
}

function ExpandButton({ open, onClick }) {
  return (
    <button type="button" className="btn btn-ghost btn-sm" onClick={onClick} aria-expanded={open}>
      {open ? 'Hide' : 'Why?'}
    </button>
  )
}

function DismissButton({ rec }) {
  const dismiss = useDismissRecommendation()
  if (rec.status !== 'OPEN') return null
  return (
    <button
      type="button"
      className="btn btn-ghost btn-sm text-slate-500"
      disabled={dismiss.isPending}
      onClick={() => dismiss.mutate(rec.id)}
      title="Hide this suggestion until tomorrow's run"
    >
      Dismiss
    </button>
  )
}

// ---------- reorder ----------

function ReorderTable({ items, selected, setSelected, expanded, toggle }) {
  const pick = (rec, on) =>
    setSelected((prev) => {
      const next = new Map(prev)
      if (on) next.set(rec.id, { rec, quantity: prev.get(rec.id)?.quantity ?? rec.details.order_quantity })
      else next.delete(rec.id)
      return next
    })
  const setQty = (rec, quantity) =>
    setSelected((prev) => new Map(prev).set(rec.id, { rec, quantity: Math.max(1, Math.round(quantity) || 1) }))
  const open = items.filter((r) => r.status === 'OPEN')
  const allOn = open.length > 0 && open.every((r) => selected.has(r.id))

  return (
    <table className="min-w-full divide-y divide-slate-200">
      <thead className="bg-slate-50">
        <tr>
          <th className="th w-8">
            <input
              type="checkbox"
              aria-label="Select every recommendation on this page"
              checked={allOn}
              disabled={!open.length}
              onChange={(e) => open.forEach((r) => pick(r, e.target.checked))}
            />
          </th>
          <th className="th">Product</th>
          <th className="th">Supplier</th>
          <th className="th text-right">Stock</th>
          <th className="th text-right">On order</th>
          <th className="th text-right">Target</th>
          <th className="th text-right">Order qty</th>
          <th className="th text-right">Value</th>
          <th className="th">Stockout risk</th>
          <th className="th" />
        </tr>
      </thead>
      <tbody className="divide-y divide-slate-100">
        {items.map((rec) => {
          const b = rec.details.breakdown
          const sel = selected.get(rec.id)
          const isOpen = expanded.has(rec.id)
          return (
            <Fragment key={rec.id}>
              <tr className={sel ? 'bg-indigo-50/40' : undefined}>
                <td className="td">
                  <input
                    type="checkbox"
                    aria-label={`Select ${rec.product.sku}`}
                    checked={!!sel}
                    disabled={rec.status !== 'OPEN'}
                    onChange={(e) => pick(rec, e.target.checked)}
                  />
                </td>
                <td className="td">
                  <ProductCell rec={rec} />
                  {rec.details.below_reorder_point && <Badge tone="red" title="Stock plus open orders is below the reorder point">Below reorder point</Badge>}
                </td>
                <td className="td">{rec.supplier?.name ?? '—'}</td>
                <td className="td text-right tabular-nums">{formatUnits(b.inputs.current_stock)}</td>
                <td className="td text-right tabular-nums">
                  {formatUnits(b.inputs.on_order)}
                  {b.inputs.in_draft > 0 && <div className="text-xs text-slate-500">+{formatUnits(b.inputs.in_draft)} draft</div>}
                </td>
                <td className="td text-right tabular-nums">{formatUnits(b.target, 0)}</td>
                <td className="td text-right">
                  {sel ? (
                    <input
                      type="number"
                      min={1}
                      className="input w-24 py-1 text-right text-sm"
                      aria-label={`Order quantity for ${rec.product.sku}`}
                      value={sel.quantity}
                      onChange={(e) => setQty(rec, Number(e.target.value))}
                    />
                  ) : (
                    <span className="font-medium tabular-nums">{formatUnits(rec.details.order_quantity)}</span>
                  )}
                </td>
                <td className="td text-right tabular-nums">{formatMoney(rec.value)}</td>
                <td className="td">
                  <span className="inline-flex items-center gap-1">
                    <RiskBadge level={rec.details.risk?.level} />
                    <span className="text-xs tabular-nums text-slate-500">{formatProbability(rec.details.risk?.probability)}</span>
                  </span>
                </td>
                <td className="td whitespace-nowrap text-right">
                  <ExpandButton open={isOpen} onClick={() => toggle(rec.id)} />
                  <DismissButton rec={rec} />
                  {rec.purchase_order_id && (
                    <Link className="btn btn-ghost btn-sm" to={`/purchase-orders/${rec.purchase_order_id}`}>
                      PO-{String(rec.purchase_order_id).padStart(6, '0')}
                    </Link>
                  )}
                </td>
              </tr>
              {isOpen && (
                <tr>
                  <td />
                  <td colSpan={9} className="td bg-slate-50/60">
                    <ReorderBreakdown rec={rec} onUseQuantity={(q) => setQty(rec, q)} />
                  </td>
                </tr>
              )}
            </Fragment>
          )
        })}
      </tbody>
    </table>
  )
}

function CreateOrdersBar({ selected, setSelected }) {
  const [confirming, setConfirming] = useState(false)
  const create = useCreatePurchaseOrders()
  const lines = [...selected.values()]
  if (!lines.length && !create.data) return null
  const bySupplier = lines.reduce((acc, { rec, quantity }) => {
    const name = rec.supplier?.name ?? 'No supplier'
    const unit = rec.details.unit_cost ?? 0
    acc[name] = acc[name] || { lines: 0, units: 0, value: 0 }
    acc[name].lines += 1
    acc[name].units += quantity
    acc[name].value += quantity * unit
    return acc
  }, {})
  const total = Object.values(bySupplier).reduce((s, x) => s + x.value, 0)

  function submit() {
    create.mutate(
      lines.map(({ rec, quantity }) => ({ recommendation_id: rec.id, quantity })),
      { onSuccess: () => setSelected(new Map()) },
    )
  }

  return (
    <>
      {lines.length > 0 && (
        <div className="sticky bottom-0 z-10 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-indigo-200 bg-white px-4 py-3 shadow-lg">
          <div className="text-sm text-slate-700">
            <strong>{lines.length}</strong> selected from {Object.keys(bySupplier).length} supplier(s) · about {formatMoney(total)} <SyntheticBadge what="The unit cost" />
          </div>
          <div className="flex gap-2">
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSelected(new Map())}>
              Clear
            </button>
            <button type="button" className="btn btn-primary" onClick={() => { create.reset(); setConfirming(true) }}>
              Create purchase orders
            </button>
          </div>
        </div>
      )}
      <Modal
        open={confirming}
        title={create.data ? 'Purchase orders created' : 'Create draft purchase orders'}
        onClose={() => setConfirming(false)}
        footer={
          create.data ? (
            <button type="button" className="btn btn-primary" onClick={() => { setConfirming(false); create.reset() }}>
              Done
            </button>
          ) : (
            <>
              <button type="button" className="btn btn-secondary" onClick={() => setConfirming(false)}>
                Cancel
              </button>
              <button type="button" className="btn btn-primary" disabled={create.isPending} onClick={submit}>
                {create.isPending ? 'Creating…' : 'Create drafts'}
              </button>
            </>
          )
        }
      >
        {create.data ? (
          <div className="space-y-2 text-sm">
            <p>
              {create.data.recommendations} recommendation(s) became {create.data.purchase_orders.length} DRAFT purchase order(s). An owner approves them on the purchase order page.
            </p>
            <ul className="list-disc pl-5">
              {create.data.purchase_orders.map((po) => (
                <li key={po.id}>
                  <Link className="text-indigo-700 hover:underline" to={`/purchase-orders/${po.id}`} onClick={() => setConfirming(false)}>
                    {po.number}
                  </Link>{' '}
                  · {po.supplier.name} · {po.items.length} line(s)
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <div className="space-y-3 text-sm">
            <p>One DRAFT purchase order per supplier (split at 200 lines), with the quantities shown:</p>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-slate-500">
                  <th className="py-1">Supplier</th>
                  <th className="py-1 text-right">Lines</th>
                  <th className="py-1 text-right">Units</th>
                  <th className="py-1 text-right">Value</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(bySupplier).map(([name, s]) => (
                  <tr key={name} className="border-t border-slate-100">
                    <td className="py-1">{name}</td>
                    <td className="py-1 text-right tabular-nums">{s.lines}</td>
                    <td className="py-1 text-right tabular-nums">{formatUnits(s.units)}</td>
                    <td className="py-1 text-right tabular-nums">{formatMoney(s.value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="text-xs text-slate-500">Values use synthetic unit costs. Drafts count towards tomorrow's suggestions, so the same order isn't suggested twice.</p>
            {create.isError && <ErrorAlert>{errorMessage(create.error)}</ErrorAlert>}
          </div>
        )}
      </Modal>
    </>
  )
}

// ---------- stockout risk ----------

function StockoutTable({ items, expanded, toggle }) {
  return (
    <table className="min-w-full divide-y divide-slate-200">
      <thead className="bg-slate-50">
        <tr>
          <th className="th">Product</th>
          <th className="th text-right">Stock</th>
          <th className="th text-right">Forecast / day</th>
          <th className="th text-right">Days of cover</th>
          <th className="th text-right">Lead time</th>
          <th className="th text-right">Arriving</th>
          <th className="th">Risk</th>
          <th className="th text-right">Expected lost revenue</th>
          <th className="th" />
        </tr>
      </thead>
      <tbody className="divide-y divide-slate-100">
        {items.map((rec) => {
          const d = rec.details
          return (
            <Fragment key={rec.id}>
              <tr>
                <td className="td"><ProductCell rec={rec} /></td>
                <td className="td text-right tabular-nums">{formatUnits(rec.product.current_stock)}</td>
                <td className="td text-right tabular-nums">{formatUnits(d.avg_daily_forecast, 1)}</td>
                <td className="td text-right tabular-nums">{d.days_of_cover === null ? '—' : formatUnits(d.days_of_cover, 1)}</td>
                <td className="td text-right tabular-nums">{d.lead_time_days} d</td>
                <td className="td text-right tabular-nums">{formatUnits(d.arriving_units)}</td>
                <td className="td">
                  <span className="inline-flex items-center gap-1">
                    <RiskBadge level={d.level} />
                    <span className="text-xs tabular-nums text-slate-600">{formatProbability(d.probability)}</span>
                  </span>
                </td>
                <td className="td text-right tabular-nums">{formatMoney(d.expected_lost_revenue)}</td>
                <td className="td whitespace-nowrap text-right">
                  <ExpandButton open={expanded.has(rec.id)} onClick={() => toggle(rec.id)} />
                  <DismissButton rec={rec} />
                </td>
              </tr>
              {expanded.has(rec.id) && (
                <tr>
                  <td colSpan={9} className="td bg-slate-50/60 text-sm text-slate-700">
                    <p>{rec.explanation}</p>
                    <p className="mt-1 text-xs text-slate-500">
                      Simulated from {formatUnits(d.samples)} demand paths over the {d.lead_time_days}-day lead time (deliveries first, then demand). Expected lost units:{' '}
                      {formatUnits(d.expected_lost_units, 1)}.
                    </p>
                  </td>
                </tr>
              )}
            </Fragment>
          )
        })}
      </tbody>
    </table>
  )
}

// ---------- dead stock ----------

function DeadStockTable({ items, expanded, toggle }) {
  return (
    <table className="min-w-full divide-y divide-slate-200">
      <thead className="bg-slate-50">
        <tr>
          <th className="th">Product</th>
          <th className="th">Status</th>
          <th className="th text-right">Stock</th>
          <th className="th text-right">Value tied up</th>
          <th className="th text-right">Days since last sale</th>
          <th className="th text-right">Forecast, 30 days</th>
          <th className="th">Suggested</th>
          <th className="th" />
        </tr>
      </thead>
      <tbody className="divide-y divide-slate-100">
        {items.map((rec) => {
          const d = rec.details
          return (
            <Fragment key={rec.id}>
              <tr>
                <td className="td"><ProductCell rec={rec} /></td>
                <td className="td">{d.status === 'DEAD' ? <Badge tone="slate">Dead</Badge> : <Badge tone="amber">Overstocked</Badge>}</td>
                <td className="td text-right tabular-nums">{formatUnits(rec.product.current_stock)}</td>
                <td className="td text-right tabular-nums">{formatMoney(d.value_tied_up)}</td>
                <td className="td text-right tabular-nums">{d.days_since_last_sale ?? '—'}</td>
                <td className="td text-right tabular-nums">{formatUnits(d.forecast_30, 1)}</td>
                <td className="td">
                  <ActionBadge action={d.action} />
                  {d.partner && (
                    <div className="mt-0.5 text-xs text-slate-600">
                      with{' '}
                      <Link className="text-indigo-700 hover:underline" to={`/products/${d.partner.product_id}`}>
                        {d.partner.name}
                      </Link>{' '}
                      (lift {d.partner.lift.toFixed(1)})
                    </div>
                  )}
                </td>
                <td className="td whitespace-nowrap text-right">
                  <ExpandButton open={expanded.has(rec.id)} onClick={() => toggle(rec.id)} />
                  <DismissButton rec={rec} />
                </td>
              </tr>
              {expanded.has(rec.id) && (
                <tr>
                  <td colSpan={8} className="td bg-slate-50/60 text-sm text-slate-700">
                    <p>{rec.explanation}</p>
                    <p className="mt-1 text-xs text-slate-500">
                      Excess over the next 30 days: {formatUnits(d.excess_units, 1)} units. Sell-through:{' '}
                      {d.sell_through === null || d.sell_through === undefined ? '—' : `${Math.round(d.sell_through * 100)}%`}.{' '}
                      {d.basket_computed_for
                        ? `Bundle partners from the basket analysis computed for ${formatDate(d.basket_computed_for)}.`
                        : 'No basket analysis yet, so no bundle partners (run it from Analytics → Basket).'}
                    </p>
                  </td>
                </tr>
              )}
            </Fragment>
          )
        })}
      </tbody>
    </table>
  )
}

// ---------- page ----------

export default function RecommendationsPage() {
  const { tab: tabKey } = useParams()
  const tab = REC_TABS.find((t) => t.key === tabKey) ?? REC_TABS[0]
  const [params, setParams] = useSearchParams()
  const [searchText, setSearchText] = useState(params.get('search') || '')
  const search = useDebounce(searchText.trim())
  const filters = {
    type: tab.type,
    status: params.get('status') || 'OPEN',
    supplier_id: params.get('supplier_id') || '',
    sort: params.get('sort') || 'urgency',
    page: Number(params.get('page')) || 1,
    search,
  }
  const update = (changes, { resetPage = true } = {}) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v === '' || v === null ? next.delete(k) : next.set(k, String(v))))
    if (resetPage) next.delete('page')
    setParams(next, { replace: true })
  }

  const query = useRecommendations({ ...filters, page_size: PAGE_SIZE })
  const refresh = useRefreshDecisions()
  const { data: clock } = useClock()
  const [selected, setSelected] = useState(() => new Map())
  const [expanded, setExpanded] = useState(() => new Set())
  const toggle = (id) =>
    setExpanded((prev) => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })

  const data = query.data
  const counts = data?.counts ?? {}
  const tableProps = { items: data?.items ?? [], expanded, toggle }

  return (
    <>
      <PageHeader
        title="Recommendations"
        subtitle={
          data?.computed_for
            ? `Computed for ${formatDate(data.computed_for)} from forecasts, stock and open purchase orders. Money in ${currencyCode()} at each product's unit cost (synthetic in the simulation).`
            : 'Reorder, stockout risk and dead stock suggestions, recomputed after every clock advance.'
        }
        actions={
          <button type="button" className="btn btn-secondary" disabled={refresh.isPending || clock?.is_running} onClick={() => refresh.mutate()}>
            {clock?.is_running ? 'Clock busy…' : 'Refresh now'}
          </button>
        }
      />
      {refresh.isError && <div className="mb-4"><ErrorAlert>{errorMessage(refresh.error)}</ErrorAlert></div>}
      {data?.is_stale && (
        <div className="mb-4 rounded-md border border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900">
          These were computed for {formatDate(data.computed_for)}, before today ({formatDate(data.today)}). Refresh to update them.
        </div>
      )}

      <nav className="mb-4 flex gap-1 border-b border-slate-200" aria-label="Recommendation types">
        {REC_TABS.map((t) => (
          <NavLink
            key={t.key}
            to={`/recommendations/${t.key}`}
            className={() =>
              `-mb-px border-b-2 px-3 py-2 text-sm font-medium ${
                t.key === tab.key ? 'border-indigo-600 text-indigo-700' : 'border-transparent text-slate-600 hover:text-slate-900'
              }`
            }
          >
            {t.label} <span className="ml-1 rounded-full bg-slate-100 px-1.5 text-xs tabular-nums text-slate-600">{counts[t.type] ?? 0}</span>
          </NavLink>
        ))}
      </nav>

      <div className="card mb-4 grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <input
          className="input"
          type="search"
          placeholder="Search SKU or name…"
          aria-label="Search products"
          value={searchText}
          onChange={(e) => { setSearchText(e.target.value); update({ page: '' }) }}
        />
        <select className="input" value={filters.supplier_id} onChange={(e) => update({ supplier_id: e.target.value })} aria-label="Supplier">
          <option value="">All suppliers</option>
          {(data?.by_supplier ?? []).map((s) => (
            <option key={s.id} value={s.id}>
              {s.name} ({s.count})
            </option>
          ))}
        </select>
        <select className="input" value={filters.sort} onChange={(e) => update({ sort: e.target.value })} aria-label="Sort">
          {SORTS.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </select>
        <select className="input" value={filters.status} onChange={(e) => update({ status: e.target.value })} aria-label="Status">
          <option value="OPEN">Open</option>
          <option value="ACCEPTED">Accepted (today)</option>
          <option value="DISMISSED">Dismissed (today)</option>
        </select>
      </div>

      <div className="card overflow-hidden">
        {query.isLoading ? (
          <LoadingState />
        ) : query.isError ? (
          <div className="p-4"><ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert></div>
        ) : !data.items.length ? (
          <EmptyState title={data.computed_for ? 'Nothing here' : 'No recommendations yet'}>
            {data.computed_for ? 'No recommendations match these filters.' : 'Advance the clock or press Refresh now to compute them.'}
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            {tab.type === 'REORDER' && <ReorderTable {...tableProps} selected={selected} setSelected={setSelected} />}
            {tab.type === 'STOCKOUT_RISK' && <StockoutTable {...tableProps} />}
            {tab.type === 'DEAD_STOCK' && <DeadStockTable {...tableProps} />}
          </div>
        )}
        {data && data.total > 0 && (
          <Pagination page={filters.page} pageSize={PAGE_SIZE} total={data.total} onPageChange={(page) => update({ page }, { resetPage: false })} />
        )}
      </div>

      {tab.type === 'REORDER' && <CreateOrdersBar selected={selected} setSelected={setSelected} />}

      <div className="mt-4 space-y-2 text-xs text-slate-500">
        <DemandNote text="Where the shop ran out in the source data, real demand was higher than recorded, so suggestions may be on the low side." />
        <p>
          Demand comes from the forecasts for forecast products and from the 28-open-day moving average for every other product. Formulas and thresholds are in
          ASSUMPTIONS.md §11.
        </p>
      </div>
    </>
  )
}
