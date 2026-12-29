import { formatMoney } from '../lib/format'

/** A money value with its currency (the business currency unless the API names another). */
export default function Money({ value, currency, className = '' }) {
  return <span className={`tabular-nums ${className}`}>{formatMoney(value, currency)}</span>
}
