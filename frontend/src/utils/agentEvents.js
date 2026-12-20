const MAX_DETAIL_CHARS = 400;

function trim(value) {
  const text = String(value ?? "").replace(/\s+/g, " ").trim();
  if (text.length <= MAX_DETAIL_CHARS) return text;
  return `${text.slice(0, MAX_DETAIL_CHARS)}…`;
}

function humanize(value) {
  return String(value ?? "").replaceAll("_", " ").trim();
}

/**
 * Turn one Agent Core SSE event into a compact progress entry.
 * Returns null for events that add no progress information.
 */
export function describeAgentEvent(type, data = {}) {
  switch (type) {
    case "start":
      return {
        label: "Request started",
        detail: data.intent ? `Intent: ${humanize(data.intent)}` : "",
        status: "done",
      };
    case "task_resumed":
      return {
        label: "Task resumed",
        detail:
          data.resumed_from_checkpoint != null
            ? `From checkpoint ${data.resumed_from_checkpoint}`
            : "",
        status: "done",
      };
    case "decision":
      return {
        label: `Decision: ${humanize(data.strategy)}`,
        detail: trim(data.rationale),
        status: "done",
      };
    case "plan": {
      const steps = data.plan?.steps || [];
      return {
        label: `Plan created · ${steps.length} step${
          steps.length === 1 ? "" : "s"
        }`,
        detail: steps
          .map((step) => `${step.tool}: ${step.description}`)
          .join("\n"),
        status: "done",
      };
    }
    case "tool_selection": {
      const tools =
        data.selected_tools || data.autonomous_tools || data.selected || [];
      return {
        label: "Tools selected",
        detail: Array.isArray(tools) ? tools.join(", ") : "",
        status: "done",
      };
    }
    case "loop_start":
      return {
        label: "Execution loop started",
        detail: data.max_iterations
          ? `Up to ${data.max_iterations} iterations`
          : "",
        status: "running",
      };
    case "loop_iteration": {
      const outcomes = data.outcomes || [];
      const failed = outcomes.filter(
        (outcome) => outcome.status && outcome.status !== "success"
      ).length;
      return {
        label: `Iteration ${data.iteration ?? "?"} · ${humanize(
          data.status || ""
        )}`,
        detail: trim(
          data.reflection?.reason ||
            outcomes
              .map(
                (outcome) =>
                  `${outcome.step?.tool || "tool"}: ${
                    outcome.status || "?"
                  }`
              )
              .join(" · ")
        ),
        status: failed > 0 ? "warning" : "done",
      };
    }
    case "loop_replan":
      return {
        label: "Replanned",
        detail: trim(data.reason),
        status: "warning",
      };
    case "loop_end":
      return {
        label: `Loop ${humanize(data.status || "finished")}`,
        detail: trim(data.stop_reason),
        status: data.status === "completed" ? "done" : "warning",
      };
    case "observation": {
      const facts = (data.facts || []).slice(0, 3);
      const errors = (data.errors || []).slice(0, 2);
      const count =
        data.count ?? (data.observations || []).length ?? 0;
      return {
        label: `Observation · ${count} result${count === 1 ? "" : "s"}${
          data.failures ? ` · ${data.failures} failed` : ""
        }`,
        detail: trim([...facts, ...errors].join("\n")),
        status: data.failures ? "warning" : "done",
      };
    }
    case "reflection": {
      const confidence =
        typeof data.confidence === "number"
          ? ` · ${Math.round(data.confidence * 100)}% confident`
          : "";
      const source =
        data.source && data.source === "model"
          ? " (model)"
          : data.source === "deterministic_fallback"
            ? " (deterministic fallback)"
            : "";
      const recommendations = (data.recommendations || [])
        .slice(0, 3)
        .map((item) => `→ ${item}`);
      return {
        label: `Reflection${source}: ${humanize(data.verdict)}${confidence}`,
        detail: trim(
          [data.reason, ...recommendations].filter(Boolean).join("\n")
        ),
        status: data.verdict === "abort" ? "warning" : "done",
      };
    }
    case "outcome_decision":
      return {
        label: `Outcome: ${humanize(data.action)}`,
        detail: trim(data.reason),
        status: "done",
      };
    case "chain_resolved": {
      const template = data.template_arguments || {};
      const resolved = data.arguments || {};
      const pairs = Object.entries(template)
        .filter(
          ([, value]) =>
            typeof value === "string" && value.includes("{{")
        )
        .map(([key, value]) => `${value} → ${resolved[key] ?? ""}`);
      const count = data.reference_count || pairs.length;
      return {
        label: `Chained input resolved · ${
          data.tool_name || data.step_id || "step"
        }`,
        detail: trim(
          pairs.join("\n") ||
            (count ? `${count} reference(s)` : "")
        ),
        status: "done",
      };
    }
    case "chain_error":
      return {
        label: `Chain failed${
          data.stage ? ` (${humanize(data.stage)})` : ""
        }`,
        detail: trim(data.error || data.message),
        status: "error",
      };
    case "approval_required":
      return {
        label: `Approval requested · ${data.tool_name || "tool"}`,
        detail: trim(
          [
            data.message,
            data.expires_in_seconds != null
              ? `expires in ${data.expires_in_seconds}s`
              : "",
          ]
            .filter(Boolean)
            .join(" · ")
        ),
        status: "warning",
      };
    case "approval_resolved":
      return {
        label: `Approval ${
          data.approved ? "granted" : "denied"
        } · ${data.tool_name || "tool"}`,
        detail: trim(data.reason || ""),
        status: data.approved ? "done" : "warning",
      };
    case "tool_retry":
      return {
        label: `Retrying tool · ${data.tool_name || "tool"} (attempt ${
          data.attempt ?? "?"
        }/${data.max_attempts ?? "?"})`,
        detail: trim(
          [
            data.message,
            data.retry_in_ms != null
              ? `retrying in ${data.retry_in_ms} ms`
              : "",
            data.auto ? "automatic recovery" : "",
          ]
            .filter(Boolean)
            .join(" · ")
        ),
        status: "warning",
      };
    case "tool_start":
      return {
        label: `Tool: ${data.tool_name || "unknown"}`,
        detail: "Running…",
        status: "running",
      };
    case "tool_result": {
      const execution = data.execution || {};
      const succeeded = data.status
        ? data.status === "success"
        : execution.success !== false;
      return {
        label: `Tool: ${data.tool_name || "unknown"} · ${
          succeeded ? "completed" : "failed"
        }`,
        detail: trim(execution.error || ""),
        status: succeeded ? "done" : "error",
      };
    }
    case "tool_error":
      return {
        label: `Tool error${data.tool_name ? `: ${data.tool_name}` : ""}`,
        detail: trim(data.message),
        status: "error",
      };
    case "done": {
      const chain = data.tool_chain;
      const chainText =
        chain?.chained
          ? ` · chained ${chain.link_count} link${
              chain.link_count === 1 ? "" : "s"
            }`
          : "";
      return {
        label: "Answer completed",
        detail:
          (data.response_time_ms
            ? `${(data.response_time_ms / 1000).toFixed(1)}s`
            : "") + chainText,
        status: "done",
      };
    }
    case "error":
      return {
        label: "Agent error",
        detail: trim(data.message),
        status: "error",
      };
    default:
      return null;
  }
}
