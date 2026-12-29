import { useEffect, useState } from 'react'
import { Link } from 'react-router'

import FormField from '../FormField'
import Modal from '../Modal'
import { Badge, ErrorAlert, LoadingState } from '../ui'
import { useFullReset, useGoLive, useStartLiveSetup, useUpdateBusinessSettings, useWorkspace, useWorkspaceOptions } from '../../hooks/useWorkspace'
import { errorMessage, fieldErrors } from '../../lib/api'
import { formatDate, formatNumber } from '../../lib/format'

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const DEFAULTS = {
  currency: 'INR',
  timezone: 'Asia/Kolkata',
  closed_weekdays: [],
  holiday_country: 'IN',
  holding_cost_rate: '0.20',
  ordering_cost: '20.00',
}

function toForm(s) {
  return {
    ...DEFAULTS,
    ...(s ?? {}),
    holding_cost_rate: String(s?.holding_cost_rate ?? DEFAULTS.holding_cost_rate),
    ordering_cost: String(s?.ordering_cost ?? DEFAULTS.ordering_cost),
  }
}

/** Currency, time zone, closed weekdays, holiday country and the two cost settings. */
function BusinessSettingsFields({ form, setForm, errors = {} }) {
  const options = useWorkspaceOptions()
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }))
  const toggleDay = (d) =>
    setForm((f) => ({
      ...f,
      closed_weekdays: f.closed_weekdays.includes(d) ? f.closed_weekdays.filter((x) => x !== d) : [...f.closed_weekdays, d].sort(),
    }))
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <FormField label="Currency" list="ws-currencies" value={form.currency} maxLength={3} required error={errors.currency}
        onChange={(e) => setForm((f) => ({ ...f, currency: e.target.value.toUpperCase() }))}
        hint="ISO code, e.g. INR. Every amount is shown in it; amounts are never converted." />
      <FormField label="Time zone" list="ws-timezones" value={form.timezone} onChange={set('timezone')} required error={errors.timezone}
        hint="Business days start at midnight here." />
      <FormField label="Holiday country" list="ws-countries" value={form.holiday_country} required error={errors.holiday_country}
        onChange={(e) => setForm((f) => ({ ...f, holiday_country: e.target.value.toUpperCase() }))}
        hint="Its public holidays help the forecasts (the shop may still trade)." />
      <div>
        <span className="label">Closed every week</span>
        <div className="flex flex-wrap gap-1" role="group" aria-label="Weekdays the shop is closed">
          {WEEKDAYS.map((name, d) => (
            <label key={name} className={`btn btn-sm ${form.closed_weekdays.includes(d) ? 'btn-primary' : 'btn-secondary'}`}>
              <input type="checkbox" className="sr-only" checked={form.closed_weekdays.includes(d)} onChange={() => toggleDay(d)} />
              {name}
            </label>
          ))}
        </div>
        <p className="mt-1 text-xs text-slate-500">{errors.closed_weekdays || 'Forecasts predict no sales on these days.'}</p>
      </div>
      <FormField label="Holding cost rate (per year)" type="number" min="0" max="1" step="0.01" value={form.holding_cost_rate}
        onChange={set('holding_cost_rate')} required error={errors.holding_cost_rate}
        hint="Share of unit cost it costs to hold stock for a year (0.20 = 20%)." />
      <FormField label={`Ordering cost (${form.currency || 'currency'} per product order)`} type="number" min="0" step="0.01"
        value={form.ordering_cost} onChange={set('ordering_cost')} required error={errors.ordering_cost}
        hint="Used when comparing ordering strategies." />
      <datalist id="ws-currencies">{options.data?.common_currencies.map((c) => <option key={c} value={c} />)}</datalist>
      <datalist id="ws-timezones">{options.data?.timezones.map((t) => <option key={t} value={t} />)}</datalist>
      <datalist id="ws-countries">{options.data?.holiday_countries.map((c) => <option key={c} value={c} />)}</datalist>
    </div>
  )
}

function settingsBody(form) {
  return { ...form, closed_weekdays: form.closed_weekdays.map(Number) }
}

