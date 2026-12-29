import { useEffect, useMemo, useState } from 'react'

import Money from '../Money'
import { Badge, ErrorAlert, Spinner } from '../ui'
import { useConfirmImport, useInspect, useJob, usePreview, useTemplates } from '../../hooks/useOnboarding'
import { errorMessage } from '../../lib/api'
import { formatDate, formatNumber } from '../../lib/format'

const NEED_TONE = { required: 'red', recommended: 'amber', optional: 'slate' }
const STATUS_TONE = { import: 'green', skip: 'slate', error: 'red' }
const STATUS_LABEL = { import: 'Import', skip: 'Skip', error: 'Error' }

// Plain-language names for the row codes counted in the preview.
const CODE_LABELS = {
  missing_value: 'Empty required value',
  invalid_number: 'Not a number',
  not_whole: 'Not a whole number',
  out_of_range: 'Out of range',
  too_long: 'Too long',
  duplicate_in_file: 'Repeated in the file',
  exists: 'Already exists',
  invalid_email: 'Email left out',
  cost_estimated: 'Cost estimated (synthetic)',
  cost_above_price: 'Cost above price',
  unknown_supplier: 'Supplier not found',
  invalid_date: 'Unreadable date',
  future_date: 'Dated in the future',
  non_positive_quantity: 'Return or zero quantity',
  invalid_price: 'Price below 0.01',
  cancelled_invoice: 'Cancellation (C invoice)',
  non_product_code: 'Not a product',
  duplicate_line: 'Duplicate line',
  inactive_product: 'Inactive product',
  unknown_sku: 'Unknown SKU',
  creates_product: 'Creates a product',
  no_price: 'No price for a new product',
  already_imported: 'Already imported',
}

const TEMPLATE_NAMES = { suppliers: ['suppliers'], products: ['products'], sales: ['sales', 'sales_wide'] }

