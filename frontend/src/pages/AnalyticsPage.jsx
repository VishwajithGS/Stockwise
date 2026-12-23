import { useState } from 'react'
import { Link, NavLink, useParams, useSearchParams } from 'react-router'

import AnalyticsFilters from '../components/AnalyticsFilters'
import CleaningReport from '../components/CleaningReport'
import Modal from '../components/Modal'
import { PageHeader } from '../components/ui'
import { useAnalyticsFilters } from '../hooks/useAnalyticsFilters'
import { useAuth } from '../hooks/useAuth'
import { OWNER_ONLY } from '../lib/roles'
import BasketTab from './analytics/BasketTab'
import FinancialTab from './analytics/FinancialTab'
import HealthTab from './analytics/HealthTab'
import SalesTab from './analytics/SalesTab'
import SeasonalityTab from './analytics/SeasonalityTab'
import NotFoundPage from './NotFoundPage'

const TABS = [
  { key: 'sales', label: 'Sales', component: SalesTab, dates: true },
  { key: 'financial', label: 'Financial', component: FinancialTab, dates: true },
  { key: 'health', label: 'Inventory health', component: HealthTab, dates: false, note: 'Health is measured as of simulated today.' },
  { key: 'seasonality', label: 'Seasonality', component: SeasonalityTab, dates: false, note: 'Seasonality covers all sales history up to today.' },
  { key: 'basket', label: 'Market basket', component: BasketTab, filters: false },
]
// Filters shared by every tab; tab-specific parameters are dropped when switching.
const SHARED = ['range', 'from', 'to', 'category_id', 'product_id']

export default function AnalyticsPage() {
  const { tab = 'sales' } = useParams()
  const [params] = useSearchParams()
  const { can } = useAuth()
  const [reportOpen, setReportOpen] = useState(false)
  const filters = useAnalyticsFilters()

  const current = TABS.find((t) => t.key === tab)
  if (!current) return <NotFoundPage />
  const Tab = current.component
  const shared = new URLSearchParams([...params].filter(([k]) => SHARED.includes(k))).toString()

  return (
    <>
      <PageHeader
        title="Analytics"
        subtitle="Up to simulated today. Sales are what the business sold; they stand in for demand, which stockouts hide."
        actions={
          can(OWNER_ONLY) ? (
            <Link to="/settings#cleaning-report" className="btn btn-secondary">
              Data cleaning report
            </Link>
          ) : (
            <button type="button" className="btn btn-secondary" onClick={() => setReportOpen(true)}>
              Data cleaning report
            </button>
          )
        }
      />
      <nav className="mb-4 flex gap-1 overflow-x-auto border-b border-slate-200" aria-label="Analytics sections">
        {TABS.map((t) => (
          <NavLink
            key={t.key}
            to={`/analytics/${t.key}${shared ? `?${shared}` : ''}`}
            className={() =>
              `-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${
                t.key === tab ? 'border-indigo-600 text-indigo-700' : 'border-transparent text-slate-500 hover:text-slate-800'
              }`
            }
          >
            {t.label}
          </NavLink>
        ))}
      </nav>
      {current.filters !== false && <AnalyticsFilters filters={filters} showDates={current.dates} note={current.note} />}
      <Tab key={tab} filters={filters} />
      <Modal open={reportOpen} title="Data cleaning report" onClose={() => setReportOpen(false)} size="xl">
        <CleaningReport />
      </Modal>
    </>
  )
}
