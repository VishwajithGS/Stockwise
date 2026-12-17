import { Navigate, Outlet, useLocation } from 'react-router'

import { useAuth } from '../hooks/useAuth'
import ForbiddenPage from '../pages/ForbiddenPage'
import { LoadingState } from './ui'

/**
 * Requires a logged-in user. With `roles`, also requires one of those roles;
 * otherwise shows the Forbidden page (e.g. when a URL is typed directly).
 */
export default function ProtectedRoute({ roles, children }) {
  const { user, isLoading, can } = useAuth()
  const location = useLocation()

  if (isLoading) return <LoadingState label="Checking your session…" />
  if (!user) return <Navigate to="/login" replace state={{ from: location }} />
  if (roles && !can(roles)) return <ForbiddenPage />
  return children ?? <Outlet />
}
