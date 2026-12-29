import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { SelectField } from '../components/FormField'
import ProductPicker from '../components/ProductPicker'
import { ErrorAlert, LoadingState, PageHeader, SyntheticBadge } from '../components/ui'
import { useCreatePurchaseOrder, usePurchaseOrder, useUpdatePurchaseOrder } from '../hooks/usePurchaseOrders'
import { useSupplierOptions } from '../hooks/useSuppliers'
import { errorCode, errorMessage } from '../lib/api'
import { currencyCode, formatMoney, formatNumber } from '../lib/format'
import NotFoundPage from './NotFoundPage'

const toLine = (product, quantity = 1, unit_cost = product.unit_cost) => ({
  product: { id: product.id, sku: product.sku, name: product.name, current_stock: product.current_stock, on_order: product.on_order, is_synthetic_cost: product.is_synthetic_cost },
  quantity,
  unit_cost: String(unit_cost ?? ''),
})

const MONEY_RE = /^\d+(\.\d{1,2})?$/

function Form({ initial, onSave, saving, error, title, cancelTo }) {
  const [supplierId, setSupplierId] = useState(initial.supplier_id ? String(initial.supplier_id) : '')
  const [notes, setNotes] = useState(initial.notes ?? '')
  const [lines, setLines] = useState(initial.lines)
  const suppliers = useSupplierOptions()
  const supplier = suppliers.data?.find((s) => String(s.id) === supplierId)

  function changeSupplier(value) {
    if (lines.length > 0 && !window.confirm('Changing the supplier removes the products already added (each product has one supplier). Continue?')) return
    setLines([])
    setSupplierId(value)
  }

  const setLine = (id, changes) => setLines((ls) => ls.map((l) => (l.product.id === id ? { ...l, ...changes } : l)))
  const remove = (id) => setLines((ls) => ls.filter((l) => l.product.id !== id))

  const lineErrors = (l) => ({
    quantity: !Number.isInteger(l.quantity) || l.quantity < 1 ? 'Whole number, 1 or more' : null,
    unit_cost: !MONEY_RE.test(l.unit_cost.trim()) ? 'Amount like 1.25' : null,
  })
  const valid = supplierId && lines.length > 0 && lines.every((l) => !Object.values(lineErrors(l)).some(Boolean))
  const total = lines.reduce((sum, l) => sum + (Number(l.unit_cost) || 0) * (l.quantity || 0), 0)
  const units = lines.reduce((sum, l) => sum + (l.quantity || 0), 0)

  function submit(e) {
    e.preventDefault()
    onSave({
      supplier_id: Number(supplierId),
      notes: notes.trim() || null,
      items: lines.map((l) => ({ product_id: l.product.id, quantity: l.quantity, unit_cost: l.unit_cost.trim() })),
    })
  }

  return (
    <form onSubmit={submit}>
      <PageHeader
        title={title}
        subtitle={`Saved as a draft. An owner approves it, then it is marked as ordered. Costs in ${currencyCode()}.`}
        actions={
          <>
            <Link to={cancelTo} className="btn btn-secondary">
              Cancel
            </Link>
            <button type="submit" className="btn btn-primary" disabled={!valid || saving}>
              {saving ? 'Saving…' : 'Save draft'}
            </button>
          </>
        }
      />

      <div className="card mb-6 grid gap-4 p-4 sm:grid-cols-2">
        <div>
          <SelectField label="Supplier" value={supplierId} onChange={(e) => changeSupplier(e.target.value)} required>
            <option value="">Choose a supplier…</option>
            {suppliers.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </SelectField>
          {supplier && (
            <p className="mt-1 flex items-center gap-2 text-xs text-slate-500">
              Lead time {supplier.avg_lead_time_days} ± {supplier.lead_time_std_days} days {supplier.is_synthetic && <SyntheticBadge what="This lead time" />}
            </p>
          )}
        </div>
        <div>
          <label htmlFor="po-notes" className="label">
            Notes
          </label>
          <textarea id="po-notes" className="input" rows={2} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
      </div>

      <div className="card mb-6 overflow-hidden">
        <div className="border-b border-slate-200 p-4">
          <label htmlFor="po-product" className="label">
            Add product
          </label>
          <ProductPicker
            id="po-product"
            onPick={(p) => setLines((ls) => [...ls, toLine(p)])}
            filters={{ supplier_id: supplierId }}
            excludeIds={lines.map((l) => l.product.id)}
            disabled={!supplierId || lines.length >= 200}
            placeholder={supplierId ? "Search this supplier's products…" : 'Choose a supplier first'}
            showCost
          />
          <p className="mt-1 text-xs text-slate-500">Only active products from the chosen supplier. Unit cost starts at the product&apos;s cost, which is synthetic.</p>
        </div>

        {lines.length === 0 ? (
          <p className="px-4 py-8 text-center text-sm text-slate-500">No products yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">Product</th>
                  <th className="th text-right">In stock</th>
                  <th className="th text-right">On order</th>
                  <th className="th w-32 text-right">Quantity</th>
                  <th className="th w-36 text-right">Unit cost</th>
                  <th className="th text-right">Line total</th>
                  <th className="th" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {lines.map((l) => {
                  const errs = lineErrors(l)
                  return (
                    <tr key={l.product.id}>
                      <td className="td">
                        <div className="text-slate-900">{l.product.name}</div>
                        <div className="font-mono text-xs text-slate-500">{l.product.sku}</div>
                      </td>
                      <td className="td text-right tabular-nums">{formatNumber(l.product.current_stock)}</td>
                      <td className="td text-right tabular-nums">{l.product.on_order != null ? formatNumber(l.product.on_order) : '—'}</td>
                      <td className="td text-right align-top">
                        <input
                          type="number"
                          min={1}
                          step={1}
                          className="input text-right"
                          value={Number.isNaN(l.quantity) ? '' : l.quantity}
                          onChange={(e) => setLine(l.product.id, { quantity: e.target.valueAsNumber })}
                          aria-label={`Quantity of ${l.product.name}`}
                          aria-invalid={!!errs.quantity}
                        />
                        {errs.quantity && <p className="mt-1 text-xs text-red-600">{errs.quantity}</p>}
                      </td>
                      <td className="td text-right align-top">
                        <input
                          inputMode="decimal"
                          className="input text-right"
                          value={l.unit_cost}
                          onChange={(e) => setLine(l.product.id, { unit_cost: e.target.value })}
                          aria-label={`Unit cost of ${l.product.name}`}
                          aria-invalid={!!errs.unit_cost}
                        />
                        {errs.unit_cost && <p className="mt-1 text-xs text-red-600">{errs.unit_cost}</p>}
                      </td>
                      <td className="td text-right tabular-nums">{formatMoney((Number(l.unit_cost) || 0) * (l.quantity || 0))}</td>
                      <td className="td text-right">
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => remove(l.product.id)} aria-label={`Remove ${l.product.name}`}>
                          ✕
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
              <tfoot className="bg-slate-50">
                <tr>
                  <td className="td font-medium" colSpan={3}>
                    Total
                  </td>
                  <td className="td text-right font-medium tabular-nums">{formatNumber(units)}</td>
                  <td className="td" />
                  <td className="td text-right font-semibold tabular-nums">{formatMoney(total)}</td>
                  <td className="td" />
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </div>

      <ErrorAlert>{error && errorMessage(error)}</ErrorAlert>
    </form>
  )
}

function NewPurchaseOrder() {
  const navigate = useNavigate()
  const create = useCreatePurchaseOrder()
  return (
    <Form
      title="New purchase order"
      initial={{ supplier_id: '', notes: '', lines: [] }}
      cancelTo="/purchase-orders"
      saving={create.isPending}
      error={create.error}
      onSave={(body) => create.mutate(body, { onSuccess: (po) => navigate(`/purchase-orders/${po.id}`) })}
    />
  )
}

function EditPurchaseOrder({ id }) {
  const navigate = useNavigate()
  const query = usePurchaseOrder(id)
  const update = useUpdatePurchaseOrder(id)
  const [initial, setInitial] = useState(null)

  // Take a snapshot once, so background refetches don't reset the form.
  useEffect(() => {
    if (query.data && !initial) {
      const po = query.data
      setInitial({
        supplier_id: po.supplier.id,
        notes: po.notes,
        lines: po.items.map((it) => toLine({ ...it.product, on_order: null }, it.quantity, it.unit_cost)),
      })
    }
  }, [query.data, initial])

  if (query.isPending) return <LoadingState />
  if (query.isError) {
    if (errorCode(query.error) === 'not_found') return <NotFoundPage />
    return <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
  }
  if (!query.data.allowed_actions.includes('edit')) {
    return (
      <>
        <PageHeader title={`Edit ${query.data.number}`} />
        <ErrorAlert>Only draft purchase orders can be edited. This one is {query.data.status.toLowerCase()}.</ErrorAlert>
        <Link to={`/purchase-orders/${id}`} className="btn btn-secondary mt-4">
          Back to the order
        </Link>
      </>
    )
  }
  if (!initial) return <LoadingState />

  return (
    <Form
      title={`Edit ${query.data.number}`}
      initial={initial}
      cancelTo={`/purchase-orders/${id}`}
      saving={update.isPending}
      error={update.error}
      onSave={(body) => update.mutate(body, { onSuccess: () => navigate(`/purchase-orders/${id}`) })}
    />
  )
}

export default function PurchaseOrderFormPage() {
  const { id } = useParams()
  return id ? <EditPurchaseOrder id={id} /> : <NewPurchaseOrder />
}
