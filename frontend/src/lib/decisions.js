/** Labels and tones for recommendations, stockout risk, dead stock and alerts. */

export const REC_TABS = [
  { key: 'reorder', type: 'REORDER', label: 'Reorder' },
  { key: 'stockout', type: 'STOCKOUT_RISK', label: 'Stockout risk' },
  { key: 'dead-stock', type: 'DEAD_STOCK', label: 'Dead stock' },
]

/** Risk levels use the reserved status colours, always with a text label. */
export const RISK = {
  HIGH: { label: 'High', tone: 'red', hint: '50% or more chance of running out before a new order can arrive.' },
  MEDIUM: { label: 'Medium', tone: 'amber', hint: '20–50% chance of running out before a new order can arrive.' },
  LOW: { label: 'Low', tone: 'green', hint: 'Under 20% chance of running out before a new order can arrive.' },
}

export const DEAD_ACTIONS = {
  BUNDLE: { label: 'Bundle', tone: 'indigo', hint: 'No demand for 90 open days; often bought with a fast seller.' },
  DISCOUNT: { label: 'Discount', tone: 'amber', hint: 'No demand for 90 open days and nothing to bundle it with.' },
  STOP_REORDERING: { label: 'Stop reordering', tone: 'slate', hint: 'Still selling, but more than 90 open days of cover.' },
}

export const ALERT_TYPES = {
  STOCKOUT_RISK: 'Stockout risk',
  REORDER_NOW: 'Reorder now',
  DEAD_STOCK: 'Dead stock',
  OVERDUE_DELIVERY: 'Overdue delivery',
}

export const SEVERITY = {
  CRITICAL: { label: 'Critical', tone: 'red' },
  WARNING: { label: 'Warning', tone: 'amber' },
  INFO: { label: 'Info', tone: 'blue' },
}

export const SORTS = [
  { value: 'urgency', label: 'Most urgent' },
  { value: 'value', label: 'Highest value' },
  { value: 'quantity', label: 'Largest order' },
  { value: 'name', label: 'Product name' },
]

export function formatProbability(p) {
  if (p === null || p === undefined) return '—'
  if (p > 0 && p < 0.005) return '<1%'
  return `${Math.round(p * 100)}%`
}

export function demandSourceLabel(source) {
  return source === 'forecast' ? 'Forecast' : 'Moving average'
}

export function formatUnits(v, digits = 0) {
  if (v === null || v === undefined) return '—'
  return Number(v).toLocaleString('en-GB', { maximumFractionDigits: digits, minimumFractionDigits: 0 })
}
