import { useState } from 'react'

import { useAdjustStock } from '../hooks/useProducts'
import { errorMessage, fieldErrors } from '../lib/api'
import { formatNumber } from '../lib/format'
import FormField from './FormField'
import Modal from './Modal'
import { ErrorAlert, Spinner } from './ui'

const EMPTY = { direction: 'remove', quantity: '', note: '' }

export default function AdjustStockModal({ product, open, onClose }) {
  const [form, setForm] = useState(EMPTY)
  const [fields, setFields] = useState({})
  const adjust = useAdjustStock(product.id)

  const qty = Number.parseInt(form.quantity, 10)
  const change = Number.isFinite(qty) && qty > 0 ? (form.direction === 'add' ? qty : -qty) : 0
  const resulting = product.current_stock + change
  const noteOk = form.note.trim().length >= 3

  function close() {
    setForm(EMPTY)
    setFields({})
    adjust.reset()
    onClose()
  }

  function onSubmit(e) {
    e.preventDefault()
    setFields({})
    adjust.mutate({ change, note: form.note.trim() }, { onSuccess: close, onError: (err) => setFields(fieldErrors(err)) })
  }

  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }))

  return (
    <Modal
      open={open}
      onClose={close}
      title={`Adjust stock: ${product.name}`}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={close}>
            Cancel
          </button>
          <button type="submit" form="adjust-form" className="btn btn-primary" disabled={!change || !noteOk || resulting < 0 || adjust.isPending}>
            {adjust.isPending && <Spinner />} Save adjustment
          </button>
        </>
      }
    >
      <form id="adjust-form" onSubmit={onSubmit} className="space-y-4">
        <ErrorAlert>{adjust.isError && errorMessage(adjust.error)}</ErrorAlert>
        <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="Direction">
          {[
            ['remove', 'Remove stock'],
            ['add', 'Add stock'],
          ].map(([value, label]) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={form.direction === value}
              onClick={() => setForm((f) => ({ ...f, direction: value }))}
              className={`btn ${form.direction === value ? 'btn-primary' : 'btn-secondary'}`}
            >
              {label}
            </button>
          ))}
        </div>
        <FormField label="Quantity" type="number" min={1} step={1} required value={form.quantity} onChange={set('quantity')} error={fields.change} autoFocus />
        <FormField label="Reason" required placeholder="e.g. Damaged in storage, stock count correction" value={form.note} onChange={set('note')} error={fields.note} hint="Required. Saved in the stock movement history." />
        <div className="rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-600">
          Stock: <strong className="tabular-nums">{formatNumber(product.current_stock)}</strong> →{' '}
          <strong className={`tabular-nums ${resulting < 0 ? 'text-red-600' : 'text-slate-900'}`}>{formatNumber(resulting)}</strong>
          {resulting < 0 && <span className="ml-2 text-red-600">Stock cannot go below zero.</span>}
        </div>
      </form>
    </Modal>
  )
}
