import {
  Activity,
  BarChart3,
  Bot,
  Bug,
  Code2,
  Database,
  FileSpreadsheet,
  FileText,
  GitPullRequest,
  History,
  LayoutDashboard,
  LifeBuoy,
  MessageSquare,
  MessagesSquare,
  Plus,
  Search,
  Settings,
  UserRound,
  Workflow,
} from "lucide-react";

export const DASHBOARD_NAV_GROUPS = [
  {
    id: "workspace",
    label: "Workspace",
    items: [
      {
        id: "overview",
        label: "Overview",
        icon: LayoutDashboard,
        to: "/dashboard",
        status: "available",
        end: true,
        keywords: ["home", "summary", "dashboard"],
      },
      {
        id: "chat",
        label: "AI Chat",
        icon: MessageSquare,
        to: "/dashboard/chat",
        legacyTo: "/chat",
        status: "legacy",
        keywords: ["assistant", "model", "messages"],
      },
      {
        id: "conversations",
        label: "Conversations",
        icon: MessagesSquare,
        to: "/dashboard/conversations",
        status: "planned",
        keywords: ["chats", "history", "threads"],
      },
    ],
  },
  {
    id: "intelligence",
    label: "AI Intelligence",
    items: [
      {
        id: "agents",
        label: "AI Agents",
        icon: Bot,
        to: "/dashboard/agents",
        legacyTo: "/agents",
        status: "legacy",
        keywords: ["automation", "runs", "tasks"],
      },
      {
        id: "research",
        label: "Research",
        icon: Search,
        to: "/dashboard/research",
        status: "planned",
        keywords: ["web", "sources", "discovery"],
      },
      {
        id: "knowledge",
        label: "Knowledge Base",
        icon: Database,
        to: "/dashboard/knowledge",
        legacyTo: "/knowledge-bases",
        status: "legacy",
        keywords: ["collections", "documents", "retrieval"],
      },
      {
        id: "documents",
        label: "Documents",
        icon: FileText,
        to: "/dashboard/documents",
        legacyTo: "/documents",
        status: "legacy",
        keywords: ["uploads", "files", "reports"],
      },
    ],
  },
  {
    id: "development",
    label: "Development",
    items: [
      {
        id: "coding",
        label: "Coding Workspace",
        icon: Code2,
        to: "/dashboard/coding",
        legacyTo: "/repair",
        status: "legacy",
        keywords: ["repair", "code", "workspace"],
      },
      {
        id: "debugging",
        label: "Debugging",
        icon: Bug,
        to: "/dashboard/coding/debugging",
        legacyTo: "/debugging",
        status: "legacy",
        keywords: ["bugs", "errors", "inspect"],
      },
      {
        id: "patches",
        label: "Patch Review",
        icon: GitPullRequest,
        to: "/dashboard/coding/patches",
        legacyTo: "/repair/history",
        status: "legacy",
        keywords: ["diff", "changes", "pull request"],
      },
    ],
  },
  {
    id: "operations",
    label: "Operations",
    items: [
      {
        id: "workflows",
        label: "Workflow History",
        icon: History,
        to: "/dashboard/workflows",
        legacyTo: "/agents/history",
        status: "legacy",
        keywords: ["runs", "executions", "history"],
      },
      {
        id: "providers",
        label: "Provider Health",
        icon: Activity,
        to: "/dashboard/providers",
        legacyTo: "/settings",
        status: "legacy",
        keywords: ["models", "status", "health"],
      },
      {
        id: "usage",
        label: "Usage and Activity",
        icon: BarChart3,
        to: "/dashboard/usage",
        status: "planned",
        keywords: ["metrics", "usage", "activity"],
      },
    ],
  },
  {
    id: "account",
    label: "Account",
    items: [
      {
        id: "settings",
        label: "Settings",
        icon: Settings,
        to: "/dashboard/settings",
        legacyTo: "/settings",
        status: "legacy",
        keywords: ["preferences", "configuration", "account"],
      },
      {
        id: "profile",
        label: "Profile",
        icon: UserRound,
        to: "/dashboard/settings/profile",
        legacyTo: "/settings",
        status: "legacy",
        keywords: ["account", "user", "personal"],
      },
      {
        id: "help",
        label: "Help and Support",
        icon: LifeBuoy,
        to: "/help",
        status: "available",
        keywords: ["support", "docs", "questions"],
      },
    ],
  },
];

