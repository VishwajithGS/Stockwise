import { useId } from 'react'

/**
 * Label + control + error/hint. Pass an input element as children, or use the
 * default <input> by passing input props.
 */
export default function FormField({ label, error, hint, children, className = '', ...inputProps }) {
  const id = useId()
  return (
    <div className={className}>
      {label && (
        <label htmlFor={id} className="label">
          {label}
        </label>
      )}
      {children ? (
        <div id={id}>{children}</div>
      ) : (
        <input id={id} className="input" aria-invalid={!!error} {...inputProps} />
      )}
      {error ? (
        <p className="mt-1 text-xs text-red-600">{error}</p>
      ) : (
        hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>
      )}
    </div>
  )
}

export function SelectField({ label, error, hint, className = '', children, ...selectProps }) {
  const id = useId()
  return (
    <div className={className}>
      {label && (
        <label htmlFor={id} className="label">
          {label}
        </label>
      )}
      <select id={id} className="input" aria-invalid={!!error} {...selectProps}>
        {children}
      </select>
      {error ? (
        <p className="mt-1 text-xs text-red-600">{error}</p>
      ) : (
        hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>
      )}
    </div>
  )
}
