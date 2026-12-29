import { useState } from 'react'
import { Link, useParams } from 'react-router'

import Modal from '../components/Modal'
import Money from '../components/Money'
import PurchaseOrderStatusBadge from '../components/PurchaseOrderStatusBadge'
import { ErrorAlert, LoadingState, PageHeader, SyntheticBadge } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useClock } from '../hooks/useClock'
import { usePurchaseOrder, usePurchaseOrderAction } from '../hooks/usePurchaseOrders'
import { errorCode, errorMessage } from '../lib/api'
import { currencyCode, formatDate, formatDateTime, formatNumber } from '../lib/format'
import { OWNER_ONLY } from '../lib/roles'
import NotFoundPage from './NotFoundPage'

const ACTIONS = {
  approve: {
    path: 'approve',
    label: 'Approve',
    button: 'btn-primary',
    ownerOnly: true,
    explain: () => 'Approving lets the order be placed with the supplier. Its quantities count as "on order" from now on.',
  },
  mark_ordered: {
    path: 'mark-ordered',
    label: 'Mark ordered',
    button: 'btn-primary',
    explain: (po, today) =>
      `The order is placed on ${formatDate(today)}. The arrival date is drawn from the supplier's synthetic lead time (${po.supplier.avg_lead_time_days} ± ${po.supplier.lead_time_std_days} days, at least 1). The simulation clock receives it on that day.`,
  },
  mark_delivered: {
    path: 'mark-delivered',
    label: 'Mark delivered',
    button: 'btn-secondary',
    explain: (po, today) =>
      `Receive every item now (${formatDate(today)}) instead of waiting for the expected arrival${po.expected_arrival ? ` on ${formatDate(po.expected_arrival)}` : ''}. Stock goes up by each item's quantity.`,
  },
  cancel: {
    path: 'cancel',
    label: 'Cancel order',
    button: 'btn-danger',
    explain: () => 'The order is closed and will not be delivered. This cannot be undone.',
  },
}

function Detail({ label, children }) {
  return (
    <div>
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-1 text-sm text-slate-900">{children}</dd>
    </div>
  )
}

function ActionDialog({ po, action, onClose }) {
  const [note, setNote] = useState('')
  const run = usePurchaseOrderAction(po.id)
  const { data: clock } = useClock()
  const spec = ACTIONS[action]

  function close() {
    setNote('')
    run.reset()
    onClose()
  }

  function submit(e) {
    e.preventDefault()
    run.mutate({ action: spec.path, note: note.trim() || undefined }, { onSuccess: close })
  }

  return (
    <Modal
      open={!!action}
      title={`${spec.label}: ${po.number}`}
      onClose={close}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={close}>
            Back
          </button>
          <button type="submit" form="po-action" className={`btn ${spec.button === 'btn-secondary' ? 'btn-primary' : spec.button}`} disabled={run.isPending}>
            {run.isPending ? 'Working…' : spec.label}
          </button>
        </>
      }
    >
      <form id="po-action" onSubmit={submit} className="space-y-3">
        <p className="text-sm text-slate-700">{spec.explain(po, clock?.today)}</p>
        <div>
          <label htmlFor="po-action-note" className="label">
            Note (optional)
          </label>
          <input id="po-action-note" className="input" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
        <ErrorAlert>{run.isError && errorMessage(run.error)}</ErrorAlert>
      </form>
    </Modal>
  )
}

function Timeline({ events }) {
  return (
    <ol className="relative ml-2 border-l border-slate-200">
      {events.map((e) => (
        <li key={e.id} className="mb-5 ml-5 last:mb-0">
          <span className="absolute -left-1.5 mt-1.5 h-3 w-3 rounded-full border-2 border-white bg-indigo-500" aria-hidden="true" />
          <div className="flex flex-wrap items-center gap-2">
            <PurchaseOrderStatusBadge status={e.to_status} />
            <span className="text-xs text-slate-500">{formatDateTime(e.occurred_at)}</span>
          </div>
          <p className="mt-1 text-sm text-slate-700">
            {e.from_status ? 'Status changed' : 'Created'} by {e.user?.name ?? <span className="italic">the simulation</span>}
          </p>
          {e.note && <p className="text-sm text-slate-500">{e.note}</p>}
        </li>
      ))}
    </ol>
  )
}