export const DASHBOARD_QUICK_ACTIONS = [
  {
    id: "new-conversation",
    label: "New conversation",
    icon: Plus,
    to: "/dashboard/chat?new=1",
    legacyTo: "/chat",
    status: "legacy",
    supportsQuery: true,
    keywords: ["chat", "message", "assistant"],
  },
  {
    id: "analyze-excel",
    label: "Analyze Excel",
    icon: FileSpreadsheet,
    to: "/dashboard/documents?intent=spreadsheet",
    legacyTo: "/documents",
    status: "legacy",
    supportsQuery: true,
    keywords: ["spreadsheet", "data", "table", "document"],
  },
  {
    id: "research-topic",
    label: "Research topic",
    icon: Search,
    to: "/dashboard/research?focus=prompt",
    status: "planned",
    supportsQuery: true,
    keywords: ["research", "web", "sources"],
  },
  {
    id: "generate-pdf",
    label: "Generate PDF",
    icon: FileText,
    to: "/dashboard/documents?intent=report",
    legacyTo: "/documents",
    status: "legacy",
    supportsQuery: true,
    keywords: ["report", "pdf", "document"],
  },
  {
    id: "debug-code",
    label: "Debug code",
    icon: Bug,
    to: "/dashboard/coding?mode=debug",
    legacyTo: "/debugging",
    status: "legacy",
    supportsQuery: true,
    keywords: ["debug", "repair", "code", "error"],
  },
  {
    id: "run-workflow",
    label: "Run AI workflow",
    icon: Workflow,
    to: "/dashboard/agents?tab=workflows",
    legacyTo: "/agents",
    status: "legacy",
    supportsQuery: true,
    keywords: ["agent", "workflow", "automation"],
  },
];

const ALL_NAV_ITEMS = DASHBOARD_NAV_GROUPS.flatMap((group) => group.items);

function normalizePath(pathname) {
  if (typeof pathname !== "string" || !pathname) return "/";
  const withoutQuery = pathname.split(/[?#]/)[0] || "/";

  if (withoutQuery.length > 1 && withoutQuery.endsWith("/")) {
    return withoutQuery.replace(/\/+$/, "") || "/";
  }

  return withoutQuery;
}

function getBasePath(target) {
  return normalizePath(target);
}

function normalizeQuery(query) {
  if (!query) return "";

  if (typeof query === "string") {
    return query.replace(/^\?/, "");
  }

  if (query instanceof URLSearchParams) {
    return query.toString();
  }

  if (typeof query === "object") {
    const params = new URLSearchParams();

    Object.entries(query).forEach(([key, value]) => {
      if (value === undefined || value === null || value === "") return;
      params.set(key, String(value));
    });

    return params.toString();
  }

  return "";
}

export function resolveDestination(entry, { query, hash } = {}) {
  if (!entry || entry.status === "planned") return null;

  const rawTarget = entry.status === "legacy" ? entry.legacyTo : entry.to;
  if (typeof rawTarget !== "string" || !rawTarget) return null;

  const [withoutHash, rawHash = ""] = rawTarget.split("#");
  const [basePath, rawQuery = ""] = withoutHash.split("?");

  if (entry.status === "legacy" || !entry.supportsQuery) {
    return basePath || "/";
  }

  const extraQuery = normalizeQuery(query);
  const queryString = [rawQuery, extraQuery].filter(Boolean).join("&");
  const finalHash =
    typeof hash === "string" && hash ? hash.replace(/^#/, "") : rawHash;

  return `${basePath || "/"}${queryString ? `?${queryString}` : ""}${
    finalHash ? `#${finalHash}` : ""
  }`;
}

export function getNavTargetById(id) {
  return ALL_NAV_ITEMS.find((item) => item.id === id) || null;
}

export function getNavItemForPath(pathname) {
  const current = normalizePath(pathname);
  let bestMatch = null;
  let bestLength = -1;

  ALL_NAV_ITEMS.forEach((item) => {
    const target = getBasePath(item.to);
    const matches = item.end
      ? current === target
      : current === target || current.startsWith(`${target}/`);

    if (matches && target.length > bestLength) {
      bestMatch = item;
      bestLength = target.length;
    }
  });

  return bestMatch;
}

export function getChatHandoffPath() {
  const chatItem = getNavTargetById("chat");
  return resolveDestination(chatItem) || "/chat";
}

export function getActivityDestination(item) {
  if (!item) return { href: null, label: "Unavailable", direct: false };

  const config = {
    run: {
      navId: "workflows",
      legacyLabel: "Open workflow history",
    },
    upload: {
      navId: "documents",
      legacyLabel: "Open documents",
    },
    report: {
      navId: "documents",
      legacyLabel: "Open documents",
    },
  }[item.source];

  if (!config) return { href: null, label: "Unavailable", direct: false };

  const navItem = getNavTargetById(config.navId);
  if (!navItem) return { href: null, label: "Unavailable", direct: false };

  if (navItem.status === "available") {
    const direct = Boolean(navItem.supportsQuery);
    let href = resolveDestination(navItem);

    if (direct) {
      if (item.source === "report") {
        href = resolveDestination(navItem, {
          query: { tab: "reports", report: item.sourceId },
        });
      } else {
        const queryKey = item.source === "run" ? "run" : "file";
        href = resolveDestination(navItem, {
          query: { [queryKey]: item.sourceId },
        });
      }
    }

    return {
      href: href || resolveDestination(navItem),
      label: direct ? "View details" : config.legacyLabel,
      direct,
    };
  }

  return {
    href: resolveDestination(navItem),
    label: config.legacyLabel,
    direct: false,
  };
}
