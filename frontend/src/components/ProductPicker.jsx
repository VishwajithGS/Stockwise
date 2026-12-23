import { useEffect, useRef, useState } from 'react'

import { useDebounce } from '../hooks/useDebounce'
import { useProducts } from '../hooks/useProducts'
import { formatMoney, formatNumber } from '../lib/format'
import { Spinner } from './ui'

/**
 * Search active products by SKU or name and pick one. `filters` narrows the
 * search (for example { supplier_id }); `excludeIds` hides products already chosen.
 */
export default function ProductPicker({ onPick, filters = {}, excludeIds = [], placeholder = 'Search SKU or name…', disabled, showCost = false, id }) {
  const [text, setText] = useState('')
  const [open, setOpen] = useState(false)
  const search = useDebounce(text.trim())
  const box = useRef(null)

  const query = useProducts({ search, status: 'active', sort: 'name', page_size: 10, ...filters }, { enabled: open && !disabled })
  const items = (query.data?.items ?? []).filter((p) => !excludeIds.includes(p.id))

  useEffect(() => {
    if (!open) return
    const onClick = (e) => box.current && !box.current.contains(e.target) && setOpen(false)
    document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [open])

  function pick(p) {
    onPick(p)
    setText('')
    setOpen(false)
  }

  return (
    <div className="relative" ref={box}>
      <input
        id={id}
        className="input"
        type="search"
        placeholder={placeholder}
        value={text}
        disabled={disabled}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setText(e.target.value)
          setOpen(true)
        }}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setOpen(false)
          if (e.key === 'Enter') {
            e.preventDefault()
            if (items.length > 0) pick(items[0])
          }
        }}
        autoComplete="off"
        aria-autocomplete="list"
      />
      {open && !disabled && (
        <ul className="absolute z-20 mt-1 max-h-72 w-full overflow-y-auto rounded-md border border-slate-200 bg-white py-1 shadow-lg" role="listbox">
          {query.isPending ? (
            <li className="flex items-center gap-2 px-3 py-2 text-sm text-slate-500">
              <Spinner /> Searching…
            </li>
          ) : query.isError ? (
            <li className="px-3 py-2 text-sm text-red-600">Could not load products.</li>
          ) : items.length === 0 ? (
            <li className="px-3 py-2 text-sm text-slate-500">No matching active products.</li>
          ) : (
            items.map((p) => (
              <li key={p.id}>
                <button
                  type="button"
                  className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-indigo-50"
                  onClick={() => pick(p)}
                  role="option"
                  aria-selected="false"
                >
                  <span className="min-w-0">
                    <span className="mr-2 font-mono text-xs text-slate-500">{p.sku}</span>
                    <span className="text-slate-900">{p.name}</span>
                  </span>
                  <span className="shrink-0 text-xs text-slate-500">
                    {formatNumber(p.current_stock)} in stock · {formatMoney(showCost ? p.unit_cost : p.unit_price, p.currency)}
                  </span>
                </button>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  )
}
