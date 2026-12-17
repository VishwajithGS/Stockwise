import { useState } from 'react'

import FormField from '../components/FormField'
import Modal from '../components/Modal'
import Pagination from '../components/Pagination'
import { EmptyState, ErrorAlert, LoadingState, PageHeader, Spinner, SyntheticBadge } from '../components/ui'
import { useDebounce } from '../hooks/useDebounce'
import { useCreateSupplier, useDeleteSupplier, useSuppliers, useUpdateSupplier } from '../hooks/useSuppliers'
import { errorMessage, fieldErrors } from '../lib/api'

const PAGE_SIZE = 20
const EMPTY = { name: '', contact_name: '', email: '', phone: '', avg_lead_time_days: '7', lead_time_std_days: '0', is_synthetic: false }

function SupplierFormModal({ supplier, open, onClose }) {
  const isEdit = !!supplier
  const [form, setForm] = useState(() =>
    supplier
      ? {
          ...EMPTY,
          ...Object.fromEntries(Object.entries(supplier).map(([k, v]) => [k, v ?? ''])),
          avg_lead_time_days: String(supplier.avg_lead_time_days),
          lead_time_std_days: String(supplier.lead_time_std_days),
          is_synthetic: supplier.is_synthetic,
        }
      : EMPTY,
  )
  const [fields, setFields] = useState({})
  const create = useCreateSupplier()
  const update = useUpdateSupplier()
  const mutation = isEdit ? update : create

  function onSubmit(e) {
    e.preventDefault()
    setFields({})
    const body = {
      name: form.name.trim(),
      contact_name: form.contact_name,
      email: form.email,
      phone: form.phone,
      avg_lead_time_days: Number(form.avg_lead_time_days),
      lead_time_std_days: Number(form.lead_time_std_days),
      is_synthetic: form.is_synthetic,
    }
    const options = { onSuccess: onClose, onError: (err) => setFields(fieldErrors(err)) }
    if (isEdit) update.mutate({ id: supplier.id, body }, options)
    else create.mutate(body, options)
  }

  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }))

  return (
    <Modal
      open={open}
      onClose={onClose}
      size="lg"
      title={isEdit ? `Edit ${supplier.name}` : 'New supplier'}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" form="supplier-form" className="btn btn-primary" disabled={mutation.isPending}>
            {mutation.isPending && <Spinner />} {isEdit ? 'Save changes' : 'Create supplier'}
          </button>
        </>
      }
    >
      <form id="supplier-form" onSubmit={onSubmit} className="space-y-4">
        <ErrorAlert>{mutation.isError && errorMessage(mutation.error)}</ErrorAlert>
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label="Name" required value={form.name} onChange={set('name')} error={fields.name} autoFocus className="sm:col-span-2" />
          <FormField label="Contact name" value={form.contact_name} onChange={set('contact_name')} error={fields.contact_name} />
          <FormField label="Email" type="email" value={form.email} onChange={set('email')} error={fields.email} />
          <FormField label="Phone" value={form.phone} onChange={set('phone')} error={fields.phone} />
          <div />
          <FormField
            label="Average lead time (days)"
            type="number"
            min="0"
            max="365"
            step="0.1"
            required
            value={form.avg_lead_time_days}
            onChange={set('avg_lead_time_days')}
            error={fields.avg_lead_time_days}
          />
          <FormField
            label="Lead time std. deviation (days)"
            type="number"
            min="0"
            max="365"
            step="0.1"
            required
            value={form.lead_time_std_days}
            onChange={set('lead_time_std_days')}
            error={fields.lead_time_std_days}
            hint="How much the lead time varies."
          />
        </div>
        <label className="flex items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={form.is_synthetic} onChange={set('is_synthetic')} className="h-4 w-4 rounded border-slate-300" />
          Synthetic supplier (generated for the simulation, not real data)
        </label>
      </form>
    </Modal>
  )
}

export default function SuppliersPage() {
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const debounced = useDebounce(search)
  const query = useSuppliers({ search: debounced, page, page_size: PAGE_SIZE })
  const remove = useDeleteSupplier()
  // null = closed, 'new' = create, object = edit
  const [editing, setEditing] = useState(null)

  function onDelete(s) {
    if (!window.confirm(`Delete supplier "${s.name}"?`)) return
    remove.mutate(s.id)
  }

  return (
    <>
      <PageHeader
        title="Suppliers"
        subtitle="Lead times feed the reorder engine in later phases."
        actions={
          <button type="button" className="btn btn-primary" onClick={() => setEditing('new')}>
            New supplier
          </button>
        }
      />

      <div className="card mb-4 p-4">
        <input
          className="input max-w-sm"
          type="search"
          placeholder="Search name, contact or email…"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setPage(1)
          }}
          aria-label="Search suppliers"
        />
      </div>

      {remove.isError && (
        <div className="mb-4">
          <ErrorAlert>{errorMessage(remove.error)}</ErrorAlert>
        </div>
      )}

      <div className="card overflow-hidden">
        {query.isError ? (
          <div className="p-4">
            <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
          </div>
        ) : query.isPending ? (
          <LoadingState />
        ) : query.data.items.length === 0 ? (
          <EmptyState title="No suppliers found">{search ? 'Try a different search.' : 'Add your first supplier.'}</EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">Name</th>
                  <th className="th">Contact</th>
                  <th className="th text-right">Lead time (days)</th>
                  <th className="th text-right">Products</th>
                  <th className="th text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {query.data.items.map((s) => (
                  <tr key={s.id} className="hover:bg-slate-50">
                    <td className="td font-medium text-slate-900">
                      <span className="inline-flex items-center gap-2">
                        {s.name}
                        {s.is_synthetic && <SyntheticBadge what="This supplier and its lead times" />}
                      </span>
                    </td>
                    <td className="td">
                      <div>{s.contact_name || <span className="text-slate-400">—</span>}</div>
                      <div className="text-xs text-slate-500">{[s.email, s.phone].filter(Boolean).join(' · ')}</div>
                    </td>
                    <td className="td text-right tabular-nums">
                      {s.avg_lead_time_days} <span className="text-slate-400">± {s.lead_time_std_days}</span>
                    </td>
                    <td className="td text-right tabular-nums">{s.product_count}</td>
                    <td className="td text-right">
                      <div className="inline-flex gap-1">
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(s)}>
                          Edit
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm text-red-600"
                          onClick={() => onDelete(s)}
                          disabled={remove.isPending}
                          title={s.product_count ? 'Reassign its products before deleting' : undefined}
                        >
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {query.data && query.data.total > 0 && <Pagination page={page} pageSize={PAGE_SIZE} total={query.data.total} onPageChange={setPage} />}
      </div>

      {editing && (
        <SupplierFormModal
          key={editing === 'new' ? 'new' : editing.id}
          open
          supplier={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}
