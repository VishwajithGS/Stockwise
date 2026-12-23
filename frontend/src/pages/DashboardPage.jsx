import { Link } from 'react-router'

import ChartCard from '../components/charts/ChartCard'
import RankedBars from '../components/charts/RankedBars'
import StatusBar from '../components/charts/StatusBar'
import TrendChart from '../components/charts/TrendChart'
import StatTile from '../components/StatTile'
import { EmptyState, ErrorAlert, LoadingState, PageHeader, SyntheticBadge } from '../components/ui'
import { useFinancialAnalytics, useInventoryHealth, useSalesAnalytics } from '../hooks/useAnalytics'
import { shiftDate } from '../hooks/useAnalyticsFilters'
import { useAuth } from '../hooks/useAuth'
import { useClock } from '../hooks/useClock'
import { errorMessage } from '../lib/api'
import { formatCompactMoney } from '../lib/charts'
import { formatDate, formatMoney, formatNumber, formatPercent } from '../lib/format'
import { MANAGERS } from '../lib/roles'

function Loading({ query, children }) {
  if (query.isError) return <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
  if (query.isPending) return <LoadingState />
  return children(query.data)
}

const dayLabel = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })

export default function DashboardPage() {
  const { user, can } = useAuth()
  const isManager = can(MANAGERS)
  const { data: clock } = useClock()
  const today = clock?.today
  const ready = !!today

  const last28 = { date_from: today ? shiftDate(today, -27) : '', date_to: today }
  const sales28 = useSalesAnalytics(last28, { enabled: ready })
  const sales90 = useSalesAnalytics({ date_from: today ? shiftDate(today, -89) : '', date_to: today }, { enabled: ready })
  const financial = useFinancialAnalytics(last28, { enabled: ready && isManager })
  const health = useInventoryHealth({ page_size: 1 }, { enabled: ready && isManager })

  const low = health.data?.summary.find((s) => s.status === 'LOW')

  return (
    <>
      <PageHeader
        title={`Welcome, ${user.name.split(' ')[0]}`}
        subtitle={today ? `Simulated today is ${formatDate(today)}. Figures cover the last 28 days unless stated; amounts in GBP.` : 'Loading…'}
      />

      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile
          label="Revenue (28 days)"
          value={sales28.data ? formatMoney(sales28.data.totals.revenue) : '…'}
          growth={sales28.data ? sales28.data.growth.revenue : undefined}
          growthLabel="vs the 28 days before"
          to={isManager ? '/analytics/sales?range=28' : '/sales'}
        />
        {isManager ? (
          <>
            <StatTile
              label="Gross profit (28 days)"
              value={financial.data ? formatMoney(financial.data.gross_profit) : '…'}
              badge={<SyntheticBadge what="Gross profit (from synthetic costs)" />}
              hint={financial.data ? `${formatPercent(financial.data.gross_margin)} margin` : null}
              to="/analytics/financial?range=28"
            />
            <StatTile
              label="Inventory value at cost"
              value={financial.data ? formatMoney(financial.data.inventory_value) : '…'}
              badge={<SyntheticBadge what="Inventory value (synthetic costs)" />}
              hint={financial.data ? `Estimated lost revenue (28 days): ${formatMoney(financial.data.lost_revenue)}` : null}
              to="/analytics/financial?range=28"
            />
            <StatTile
              label="Products at risk"
              value={health.data ? formatNumber(low?.products ?? 0) : '…'}
              hint="Out of stock, or will run out before a new order can arrive"
              to="/analytics/health?status=LOW&sort=days_of_cover"
            />
          </>
        ) : (
          <>
            <StatTile label="Units sold (28 days)" value={sales28.data ? formatNumber(sales28.data.totals.units) : '…'} growth={sales28.data?.growth.units} growthLabel="vs the 28 days before" />
            <StatTile label="Invoices (28 days)" value={sales28.data ? formatNumber(sales28.data.totals.invoices) : '…'} growth={sales28.data?.growth.invoices} growthLabel="vs the 28 days before" />
            <StatTile label="Revenue per open day" value={sales28.data ? formatMoney(sales28.data.totals.avg_revenue_per_open_day) : '…'} hint="Closed days are left out" />
          </>
        )}
      </div>

      <div className="mb-6 grid gap-6 lg:grid-cols-3">
        <ChartCard className="lg:col-span-2" title="Revenue, last 90 days" subtitle="Daily, in GBP. Gaps are days the shop was closed.">
          <Loading query={sales90}>
            {(d) =>
              d.totals.lines === 0 ? (
                <EmptyState title="No sales yet" />
              ) : (
                <TrendChart
                  data={d.series.map((p) => ({ x: p.period_start, value: p.open_days === 0 && p.units === 0 ? null : Number(p.revenue), raw: p }))}
                  label="Revenue"
                  formatX={dayLabel}
                  formatTooltipX={formatDate}
                  formatY={formatCompactMoney}
                  tooltipRows={(p) => [{ label: 'Units', value: formatNumber(p.raw.units) }]}
                  height={240}
                />
              )
            }
          </Loading>
        </ChartCard>
        {isManager ? (
          <ChartCard title="Inventory health" subtitle="Active products, as of today">
            <Loading query={health}>{(d) => <StatusBar summary={d.summary} linkTo={(s) => `/analytics/health?status=${s}`} />}</Loading>
          </ChartCard>
        ) : (
          <ChartCard title="Quick links">
            <ul className="space-y-2 text-sm">
              <li>
                <Link className="text-indigo-600 hover:underline" to="/sales">
                  Record or review sales
                </Link>
              </li>
              <li>
                <Link className="text-indigo-600 hover:underline" to="/products">
                  Check stock levels
                </Link>
              </li>
            </ul>
          </ChartCard>
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <ChartCard className="lg:col-span-2" title="Top products (28 days)" subtitle="By revenue">
          <Loading query={sales28}>
            {(d) =>
              d.top_products.length === 0 ? (
                <EmptyState title="No sales in the last 28 days" />
              ) : (
                <RankedBars
                  items={d.top_products.slice(0, 8).map((p) => ({ key: p.id, id: p.id, label: p.name, title: `${p.sku} · ${p.name}`, value: p.revenue, units: p.units }))}
                  format={(v) => formatMoney(v)}
                  detail={(i) => `${formatNumber(i.units)} units`}
                  linkTo={(i) => `/products/${i.id}`}
                />
              )
            }
          </Loading>
        </ChartCard>
        <ChartCard title="Recent alerts" subtitle="Coming in a later phase">
          <p className="text-sm text-slate-500">
            Low-stock and stockout-risk alerts will appear here.
            {isManager && (
              <>
                {' '}
                Until then, see{' '}
                <Link className="text-indigo-600 hover:underline" to="/analytics/health?status=LOW">
                  products at risk
                </Link>
                .
              </>
            )}
          </p>
        </ChartCard>
      </div>
    </>
  )
}
