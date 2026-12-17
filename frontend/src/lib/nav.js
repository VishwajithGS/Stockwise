import { ALL_ROLES, MANAGERS, OWNER_ONLY } from './roles'

/**
 * Sidebar items and who can see them. `built: false` pages show a placeholder
 * until their phase is implemented. Routes use the same role lists.
 */
export const NAV_ITEMS = [
  { to: '/', label: 'Dashboard', roles: ALL_ROLES, built: true, end: true },
  { to: '/products', label: 'Products', roles: ALL_ROLES, built: true },
  { to: '/sales', label: 'Sales', roles: ALL_ROLES, built: false, blurb: 'Record and review sales, replayed from the Online Retail II dataset.' },
  { to: '/suppliers', label: 'Suppliers', roles: MANAGERS, built: true },
  { to: '/purchase-orders', label: 'Purchase Orders', roles: MANAGERS, built: false, blurb: 'Create, send and receive purchase orders from suppliers.' },
  { to: '/analytics', label: 'Analytics', roles: MANAGERS, built: false, blurb: 'Sales trends, dead stock and market basket bundle suggestions.' },
  { to: '/forecasts', label: 'Forecasts', roles: MANAGERS, built: false, blurb: 'Demand forecasts with uncertainty ranges, compared against baselines.' },
  { to: '/recommendations', label: 'Recommendations', roles: MANAGERS, built: false, blurb: 'Reorder suggestions from the order-up-to policy, and stockout risk.' },
  { to: '/what-if', label: 'What-If', roles: MANAGERS, built: false, blurb: 'Monte Carlo and newsvendor simulations for ordering decisions.' },
  { to: '/backtesting', label: 'Backtesting', roles: MANAGERS, built: false, blurb: 'Compare reorder strategies on historical data.' },
  { to: '/alerts', label: 'Alerts', roles: ALL_ROLES, built: false, blurb: 'Low stock, stockout risk and other alerts.' },
  { to: '/settings', label: 'Settings', roles: OWNER_ONLY, built: false, blurb: 'Simulation clock, holding cost rate and other settings.' },
  { to: '/users', label: 'Users', roles: OWNER_ONLY, built: true },
]
