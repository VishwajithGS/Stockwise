import { useState } from 'react'

import { useRecordSale } from '../hooks/useSales'
import { errorMessage } from '../lib/api'
import { currencyCode, formatMoney, formatNumber } from '../lib/format'
import Modal from './Modal'
import ProductPicker from './ProductPicker'
import { ErrorAlert } from './ui'

/** Record a manual sale of one or more products at their list prices, dated simulated now. */
export default function RecordSaleModal({ open, onClose }) {
  const [lines, setLines] = useState([])
  const [done, setDone] = useState(null)
  const record = useRecordSale()

  function close() {
    setLines([])
    setDone(null)
    record.reset()
    onClose()
  }

  const setQty = (id, quantity) => setLines((ls) => ls.map((l) => (l.product.id === id ? { ...l, quantity } : l)))
  const remove = (id) => setLines((ls) => ls.filter((l) => l.product.id !== id))
  const add = (product) => setLines((ls) => [...ls, { product, quantity: 1 }])

  const valid = lines.length > 0 && lines.every((l) => Number.isInteger(l.quantity) && l.quantity >= 1)
  const total = lines.reduce((sum, l) => sum + Number(l.product.unit_price) * (l.quantity || 0), 0)

  function submit(e) {
    e.preventDefault()
    record.mutate(
      lines.map((l) => ({ product_id: l.product.id, quantity: l.quantity })),
      { onSuccess: (result) => setDone(result) },
    )
  }

  if (done) {
    return (
      <Modal
        open={open}
        title="Sale recorded"
        onClose={close}
        footer={
          <button type="button" className="btn btn-primary" onClick={close}>
            Done
          </button>
        }
      >
        <p className="text-sm">
          Invoice <span className="font-mono font-medium">{done.invoice_no}</span>: {formatNumber(done.total_units)} unit(s) for{' '}
          <strong>{formatMoney(done.total_revenue, done.currency)}</strong>. Stock has been reduced.
        </p>
      </Modal>
    )
  }

  return (
    <Modal
      open={open}
      title="Record sale"
      onClose={close}
      size="lg"
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={close}>
            Cancel
          </button>
          <button type="submit" form="record-sale" className="btn btn-primary" disabled={!valid || record.isPending}>
            {record.isPending ? 'Saving…' : `Record sale · ${formatMoney(total)}`}
          </button>
        </>
      }
    >
      <form id="record-sale" onSubmit={submit} className="space-y-4">
        <div>
          <label htmlFor="sale-product" className="label">
            Add product
          </label>
          <ProductPicker id="sale-product" onPick={add} excludeIds={lines.map((l) => l.product.id)} disabled={lines.length >= 50} />
          <p className="mt-1 text-xs text-slate-500">Sold at list price ({currencyCode()}), dated at the current business time. The whole sale is rejected if any product lacks stock.</p>
        </div>

        {lines.length > 0 && (
          <div className="overflow-x-auto rounded-md border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">Product</th>
                  <th className="th text-right">In stock</th>
                  <th className="th text-right">Price</th>
                  <th className="th w-28 text-right">Qty</th>
                  <th className="th text-right">Total</th>
                  <th className="th" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {lines.map(({ product: p, quantity }) => {
                  const short = quantity > p.current_stock
                  return (
                    <tr key={p.id}>
                      <td className="td">
                        <div className="text-slate-900">{p.name}</div>
                        <div className="font-mono text-xs text-slate-500">{p.sku}</div>
                      </td>
                      <td className={`td text-right tabular-nums ${p.current_stock === 0 ? 'text-red-600' : ''}`}>{formatNumber(p.current_stock)}</td>
                      <td className="td text-right tabular-nums">{formatMoney(p.unit_price, p.currency)}</td>
                      <td className="td text-right">
                        <input
                          type="number"
                          min={1}
                          max={100000}
                          step={1}
                          className={`input text-right ${short ? 'border-amber-400' : ''}`}
                          value={Number.isNaN(quantity) ? '' : quantity}
                          onChange={(e) => setQty(p.id, e.target.valueAsNumber)}
                          aria-label={`Quantity of ${p.name}`}
                        />
                        {short && <p className="mt-1 text-xs text-amber-700">More than in stock</p>}
                      </td>
                      <td className="td text-right tabular-nums">{formatMoney(Number(p.unit_price) * (quantity || 0))}</td>
                      <td className="td text-right">
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => remove(p.id)} aria-label={`Remove ${p.name}`}>
                          ✕
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        <ErrorAlert>{record.isError && errorMessage(record.error)}</ErrorAlert>
      </form>
    </Modal>
  )
}
