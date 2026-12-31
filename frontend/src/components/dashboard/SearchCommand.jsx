import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { CornerDownLeft, Search } from "lucide-react";
import {
  DASHBOARD_NAV_GROUPS,
  DASHBOARD_QUICK_ACTIONS,
  resolveDestination,
} from "../../data/dashboardNavigation";

function buildSearchEntries() {
  const navigationEntries = DASHBOARD_NAV_GROUPS.flatMap((group) =>
    group.items
      .filter(
        (item) =>
          item.status !== "planned" && Boolean(resolveDestination(item))
      )
      .map((item) => ({
        id: `nav:${item.id}`,
        label: item.label,
        icon: item.icon,
        group: group.label,
        legacy: item.status === "legacy",
        destination: resolveDestination(item),
        keywords: item.keywords || [],
      }))
  );

  const actionEntries = DASHBOARD_QUICK_ACTIONS.filter(
    (action) =>
      action.status !== "planned" && Boolean(resolveDestination(action))
  ).map((action) => ({
    id: `action:${action.id}`,
    label: action.label,
    icon: action.icon,
    group: "Quick actions",
    legacy: action.status === "legacy",
    destination: resolveDestination(action),
    keywords: action.keywords || [],
  }));

  return [...navigationEntries, ...actionEntries];
}

const SEARCH_ENTRIES = buildSearchEntries();

export default function SearchCommand({ open, onClose }) {
  const navigate = useNavigate();
  const dialogRef = useRef(null);
  const inputRef = useRef(null);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);

  const normalizedQuery = query.trim().toLowerCase();
  const results = normalizedQuery
    ? SEARCH_ENTRIES.filter((entry) =>
        `${entry.label} ${entry.group} ${entry.keywords.join(" ")}`
          .toLowerCase()
          .includes(normalizedQuery)
      )
    : SEARCH_ENTRIES;
  const safeActiveIndex = results.length
    ? Math.min(activeIndex, results.length - 1)
    : -1;

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && !dialog.open) {
      try {
        dialog.showModal();
      } catch {
        // Ignore browsers that cannot open the dialog in this state.
      }
      inputRef.current?.focus();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  function closePalette() {
    setQuery("");
    setActiveIndex(0);
    onClose?.();
  }

  function handleSelect(entry) {
    if (!entry?.destination) return;
    navigate(entry.destination);
    closePalette();
  }

  function handleKeyDown(event) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((index) =>
        results.length
          ? (Math.min(index, results.length - 1) + 1) % results.length
          : 0
      );
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((index) =>
        results.length
          ? (Math.max(index, 0) - 1 + results.length) % results.length
          : 0
      );
    } else if (event.key === "Home") {
      event.preventDefault();
      setActiveIndex(0);
    } else if (event.key === "End") {
      event.preventDefault();
      setActiveIndex(Math.max(results.length - 1, 0));
    } else if (event.key === "Enter") {
      event.preventDefault();
      const selected = results[safeActiveIndex];
      if (selected) handleSelect(selected);
    } else if (event.key === "Escape") {
      event.preventDefault();
      closePalette();
    }
  }

  const activeOptionId =
    safeActiveIndex >= 0
      ? `dashboard-search-option-${safeActiveIndex}`
      : undefined;

  return (
    <dialog
      ref={dialogRef}
      aria-label="Search pages and actions"
      onCancel={(event) => {
        event.preventDefault();
        closePalette();
      }}
      onClick={(event) => {
        if (event.target === dialogRef.current) closePalette();
      }}
      className="m-auto max-h-[min(80vh,640px)] w-[min(92vw,640px)] max-w-none overflow-hidden rounded-dash-card border border-dash-border bg-dash-card p-0 text-dash-text shadow-dash-card backdrop:bg-black/60 backdrop:backdrop-blur-sm"
    >
      <div className="flex flex-col">
        <div className="flex items-center gap-3 border-b border-dash-border px-4 py-3">
          <Search size={18} aria-hidden="true" className="shrink-0 text-dash-muted" />
          <input
            ref={inputRef}
            type="text"
            role="combobox"
            aria-label="Search pages and actions"
            aria-expanded="true"
            aria-controls="dashboard-search-listbox"
            aria-autocomplete="list"
            aria-activedescendant={activeOptionId}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActiveIndex(0);
            }}
            onKeyDown={handleKeyDown}
            placeholder="Search pages and actions…"
            className="min-w-0 flex-1 bg-transparent text-sm text-dash-text placeholder:text-dash-muted focus:outline-none"
          />
          <kbd className="rounded-md border border-dash-border bg-dash-elevated px-1.5 py-0.5 font-sans text-[10px] text-dash-muted">
            Esc
          </kbd>
        </div>

        <div
          id="dashboard-search-listbox"
          role="listbox"
          aria-label="Search results"
          className="max-h-[min(60vh,440px)] overflow-y-auto p-2"
        >
          {results.length === 0 ? (
            <p className="px-3 py-8 text-center text-sm text-dash-muted">
              No matching pages or actions.
            </p>
          ) : (
            results.map((entry, index) => {
              const Icon = entry.icon;
              const showGroupLabel =
                index === 0 || results[index - 1].group !== entry.group;
              const isActive = index === safeActiveIndex;

              return (
                <div key={entry.id}>
                  {showGroupLabel && (
                    <div
                      role="presentation"
                      className="px-3 pb-1 pt-3 text-[10px] font-semibold uppercase tracking-[0.16em] text-dash-muted first:pt-1"
                    >
                      {entry.group}
                    </div>
                  )}
                  <div
                    id={`dashboard-search-option-${index}`}
                    role="option"
                    aria-selected={isActive}
                    tabIndex={-1}
                    onMouseEnter={() => setActiveIndex(index)}
                    onMouseDown={(event) => {
                      event.preventDefault();
                      handleSelect(entry);
                    }}
                    className={`flex cursor-pointer items-start gap-3 rounded-xl px-3 py-2.5 transition-colors duration-150 motion-reduce:transition-none ${
                      isActive ? "bg-dash-elevated" : "hover:bg-dash-elevated/60"
                    }`}
                  >
                    <span
                      className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${
                        isActive
                          ? "bg-dash-accent/15 text-dash-accent"
                          : "bg-dash-elevated text-dash-muted"
                      }`}
                    >
                      <Icon size={16} aria-hidden="true" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="truncate text-sm font-medium text-dash-text">
                          {entry.label}
                        </span>
                        {entry.legacy && (
                          <span className="rounded-full border border-dash-border bg-dash-card px-2 py-0.5 text-[10px] font-medium text-dash-muted">
                            Opens current page
                          </span>
                        )}
                      </span>
                      <span className="mt-0.5 block truncate text-xs text-dash-muted">
                        {entry.group}
                      </span>
                    </span>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <div className="hidden items-center justify-between gap-3 border-t border-dash-border px-4 py-2.5 text-[11px] text-dash-muted sm:flex">
          <div className="flex items-center gap-4">
            <span className="inline-flex items-center gap-1.5">
              <kbd className="rounded border border-dash-border bg-dash-elevated px-1.5 py-0.5 font-sans text-[10px]">
                ↑
              </kbd>
              <kbd className="rounded border border-dash-border bg-dash-elevated px-1.5 py-0.5 font-sans text-[10px]">
                ↓
              </kbd>
              Navigate
            </span>
            <span className="inline-flex items-center gap-1.5">
              <CornerDownLeft size={12} aria-hidden="true" />
              Open
            </span>
          </div>
          <span>Esc to close</span>
        </div>
      </div>
    </dialog>
  );
}