function LiveSetupDialog({ open, onClose, workspace }) {
  const [form, setForm] = useState(() => toForm(null))
  const [typed, setTyped] = useState('')
  const [deactivateDemo, setDeactivateDemo] = useState(true)
  const start = useStartLiveSetup()

  function close() {
    setTyped('')
    start.reset()
    onClose()
  }

  function submit(e) {
    e.preventDefault()
    start.mutate(
      { confirm: typed, settings: settingsBody(form), deactivate_demo_users: deactivateDemo },
      { onSuccess: close },
    )
  }

  const errors = start.isError ? fieldErrors(start.error) : {}
  return (
    <Modal
      open={open}
      title="Switch to live mode"
      onClose={close}
      size="lg"
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={close}>Cancel</button>
          <button type="submit" form="live-setup-form" className="btn btn-danger" disabled={typed.trim().toUpperCase() !== 'LIVE' || start.isPending}>
            {start.isPending ? 'Switching…' : 'Delete simulation data and start live setup'}
          </button>
        </>
      }
    >
      <form id="live-setup-form" onSubmit={submit} className="space-y-4 text-sm">
        <div className="rounded-md bg-red-50 p-3 text-red-800 ring-1 ring-red-200">
          <p className="font-medium">This is one-way and permanently deletes all simulation data.</p>
          <p className="mt-1">
            Products, suppliers, categories, sales, the dataset history, stock movements, purchase orders, forecasts,
            recommendations, alerts and backtests are deleted. Users are kept. Going back needs a full reset.
          </p>
        </div>
        <p className="text-slate-600">
          After the switch, &ldquo;today&rdquo; is the real date, and you import your own suppliers, products and sales history.
          Recommendations start when you choose <em>Go live</em>.
        </p>
        <BusinessSettingsFields form={form} setForm={setForm} errors={errors} />
        {workspace?.demo_users_active > 0 && (
          <label className="flex items-start gap-2">
            <input type="checkbox" className="mt-1" checked={deactivateDemo} onChange={(e) => setDeactivateDemo(e.target.checked)} />
            <span>
              Deactivate the {workspace.demo_users_active} demo account(s) (…@stockwise.example.com). Their password is public.
              Your own account is never deactivated.
            </span>
          </label>
        )}
        <div>
          <label htmlFor="live-confirm" className="label">Type LIVE to confirm</label>
          <input id="live-confirm" className="input w-48" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
        </div>
        <ErrorAlert>{start.isError && errorMessage(start.error)}</ErrorAlert>
      </form>
    </Modal>
  )
}

function ResetDialog({ open, onClose, workspace }) {
  const [typed, setTyped] = useState('')
  const [reload, setReload] = useState(true)
  const reset = useFullReset()

  function close() {
    setTyped('')
    reset.reset()
    onClose()
  }

  function submit(e) {
    e.preventDefault()
    reset.mutate({ confirm: typed, reload_dataset: reload }, { onSuccess: close })
  }

  return (
    <Modal
      open={open}
      title="Full reset to simulation"
      onClose={close}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={close}>Cancel</button>
          <button type="submit" form="full-reset-form" className="btn btn-danger" disabled={typed.trim().toUpperCase() !== 'RESET' || reset.isPending}>
            {reset.isPending ? 'Resetting…' : 'Delete everything and reset'}
          </button>
        </>
      }
    >
      <form id="full-reset-form" onSubmit={submit} className="space-y-3 text-sm">
        <p>
          This <strong>permanently deletes all business data</strong>: products, suppliers, sales, stock, purchase orders, forecasts and the rest.
          Users are kept. StockWise returns to simulation mode.
        </p>
        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-1" checked={reload} onChange={(e) => setReload(e.target.checked)} disabled={!workspace?.dataset_available} />
          <span>
            Reload the simulation dataset afterwards (about a minute, in the background).
            {!workspace?.dataset_available && ' The dataset files are not on this server; load them with the seed command instead.'}
          </span>
        </label>
        <div>
          <label htmlFor="full-reset-confirm" className="label">Type RESET to confirm</label>
          <input id="full-reset-confirm" className="input w-48" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
        </div>
        <ErrorAlert>{reset.isError && errorMessage(reset.error)}</ErrorAlert>
      </form>
    </Modal>
  )
}

