import { useEffect, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import Sidebar from "../components/dashboard/Sidebar";
import MobileNavigation from "../components/dashboard/MobileNavigation";
import SearchCommand from "../components/dashboard/SearchCommand";
import Topbar from "../components/dashboard/Topbar";

const SIDEBAR_STORAGE_KEY = "cg.dashboard.sidebar-collapsed";

function readSidebarPreference() {
  try {
    const stored = window.sessionStorage.getItem(SIDEBAR_STORAGE_KEY);
    if (stored === "1" || stored === "0") return stored;
  } catch {
    // Ignore storage access failures (for example, private browsing).
  }

  return null;
}

function getInitialSidebarState() {
  const stored = readSidebarPreference();
  if (stored !== null) {
    return { collapsed: stored === "1", explicit: true };
  }

  const isDesktop =
    typeof window !== "undefined" &&
    window.matchMedia("(min-width: 1280px)").matches;

  return { collapsed: !isDesktop, explicit: false };
}

export default function DashboardLayout() {
  const location = useLocation();
  const [sidebar, setSidebar] = useState(getInitialSidebarState);
  const [mobileMenu, setMobileMenu] = useState({
    open: false,
    pathname: location.pathname,
  });
  const [searchOpen, setSearchOpen] = useState(false);
  const mobileOpen =
    mobileMenu.open && mobileMenu.pathname === location.pathname;

  useEffect(() => {
    const mediaQuery = window.matchMedia("(min-width: 1280px)");

    function handleBreakpointChange(event) {
      setSidebar((previous) => {
        if (previous.explicit) return previous;
        const collapsed = !event.matches;
        if (previous.collapsed === collapsed) return previous;
        return { collapsed, explicit: false };
      });
    }

    mediaQuery.addEventListener("change", handleBreakpointChange);
    return () => {
      mediaQuery.removeEventListener("change", handleBreakpointChange);
    };
  }, []);

  useEffect(() => {
    if (!sidebar.explicit) return;

    try {
      window.sessionStorage.setItem(
        SIDEBAR_STORAGE_KEY,
        sidebar.collapsed ? "1" : "0"
      );
    } catch {
      // Ignore storage access failures (for example, private browsing).
    }
  }, [sidebar.collapsed, sidebar.explicit]);

  useEffect(() => {
    function handleGlobalKeyDown(event) {
      if (
        (event.ctrlKey || event.metaKey) &&
        event.key.toLowerCase() === "k"
      ) {
        event.preventDefault();
        setSearchOpen(true);
      }
    }

    window.addEventListener("keydown", handleGlobalKeyDown);
    return () => {
      window.removeEventListener("keydown", handleGlobalKeyDown);
    };
  }, []);

  function toggleCollapsed() {
    setSidebar((previous) => ({
      collapsed: !previous.collapsed,
      explicit: true,
    }));
  }

  return (
    <div className="dashboard-shell relative isolate h-dvh overflow-hidden bg-dash-bg text-dash-text">
      <a
        href="#dashboard-main"
        className="sr-only rounded-lg bg-dash-elevated px-4 py-2 text-sm font-medium text-dash-text focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:ring-2 focus:ring-dash-accent"
      >
        Skip to dashboard content
      </a>

      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 z-0 bg-[radial-gradient(circle_at_top_left,rgba(139,92,246,0.10),transparent_40%),radial-gradient(circle_at_bottom_right,rgba(59,130,246,0.08),transparent_40%)]"
      />

      <div className="relative z-10 flex h-dvh">
        <Sidebar
          className="hidden md:flex"
          collapsed={sidebar.collapsed}
          onToggleCollapsed={toggleCollapsed}
        />

        <div className="flex min-w-0 flex-1 flex-col">
          <Topbar
            onOpenMobile={() =>
              setMobileMenu({ open: true, pathname: location.pathname })
            }
            onOpenSearch={() => setSearchOpen(true)}
          />
          <main
            id="dashboard-main"
            tabIndex={-1}
            className="min-h-0 flex-1 overflow-y-auto focus:outline-none"
          >
            <Outlet />
          </main>
        </div>
      </div>

      <MobileNavigation
        open={mobileOpen}
        onClose={() =>
          setMobileMenu({ open: false, pathname: location.pathname })
        }
      />
      <SearchCommand open={searchOpen} onClose={() => setSearchOpen(false)} />
    </div>
  );
}
