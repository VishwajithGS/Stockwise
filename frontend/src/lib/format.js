const moneyFormatters = {}

/** Format a money value (number or decimal string from the API) in its currency, default GBP. */
export function formatMoney(value, currency = 'GBP') {
  if (value === null || value === undefined || value === '') return '—'
  moneyFormatters[currency] ??= new Intl.NumberFormat('en-GB', { style: 'currency', currency })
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
