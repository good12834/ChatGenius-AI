import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ChevronDown, LogOut, Menu, Search } from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import {
  getNavItemForPath,
  getNavTargetById,
  resolveDestination,
} from "../../data/dashboardNavigation";
import { getInitials } from "../../utils/dashboardFormat";

const FOCUS_RING =
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-dash-accent focus-visible:ring-offset-2 focus-visible:ring-offset-dash-bg";

export default function Topbar({ onOpenMobile, onOpenSearch }) {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout } = useAuth();
  const [menuState, setMenuState] = useState({
    open: false,
    pathname: location.pathname,
  });
  const menuRef = useRef(null);
  const triggerRef = useRef(null);
  const menuOpen =
    menuState.open && menuState.pathname === location.pathname;

  const currentItem = getNavItemForPath(location.pathname);
  const pageTitle = currentItem?.label || "Dashboard";
  const displayName = user?.name?.trim() || user?.email || "User";
  const initials = getInitials(user?.name, user?.email);
  const isMac =
    typeof navigator !== "undefined" &&
    /Mac|iPhone|iPad/.test(navigator.userAgent);

  const settingsHref =
    resolveDestination(getNavTargetById("settings")) || "/settings";
  const helpHref = resolveDestination(getNavTargetById("help")) || "/help";

  const closeMenu = useCallback(() => {
    setMenuState({ open: false, pathname: location.pathname });
  }, [location.pathname]);

  useEffect(() => {
    if (!menuOpen) return undefined;

    function handlePointerDown(event) {
      if (menuRef.current && !menuRef.current.contains(event.target)) {
        closeMenu();
      }
    }

    function handleKeyDown(event) {
      if (event.key === "Escape") {
        closeMenu();
        triggerRef.current?.focus();
      }
    }

    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);

    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [closeMenu, menuOpen]);

  async function handleLogout() {
    closeMenu();
    try {
      await logout();
    } finally {
      navigate("/login", { replace: true });
    }
  }

  return (
    <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center gap-3 border-b border-dash-border bg-dash-bg/80 px-4 backdrop-blur-xl sm:px-6">
      <button
        type="button"
        onClick={onOpenMobile}
        aria-label="Open navigation"
        className={`rounded-lg p-2 text-dash-muted transition-colors duration-150 hover:bg-dash-elevated hover:text-dash-text md:hidden motion-reduce:transition-none ${FOCUS_RING}`}
      >
        <Menu size={20} aria-hidden="true" />
      </button>

      <p className="min-w-0 flex-1 truncate text-sm font-semibold text-dash-text">
        {pageTitle}
      </p>

      <div className="flex shrink-0 items-center gap-2">
        <button
          type="button"
          onClick={onOpenSearch}
          aria-label="Search pages and actions"
          aria-haspopup="dialog"
          aria-keyshortcuts="Control+K Meta+K"
          className={`inline-flex items-center gap-2 rounded-xl border border-dash-border bg-dash-card/70 py-2 pl-3 pr-2 text-sm text-dash-muted transition-colors duration-150 hover:border-dash-accent/40 hover:bg-dash-elevated hover:text-dash-text motion-reduce:transition-none ${FOCUS_RING}`}
        >
          <Search size={16} aria-hidden="true" />
          <span className="hidden sm:inline">Search…</span>
          <kbd className="hidden rounded-md border border-dash-border bg-dash-elevated px-1.5 py-0.5 font-sans text-[10px] text-dash-muted lg:inline-flex">
            {isMac ? "⌘ K" : "Ctrl K"}
          </kbd>
        </button>

        {/* Reserved for future notification and theme controls. */}

        <div ref={menuRef} className="relative">
          <button
            ref={triggerRef}
            type="button"
            onClick={() =>
              setMenuState({
                open: !menuOpen,
                pathname: location.pathname,
              })
            }
            aria-label={`Open profile menu for ${displayName}`}
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            className={`flex items-center gap-2 rounded-xl border border-dash-border bg-dash-card/70 p-1 pr-2 text-dash-text transition-colors duration-150 hover:border-dash-accent/40 hover:bg-dash-elevated motion-reduce:transition-none ${FOCUS_RING}`}
          >
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-dash-accent/15 text-xs font-semibold text-dash-accent">
              {initials}
            </span>
            <ChevronDown
              size={14}
              aria-hidden="true"
              className="text-dash-muted"
            />
          </button>

          {menuOpen && (
            <div
              role="menu"
              aria-label="Profile menu"
              className="absolute right-0 z-50 mt-2 w-60 overflow-hidden rounded-xl border border-dash-border bg-dash-card p-1.5 shadow-dash-card"
            >
              <div className="border-b border-dash-border px-2.5 py-2">
                <p className="truncate text-sm font-medium text-dash-text">
                  {displayName}
                </p>
                {user?.email && (
                  <p className="mt-0.5 truncate text-xs text-dash-muted">
                    {user.email}
                  </p>
                )}
              </div>

              <Link
                to={settingsHref}
                role="menuitem"
                onClick={closeMenu}
                className={`mt-1 block rounded-lg px-2.5 py-2 text-sm text-dash-text transition-colors duration-150 hover:bg-dash-elevated motion-reduce:transition-none ${FOCUS_RING}`}
              >
                Settings
              </Link>
              <Link
                to={helpHref}
                role="menuitem"
                onClick={closeMenu}
                className={`block rounded-lg px-2.5 py-2 text-sm text-dash-text transition-colors duration-150 hover:bg-dash-elevated motion-reduce:transition-none ${FOCUS_RING}`}
              >
                Help and Support
              </Link>
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  void handleLogout();
                }}
                className={`mt-1 flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm text-dash-danger transition-colors duration-150 hover:bg-dash-danger/10 motion-reduce:transition-none ${FOCUS_RING}`}
              >
                <LogOut size={15} aria-hidden="true" />
                Sign out
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
