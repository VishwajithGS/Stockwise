import { useState } from 'react'

import { useDebounce } from '../hooks/useDebounce'
import { useRecalculate } from '../hooks/useDecisions'
import { errorMessage } from '../lib/api'
import { demandSourceLabel, formatUnits } from '../lib/decisions'
import { formatDate, formatMoney } from '../lib/format'
import { Spinner, SyntheticBadge } from './ui'

function Row({ label, formula, value, strong }) {
  return (
    <tr>
      <td className="py-1 pr-4 text-slate-600">{label}</td>
      <td className="py-1 pr-4 font-mono text-xs text-slate-500">{formula}</td>
      <td className={`py-1 text-right tabular-nums ${strong ? 'font-semibold text-slate-900' : 'text-slate-800'}`}>{value}</td>
    </tr>
  )
}

/**
 * The order-up-to calculation step by step, with a service-level slider that
 * recalculates safety stock and the order quantity (on the server, with the same
 * pure function; nothing is saved). `onUseQuantity` lets the parent adopt it.
 */
export default function ReorderBreakdown({ rec, onUseQuantity }) {
  const stored = rec.details.breakdown
  const initial = stored.inputs.service_level
  const [level, setLevel] = useState(initial)
  const debounced = useDebounce(level, 250)
  const changed = Math.abs(debounced - initial) > 1e-9
  const recalc = useRecalculate(rec.id, debounced, changed)
  const b = changed && recalc.data ? recalc.data.breakdown : stored
  const value = changed && recalc.data ? recalc.data.order_value : rec.details.order_value
  const i = b.inputs
  const P = b.protection_period_days

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_18rem]">
      <div className="min-w-0">
        <p className="mb-3 text-sm text-slate-700">{changed && recalc.data ? recalc.data.explanation : rec.explanation}</p>
        <table className="w-full text-sm">
          <tbody className="divide-y divide-slate-100">
            <Row label="Protection period P" formula="lead time L + review R" value={`${i.lead_time_days} + ${i.review_period_days} = ${P} days`} />
            <Row
              label={`Demand over P (${demandSourceLabel(i.demand_source)})`}
              formula={i.demand_source === 'forecast' ? 'Σ p50, next P days' : '28-open-day average × open days'}
              value={formatUnits(i.forecast_over_period, 1)}
            />
            <Row label="Daily error σ" formula={i.demand_source === 'forecast' ? 'forecast error std' : 'demand std (28 open days)'} value={formatUnits(i.sigma, 2)} />
            <Row label={`z for ${(i.service_level * 100).toFixed(1).replace(/\.0$/, '')}% service`} formula="norm.ppf(service level)" value={b.z.toFixed(3)} />
            <Row label="Safety stock" formula="z × σ × √P" value={formatUnits(b.safety_stock, 1)} />
            <Row label="Target (order-up-to level)" formula="demand over P + safety stock" value={formatUnits(b.target, 1)} />
            <Row label="Inventory position" formula="stock + on order + in draft" value={`${formatUnits(i.current_stock)} + ${formatUnits(i.on_order)} + ${formatUnits(i.in_draft)} = ${formatUnits(b.inventory_position)}`} />
            <Row label="Order quantity" formula="max(0, ⌈target − position⌉)" value={formatUnits(b.order_quantity)} strong />
            <Row label="Order value" formula="quantity × unit cost" value={<span className="inline-flex items-center gap-1">{formatMoney(value)} <SyntheticBadge what="The unit cost" /></span>} />
          </tbody>
        </table>
        <p className="mt-2 text-xs text-slate-500">
          Covers {formatDate(rec.details.period_from)} – {formatDate(rec.details.period_to)}. Reorder point (lead-time demand + safety stock over L):{' '}
          {formatUnits(rec.details.reorder_point, 1)}
          {rec.details.below_reorder_point ? ' — stock plus open orders is below it.' : '.'}
          {rec.details.drafts?.length ? ` Already in draft purchase order(s): ${rec.details.drafts.map((d) => `PO-${String(d).padStart(6, '0')}`).join(', ')}.` : ''}
        </p>
        {rec.details.drivers?.length > 0 && (
          <div className="mt-3">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Main forecast drivers</h4>
            <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-slate-700">
              {rec.details.drivers.map((d) => (
                <li key={d}>{d}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
        <label htmlFor={`sl-${rec.id}`} className="label">
          Service level: {(level * 100).toFixed(1).replace(/\.0$/, '')}%
        </label>
        <input
          id={`sl-${rec.id}`}
          type="range"
          min={0.8}
          max={0.99}
          step={0.005}
          value={level}
          onChange={(e) => setLevel(Number(e.target.value))}
          className="w-full accent-indigo-600"
        />
        <div className="flex justify-between text-[11px] text-slate-500">
          <span>80%</span>
          <span>99%</span>
        </div>
        <p className="mt-2 text-xs text-slate-600">
          The chance of not running out before the next order arrives. Higher means more safety stock and a bigger order.
        </p>
        <div className="mt-2 flex items-center gap-2 text-sm">
          {recalc.isFetching && <Spinner className="text-indigo-600" />}
          <span>
            Safety stock <strong className="tabular-nums">{formatUnits(b.safety_stock, 1)}</strong>, order{' '}
            <strong className="tabular-nums">{formatUnits(b.order_quantity)}</strong>
          </span>
        </div>
        {recalc.isError && <p className="mt-1 text-xs text-red-600">{errorMessage(recalc.error)}</p>}
        <div className="mt-3 flex gap-2">
          {onUseQuantity && rec.status === 'OPEN' && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => onUseQuantity(b.order_quantity)} disabled={b.order_quantity < 1}>
              Use {formatUnits(b.order_quantity)}
            </button>
          )}
          {changed && (
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLevel(initial)}>
              Reset
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
