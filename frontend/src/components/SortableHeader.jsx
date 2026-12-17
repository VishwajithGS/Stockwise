/** Table header cell that toggles sort; `sort` uses the API format ("name" / "-name"). */
export default function SortableHeader({ field, label, sort, onSort, align = 'left' }) {
  const active = sort.replace(/^-/, '') === field
  const descending = sort.startsWith('-')
  const next = active && !descending ? `-${field}` : field

  return (
    <th className={`th ${align === 'right' ? 'text-right' : ''}`} aria-sort={active ? (descending ? 'descending' : 'ascending') : 'none'}>
      <button type="button" onClick={() => onSort(next)} className="inline-flex items-center gap-1 uppercase hover:text-slate-800">
        {label}
        <span className={active ? 'text-indigo-600' : 'text-slate-300'}>{active && descending ? '▼' : '▲'}</span>
      </button>
    </th>
  )
}
