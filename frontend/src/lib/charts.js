/**
 * Chart colours and labels. Values come from the validated default data-viz
 * palette (categorical slots in fixed order, a one-hue blue sequential ramp and
 * a reserved status palette). The app is light-mode only, on white cards.
 */
import { currencySymbol } from './format'

// Categorical slots, in this order only (never cycled). Lines with all-pairs
// visibility use at most the first three.
export const SERIES = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']

// Sequential blue ramp, light -> dark (100 ... 700).
export const BLUE_RAMP = ['#cce3fd', '#b6d5f8', '#9dc8f7', '#84b9f3', '#6aabf1', '#519ced', '#338ced', '#257de0', '#2370cd', '#1b64be', '#1757ac', '#0f4a96', '#0e3d7e']

export const INK = { primary: '#191919', secondary: '#666666', grid: '#e7e7e7', axis: '#c2c2c2' }

/** Health status: reserved status colours, always shown with a text label. */
export const HEALTH = {
  LOW: { label: 'Low', color: '#dc3c3d', tone: 'red', hint: 'Out of stock, or runs out before a new order can arrive.' },
  OVERSTOCKED: { label: 'Overstocked', color: '#fbb315', tone: 'amber', hint: 'More than 90 open days of cover.' },
  DEAD: { label: 'Dead', color: '#9ca3af', tone: 'slate', hint: 'No demand in the last 90 open days.' },
  HEALTHY: { label: 'Healthy', color: '#0aac23', tone: 'green', hint: 'Enough stock, not too much.' },
}
export const HEALTH_ORDER = ['LOW', 'OVERSTOCKED', 'DEAD', 'HEALTHY']

export const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
export const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

/** Pick a ramp step for value in [0, max]; zero stays the lightest step. */
export function rampColor(value, max) {
  if (!max || value <= 0) return BLUE_RAMP[0]
  const i = Math.min(BLUE_RAMP.length - 1, Math.round((value / max) * (BLUE_RAMP.length - 1)))
  return BLUE_RAMP[i]
}

/** Text colour that stays readable on a ramp step. */
export function inkOn(color) {
  return BLUE_RAMP.indexOf(color) >= 6 ? '#ffffff' : INK.primary
}

const compact = new Intl.NumberFormat('en-GB', { notation: 'compact', maximumFractionDigits: 1 })
export const formatCompact = (v) => compact.format(Number(v) || 0)
export const formatCompactMoney = (v) => `${currencySymbol()}${compact.format(Number(v) || 0)}`

/** Signed percentage change, e.g. +12.5% (null -> em dash). */
export function formatGrowth(value) {
  if (value === null || value === undefined) return '—'
  const pct = (value * 100).toFixed(1).replace(/\.0$/, '')
  return `${value > 0 ? '+' : ''}${pct}%`
}
