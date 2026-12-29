import { Link, useSearchParams } from 'react-router'

import Pagination from '../components/Pagination'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useAlerts, useMarkAlertRead, useMarkAllAlertsRead } from '../hooks/useDecisions'
import { errorMessage } from '../lib/api'
import { ALERT_TYPES, SEVERITY } from '../lib/decisions'
import { formatDate } from '../lib/format'
import { MANAGERS } from '../lib/roles'

const PAGE_SIZE = 25

/** Where an alert leads: the product, the supplier's reorder list, or the purchase order. */
function alertLink(a) {
  if (a.type === 'REORDER_NOW' && a.supplier) return { to: `/recommendations/reorder?supplier_id=${a.supplier.id}`, label: 'See reorders' }
  if (a.type === 'OVERDUE_DELIVERY' && a.purchase_order_id) return { to: `/purchase-orders/${a.purchase_order_id}`, label: 'Open order' }
  if (a.type === 'DEAD_STOCK' && a.product) return { to: '/recommendations/dead-stock', label: 'See dead stock' }
  if (a.product) return { to: `/products/${a.product.id}`, label: 'Open product' }
  return null
}

export function AlertRow({ alert, canFollow = true, compact = false }) {
  const read = useMarkAlertRead()
  const sev = SEVERITY[alert.severity]
  const link = canFollow ? alertLink(alert) : alert.product ? { to: `/products/${alert.product.id}`, label: 'Open product' } : null
  return (
    <li className={`flex flex-wrap items-start justify-between gap-3 px-4 py-3 ${alert.is_read ? '' : 'bg-indigo-50/40'}`}>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={sev.tone}>{sev.label}</Badge>
          <span className="text-xs font-medium uppercase tracking-wide text-slate-500">{ALERT_TYPES[alert.type]}</span>
          {!alert.is_read && <span className="h-2 w-2 rounded-full bg-indigo-600" aria-label="Unread" />}
        </div>
        <p className="mt-1 text-sm text-slate-800">{alert.message}</p>
        {!compact && (
          <p className="mt-0.5 text-xs text-slate-500">
            Since {formatDate(alert.created_for_date)}
            {alert.resolved_on ? ` · resolved ${formatDate(alert.resolved_on)}` : alert.last_seen_on !== alert.created_for_date ? ` · still true on ${formatDate(alert.last_seen_on)}` : ''}
          </p>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-1">
        {link && (
          <Link className="btn btn-ghost btn-sm" to={link.to} onClick={() => !alert.is_read && read.mutate(alert.id)}>
            {link.label}
          </Link>
        )}
        {!alert.is_read && !alert.resolved_on && (
          <button type="button" className="btn btn-ghost btn-sm text-slate-500" disabled={read.isPending} onClick={() => read.mutate(alert.id)}>
            Mark read
          </button>
        )}
      </div>
    </li>
  )
}

export default function AlertsPage() {
  const { can } = useAuth()
  const isManager = can(MANAGERS)
  const [params, setParams] = useSearchParams()
  const filters = {
    active: params.get('active') !== 'false',
    type: params.get('type') || '',
    unread: params.get('unread') || '',
    page: Number(params.get('page')) || 1,
  }
  const update = (changes, { resetPage = true } = {}) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v === '' || v === null ? next.delete(k) : next.set(k, String(v))))
    if (resetPage) next.delete('page')
    setParams(next, { replace: true })
  }
  const query = useAlerts({ ...filters, page_size: PAGE_SIZE })
  const readAll = useMarkAllAlertsRead()
  const data = query.data

  return (
    <>
      <PageHeader
        title="Alerts"
        subtitle={
          isManager
            ? 'Stockout risk, reorders due, dead stock and late deliveries, as of the simulated today. Read state is shared by the team.'
            : 'Products likely to run out soon, as of the simulated today.'
        }
        actions={
          <button type="button" className="btn btn-secondary" disabled={!data?.unread || readAll.isPending} onClick={() => readAll.mutate()}>
            Mark all read
          </button>
        }
      />

      <div className="card mb-4 grid gap-3 p-4 sm:grid-cols-3">
        <select className="input" value={filters.active ? 'true' : 'false'} onChange={(e) => update({ active: e.target.value === 'true' ? '' : 'false' })} aria-label="Active or resolved">
          <option value="true">Active</option>
          <option value="false">Resolved</option>
        </select>
        {isManager && (
          <select className="input" value={filters.type} onChange={(e) => update({ type: e.target.value })} aria-label="Type">
            <option value="">All types</option>
            {Object.entries(ALERT_TYPES).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        )}
        <select className="input" value={filters.unread} onChange={(e) => update({ unread: e.target.value })} aria-label="Read state">
          <option value="">Read and unread</option>
          <option value="true">Unread only</option>
          <option value="false">Read only</option>
        </select>
      </div>

      {readAll.isError && <div className="mb-4"><ErrorAlert>{errorMessage(readAll.error)}</ErrorAlert></div>}

      <div className="card overflow-hidden">
        {query.isLoading ? (
          <LoadingState />
        ) : query.isError ? (
          <div className="p-4"><ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert></div>
        ) : !data.items.length ? (
          <EmptyState title="No alerts">{filters.active ? 'Nothing needs attention right now.' : 'No resolved alerts yet.'}</EmptyState>
        ) : (
          <ul className="divide-y divide-slate-100">
            {data.items.map((a) => (
              <AlertRow key={a.id} alert={a} canFollow={isManager} />
            ))}
          </ul>
        )}
        {data && data.total > 0 && (
          <Pagination page={filters.page} pageSize={PAGE_SIZE} total={data.total} onPageChange={(page) => update({ page }, { resetPage: false })} />
        )}
      </div>
      <p className="mt-3 text-xs text-slate-500">
        Alerts are recomputed after every clock advance: they resolve on their own when the condition clears. Stockout chances are estimates from forecasts of demand, and
        sales in the source data understate demand where the shop ran out.
      </p>
    </>
  )
}
