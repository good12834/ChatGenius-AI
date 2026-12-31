import { useNavigate } from "react-router-dom";
import {
  Bot,
  CircleAlert,
  CircleCheck,
  Database,
  FileText,
  MessagesSquare,
} from "lucide-react";
import WelcomeHeader from "../../components/dashboard/WelcomeHeader";
import AICommandCenter from "../../components/dashboard/AICommandCenter";
import QuickActionCard from "../../components/dashboard/QuickActionCard";
import StatCard from "../../components/dashboard/StatCard";
import RecentActivity from "../../components/dashboard/RecentActivity";
import { useDashboardStats } from "../../hooks/useDashboardStats";
import { useRecentActivity } from "../../hooks/useRecentActivity";
import {
  DASHBOARD_QUICK_ACTIONS,
  getChatHandoffPath,
  getNavTargetById,
  resolveDestination,
} from "../../data/dashboardNavigation";

function getWorkflowHistoryHref(status) {
  const workflowItem = getNavTargetById("workflows");
  if (!workflowItem) return null;

  const supportsFilter =
    workflowItem.status === "available" && workflowItem.supportsQuery;

  return resolveDestination(
    workflowItem,
    supportsFilter ? { query: { status } } : undefined
  );
}

export default function DashboardOverview() {
  const navigate = useNavigate();
  const { stats, retry } = useDashboardStats();
  const recentActivity = useRecentActivity();

  const documentsHref = resolveDestination(getNavTargetById("documents"));
  const knowledgeHref = resolveDestination(getNavTargetById("knowledge"));
  const workflowHref = getWorkflowHistoryHref();
  const completedHref = getWorkflowHistoryHref("completed");
  const failedHref = getWorkflowHistoryHref("failed");

  const statCards = [
    {
      key: "conversations",
      label: "Conversations",
      icon: MessagesSquare,
      tone: "accent",
      hint: "Active and archived",
      href: null,
      linkLabel: "View conversations",
    },
    {
      key: "agentExecutions",
      label: "Agent executions",
      icon: Bot,
      tone: "accent",
      hint: "All recorded agent runs",
      href: workflowHref,
      linkLabel: "View history",
    },
    {
      key: "documents",
      label: "Documents",
      icon: FileText,
      tone: "neutral",
      hint: "Uploaded files",
      href: documentsHref,
      linkLabel: "View documents",
    },
    {
      key: "knowledgeBases",
      label: "Knowledge bases",
      icon: Database,
      tone: "accent",
      hint: "Your knowledge collections",
      href: knowledgeHref,
      linkLabel: "View knowledge bases",
    },
    {
      key: "completedWorkflows",
      label: "Completed workflows",
      icon: CircleCheck,
      tone: "success",
      hint: "Runs that finished successfully",
      href: completedHref,
      linkLabel: "View history",
    },
    {
      key: "failedWorkflows",
      label: "Failed workflows",
      icon: CircleAlert,
      tone: "danger",
      hint: "Runs that need attention",
      href: failedHref,
      linkLabel: "View history",
    },
  ];

  function handlePromptSubmit(prompt) {
    navigate(getChatHandoffPath(), {
      state: { initialPrompt: prompt },
    });
  }

  return (
    <div className="mx-auto w-full max-w-[1600px] space-y-8 p-4 sm:p-6 lg:p-8">
      <WelcomeHeader />

      <AICommandCenter onSubmit={handlePromptSubmit} />

      <section aria-labelledby="quick-actions-heading">
        <h2
          id="quick-actions-heading"
          className="mb-3 text-sm font-semibold text-dash-text"
        >
          Quick actions
        </h2>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
          {DASHBOARD_QUICK_ACTIONS.map((action) => {
            const destination = resolveDestination(action);
            return (
              <QuickActionCard
                key={action.id}
                label={action.label}
                icon={action.icon}
                disabled={!destination}
                onSelect={() => {
                  if (destination) navigate(destination);
                }}
              />
            );
          })}
        </div>
      </section>

      <section aria-labelledby="workspace-summary-heading">
        <h2
          id="workspace-summary-heading"
          className="mb-3 text-sm font-semibold text-dash-text"
        >
          Workspace
        </h2>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {statCards.map((card) => (
            <StatCard
              key={card.key}
              label={card.label}
              icon={card.icon}
              state={stats[card.key]}
              onRetry={() => {
                void retry(card.key);
              }}
              tone={card.tone}
              hint={card.hint}
              href={card.href}
              linkLabel={card.linkLabel}
            />
          ))}
        </div>
      </section>

      <RecentActivity
        state={{
          status: recentActivity.status,
          items: recentActivity.items,
          failedSources: recentActivity.failedSources,
          error: recentActivity.error,
        }}
        onRetry={() => {
          void recentActivity.retry();
        }}
      />
    </div>
  );
}
