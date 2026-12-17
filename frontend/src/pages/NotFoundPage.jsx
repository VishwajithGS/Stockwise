import { Link } from 'react-router'

export default function NotFoundPage() {
  return (
    <div className="card mx-auto mt-10 max-w-md px-6 py-12 text-center">
      <div className="text-4xl font-bold text-slate-300">404</div>
      <h1 className="mt-2 text-lg font-semibold text-slate-900">Page not found</h1>
      <Link to="/" className="btn btn-primary mt-6">
        Back to dashboard
      </Link>
    </div>
  )
}
