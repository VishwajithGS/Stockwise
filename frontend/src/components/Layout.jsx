import { NavLink, Outlet } from 'react-router'

import { useAuth } from '../hooks/useAuth'
import { useBusinessCurrency, useClock, useRefreshWhenClockJobEnds } from '../hooks/useClock'
import { NAV_ITEMS } from '../lib/nav'
import { ROLE_LABELS } from '../lib/roles'
import AlertBell from './AlertBell'
import ClockWidget from './ClockWidget'

function Sidebar() {
  const { can } = useAuth()
  const { data: clock } = useClock()
  const items = NAV_ITEMS.filter((item) => can(item.roles) && (!item.liveOnly || clock?.mode === 'LIVE'))

  return (
    <aside className="flex w-60 shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="flex h-14 items-center gap-2 border-b border-slate-200 px-5">
        <img src="/favicon.svg" alt="" className="h-7 w-7" />
        <span className="text-lg font-semibold text-slate-900">StockWise</span>
      </div>
      <nav className="flex-1 overflow-y-auto px-3 py-4">
        <ul className="space-y-0.5">
          {items.map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `flex items-center justify-between rounded-md px-3 py-2 text-sm font-medium ${
                    isActive ? 'bg-indigo-50 text-indigo-700' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`
                }
              >
                {item.label}
                {!item.built && <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Soon</span>}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </aside>
  )
}

function Topbar() {
  const { user, logout } = useAuth()
  useBusinessCurrency()
  useRefreshWhenClockJobEnds()

  return (
    <header className="flex h-14 items-center justify-between gap-4 border-b border-slate-200 bg-white px-6">
      <ClockWidget />
      <div className="flex shrink-0 items-center gap-4">
        <AlertBell />
        <div className="text-right leading-tight">
          <div className="text-sm font-medium text-slate-900">{user?.name}</div>
          <div className="text-xs text-slate-500">{ROLE_LABELS[user?.role]}</div>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={logout}>
          Log out
        </button>
      </div>
    </header>
  )
}

export default function Layout() {
  return (
    <div className="flex h-screen">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <main className="flex-1 overflow-y-auto px-6 py-6">
          <div className="mx-auto max-w-7xl">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}
