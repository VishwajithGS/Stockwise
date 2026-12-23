import { useState } from 'react'

import { EmptyState, ErrorAlert, LoadingState, SyntheticBadge } from './ui'
import { useCleaningReport } from '../hooks/useSettings'
import { errorCode, errorMessage } from '../lib/api'
import { formatDate, formatDateTime, formatNumber } from '../lib/format'

function Section({ title, subtitle, actions, children }) {
  return (
    <section className="card mb-6">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div>
          <h2 className="font-semibold text-slate-900">{title}</h2>
          {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
        </div>
        {actions}
      </div>
      <div className="p-4">{children}</div>
    </section>
  )
}

function Stat({ label, children }) {
  return (
    <div>
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-1 text-sm text-slate-900">{children}</dd>
    </div>
  )
}


/** The dataset cleaning report: rules, outliers, excluded codes, synthetic values. */
export default function CleaningReport() {
  const report = useCleaningReport()
  const [showOutliers, setShowOutliers] = useState(false)

  if (report.isPending) return <Section title="Data cleaning report"><LoadingState /></Section>
  if (report.isError)
    return (
      <Section title="Data cleaning report">
        {errorCode(report.error) === 'no_report' ? (
          <EmptyState title="No cleaning report yet">Run python -m app.data.prepare and python -m app.data.seed.</EmptyState>
        ) : (
          <ErrorAlert onRetry={report.refetch}>{errorMessage(report.error)}</ErrorAlert>
        )}
      </Section>
    )

  const { cleaning: c, synthetic: s } = report.data
  const outliers = c.outliers ?? {}

  return (
    <Section
      title="Data cleaning report"
      subtitle={`UCI Online Retail II (${report.data.source_file ?? 'dataset'}), loaded ${formatDateTime(report.data.created_at)}.`}
    >
      <dl className="mb-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <Stat label="Raw lines">{formatNumber(c.raw_rows)}</Stat>
        <Stat label="Lines removed">{formatNumber(c.rows_removed)}</Stat>
        <Stat label="Clean lines">{formatNumber(c.clean_rows)}</Stat>
        <Stat label="Products">{formatNumber(c.products)}</Stat>
        <Stat label="Date range">
          {formatDate(c.date_from)} – {formatDate(c.date_to)}
        </Stat>
      </dl>

      <h3 className="mb-2 text-sm font-semibold text-slate-900">Rows removed per rule (applied in this order)</h3>
      <div className="mb-5 overflow-x-auto rounded-md border border-slate-200">
        <table className="min-w-full divide-y divide-slate-200">
          <thead className="bg-slate-50">
            <tr>
              <th className="th">Rule</th>
              <th className="th">What it removes</th>
              <th className="th text-right">Lines</th>
              <th className="th text-right">Units</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {c.rules?.map((r) => (
              <tr key={r.rule}>
                <td className="td whitespace-nowrap font-mono text-xs">{r.rule}</td>
                <td className="td text-xs">{r.description}</td>
                <td className="td text-right tabular-nums">{formatNumber(r.rows_removed)}</td>
                <td className="td text-right tabular-nums">{formatNumber(r.units_removed)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3 className="mb-1 text-sm font-semibold text-slate-900">Outlier quantities (capped, not removed)</h3>
      <p className="mb-2 text-xs text-slate-600">
        {outliers.rule} {formatNumber(outliers.lines_capped)} lines capped, {formatNumber(outliers.units_removed_by_capping)} units removed by
        capping.
      </p>
      {outliers.lines?.length > 0 && (
        <>
          <button type="button" className="btn btn-ghost btn-sm mb-2" onClick={() => setShowOutliers((v) => !v)}>
            {showOutliers ? 'Hide' : 'Show'} capped lines
          </button>
          {showOutliers && (
            <div className="mb-5 max-h-80 overflow-auto rounded-md border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200">
                <thead className="sticky top-0 bg-slate-50">
                  <tr>
                    <th className="th">Date</th>
                    <th className="th">Invoice</th>
                    <th className="th">Product</th>
                    <th className="th text-right">Original</th>
                    <th className="th text-right">Capped to</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {outliers.lines.map((l) => (
                    <tr key={`${l.invoice}-${l.stock_code}-${l.original_quantity}`}>
                      <td className="td whitespace-nowrap">{formatDate(l.date)}</td>
                      <td className="td font-mono text-xs">{l.invoice}</td>
                      <td className="td text-xs">
                        <span className="font-mono">{l.stock_code}</span> {l.description}
                      </td>
                      <td className="td text-right tabular-nums">{formatNumber(l.original_quantity)}</td>
                      <td className="td text-right tabular-nums">{formatNumber(l.capped_quantity)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {c.excluded_non_product_codes?.length > 0 && (
        <>
          <h3 className="mb-2 mt-3 text-sm font-semibold text-slate-900">Excluded non-product codes (largest first)</h3>
          <div className="mb-5 flex flex-wrap gap-2">
            {c.excluded_non_product_codes.slice(0, 20).map((x) => (
              <span key={x.stock_code} className="rounded bg-slate-100 px-2 py-1 text-xs text-slate-700" title={`${formatNumber(x.rows)} lines`}>
                <span className="font-mono">{x.stock_code}</span> {x.description} · {formatNumber(x.rows)}
              </span>
            ))}
          </div>
        </>
      )}

      {c.forecast_products && (
        <p className="mb-3 text-sm">
          <span className="font-semibold text-slate-900">Forecast products:</span> {c.forecast_products.rule}
        </p>
      )}

      {s && (
        <>
          <h3 className="mb-2 mt-4 flex items-center gap-2 text-sm font-semibold text-slate-900">
            Synthetic values <SyntheticBadge what="These values" />
          </h3>
          <p className="mb-2 text-xs text-slate-600">
            Generated with seed {s.seed}. Unit cost = unit price × a category margin factor between {s.margin_factor_range?.join(' and ')}. Not part of
            the real dataset.
          </p>
          <div className="mb-3 overflow-x-auto rounded-md border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">Supplier</th>
                  <th className="th">Categories</th>
                  <th className="th text-right">Mean lead time</th>
                  <th className="th text-right">Std dev</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {s.suppliers?.map((sup) => (
                  <tr key={sup.name}>
                    <td className="td font-medium text-slate-900">{sup.name}</td>
                    <td className="td text-xs">{sup.categories?.join(', ')}</td>
                    <td className="td text-right tabular-nums">{sup.avg_lead_time_days} days</td>
                    <td className="td text-right tabular-nums">{sup.lead_time_std_days} days</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {s.margin_factors && (
            <div className="flex flex-wrap gap-2">
              {Object.entries(s.margin_factors).map(([cat, f]) => (
                <span key={cat} className="rounded bg-amber-50 px-2 py-1 text-xs text-amber-900 ring-1 ring-amber-200">
                  {cat}: ×{f}
                </span>
              ))}
            </div>
          )}
        </>
      )}

      {c.known_limitations?.length > 0 && (
        <div className="mt-5 rounded-md border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
          <p className="mb-1 font-semibold">Known limitations</p>
          <ul className="list-disc space-y-1 pl-4">
            {c.known_limitations.map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
        </div>
      )}
    </Section>
  )
}