function download(template) {
  const url = URL.createObjectURL(new Blob([template.content], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = template.filename
  a.click()
  URL.revokeObjectURL(url)
}

function Templates({ kind }) {
  const { data } = useTemplates()
  const items = (data?.items ?? []).filter((t) => TEMPLATE_NAMES[kind].includes(t.name))
  if (!items.length) return null
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
      <span>Templates with example rows:</span>
      {items.map((t) => (
        <button key={t.name} type="button" className="btn btn-secondary btn-sm" onClick={() => download(t)} title={t.description}>
          {t.filename}
        </button>
      ))}
    </div>
  )
}

function MappingTable({ fields, columns, mapping, sample, onChange }) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full divide-y divide-slate-200">
        <thead className="bg-slate-50">
          <tr>
            <th className="th">StockWise field</th>
            <th className="th">Column in your file</th>
            <th className="th">First value</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {fields.map((f) => {
            const col = mapping[f.key] ?? ''
            return (
              <tr key={f.key}>
                <td className="td">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-slate-900">{f.label}</span>
                    <Badge tone={NEED_TONE[f.need]}>{f.need}</Badge>
                  </div>
                  {f.description && <div className="mt-0.5 text-xs text-slate-500">{f.description}</div>}
                </td>
                <td className="td">
                  <select
                    className="input"
                    aria-label={`Column for ${f.label}`}
                    value={col}
                    onChange={(e) => onChange({ ...mapping, [f.key]: e.target.value || null })}
                  >
                    <option value="">— not in the file —</option>
                    {columns.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </td>
                <td className="td font-mono text-xs text-slate-600">{col ? (sample?.[0]?.[col] ?? '—') : ''}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Stat({ label, children }) {
  return (
    <div className="rounded-md border border-slate-200 px-3 py-2">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-0.5 text-lg font-semibold text-slate-900">{children}</div>
    </div>
  )
}

function Totals({ kind, totals, currency }) {
  const t = totals ?? {}
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
      <Stat label="Rows">{formatNumber(t.rows ?? 0)}</Stat>
      <Stat label="To import">{formatNumber(t.to_import ?? 0)}</Stat>
      <Stat label="Skipped">{formatNumber(t.skipped ?? 0)}</Stat>
      <Stat label="Errors">{formatNumber(t.errors ?? 0)}</Stat>
      <Stat label="With warnings">{formatNumber(t.warnings ?? 0)}</Stat>
      {kind === 'products' && (
        <>
          <Stat label="Opening stock (units)">{formatNumber(t.stock_units ?? 0)}</Stat>
          <Stat label="Stock value at cost">
            <Money value={t.stock_value} currency={currency} />
          </Stat>
          <Stat label="Estimated costs">{formatNumber(t.estimated_costs ?? 0)}</Stat>
          <Stat label="Without supplier">{formatNumber(t.without_supplier ?? 0)}</Stat>
          <Stat label="New categories">{formatNumber(t.new_category_count ?? 0)}</Stat>
        </>
      )}
      {kind === 'sales' && (
        <>
          <Stat label="Date range">
            <span className="text-sm">{t.first_day ? `${formatDate(t.first_day)} – ${formatDate(t.last_day)}` : '—'}</span>
          </Stat>
          <Stat label="Products">{formatNumber(t.products ?? 0)}</Stat>
          <Stat label="Units">{formatNumber(t.units ?? 0)}</Stat>
          <Stat label="Revenue">
            <Money value={t.revenue} currency={currency} />
          </Stat>
          <Stat label="Without invoice no.">{formatNumber(t.without_invoice ?? 0)}</Stat>
        </>
      )}
    </div>
  )
}

function Counts({ counts }) {
  const groups = [
    ['errors', 'Errors (fix the file to import these)', 'red'],
    ['skipped', 'Skipped', 'slate'],
    ['warnings', 'Imported with a warning', 'amber'],
  ]
  const any = groups.some(([k]) => Object.keys(counts?.[k] ?? {}).length)
  if (!any) return null
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      {groups.map(([k, title, tone]) => {
        const entries = Object.entries(counts?.[k] ?? {})
        if (!entries.length) return <div key={k} />
        return (
          <div key={k}>
            <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</div>
            <ul className="space-y-1">
              {entries.map(([code, n]) => (
                <li key={code} className="flex items-center justify-between gap-2 text-sm">
                  <span>{CODE_LABELS[code] ?? code}</span>
                  <Badge tone={tone}>{formatNumber(n)}</Badge>
                </li>
              ))}
            </ul>
          </div>
        )
      })}
    </div>
  )
}

function display(value) {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'number') return formatNumber(Math.round(value * 100) / 100)
  return String(value)
}

function PreviewRows({ rows }) {
  if (!rows?.length) return null
  const keys = Object.keys(rows[0].values)
  return (
    <div className="max-h-80 overflow-auto rounded-md border border-slate-200">
      <table className="min-w-full divide-y divide-slate-200">
        <thead className="sticky top-0 bg-slate-50">
          <tr>
            <th className="th">Row</th>
            <th className="th">Result</th>
            {keys.map((k) => (
              <th key={k} className="th">
                {k.replaceAll('_', ' ')}
              </th>
            ))}
            <th className="th">Note</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((r, i) => (
            <tr key={`${r.row}-${i}`}>
              <td className="td tabular-nums text-slate-500">{r.row}</td>
              <td className="td">
                <Badge tone={STATUS_TONE[r.status]}>{STATUS_LABEL[r.status]}</Badge>
              </td>
              {keys.map((k) => (
                <td key={k} className="td whitespace-nowrap font-mono text-xs">
                  {k === 'date' && r.values[k] ? r.values[k].replace('T', ' ').slice(0, 16) : display(r.values[k])}
                </td>
              ))}
              <td className={`td text-xs ${r.status === 'error' ? 'text-red-700' : r.warning ? 'text-amber-800' : 'text-slate-500'}`}>
                {r.message ?? r.warning ?? ''}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function IssueList({ title, items, total, tone }) {
  if (!items?.length) return null
  return (
    <details className="rounded-md border border-slate-200">
      <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-slate-700">
        {title} <Badge tone={tone}>{formatNumber(total)}</Badge>
        {total > items.length && <span className="ml-2 text-xs text-slate-500">(first {items.length} shown)</span>}
      </summary>
      <ul className="max-h-64 divide-y divide-slate-100 overflow-auto border-t border-slate-200 text-sm">
        {items.map((it, i) => (
          <li key={i} className="flex gap-3 px-3 py-1.5">
            <span className="w-16 shrink-0 tabular-nums text-slate-500">Row {it.row}</span>
            {it.column && <span className="shrink-0 font-mono text-xs text-slate-500">{it.column}</span>}
            <span>{it.message}</span>
          </li>
        ))}
      </ul>
    </details>
  )
}

function DateChooser({ preview, value, onChange }) {
  const info = preview?.date
  if (!info) return null
  const candidates = new Set(info.candidates.map((c) => c.key))
  const needsChoice = preview.blocking.some((b) => b.code === 'ambiguous_dates')
  return (
    <div className={`rounded-md border px-3 py-2 ${needsChoice ? 'border-red-300 bg-red-50' : 'border-slate-200'}`}>
      <label className="label" htmlFor="date-format">
        Date format {info.source === 'headers' ? '(the date column headers)' : `(column “${info.source}”)`}
      </label>
      <select id="date-format" className="input max-w-sm" value={value ?? info.format ?? ''} onChange={(e) => onChange(e.target.value || null)}>
        {!value && !info.format && <option value="">Choose the format…</option>}
        {preview.date_formats.map((f) => (
          <option key={f.key} value={f.key}>
            {f.label}
            {candidates.has(f.key) && needsChoice ? ' — fits these dates' : ''}
          </option>
        ))}
      </select>
      <p className="mt-1 text-xs text-slate-600">
        {needsChoice
          ? 'These dates fit more than one format, so StockWise will not guess: choose the one your file uses.'
          : value
            ? 'Your choice is used.'
            : 'Detected from the dates in the file. Change it if it is wrong.'}
      </p>
    </div>
  )
}

function SalesOptions({ options, onChange, totals }) {
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      <fieldset>
        <legend className="label">Layout</legend>
        {[
          ['long', 'One row per sale line'],
          ['wide', 'One row per product, one column per date'],
        ].map(([v, label]) => (
          <label key={v} className="flex items-center gap-2 text-sm">
            <input type="radio" name="layout" checked={options.layout === v} onChange={() => onChange({ ...options, layout: v, date_format: null })} />
            {label}
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend className="label">SKUs that aren&apos;t products</legend>
        {[
          ['skip', `Skip those rows${totals ? ` (${formatNumber(totals.rows_if_skipping_unknown ?? 0)} rows imported)` : ''}`],
          ['create', `Create the products${totals ? ` (${formatNumber(totals.rows_if_creating_unknown ?? 0)} rows imported)` : ''}`],
        ].map(([v, label]) => (
          <label key={v} className="flex items-center gap-2 text-sm">
            <input type="radio" name="unknown" checked={options.unknown_skus === v} onChange={() => onChange({ ...options, unknown_skus: v })} />
            {label}
          </label>
        ))}
        {totals?.unknown_skus > 0 && (
          <p className="mt-1 text-xs text-slate-500">
            {formatNumber(totals.unknown_skus)} unknown SKU(s) on {formatNumber(totals.unknown_sku_rows)} row(s). New products start with stock 0 and an
            estimated (synthetic) cost.
          </p>
        )}
      </fieldset>
      <fieldset>
        <legend className="label">Extra cleaning</legend>
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-1"
            checked={options.apply_dataset_rules}
            onChange={(e) => onChange({ ...options, apply_dataset_rules: e.target.checked })}
          />
          Skip cancellation invoices (starting with “C”) and non-product codes, as for the Online Retail II dataset
        </label>
      </fieldset>
    </div>
  )
}

function SalesJob({ jobId, onDone }) {
  const { data: job } = useJob(jobId)
  if (!job) return <Spinner />
  if (!job.is_finished)
    return (
      <div className="flex items-center gap-2 text-sm text-slate-600">
        <Spinner /> {job.message ?? 'Importing the sales history…'} {job.percent != null && `(${job.percent}%)`}
      </div>
    )
  if (job.status === 'FAILED') return <ErrorAlert>The import failed, so nothing was imported: {job.error}</ErrorAlert>
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
      {job.result?.message}
      {onDone && (
        <button type="button" className="btn btn-secondary btn-sm" onClick={onDone}>
          Next step
        </button>
      )}
    </div>
  )
}

const DEFAULT_OPTIONS = { mapping: null, layout: 'long', date_format: null, unknown_skus: 'skip', apply_dataset_rules: false, sheet: null }

/** Upload -> column mapping -> preview -> confirm, for suppliers, products or sales. */
export default function ImportStep({ kind, intro, onDone }) {
  const [file, setFile] = useState(null)
  const [options, setOptions] = useState(DEFAULT_OPTIONS)
  const [result, setResult] = useState(null)
  const inspect = useInspect()
  const preview = usePreview()
  const confirm = useConfirmImport()
  const info = inspect.data

  const fields = useMemo(() => {
    if (!info) return []
    return kind === 'sales' && options.layout === 'wide' ? info.wide_fields : info.fields
  }, [info, kind, options.layout])

  function choose(f, sheet = null) {
    setFile(f)
    setResult(null)
    preview.reset()
    confirm.reset()
    if (!f) return inspect.reset()
    inspect.mutate(
      { kind, file: f, sheet },
      {
        onSuccess: (data) => {
          const wide = kind === 'sales' && data.suggested_layout === 'wide'
          setOptions({
            ...DEFAULT_OPTIONS,
            sheet: data.sheet,
            layout: wide ? 'wide' : 'long',
            mapping: { ...data.suggested_mapping, ...data.wide_suggested_mapping, ...(wide ? data.wide_suggested_mapping : data.suggested_mapping) },
          })
        },
      },
    )
  }

  // Preview again whenever the file or an option changes.
  const { mutate: runPreview } = preview
  useEffect(() => {
    if (file && info && options.mapping) runPreview({ kind, file, options })
  }, [file, info, options, kind, runPreview])

  function onConfirm() {
    confirm.mutate({ kind, file, options }, { onSuccess: (data) => setResult(data) })
  }

  const p = preview.data
  const toImport = p?.totals?.to_import ?? 0

  return (
    <div className="space-y-4">
      {intro && <p className="text-sm text-slate-600">{intro}</p>}
      <Templates kind={kind} />

      <div>
        <label className="label" htmlFor={`file-${kind}`}>
          File (.csv or .xlsx)
        </label>
        <input
          id={`file-${kind}`}
          type="file"
          accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          className="block text-sm"
          onChange={(e) => choose(e.target.files?.[0] ?? null)}
        />
        {info && (
          <p className="mt-1 text-xs text-slate-500">
            {info.file_type.toUpperCase()} · {formatNumber(info.rows)} data rows · {info.columns.length} columns. The first row must hold the headers.
          </p>
        )}
      </div>

      {inspect.isPending && <Spinner />}
      {inspect.isError && <ErrorAlert>{errorMessage(inspect.error)}</ErrorAlert>}

      {info && info.sheets.length > 1 && (
        <div>
          <label className="label" htmlFor={`sheet-${kind}`}>
            Sheet
          </label>
          <select id={`sheet-${kind}`} className="input max-w-xs" value={options.sheet ?? ''} onChange={(e) => choose(file, e.target.value)}>
            {info.sheets.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </div>
      )}

      {info && (
        <>
          {kind === 'sales' && <SalesOptions options={options} onChange={setOptions} totals={p?.totals} />}
          <div className="card overflow-hidden">
            <div className="border-b border-slate-200 px-4 py-2 text-sm font-medium text-slate-700">
              Column mapping <span className="font-normal text-slate-500">— suggested from the headers; check each one. Columns not chosen are ignored.</span>
            </div>
            <MappingTable fields={fields} columns={info.columns} mapping={options.mapping ?? {}} sample={info.sample} onChange={(m) => setOptions({ ...options, mapping: m })} />
          </div>
        </>
      )}

      {preview.isError && <ErrorAlert>{errorMessage(preview.error)}</ErrorAlert>}
      {p && (
        <div className="space-y-3">
          {p.blocking.map((b) => (
            <ErrorAlert key={b.code}>{b.message}</ErrorAlert>
          ))}
          <DateChooser preview={p} value={options.date_format} onChange={(v) => setOptions({ ...options, date_format: v })} />
          {p.notices.map((n, i) => (
            <div key={`${n.code}-${i}`} className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900">
              {n.message}
            </div>
          ))}
          {p.ignored_columns.length > 0 && <p className="text-xs text-slate-500">Ignored columns: {p.ignored_columns.join(', ')}</p>}
          {p.rows.length > 0 && (
            <>
              <Totals kind={kind} totals={p.totals} currency={p.currency} />
              <Counts counts={p.counts} />
              <div>
                <div className="mb-1 text-sm font-medium text-slate-700">The first rows, as they will be imported</div>
                <PreviewRows rows={p.rows} />
              </div>
              <IssueList title="Errors" items={p.errors} total={p.totals.errors} tone="red" />
              <IssueList title="Skipped" items={p.skipped} total={p.totals.skipped} tone="slate" />
              <IssueList title="Warnings" items={p.warnings} total={p.totals.warnings} tone="amber" />
            </>
          )}
        </div>
      )}
      {preview.isPending && (
        <div className="flex items-center gap-2 text-sm text-slate-500">
          <Spinner /> Checking the rows…
        </div>
      )}

      {p && !result && (
        <div className="flex flex-wrap items-center gap-3 border-t border-slate-200 pt-4">
          <button type="button" className="btn btn-primary" disabled={!p.can_confirm || confirm.isPending || preview.isPending} onClick={onConfirm}>
            {confirm.isPending ? 'Importing…' : `Import ${formatNumber(toImport)} row${toImport === 1 ? '' : 's'}`}
          </button>
          <span className="text-xs text-slate-500">
            Nothing is saved until you click Import. Rows with errors or skips are left out; if anything fails, nothing is imported.
          </span>
        </div>
      )}
      {confirm.isError && <ErrorAlert>{errorMessage(confirm.error)}</ErrorAlert>}
      {result?.job ? (
        <SalesJob jobId={result.job.id} onDone={onDone} />
      ) : (
        result && (
          <div className="flex flex-wrap items-center gap-3 rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
            {result.message}
            {onDone && (
              <button type="button" className="btn btn-secondary btn-sm" onClick={onDone}>
                Next step
              </button>
            )}
          </div>
        )
      )}
    </div>
  )
}
