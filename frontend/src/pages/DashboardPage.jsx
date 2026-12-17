import { Link } from 'react-router'

import { PageHeader } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useClock } from '../hooks/useClock'
import { useProducts } from '../hooks/useProducts'
import { formatDate, formatNumber } from '../lib/format'
import { MANAGERS } from '../lib/roles'

function StatCard({ label, value, hint, to }) {
  const body = (
    <div className="card p-5 transition-colors hover:border-indigo-200">
      <div className="text-sm text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  )
  return to ? <Link to={to}>{body}</Link> : body
}

export default function DashboardPage() {
  const { user, can } = useAuth()
  const { data: clock } = useClock()
  const active = useProducts({ status: 'active', page_size: 1 })
  const inactive = useProducts({ status: 'inactive', page_size: 1 })

  return (
    <>
      <PageHeader title={`Welcome, ${user.name.split(' ')[0]}`} subtitle="An overview of your inventory." />
      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard
          label="Simulated today"
          value={clock ? formatDate(clock.today) : '…'}
          hint="All business dates come from the simulation clock."
        />
        <StatCard label="Active products" value={active.data ? formatNumber(active.data.total) : '…'} to="/products" />
        <StatCard
          label="Inactive products"
          value={inactive.data ? formatNumber(inactive.data.total) : '…'}
          to="/products?status=inactive"
        />
      </div>
      <div className="card mt-6 p-5 text-sm text-slate-600">
        <h2 className="mb-1 font-semibold text-slate-900">Coming next</h2>
        Sales replay, forecasts, reorder recommendations and alerts will appear here in later phases.
        {can(MANAGERS) && (
          <>
            {' '}
            For now you can <Link className="font-medium text-indigo-600 hover:underline" to="/products/new">add products</Link> and{' '}
            <Link className="font-medium text-indigo-600 hover:underline" to="/suppliers">manage suppliers</Link>.
          </>
        )}
      </div>
    </>
  )
}
