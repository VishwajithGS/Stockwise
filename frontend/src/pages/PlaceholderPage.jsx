import { PageHeader } from '../components/ui'

export default function PlaceholderPage({ title, blurb }) {
  return (
    <>
      <PageHeader title={title} />
      <div className="card flex flex-col items-center px-6 py-16 text-center">
        <div className="mb-3 rounded-full bg-indigo-50 px-3 py-1 text-xs font-semibold uppercase tracking-wide text-indigo-700">
          Coming in a later phase
        </div>
        <p className="max-w-md text-sm text-slate-600">{blurb || 'This page has not been built yet.'}</p>
      </div>
    </>
  )
}
