import { useSearchParams } from 'react-router'

import { useClock } from './useClock'

export const RANGES = [
  { value: '28', label: '28 days' },
  { value: '90', label: '90 days' },
  { value: '365', label: '1 year' },
  { value: 'all', label: 'All' },
  { value: 'custom', label: 'Custom' },
]

/** ISO date `days` days before/after an ISO date (UTC, no timezone drift). */
export function shiftDate(iso, days) {
  const d = new Date(`${iso}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}

/**
 * Analytics filters kept in the URL (range, from, to, category_id, product_id).
 * Preset ranges end at simulated today. `apiParams` is ready once the clock loads.
 */
export function useAnalyticsFilters(defaultRange = '90') {
  const [params, setParams] = useSearchParams()
  const { data: clock } = useClock()

  const range = params.get('range') || defaultRange
  const from = params.get('from') || ''
  const to = params.get('to') || ''
  const category_id = params.get('category_id') || ''
  const product_id = params.get('product_id') || ''

  let date_from = ''
  let date_to = ''
  if (clock) {
    if (range === 'custom') {
      date_from = from
      date_to = to
    } else if (range === 'all') {
      date_from = clock.data_first_day ?? ''
    } else {
      date_from = shiftDate(clock.today, -(Number(range) - 1))
    }
  }

  const update = (changes) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v === '' || v === null || v === undefined ? next.delete(k) : next.set(k, String(v))))
    next.delete('page')
    setParams(next, { replace: true })
  }

  return {
    range,
    from,
    to,
    category_id,
    product_id,
    update,
    ready: !!clock,
    today: clock?.today,
    apiParams: { date_from, date_to, category_id, product_id },
    filterParams: { category_id, product_id },
  }
}
