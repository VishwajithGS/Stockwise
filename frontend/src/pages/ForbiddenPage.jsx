import { Link } from 'react-router'

export default function ForbiddenPage() {
  return (
    <div className="card mx-auto mt-10 max-w-md px-6 py-12 text-center">
      <div className="text-4xl font-bold text-slate-300">403</div>
      <h1 className="mt-2 text-lg font-semibold text-slate-900">You don't have access to this page</h1>
      <p className="mt-1 text-sm text-slate-500">Ask an owner if you need access.</p>
      <Link to="/" className="btn btn-primary mt-6">
        Back to dashboard
      </Link>
    </div>
  )
}
