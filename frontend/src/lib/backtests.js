import { SERIES } from './charts'

/** The three strategies, in their fixed order and colours (never re-ordered by rank). */
export const STRATEGIES = [
  {
    key: 'FIXED_THRESHOLD',
    label: 'Fixed threshold',
    short: 'Fixed',
    color: SERIES[0],
    how: 'Orders a fixed quantity Q whenever stock + on order falls to a threshold s. s and Q are set in days of average demand before the period and never change.',
  },
  {
    key: 'MA_ORDER_UP_TO',
    label: 'Moving-average order-up-to',
    short: 'Moving avg',
    color: SERIES[1],
    how: 'Every review period, orders up to a target: the 28-open-day moving average over the protection period plus safety stock (the Phase 5 formula).',
  },
  {
    key: 'ML_ORDER_UP_TO',
    label: 'ML order-up-to',
    short: 'ML',
    color: SERIES[2],
    how: 'The same order-up-to formula, using the forecasting model’s p50 and its daily error spread. The model is retrained as the replay moves forward, on data up to each day only.',
  },
]
export const STRATEGY = Object.fromEntries(STRATEGIES.map((s) => [s.key, s]))

/** "s 14 days, Q 84 days" or "service level 99.9%". */
export function settingLabel(params) {
  if (!params) return '—'
  if (params.service_level != null) return `service level ${(params.service_level * 100).toFixed(1).replace(/\.0$/, '')}%`
  return `s ${params.s_days} days, Q ${params.q_days} days`
}

export function retrainLabel(days) {
  return days === 7 ? 'weekly' : days === 28 ? 'every 4 weeks' : `every ${days} days`
}