function LiveSettingsForm({ workspace }) {
  const [form, setForm] = useState(() => toForm(workspace.settings))
  const update = useUpdateBusinessSettings()
  useEffect(() => setForm(toForm(workspace.settings)), [workspace.settings])
  const errors = update.isError ? fieldErrors(update.error) : {}
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault()
        update.mutate(settingsBody(form))
      }}
    >
      <BusinessSettingsFields form={form} setForm={setForm} errors={errors} />
      <div className="flex items-center gap-3">
        <button type="submit" className="btn btn-primary btn-sm" disabled={update.isPending}>
          {update.isPending ? 'Saving…' : 'Save business settings'}
        </button>
        {update.isSuccess && <span className="text-xs text-emerald-700">Saved.</span>}
      </div>
      <ErrorAlert>{update.isError && errorMessage(update.error)}</ErrorAlert>
    </form>
  )
}

/** Settings: which data StockWise runs on, and switching between simulation and live. */
export default function WorkspaceSection({ Section }) {
  const ws = useWorkspace()
  const goLive = useGoLive()
  const [liveOpen, setLiveOpen] = useState(false)
  const [resetOpen, setResetOpen] = useState(false)

  if (ws.isPending) return <Section title="Data mode"><LoadingState /></Section>
  if (ws.isError)
    return (
      <Section title="Data mode">
        <ErrorAlert onRetry={ws.refetch}>{errorMessage(ws.error)}</ErrorAlert>
      </Section>
    )

  const w = ws.data
  const live = w.mode === 'LIVE'
  const c = w.counts
  return (
    <Section
      title="Data mode"
      subtitle={live ? 'StockWise runs on your business data, with the real date.' : 'StockWise runs on the simulation dataset (Online Retail II, 2009–2011).'}
      actions={
        <div className="flex flex-wrap gap-2">
          {!live && (
            <button type="button" className="btn btn-danger btn-sm" onClick={() => setLiveOpen(true)}>
              Switch to live mode…
            </button>
          )}
          {live && !w.setup_complete && (
            <button type="button" className="btn btn-primary btn-sm" disabled={goLive.isPending || c.products === 0} onClick={() => goLive.mutate()}
              title={c.products === 0 ? 'Import or add products first.' : 'Start forecasts, recommendations and the nightly refresh.'}>
              {goLive.isPending ? 'Going live…' : 'Go live'}
            </button>
          )}
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setResetOpen(true)}>
            Full reset to simulation…
          </button>
        </div>
      }
    >
      <dl className="mb-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Mode</dt>
          <dd className="mt-1 text-sm">
            {live ? <Badge tone="green">{w.setup_complete ? 'Live' : 'Live · setting up'}</Badge> : <Badge tone="amber">Simulation</Badge>}
          </dd>
        </div>
        <div>
          <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Today</dt>
          <dd className="mt-1 text-sm text-slate-900">
            {formatDate(w.today)} {live && <span className="text-slate-500">({w.timezone})</span>}
          </dd>
        </div>
        <div>
          <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{live ? 'Live since' : 'Currency'}</dt>
          <dd className="mt-1 text-sm text-slate-900">{live ? formatDate(w.live_since) : w.currency}</dd>
        </div>
        <div>
          <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Data</dt>
          <dd className="mt-1 text-sm text-slate-900">
            {formatNumber(c.products)} products · {formatNumber(c.suppliers)} suppliers · {formatNumber(c.sales)} sales lines
            {c.history_first_day && <span className="block text-xs text-slate-500">{formatDate(c.history_first_day)} – {formatDate(c.history_last_day)}</span>}
          </dd>
        </div>
      </dl>

      {live && !w.setup_complete && (
        <p className="mb-4 rounded-md bg-emerald-50 p-3 text-sm text-emerald-900 ring-1 ring-emerald-200">
          Live setup: use the <Link to="/onboarding" className="font-medium underline">Onboarding wizard</Link> to import your suppliers, products and
          sales history from CSV or Excel files (or add them one at a time), check the readiness of your data, then choose Go live. Recommendations and the nightly refresh start then.
        </p>
      )}
      {live && w.setup_complete && (
        <p className="mb-4 text-sm text-slate-600">
          Every night after 2 AM ({w.timezone}) StockWise records the day&apos;s closing stock, then refreshes forecasts (retraining weekly),
          recommendations and alerts.
        </p>
      )}
      {live && <LiveSettingsForm workspace={w} />}
      <ErrorAlert>{goLive.isError && errorMessage(goLive.error)}</ErrorAlert>

      <LiveSetupDialog open={liveOpen} onClose={() => setLiveOpen(false)} workspace={w} />
      <ResetDialog open={resetOpen} onClose={() => setResetOpen(false)} workspace={w} />
    </Section>
  )
}
