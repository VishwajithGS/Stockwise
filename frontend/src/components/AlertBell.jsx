import { Link } from 'react-router'

import { useUnreadAlerts } from '../hooks/useDecisions'

/** Top bar bell with the number of unread active alerts (shared by the team). */
export default function AlertBell() {
  const { data } = useUnreadAlerts()
  const unread = data?.unread ?? 0
  const label = unread ? `${unread} unread alert${unread === 1 ? '' : 's'}` : 'Alerts: none unread'
  return (
    <Link
      to="/alerts"
      className="relative inline-flex h-9 w-9 items-center justify-center rounded-full text-slate-600 hover:bg-slate-100 hover:text-slate-900"
      aria-label={label}
      title={label}
    >
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" className="h-5 w-5" aria-hidden="true">
        <path strokeLinecap="round" strokeLinejoin="round" d="M14.857 17.082a23.848 23.848 0 0 0 5.454-1.31A8.967 8.967 0 0 1 18 9.75V9A6 6 0 0 0 6 9v.75a8.967 8.967 0 0 1-2.312 6.022c1.733.64 3.56 1.085 5.455 1.31m5.714 0a24.255 24.255 0 0 1-5.714 0m5.714 0a3 3 0 1 1-5.714 0" />
      </svg>
      {unread > 0 && (
        <span className="absolute -right-0.5 -top-0.5 min-w-[1.1rem] rounded-full bg-red-600 px-1 text-center text-[10px] font-semibold leading-[1.1rem] text-white">
          {unread > 99 ? '99+' : unread}
        </span>
      )}
    </Link>
  )
}
