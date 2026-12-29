import { useRef, useState } from 'react'
import { Link } from 'react-router'

import Money from '../components/Money'
import { Badge, EmptyState, ErrorAlert, PageHeader } from '../components/ui'
import { useImportConfirm, useImportPreview } from '../hooks/useSales'
import { errorMessage } from '../lib/api'
import { currencyCode, formatDate, formatDateTime, formatNumber } from '../lib/format'

const TEMPLATE = 'Invoice,StockCode,Description,Quantity,InvoiceDate,Price,Customer ID,Country\n' + 'INV-1001,85123A,WHITE HANGING HEART T-LIGHT HOLDER,6,2011-01-04 10:30,2.95,13085,United Kingdom\n'

function downloadTemplate() {
  const url = URL.createObjectURL(new Blob([TEMPLATE], { type: 'text/csv' }))
  const a = document.createElement('a')
  a.href = url
  a.download = 'sales-import-template.csv'
  a.click()
  URL.revokeObjectURL(url)
}

function Stat({ label, children, tone }) {
  return (
    <div className="card px-4 py-3">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className={`mt-1 text-xl font-semibold ${tone ?? 'text-slate-900'}`}>{children}</div>
    </div>
  )
}

function RowsTable({ rows, withReason, currency }) {
  return (
    <div className="max-h-96 overflow-auto">
      <table className="min-w-full divide-y divide-slate-200">
        <thead className="sticky top-0 bg-slate-50">
          <tr>
            <th className="th">Line</th>
            <th className="th">Invoice</th>
            <th className="th">Stock code</th>
            <th className="th text-right">Qty</th>
            <th className="th text-right">Price</th>
            <th className="th">Date</th>
            {withReason ? <th className="th">Why skipped</th> : <th className="th">Product</th>}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((r) => (
            <tr key={r.row}>
              <td className="td tabular-nums text-slate-500">{r.row}</td>
              <td className="td font-mono text-xs">{r.invoice ?? '—'}</td>
              <td className="td font-mono text-xs">{r.stock_code ?? '—'}</td>
              <td className="td text-right tabular-nums">{r.quantity ?? '—'}</td>
              <td className="td text-right">{r.unit_price != null ? <Money value={r.unit_price} currency={currency} /> : '—'}</td>
              <td className="td whitespace-nowrap">{formatDateTime(r.sold_at)}</td>
              {withReason ? (
                <td className="td text-xs text-red-700">{r.message}</td>
              ) : (
                <td className="td text-xs">{r.product_name ?? '—'}</td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function SalesImportPage() {
  const [file, setFile] = useState(null)
  const inputRef = useRef(null)
  const preview = useImportPreview()
  const confirm = useImportConfirm()
  const report = preview.data

  function choose(e) {
    setFile(e.target.files?.[0] ?? null)
    preview.reset()
    confirm.reset()
  }

  function startOver() {
    setFile(null)
    preview.reset()
    confirm.reset()
    if (inputRef.current) inputRef.current.value = ''
  }

  if (confirm.isSuccess) {
    const r = confirm.data
    return (
      <>
        <PageHeader title="Import sales from CSV" />
        <div className="card p-6">
          <h2 className="text-lg font-semibold text-emerald-700">Imported {formatNumber(r.imported_rows)} sale line(s)</h2>
          <p className="mt-2 text-sm text-slate-600">
            {formatNumber(r.units)} units, <Money value={r.revenue} currency={r.currency} />. Stock was reduced for each line.
            {r.skipped_rows > 0 && ` ${formatNumber(r.skipped_rows)} row(s) were skipped.`}
          </p>
          <div className="mt-4 flex gap-2">
            <Link to="/sales?source=IMPORTED" className="btn btn-primary">
              View imported sales
            </Link>
            <button type="button" className="btn btn-secondary" onClick={startOver}>
              Import another file
            </button>
          </div>
        </div>
      </>
    )
  }

  return (
    <>
      <div className="mb-2 text-sm">
        <Link to="/sales" className="text-slate-500 hover:text-slate-800">
          ← Sales
        </Link>
      </div>
      <PageHeader title="Import sales from CSV" subtitle="Upload, check the preview, then confirm. Nothing is saved until you confirm." />

      <div className="card mb-6 p-4">
        <div className="mb-4 text-sm text-slate-600">
          <p>
            Required columns: <span className="font-mono text-xs">Invoice, StockCode, Quantity, InvoiceDate, Price</span>. Optional:{' '}
            <span className="font-mono text-xs">Description, Customer ID, Country</span>. Same layout as the Online Retail II dataset; prices in {currencyCode()}.
          </p>
          <p className="mt-1">
            The dataset&apos;s cleaning rules are applied (cancelled invoices, non-product codes, non-positive quantities, prices below 0.01,
            duplicates). Rows must match an active product&apos;s SKU, be dated between the timeline start and simulated today, and fit in stock.
            Imported sales keep their date in the sales list; the stock movement is dated now.
          </p>
          <button type="button" className="btn btn-ghost btn-sm mt-2 -ml-2" onClick={downloadTemplate}>
            Download a template
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <input ref={inputRef} type="file" accept=".csv,text/csv" onChange={choose} className="text-sm" aria-label="CSV file" />
          <button type="button" className="btn btn-primary" disabled={!file || preview.isPending} onClick={() => preview.mutate(file)}>
            {preview.isPending ? 'Checking…' : 'Preview'}
          </button>
        </div>
        <div className="mt-3">
          <ErrorAlert>{preview.isError && errorMessage(preview.error)}</ErrorAlert>
        </div>
      </div>

      {report && (
        <>
          <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <Stat label="Rows in file">{formatNumber(report.total_rows)}</Stat>
            <Stat label="Valid" tone="text-emerald-700">
              {formatNumber(report.valid_rows)}
            </Stat>
            <Stat label="Skipped" tone={report.skipped_rows ? 'text-red-600' : undefined}>
              {formatNumber(report.skipped_rows)}
            </Stat>
            <Stat label="Units">{formatNumber(report.units)}</Stat>
            <Stat label={`Revenue (${currencyCode()})`}>
              <Money value={report.revenue} currency={report.currency} />
            </Stat>
          </div>
          <p className="mb-4 text-xs text-slate-500">
            Allowed dates: {formatDate(report.date_from)} to {formatDate(report.date_to)} (timeline start to simulated today).
          </p>

          {Object.keys(report.skipped_by_reason).length > 0 && (
            <div className="mb-4 flex flex-wrap gap-2">
              {Object.entries(report.skipped_by_reason).map(([reason, n]) => (
                <Badge key={reason} tone="red">
                  {reason.replaceAll('_', ' ')}: {formatNumber(n)}
                </Badge>
              ))}
            </div>
          )}

          <div className="card mb-6 flex flex-wrap items-center justify-between gap-3 p-4">
            <p className="text-sm text-slate-700">
              {report.valid_rows > 0
                ? `Import ${formatNumber(report.valid_rows)} valid row(s)? Skipped rows are not imported.`
                : 'There are no valid rows to import.'}
            </p>
            <div className="flex gap-2">
              <button type="button" className="btn btn-secondary" onClick={startOver}>
                Start over
              </button>
              <button type="button" className="btn btn-primary" disabled={report.valid_rows === 0 || confirm.isPending} onClick={() => confirm.mutate(file)}>
                {confirm.isPending ? 'Importing…' : `Import ${formatNumber(report.valid_rows)} row(s)`}
              </button>
            </div>
          </div>
          <div className="mb-6">
            <ErrorAlert>{confirm.isError && errorMessage(confirm.error)}</ErrorAlert>
          </div>

          {report.skipped.length > 0 && (
            <div className="card mb-6 overflow-hidden">
              <div className="border-b border-slate-200 px-4 py-3">
                <h2 className="font-semibold text-slate-900">Skipped rows</h2>
                {report.skipped_rows > report.skipped.length && (
                  <p className="text-xs text-slate-500">Showing the first {report.skipped.length} of {formatNumber(report.skipped_rows)}.</p>
                )}
              </div>
              <RowsTable rows={report.skipped} withReason currency={report.currency} />
            </div>
          )}

          <div className="card overflow-hidden">
            <div className="border-b border-slate-200 px-4 py-3">
              <h2 className="font-semibold text-slate-900">Valid rows</h2>
              {report.valid_rows > report.valid.length && (
                <p className="text-xs text-slate-500">Showing the first {report.valid.length} of {formatNumber(report.valid_rows)}.</p>
              )}
            </div>
            {report.valid.length === 0 ? <EmptyState title="No valid rows" /> : <RowsTable rows={report.valid} currency={report.currency} />}
          </div>
        </>
      )}
    </>
  )
}
