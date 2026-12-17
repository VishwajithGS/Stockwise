import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router'

import FormField from '../components/FormField'
import { ErrorAlert, LoadingState, Spinner } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useSetupStatus } from '../hooks/useClock'
import { errorMessage } from '../lib/api'

export function AuthShell({ title, subtitle, children }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center text-center">
          <img src="/favicon.svg" alt="" className="mb-3 h-10 w-10" />
          <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
          {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
        </div>
        <div className="card p-6">{children}</div>
      </div>
    </div>
  )
}

export default function LoginPage() {
  const { user, login } = useAuth()
  const setup = useSetupStatus()
  const navigate = useNavigate()
  const location = useLocation()
  const [form, setForm] = useState({ email: '', password: '' })
  const [error, setError] = useState(null)
  const [submitting, setSubmitting] = useState(false)

  const from = location.state?.from?.pathname || '/'

  if (user) return <Navigate to={from} replace />
  if (setup.isPending) return <LoadingState />
  if (setup.data?.needs_setup) return <Navigate to="/setup" replace />

  async function onSubmit(e) {
    e.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      await login(form.email.trim(), form.password)
      navigate(from, { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setSubmitting(false)
    }
  }

  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }))

  return (
    <AuthShell title="Sign in to StockWise" subtitle="Predictive inventory decisions">
      <form onSubmit={onSubmit} className="space-y-4">
        <ErrorAlert>{error}</ErrorAlert>
        <FormField label="Email" type="email" autoComplete="email" required value={form.email} onChange={set('email')} autoFocus />
        <FormField label="Password" type="password" autoComplete="current-password" required value={form.password} onChange={set('password')} />
        <button type="submit" className="btn btn-primary w-full" disabled={submitting}>
          {submitting && <Spinner />} Sign in
        </button>
      </form>
    </AuthShell>
  )
}