export default function PurchaseOrderDetailPage() {
  const { id } = useParams()
  const { can } = useAuth()
  const isOwner = can(OWNER_ONLY)
  const query = usePurchaseOrder(id)
  const [action, setAction] = useState(null)

  if (query.isPending) return <LoadingState />
  if (query.isError) {
    if (errorCode(query.error) === 'not_found') return <NotFoundPage />
    return <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
  }
  const po = query.data
  const allowed = po.allowed_actions
  const awaitingOwner = allowed.includes('approve') && !isOwner

  return (
    <>
      <div className="mb-2 text-sm">
        <Link to="/purchase-orders" className="text-slate-500 hover:text-slate-800">
          ← Purchase orders
        </Link>
      </div>
      <PageHeader
        title={
          <span className="flex items-center gap-3">
            <span className="font-mono">{po.number}</span> <PurchaseOrderStatusBadge status={po.status} />
          </span>
        }
        subtitle={`${po.supplier.name} · ${formatNumber(po.total_units)} units · costs in ${currencyCode()}`}
        actions={
          <>
            {allowed.includes('edit') && (
              <Link to={`/purchase-orders/${po.id}/edit`} className="btn btn-secondary">
                Edit
              </Link>
            )}
            {Object.entries(ACTIONS)
              .filter(([key, spec]) => allowed.includes(key) && (!spec.ownerOnly || isOwner))
              .map(([key, spec]) => (
                <button key={key} type="button" className={`btn ${spec.button}`} onClick={() => setAction(key)}>
                  {spec.label}
                </button>
              ))}
          </>
        }
      />

      {awaitingOwner && (
        <div className="mb-4 rounded-md border border-indigo-200 bg-indigo-50 px-4 py-3 text-sm text-indigo-800">Waiting for an owner to approve this order.</div>
      )}
      {po.status === 'ORDERED' && (
        <div className="mb-4 rounded-md border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-800">
          Expected on <strong>{formatDate(po.expected_arrival)}</strong> ({po.lead_time_days} day lead time, synthetic). The simulation clock receives it
          when it reaches that day.
        </div>
      )}

      <div className="mb-6 grid gap-6 lg:grid-cols-3">
        <div className="card p-4 lg:col-span-2">
          <dl className="grid gap-4 sm:grid-cols-3">
            <Detail label="Supplier">
              <span className="inline-flex items-center gap-1.5">
                {po.supplier.name} {po.supplier.is_synthetic && <SyntheticBadge what="This supplier" />}
              </span>
            </Detail>
            <Detail label="Supplier lead time">
              {po.supplier.avg_lead_time_days} ± {po.supplier.lead_time_std_days} days
            </Detail>
            <Detail label="Total cost">
              <Money value={po.total_cost} currency={po.currency} />
            </Detail>
            <Detail label="Created by">{po.creator?.name ?? '—'}</Detail>
            <Detail label="Approved by">{po.approver ? `${po.approver.name}, ${formatDate(po.approved_at)}` : '—'}</Detail>
            <Detail label="Ordered">{formatDate(po.ordered_at)}</Detail>
            <Detail label="Expected arrival">{formatDate(po.expected_arrival)}</Detail>
            <Detail label="Delivered">{formatDate(po.delivered_at)}</Detail>
            {po.cancelled_at && <Detail label="Cancelled">{formatDate(po.cancelled_at)}</Detail>}
          </dl>
          {po.notes && (
            <div className="mt-4 border-t border-slate-100 pt-3">
              <div className="text-xs font-medium uppercase tracking-wide text-slate-500">Notes</div>
              <p className="mt-1 whitespace-pre-line text-sm text-slate-700">{po.notes}</p>
            </div>
          )}
        </div>

        <div className="card p-4">
          <h2 className="mb-3 font-semibold text-slate-900">Status timeline</h2>
          <p className="mb-3 text-xs text-slate-500">Dates come from the simulation clock.</p>
          <Timeline events={po.events} />
        </div>
      </div>

      <div className="card overflow-hidden">
        <div className="border-b border-slate-200 px-4 py-3">
          <h2 className="font-semibold text-slate-900">Items</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200">
            <thead className="bg-slate-50">
              <tr>
                <th className="th">Product</th>
                <th className="th text-right">In stock</th>
                <th className="th text-right">Quantity</th>
                <th className="th text-right">Unit cost</th>
                <th className="th text-right">Line total</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {po.items.map((it) => (
                <tr key={it.id}>
                  <td className="td">
                    <Link to={`/products/${it.product.id}`} className="hover:text-indigo-600">
                      <span className="mr-2 font-mono text-xs text-slate-500">{it.product.sku}</span>
                      {it.product.name}
                    </Link>
                  </td>
                  <td className="td text-right tabular-nums">{formatNumber(it.product.current_stock)}</td>
                  <td className="td text-right tabular-nums">{formatNumber(it.quantity)}</td>
                  <td className="td text-right">
                    <span className="inline-flex items-center gap-1.5">
                      {it.product.is_synthetic_cost && <SyntheticBadge what="This cost" />}
                      <Money value={it.unit_cost} currency={po.currency} />
                    </span>
                  </td>
                  <td className="td text-right font-medium">
                    <Money value={it.line_total} currency={po.currency} />
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot className="bg-slate-50">
              <tr>
                <td className="td font-medium" colSpan={2}>
                  Total
                </td>
                <td className="td text-right font-medium tabular-nums">{formatNumber(po.total_units)}</td>
                <td className="td" />
                <td className="td text-right font-semibold">
                  <Money value={po.total_cost} currency={po.currency} />
                </td>
              </tr>
            </tfoot>
          </table>
        </div>
      </div>

      {action && <ActionDialog po={po} action={action} onClose={() => setAction(null)} />}
    </>
  )
}
