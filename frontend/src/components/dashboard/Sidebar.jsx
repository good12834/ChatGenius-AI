import { Link, NavLink } from "react-router-dom";
import { PanelLeftClose, PanelLeftOpen, Sparkles, X } from "lucide-react";
import {
  DASHBOARD_NAV_GROUPS,
  resolveDestination,
} from "../../data/dashboardNavigation";

const FOCUS_RING =
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-dash-accent focus-visible:ring-offset-2 focus-visible:ring-offset-dash-sidebar";

export default function Sidebar({
  collapsed = false,
  onToggleCollapsed,
  className = "flex",
  variant = "desktop",
  onNavigate,
  onClose,
}) {
  const isMobile = variant === "mobile";
  const isCollapsed = !isMobile && collapsed;

  return (
    <aside
      id="dashboard-sidebar"
      aria-label="Dashboard navigation"
      className={`${className} h-full shrink-0 flex-col border-r border-dash-border bg-dash-sidebar ${
        isMobile
          ? "w-full"
          : isCollapsed
            ? "w-[76px] motion-safe:transition-[width] motion-safe:duration-200 motion-reduce:transition-none"
            : "w-[272px] motion-safe:transition-[width] motion-safe:duration-200 motion-reduce:transition-none"
      }`}
    >
      <div
        className={`flex shrink-0 border-b border-dash-border ${
          isCollapsed
            ? "flex-col items-center gap-2 px-2 py-3"
            : "min-h-16 items-center justify-between gap-2 px-4 py-3"
        }`}
      >
        <Link
          to="/dashboard"
          onClick={onNavigate}
          aria-label="ChatGenius AI dashboard"
          className={`flex min-w-0 items-center gap-3 rounded-lg ${FOCUS_RING}`}
        >
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-dash-accent to-dash-blue text-white">
            <Sparkles size={18} aria-hidden="true" />
          </span>
          {!isCollapsed && (
            <span className="truncate text-sm font-semibold tracking-tight text-dash-text">
              ChatGenius AI
            </span>
          )}
        </Link>

        {isMobile ? (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close navigation"
            className={`rounded-lg p-2 text-dash-muted transition-colors duration-150 hover:bg-dash-elevated hover:text-dash-text motion-reduce:transition-none ${FOCUS_RING}`}
          >
            <X size={18} aria-hidden="true" />
          </button>
        ) : (
          <button
            type="button"
            onClick={onToggleCollapsed}
            aria-expanded={!isCollapsed}
            aria-controls="dashboard-sidebar"
            aria-label={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            className={`rounded-lg p-2 text-dash-muted transition-colors duration-150 hover:bg-dash-elevated hover:text-dash-text motion-reduce:transition-none ${FOCUS_RING}`}
          >
            {isCollapsed ? (
              <PanelLeftOpen size={18} aria-hidden="true" />
            ) : (
              <PanelLeftClose size={18} aria-hidden="true" />
            )}
          </button>
        )}
      </div>

      <nav
        aria-label="Primary"
        className="min-h-0 flex-1 overflow-y-auto px-3 py-4"
      >
        {DASHBOARD_NAV_GROUPS.map((group, groupIndex) => (
          <div
            key={group.id}
            className={groupIndex === 0 ? "" : isCollapsed ? "mt-3" : "mt-6"}
          >
            {isCollapsed ? (
              <div
                className={`mb-2 ${
                  groupIndex === 0 ? "sr-only" : "border-t border-dash-border pt-3"
                }`}
              >
                <span className="sr-only">{group.label}</span>
              </div>
            ) : (
              <p className="mb-2 px-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-dash-muted">
                {group.label}
              </p>
            )}

            <ul className="space-y-1">
              {group.items.map((item) => {
                const Icon = item.icon;
                const destination = resolveDestination(item);

                if (!destination) {
                  return (
                    <li key={item.id}>
                      <div
                        aria-disabled="true"
                        title={isCollapsed ? `${item.label} – Soon` : undefined}
                        className={`relative flex items-center gap-3 rounded-xl px-2.5 py-2 text-sm font-medium text-dash-muted/60 ${
                          isCollapsed ? "justify-center" : ""
                        }`}
                      >
                        <Icon size={18} aria-hidden="true" className="shrink-0" />
                        <span
                          className={
                            isCollapsed ? "sr-only" : "min-w-0 flex-1 truncate"
                          }
                        >
                          {item.label}
                          {isCollapsed ? " – Soon" : ""}
                        </span>
                        {!isCollapsed && (
                          <span className="rounded-full border border-dash-border bg-dash-elevated px-1.5 py-0.5 text-[10px] font-medium text-dash-muted">
                            Soon
                          </span>
                        )}
                      </div>
                    </li>
                  );
                }

                return (
                  <li key={item.id}>
                    <NavLink
                      to={destination}
                      end={item.end}
                      onClick={onNavigate}
                      title={isCollapsed ? item.label : undefined}
                      aria-label={isCollapsed ? item.label : undefined}
                      className={({ isActive }) =>
                        `relative flex items-center gap-3 rounded-xl px-2.5 py-2 text-sm font-medium transition-colors duration-150 motion-reduce:transition-none ${FOCUS_RING} ${
                          isCollapsed ? "justify-center" : ""
                        } ${
                          isActive
                            ? "bg-dash-accent/10 text-dash-text"
                            : "text-dash-muted hover:bg-dash-elevated hover:text-dash-text"
                        }`
                      }
                    >
                      {({ isActive }) => (
                        <>
                          <span
                            aria-hidden="true"
                            className={`absolute inset-y-2 left-0 w-0.5 rounded-full bg-dash-accent ${
                              isActive ? "opacity-100" : "opacity-0"
                            }`}
                          />
                          <Icon
                            size={18}
                            aria-hidden="true"
                            className={`shrink-0 ${
                              isActive ? "text-dash-accent" : ""
                            }`}
                          />
                          <span
                            className={
                              isCollapsed
                                ? "sr-only"
                                : "min-w-0 flex-1 truncate"
                            }
                          >
                            {item.label}
                          </span>
                        </>
                      )}
                    </NavLink>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
    </aside>
  );
}
