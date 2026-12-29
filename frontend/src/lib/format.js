const moneyFormatters = {}

// The business currency: GBP for the simulation dataset, the business's own in live
// mode. Set from the clock by useBusinessCurrency() (in the layout).
let defaultCurrency = 'GBP'

export function setDefaultCurrency(code) {
  if (code) defaultCurrency = code
}

/** The currency money values are in right now (e.g. for "amounts in INR" labels). */
export function currencyCode() {
  return defaultCurrency
}

/** The symbol of a currency (default the business's), e.g. "£" or "₹"; the code when it has none. */
export function currencySymbol(currency = defaultCurrency) {
  try {
    const part = new Intl.NumberFormat('en-GB', { style: 'currency', currency }).formatToParts(0).find((p) => p.type === 'currency')
    return part ? part.value : currency
  } catch {
    return currency
  }
}

/** Format a money value (number or decimal string from the API) in its currency, default the business's. */
export function formatMoney(value, currency = defaultCurrency) {
  if (value === null || value === undefined || value === '') return '—'
  // Indian digit grouping (₹1,20,000.00) for rupees, British otherwise.
  moneyFormatters[currency] ??= new Intl.NumberFormat(currency === 'INR' ? 'en-IN' : 'en-GB', { style: 'currency', currency })
  return moneyFormatters[currency].format(Number(value))
}

export function formatDate(value) {
  if (!value) return '—'
  // Plain dates ("2011-01-01") are shown as-is, without timezone shifting.
  const d = typeof value === 'string' && value.length === 10 ? new Date(`${value}T00:00:00`) : new Date(value)
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
}

export function formatDateTime(value) {
  if (!value) return '—'
  return new Date(value).toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function formatNumber(value) {
  if (value === null || value === undefined) return '—'
  return new Intl.NumberFormat('en-GB').format(value)
}

export function formatPercent(value) {
  if (value === null || value === undefined) return '—'
  return `${(value * 100).toFixed(1).replace(/\.0$/, '')}%`
}
