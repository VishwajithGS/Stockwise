import { useState } from 'react'
import { Navigate, useNavigate } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'

import FormField from '../components/FormField'
import { ErrorAlert, LoadingState, Spinner } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useSetupStatus } from '../hooks/useClock'
import { authApi, errorMessage, fieldErrors } from '../lib/api'
import { AuthShell } from './LoginPage'

/** First run only: creates the OWNER account, then signs in. */
export default function SetupOwnerPage() {
  const { user, login } = useAuth()
  const setup = useSetupStatus()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [form, setForm] = useState({ name: '', email: '', password: '', confirm: '' })
  const [error, setError] = useState(null)
  const [fields, setFields] = useState({})
  const [submitting, setSubmitting] = useState(false)

  if (user) return <Navigate to="/" replace />
  if (setup.isPending) return <LoadingState />
  if (setup.data && !setup.data.needs_setup) return <Navigate to="/login" replace />

  async function onSubmit(e) {
    e.preventDefault()
    setError(null)
    setFields({})
    if (form.password !== form.confirm) {
      setFields({ confirm: 'Passwords do not match.' })
      return
    }
    setSubmitting(true)
    try {
      await authApi.register({ name: form.name, email: form.email.trim(), password: form.password })
      await login(form.email.trim(), form.password)
      queryClient.setQueryData(['setup-status'], { needs_setup: false })
      navigate('/', { replace: true })
    } catch (err) {
      setError(errorMessage(err))
      setFields(fieldErrors(err))
    } finally {
      setSubmitting(false)
    }
  }

  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }))

  return (
    <AuthShell title="Set up StockWise" subtitle="Create the owner account. You can add your team afterwards.">
      <form onSubmit={onSubmit} className="space-y-4">
        <ErrorAlert>{error}</ErrorAlert>
        <FormField label="Your name" required value={form.name} onChange={set('name')} error={fields.name} autoFocus />
        <FormField label="Email" type="email" required value={form.email} onChange={set('email')} error={fields.email} />
        <FormField
          label="Password"
          type="password"
          autoComplete="new-password"
          required
          minLength={8}
          value={form.password}
          onChange={set('password')}
          error={fields.password}
          hint="At least 8 characters."
        />
        <FormField label="Confirm password" type="password" autoComplete="new-password" required value={form.confirm} onChange={set('confirm')} error={fields.confirm} />
        <button type="submit" className="btn btn-primary w-full" disabled={submitting}>
          {submitting && <Spinner />} Create owner account
        </button>
      </form>
    </AuthShell>
  )
}
