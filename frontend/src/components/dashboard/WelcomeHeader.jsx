import { useAuth } from "../../context/AuthContext";
import {
  formatDateInput,
  formatLongDate,
  getGreeting,
} from "../../utils/dashboardFormat";

export default function WelcomeHeader() {
  const { user } = useAuth();
  const now = new Date();
  const firstName = user?.name?.trim().split(/\s+/)[0] || "there";
  const greeting = `${getGreeting(now)}, ${firstName}`;

  return (
    <section aria-labelledby="dashboard-welcome-heading" className="flex flex-col gap-1">
      <h1
        id="dashboard-welcome-heading"
        className="text-2xl font-semibold tracking-tight text-dash-text sm:text-3xl"
      >
        {greeting}
      </h1>
      <div className="flex flex-col gap-1 text-sm text-dash-muted sm:flex-row sm:items-center sm:gap-2">
        <time dateTime={formatDateInput(now)}>{formatLongDate(now)}</time>
        <span aria-hidden="true" className="hidden sm:inline">
          ·
        </span>
        <p>Here&apos;s what&apos;s happening across your workspace.</p>
      </div>
    </section>
  );
}
