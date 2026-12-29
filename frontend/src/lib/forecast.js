/** Labels and formatting for the forecasting pages (Phase 4). */

export const MODEL_LABELS = {
  lightgbm: 'LightGBM (global)',
  moving_average: '28-day moving average',
  seasonal_naive: 'Seasonal naive (same weekday)',
  sba: 'Croston / SBA',
  stockwise: 'StockWise (selected per group)',
}

export const MODEL_ORDER = ['stockwise', 'lightgbm', 'moving_average', 'seasonal_naive', 'sba']

export const GROUP_LABELS = {
  fast: 'Fast movers',
  slow: 'Slow movers',
  intermittent: 'Intermittent',
  new: 'New (short history)',
  all: 'All products',
}

export const GROUP_HINTS = {
  fast: 'At least 40 units per open day on average (last 180 open days).',
  slow: 'Regular demand below 40 units per open day.',
  intermittent: 'No demand on at least 30% of open days (last 180 open days).',
  new: 'Fewer than 56 open days of history.',
}

export const GROUP_ORDER = ['fast', 'slow', 'intermittent', 'new']

export const HORIZONS = [7, 14, 30]

export const LEADS = [
  { value: '1-7', label: '1–7 days ahead' },
  { value: '8-14', label: '8–14 days ahead' },
  { value: '15-30', label: '15–30 days ahead' },
  { value: 'all', label: 'All leads (1–30)' },
]

export const modelLabel = (m) => MODEL_LABELS[m] ?? m ?? '—'
export const groupLabel = (g) => GROUP_LABELS[g] ?? g ?? '—'

/** Units with at most one decimal (null -> em dash). */
export function formatUnits(v) {
  if (v === null || v === undefined) return '—'
  return new Intl.NumberFormat('en-GB', { maximumFractionDigits: 1 }).format(v)
}

/** WAPE as a percentage of actual demand. */
export function formatWape(v) {
  if (v === null || v === undefined) return '—'
  return `${(v * 100).toFixed(1)}%`
}

/** Signed bias: + means over-forecast. */
export function formatBias(v) {
  if (v === null || v === undefined) return '—'
  const pct = (v * 100).toFixed(1)
  return `${v > 0 ? '+' : ''}${pct}%`
}
