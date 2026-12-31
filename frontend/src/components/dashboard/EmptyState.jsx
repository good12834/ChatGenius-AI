export default function EmptyState({
  icon: Icon,
  title,
  description,
  action = null,
  className = "",
}) {
  return (
    <div
      className={`flex flex-col items-center justify-center px-6 py-12 text-center ${className}`}
    >
      {Icon && (
        <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl border border-dash-border bg-dash-elevated text-dash-muted">
          <Icon size={22} aria-hidden="true" />
        </div>
      )}
      <h3 className="text-base font-medium text-dash-text">{title}</h3>
      {description && (
        <p className="mt-1.5 max-w-md text-sm text-dash-muted">{description}</p>
      )}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}
