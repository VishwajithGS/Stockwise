import { ALL_ROLES, MANAGERS, OWNER_ONLY } from './roles'

/**
 * Sidebar items and who can see them. `built: false` pages show a placeholder
 * until their phase is implemented. Routes use the same role lists. `liveOnly`
 * items are shown only in live mode (their page explains itself in simulation).
 */
export const NAV_ITEMS = [
  { to: '/', label: 'Dashboard', roles: ALL_ROLES, built: true, end: true },
  { to: '/onboarding', label: 'Onboarding', roles: MANAGERS, built: true, liveOnly: true },
  { to: '/products', label: 'Products', roles: ALL_ROLES, built: true },
  { to: '/sales', label: 'Sales', roles: ALL_ROLES, built: true },
  { to: '/suppliers', label: 'Suppliers', roles: MANAGERS, built: true },
  { to: '/purchase-orders', label: 'Purchase Orders', roles: MANAGERS, built: true },
  { to: '/analytics', label: 'Analytics', roles: MANAGERS, built: true },
  { to: '/forecasts', label: 'Forecasts', roles: MANAGERS, built: true },
  { to: '/model-performance', label: 'Model Performance', roles: MANAGERS, built: true },
  { to: '/recommendations', label: 'Recommendations', roles: MANAGERS, built: true },
  { to: '/what-if', label: 'What-If', roles: MANAGERS, built: true },
  { to: '/backtesting', label: 'Backtesting', roles: MANAGERS, built: true, blurb: 'Compare reorder strategies on historical data.' },
  { to: '/alerts', label: 'Alerts', roles: ALL_ROLES, built: true },
  { to: '/settings', label: 'Settings', roles: OWNER_ONLY, built: true },
  { to: '/users', label: 'Users', roles: OWNER_ONLY, built: true },
]
