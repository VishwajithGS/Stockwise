import { formatMoney } from '../lib/format'

/** A money value with its currency (GBP for this dataset). */
export default function Money({ value, currency = 'GBP', className = '' }) {
  return <span className={`tabular-nums ${className}`}>{formatMoney(value, currency)}</span>
}
