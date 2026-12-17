import { useState } from 'react'

import FormField, { SelectField } from '../components/FormField'
import Modal from '../components/Modal'
import { Badge, EmptyState, ErrorAlert, LoadingState, PageHeader, Spinner, StatusBadge } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useCreateUser, useUpdateUser, useUsers } from '../hooks/useUsers'
import { errorMessage, fieldErrors } from '../lib/api'
import { formatDate } from '../lib/format'
import { ROLE_LABELS, ROLES } from '../lib/roles'

const EMPTY = { name: '', email: '', password: '', role: ROLES.SALES_STAFF }

function CreateUserModal({ open, onClose }) {
  const [form, setForm] = useState(EMPTY)
  const [fields, setFields] = useState({})
  const create = useCreateUser()

  function close() {
    setForm(EMPTY)
    setFields({})
    create.reset()
    onClose()
  }

  function onSubmit(e) {
    e.preventDefault()
    setFields({})
    create.mutate({ ...form, email: form.email.trim() }, { onSuccess: close, onError: (err) => setFields(fieldErrors(err)) })
  }

  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }))

  return (
    <Modal
      open={open}
      onClose={close}
      title="Add user"
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={close}>
            Cancel
          </button>
          <button type="submit" form="user-form" className="btn btn-primary" disabled={create.isPending}>
            {create.isPending && <Spinner />} Create user
          </button>
        </>
      }
    >
      <form id="user-form" onSubmit={onSubmit} className="space-y-4">
        <ErrorAlert>{create.isError && errorMessage(create.error)}</ErrorAlert>
        <FormField label="Name" required value={form.name} onChange={set('name')} error={fields.name} autoFocus />
        <FormField label="Email" type="email" required value={form.email} onChange={set('email')} error={fields.email} />
        <FormField
          label="Temporary password"
          type="password"
          autoComplete="new-password"
          required
          minLength={8}
          value={form.password}
          onChange={set('password')}
          error={fields.password}
          hint="At least 8 characters. Share it with the user securely."
        />
        <SelectField label="Role" value={form.role} onChange={set('role')} error={fields.role}>
          {Object.values(ROLES).map((r) => (
            <option key={r} value={r}>
              {ROLE_LABELS[r]}
            </option>
          ))}
        </SelectField>
      </form>
    </Modal>
  )
}

export default function UsersPage() {
  const { user: me } = useAuth()
  const query = useUsers()
  const update = useUpdateUser()
  const [creating, setCreating] = useState(false)

  function changeRole(u, role) {
    update.mutate({ id: u.id, body: { role } })
  }

  function toggleActive(u) {
    if (u.is_active && !window.confirm(`Deactivate ${u.name}? They will no longer be able to log in.`)) return
    update.mutate({ id: u.id, body: { is_active: !u.is_active } })
  }

  return (
    <>
      <PageHeader
        title="Users"
        subtitle="Owners manage who can use StockWise and what they can do."
        actions={
          <button type="button" className="btn btn-primary" onClick={() => setCreating(true)}>
            Add user
          </button>
        }
      />

      {update.isError && (
        <div className="mb-4">
          <ErrorAlert>{errorMessage(update.error)}</ErrorAlert>
        </div>
      )}

      <div className="card overflow-hidden">
        {query.isError ? (
          <div className="p-4">
            <ErrorAlert onRetry={query.refetch}>{errorMessage(query.error)}</ErrorAlert>
          </div>
        ) : query.isPending ? (
          <LoadingState />
        ) : query.data.length === 0 ? (
          <EmptyState title="No users" />
        ) : (
          <table className="min-w-full divide-y divide-slate-200">
            <thead className="bg-slate-50">
              <tr>
                <th className="th">Name</th>
                <th className="th">Email</th>
                <th className="th">Role</th>
                <th className="th">Status</th>
                <th className="th">Added</th>
                <th className="th text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {query.data.map((u) => (
                <tr key={u.id} className={u.is_active ? '' : 'bg-slate-50/60 text-slate-400'}>
                  <td className="td font-medium text-slate-900">
                    {u.name} {u.id === me.id && <Badge tone="indigo">You</Badge>}
                  </td>
                  <td className="td">{u.email}</td>
                  <td className="td">
                    <select
                      className="input py-1"
                      value={u.role}
                      onChange={(e) => changeRole(u, e.target.value)}
                      disabled={update.isPending}
                      aria-label={`Role for ${u.name}`}
                    >
                      {Object.values(ROLES).map((r) => (
                        <option key={r} value={r}>
                          {ROLE_LABELS[r]}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td className="td">
                    <StatusBadge active={u.is_active} />
                  </td>
                  <td className="td whitespace-nowrap">{formatDate(u.created_at)}</td>
                  <td className="td text-right">
                    <button type="button" className={`btn btn-ghost btn-sm ${u.is_active ? 'text-red-600' : ''}`} onClick={() => toggleActive(u)} disabled={update.isPending}>
                      {u.is_active ? 'Deactivate' : 'Reactivate'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <CreateUserModal open={creating} onClose={() => setCreating(false)} />
    </>
  )
}
