import { useCallback, useEffect, useState } from "react";
import { toast } from "react-hot-toast";
import { Activity, RefreshCw, ShieldCheck } from "lucide-react";
import { getProviderReliability } from "../../services/settingsService";

const STATUS_STYLES = {
  healthy: "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300",
  degraded: "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  recovering: "bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300",
  circuit_open: "bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300",
  unknown: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
};

const STATUS_LABELS = {
  healthy: "Healthy",
  degraded: "Degraded",
  recovering: "Recovering",
  circuit_open: "Circuit open",
  unknown: "No data yet",
};

function formatLatency(value) {
  if (value === null || value === undefined) return "—";
  return `${Math.round(value)} ms`;
}

function formatRate(value) {
  if (value === null || value === undefined) return "—";
  return `${Math.round(value * 100)}%`;
}

function formatTimestamp(value) {
  if (!value) return "—";
  try {
    return new Date(value * 1000).toLocaleString();
  } catch {
    return "—";
  }
}

function ProviderCard({ name, provider }) {
  const status = provider?.status || "unknown";
  const circuit = provider?.circuit || {};
  const requests = provider?.requests || {};

  return (
    <div className="rounded-2xl border border-slate-200 p-5 dark:border-slate-700 dark:bg-slate-800/40">
      <div className="mb-4 flex items-center justify-between gap-3">
        <h3 className="text-base font-semibold capitalize">{name}</h3>
        <span
          className={`rounded-full px-2.5 py-1 text-xs font-medium ${
            STATUS_STYLES[status] || STATUS_STYLES.unknown
          }`}
        >
          {STATUS_LABELS[status] || status}
        </span>
      </div>

      <dl className="grid grid-cols-2 gap-3 text-sm">
        <div>
          <dt className="text-xs text-slate-500 dark:text-slate-400">Circuit</dt>
          <dd className="font-medium capitalize">
            {(circuit.state || "closed").replace("_", " ")}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500 dark:text-slate-400">
            Consecutive failures
          </dt>
          <dd className="font-medium">
            {circuit.consecutive_failures ?? 0} /{" "}
            {circuit.failure_threshold ?? "—"}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500 dark:text-slate-400">Requests</dt>
          <dd className="font-medium">
            {requests.total ?? 0} total
            <span className="ml-1 text-xs text-slate-500 dark:text-slate-400">
              ({requests.success ?? 0} ok / {requests.failure ?? 0} failed)
            </span>
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500 dark:text-slate-400">
            Success rate
          </dt>
          <dd className="font-medium">{formatRate(provider?.success_rate)}</dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500 dark:text-slate-400">
            Retries / fallbacks
          </dt>
          <dd className="font-medium">
            {requests.retries ?? 0} / {requests.fallbacks ?? 0}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500 dark:text-slate-400">
            Blocked by circuit
          </dt>
          <dd className="font-medium">{requests.blocked_by_circuit ?? 0}</dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500 dark:text-slate-400">
            Last failure
          </dt>
          <dd className="font-medium">
            {provider?.last_failure_category
              ? provider.last_failure_category.replace(/_/g, " ")
              : "None"}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500 dark:text-slate-400">
            Last latency
          </dt>
          <dd className="font-medium">
            {formatLatency(provider?.last_latency_ms)}
          </dd>
        </div>
      </dl>

      {circuit.state === "open" && circuit.retry_after_seconds > 0 ? (
        <p className="mt-4 rounded-xl bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-900/20 dark:text-red-300">
          Calls are paused for about{" "}
          {Math.ceil(circuit.retry_after_seconds)}s before a recovery probe is
          allowed.
        </p>
      ) : null}
      <p className="mt-4 text-xs text-slate-500 dark:text-slate-400">
        Last success: {formatTimestamp(provider?.last_success_at)}
      </p>
    </div>
  );
}

export default function ProviderReliabilityPanel() {
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [snapshot, setSnapshot] = useState(null);

  const load = useCallback(async (isRefresh = false) => {
    if (isRefresh) setRefreshing(true);
    else setLoading(true);
    try {
      const data = await getProviderReliability();
      setSnapshot(data);
    } catch (err) {
      toast.error(
        err.response?.data?.message || "Could not load provider reliability."
      );
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-10 text-sm text-slate-500 dark:text-slate-400">
        Loading provider reliability…
      </div>
    );
  }

  const providers = snapshot?.providers || {};
  const policy = snapshot?.policy || {};
  const retry = policy.retry || {};
  const circuit = policy.circuit_breaker || {};
  const timeouts = policy.timeouts || {};
  const routing = policy.routing || {};

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold">
            <Activity size={19} className="text-blue-500" />
            Provider Reliability
          </h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Live health, circuit breaker, retry, and fallback status for
            ChatGenius AI providers. Secrets and raw provider errors are never
            shown.
          </p>
        </div>
        <button
          type="button"
          onClick={() => load(true)}
          disabled={refreshing}
          className="inline-flex items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-sm font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
        >
          <RefreshCw size={15} className={refreshing ? "animate-spin" : ""} />
          Refresh
        </button>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <ProviderCard name="Ollama (local)" provider={providers.ollama} />
        <ProviderCard name="Gemini (cloud)" provider={providers.gemini} />
      </div>

      <div className="rounded-2xl border border-slate-200 p-5 dark:border-slate-700 dark:bg-slate-800/40">
        <h3 className="mb-4 flex items-center gap-2 text-base font-semibold">
          <ShieldCheck size={17} className="text-emerald-500" />
          Active Resilience Policy
        </h3>
        <dl className="grid gap-4 text-sm md:grid-cols-2">
          <div>
            <dt className="text-xs text-slate-500 dark:text-slate-400">
              Timeouts
            </dt>
            <dd className="mt-1 space-y-1">
              <div>Gemini chat: {timeouts.gemini_chat_ms ?? "—"} ms</div>
              <div>
                Gemini research: {timeouts.gemini_research_ms ?? "—"} ms
              </div>
              <div>
                Ollama total: {timeouts.ollama_seconds ?? "—"}s (connect{" "}
                {timeouts.ollama_connect_seconds ?? "—"}s)
              </div>
            </dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500 dark:text-slate-400">
              Retry policy
            </dt>
            <dd className="mt-1 space-y-1">
              <div>
                {retry.enabled ? "Enabled" : "Disabled"} · max{" "}
                {retry.max_retries ?? 0} retries
              </div>
              <div>
                Backoff {retry.base_delay_ms ?? "—"}–{retry.max_delay_ms ?? "—"}{" "}
                ms · jitter {Math.round((retry.jitter ?? 0) * 100)}%
              </div>
              <div>
                Retry-After ceiling: {retry.max_retry_after_seconds ?? "—"}s
              </div>
            </dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500 dark:text-slate-400">
              Circuit breaker
            </dt>
            <dd className="mt-1 space-y-1">
              <div>
                Opens after {circuit.failure_threshold ?? "—"} consecutive
                failures
              </div>
              <div>Cooldown: {circuit.cooldown_seconds ?? "—"}s</div>
            </dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500 dark:text-slate-400">
              Routing isolation
            </dt>
            <dd className="mt-1 space-y-1">
              <div>
                Gemini: {routing.gemini_enabled ? "enabled" : "disabled"} ·
                Ollama: {routing.ollama_enabled ? "enabled" : "disabled"}
              </div>
              <div>
                Auto fallback (Gemini → Ollama):{" "}
                {routing.auto_fallback_enabled ? "enabled" : "disabled"}
              </div>
              <div>
                Explicit provider selections stay on the selected provider.
              </div>
            </dd>
          </div>
        </dl>
      </div>
    </div>
  );
}
