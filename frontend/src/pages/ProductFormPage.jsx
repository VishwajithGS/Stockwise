import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import FormField, { SelectField } from '../components/FormField'
import { ErrorAlert, LoadingState, PageHeader, Spinner } from '../components/ui'
import { useCategories, useCreateCategory } from '../hooks/useCategories'
import { useCreateProduct, useProduct, useUpdateProduct } from '../hooks/useProducts'
import { useSupplierOptions } from '../hooks/useSuppliers'
import { errorMessage, fieldErrors } from '../lib/api'
import { currencyCode } from '../lib/format'

const EMPTY = {
  sku: '',
  name: '',
  category_id: '',
  supplier_id: '',
  unit_price: '',
  unit_cost: '',
  is_synthetic_cost: false,
  service_level: '0.95',
  review_period_days: '7',
  initial_stock: '0',
}

function fromProduct(p) {
  return {
    sku: p.sku,
    name: p.name,
    category_id: p.category_id ?? '',
    supplier_id: p.supplier_id ?? '',
    unit_price: p.unit_price,
    unit_cost: p.unit_cost,
    is_synthetic_cost: p.is_synthetic_cost,
    service_level: String(p.service_level),
    review_period_days: String(p.review_period_days),
  }
}

function toBody(form, isEdit) {
  const body = {
    sku: form.sku.trim(),
    name: form.name.trim(),
    category_id: form.category_id ? Number(form.category_id) : null,
    supplier_id: form.supplier_id ? Number(form.supplier_id) : null,
    unit_price: form.unit_price,
    unit_cost: form.unit_cost,
    is_synthetic_cost: form.is_synthetic_cost,
    service_level: Number(form.service_level),
    review_period_days: Number(form.review_period_days),
  }
  if (!isEdit) body.initial_stock = Number(form.initial_stock || 0)
  return body
}

function NewCategoryInline({ onCreated }) {
  const [name, setName] = useState('')
  const create = useCreateCategory()
  return (
    <div className="mt-2 flex gap-2">
      <input className="input" placeholder="New category name" value={name} onChange={(e) => setName(e.target.value)} />
      <button
        type="button"
        className="btn btn-secondary whitespace-nowrap"
        disabled={!name.trim() || create.isPending}
        onClick={() => create.mutate({ name: name.trim() }, { onSuccess: (c) => { setName(''); onCreated(c) } })}
      >
        Add
      </button>
      {create.isError && <span className="self-center text-xs text-red-600">{errorMessage(create.error)}</span>}
    </div>
  )
}

export default function ProductFormPage() {
  const { id } = useParams()
  const isEdit = !!id
  const navigate = useNavigate()
  const existing = useProduct(id)
  const categories = useCategories()
  const suppliers = useSupplierOptions()
  const create = useCreateProduct()
  const update = useUpdateProduct(id)
  const mutation = isEdit ? update : create

  const [form, setForm] = useState(EMPTY)
  const [fields, setFields] = useState({})
  const [addingCategory, setAddingCategory] = useState(false)

  useEffect(() => {
    if (existing.data) setForm(fromProduct(existing.data))
  }, [existing.data])

  if (isEdit && existing.isPending) return <LoadingState />
  if (isEdit && existing.isError) return <ErrorAlert>{errorMessage(existing.error)}</ErrorAlert>

  function onSubmit(e) {
    e.preventDefault()
    setFields({})
    mutation.mutate(toBody(form, isEdit), {
      onSuccess: (product) => navigate(`/products/${product.id}`),
      onError: (err) => setFields(fieldErrors(err)),
    })
  }

  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }))

  return (
    <>
      <div className="mb-2 text-sm">
        <Link to={isEdit ? `/products/${id}` : '/products'} className="text-slate-500 hover:text-slate-800">
          ← {isEdit ? 'Back to product' : 'Products'}
        </Link>
      </div>
      <PageHeader title={isEdit ? `Edit ${existing.data?.name}` : 'New product'} />

      <form onSubmit={onSubmit} className="card max-w-3xl space-y-6 p-6">
        <ErrorAlert>{mutation.isError && errorMessage(mutation.error)}</ErrorAlert>

        <section className="grid gap-4 sm:grid-cols-2">
          <FormField label="SKU" required value={form.sku} onChange={set('sku')} error={fields.sku} maxLength={64} />
          <FormField label="Name" required value={form.name} onChange={set('name')} error={fields.name} maxLength={255} />
          <div>
            <SelectField label="Category" value={form.category_id} onChange={set('category_id')} error={fields.category_id}>
              <option value="">No category</option>
              {categories.data?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </SelectField>
            {addingCategory ? (
              <NewCategoryInline
                onCreated={(c) => {
                  setForm((f) => ({ ...f, category_id: String(c.id) }))
                  setAddingCategory(false)
                }}
              />
            ) : (
              <button type="button" className="mt-1 text-xs font-medium text-indigo-600 hover:underline" onClick={() => setAddingCategory(true)}>
                + New category
              </button>
            )}
          </div>
          <SelectField label="Supplier" value={form.supplier_id} onChange={set('supplier_id')} error={fields.supplier_id}>
            <option value="">No supplier</option>
            {suppliers.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
                {s.is_synthetic ? ' (synthetic)' : ''}
              </option>
            ))}
          </SelectField>
        </section>

        <section className="grid gap-4 sm:grid-cols-2">
          <FormField label={`Unit price (${currencyCode()})`} type="number" min="0" step="0.01" required value={form.unit_price} onChange={set('unit_price')} error={fields.unit_price} />
          <div>
            <FormField label={`Unit cost (${currencyCode()})`} type="number" min="0" step="0.01" required value={form.unit_cost} onChange={set('unit_cost')} error={fields.unit_cost} />
            <label className="mt-2 flex items-center gap-2 text-sm text-slate-600">
              <input type="checkbox" checked={form.is_synthetic_cost} onChange={set('is_synthetic_cost')} className="h-4 w-4 rounded border-slate-300" />
              This cost is synthetic (generated, not real data)
            </label>
          </div>
        </section>

        <section className="grid gap-4 sm:grid-cols-3">
          <FormField
            label="Service level"
            type="number"
            min="0.5"
            max="0.999"
            step="0.001"
            required
            value={form.service_level}
            onChange={set('service_level')}
            error={fields.service_level}
            hint="Target chance of not running out, e.g. 0.95."
          />
          <FormField
            label="Review period (days)"
            type="number"
            min="1"
            max="365"
            step="1"
            required
            value={form.review_period_days}
            onChange={set('review_period_days')}
            error={fields.review_period_days}
          />
          {!isEdit && (
            <FormField
              label="Opening stock"
              type="number"
              min="0"
              step="1"
              value={form.initial_stock}
              onChange={set('initial_stock')}
              error={fields.initial_stock}
              hint="Recorded as an INITIAL stock movement."
            />
          )}
        </section>

        {isEdit && <p className="text-xs text-slate-500">Stock can't be edited here. Use "Adjust stock" on the product page so the change is recorded.</p>}

        <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
          <Link to={isEdit ? `/products/${id}` : '/products'} className="btn btn-secondary">
            Cancel
          </Link>
          <button type="submit" className="btn btn-primary" disabled={mutation.isPending}>
            {mutation.isPending && <Spinner />} {isEdit ? 'Save changes' : 'Create product'}
          </button>
        </div>
      </form>
    </>
  )
}
