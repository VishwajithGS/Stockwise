import { NavLink, Outlet } from 'react-router'

import { useAuth } from '../hooks/useAuth'
import { useClock } from '../hooks/useClock'
import { formatDate } from '../lib/format'
import { NAV_ITEMS } from '../lib/nav'
import { ROLE_LABELS } from '../lib/roles'

function Sidebar() {
  const { can } = useAuth()
  const items = NAV_ITEMS.filter((item) => can(item.roles))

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
  const { data: clock } = useClock()

  return (
    <header className="flex h-14 items-center justify-between border-b border-slate-200 bg-white px-6">
      <div
        className="flex items-center gap-2 rounded-full bg-amber-50 px-3 py-1 text-xs font-medium text-amber-800 ring-1 ring-amber-200"
        title="The app treats this historical date as today and replays real sales from it."
      >
        <span aria-hidden="true">◷</span>
        Simulated today: {clock ? formatDate(clock.today) : '…'}
      </div>
      <div className="flex items-center gap-4">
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
