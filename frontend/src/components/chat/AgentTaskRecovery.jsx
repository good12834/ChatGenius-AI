import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Loader2,
  Play,
  RefreshCw,
  Trash2,
  XCircle,
} from "lucide-react";

import AgentProgress from "./AgentProgress";
import { describeAgentEvent } from "../../utils/agentEvents";
import agentTaskService from "../../services/agentTaskService";

const STATUS_LABELS = {
  pending: "Pending",
  running: "Running",
  awaiting_answer: "Awaiting answer",
  interrupted: "Interrupted",
};

function eventEntry(eventName, payload) {
  if (eventName === "token" || eventName === "ping") return null;
  const described = describeAgentEvent(eventName, payload);
  if (!described) return null;
  return {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    type: eventName,
    at: Date.now(),
    ...described,
  };
}

export default function AgentTaskRecovery({ conversationId, onRecovered }) {
  const [tasks, setTasks] = useState([]);
  const [resumingId, setResumingId] = useState(null);
  const [progress, setProgress] = useState([]);
  const [answer, setAnswer] = useState("");
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const controllerRef = useRef(null);

  const load = useCallback(async ({ markStale = false } = {}) => {
    if (!conversationId) {
      setTasks([]);
      return;
    }
    try {
      const response = await agentTaskService.listTasks({
        conversationId,
        recoverable: true,
        markStale,
        limit: 20,
      });
      setTasks(response.tasks || []);
    } catch {
      // Recovery is optional; never break the chat because it is unavailable.
      setTasks([]);
    }
  }, [conversationId]);

  useEffect(() => {
    // The component is keyed by conversation in the parent, so a
    // conversation switch remounts it with fresh state.
    if (!conversationId) return undefined;

    let active = true;
    agentTaskService
      .listTasks({
        conversationId,
        recoverable: true,
        markStale: true,
        limit: 20,
      })
      .then((response) => {
        if (active) setTasks(response.tasks || []);
      })
      .catch(() => {
        if (active) setTasks([]);
      });

    return () => {
      active = false;
    };
  }, [conversationId]);

  useEffect(() => () => controllerRef.current?.abort(), []);

  const resume = async (task) => {
    if (resumingId) return;

    const controller = new AbortController();
    controllerRef.current = controller;
    setResumingId(task.id);
    setProgress([]);
    setAnswer("");
    setError("");

    try {
      await agentTaskService.streamResumeTask(
        task.id,
        {
          onEvent: (eventName, payload) => {
            if (eventName === "token") {
              setAnswer((previous) => previous + (payload.content || ""));
              return;
            }
            const entry = eventEntry(eventName, payload);
            if (!entry) return;
            setProgress((previous) => [...previous.slice(-59), entry]);
          },
          onDone: () => {
            setTasks((previous) =>
              previous.filter((item) => item.id !== task.id)
            );
            onRecovered?.();
            load();
          },
          onError: (payload) => {
            setError(
              payload?.message || "The agent task could not be resumed."
            );
          },
        },
        { signal: controller.signal }
      );
    } catch (err) {
      if (err.name !== "AbortError") {
        setError(err.message || "The agent task could not be resumed.");
      }
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = null;
        setResumingId(null);
      }
    }
  };

  const cancel = async (task) => {
    setBusyId(task.id);
    try {
      await agentTaskService.cancelTask(task.id);
      setTasks((previous) =>
        previous.filter((item) => item.id !== task.id)
      );
    } catch (err) {
      setError(err.response?.data?.message || "Could not cancel the task.");
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (task) => {
    setBusyId(task.id);
    try {
      await agentTaskService.deleteTask(task.id);
      setTasks((previous) =>
        previous.filter((item) => item.id !== task.id)
      );
    } catch (err) {
      setError(err.response?.data?.message || "Could not delete the task.");
    } finally {
      setBusyId(null);
    }
  };

  if (!conversationId) return null;
  if (!tasks.length && !resumingId && !error) return null;

  return (
    <div className="border-b border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-100">
      <div className="mx-auto flex max-w-3xl flex-col gap-2">
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-2 font-medium">
            <AlertTriangle size={15} className="text-amber-400" />
            {tasks.length
              ? `${tasks.length} interrupted agent run${
                  tasks.length === 1 ? "" : "s"
                } can be recovered`
              : "Agent run recovery"}
          </span>

          <button
            type="button"
            onClick={() => load({ markStale: true })}
            disabled={Boolean(resumingId)}
            className="flex items-center gap-1 rounded-lg px-2 py-1 text-xs text-amber-200 hover:bg-amber-500/20 disabled:opacity-40"
          >
            <RefreshCw size={12} />
            Refresh
          </button>
        </div>

        {tasks.map((task) => (
          <div
            key={task.id}
            className="rounded-xl border border-amber-500/30 bg-gray-900/60 p-3"
          >
            <p className="text-xs text-gray-300">
              <span className="mr-2 rounded-full bg-amber-500/20 px-2 py-0.5 text-amber-200">
                {STATUS_LABELS[task.status] || task.status}
              </span>
              {(task.message || "Agent task").slice(0, 140)}
            </p>

            <p className="mt-1 text-[11px] text-gray-500">
              {task.tool_call_count || 0} tool call(s) ·{" "}
              {task.checkpoint_count || 0} checkpoint(s) ·{" "}
              {task.updated_at || task.created_at}
            </p>

            <div className="mt-2 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => resume(task)}
                disabled={Boolean(resumingId) || busyId === task.id}
                className="flex items-center gap-1 rounded-lg bg-amber-500 px-2.5 py-1 text-xs font-medium text-gray-950 hover:bg-amber-400 disabled:opacity-40"
              >
                {resumingId === task.id ? (
                  <Loader2 size={12} className="animate-spin" />
                ) : (
                  <Play size={12} />
                )}
                Resume
              </button>

              <button
                type="button"
                onClick={() => cancel(task)}
                disabled={Boolean(resumingId) || busyId === task.id}
                className="flex items-center gap-1 rounded-lg border border-amber-500/40 px-2.5 py-1 text-xs text-amber-200 hover:bg-amber-500/20 disabled:opacity-40"
              >
                <XCircle size={12} />
                Cancel
              </button>

              <button
                type="button"
                onClick={() => remove(task)}
                disabled={Boolean(resumingId) || busyId === task.id}
                className="flex items-center gap-1 rounded-lg border border-gray-600 px-2.5 py-1 text-xs text-gray-400 hover:bg-gray-800 disabled:opacity-40"
              >
                <Trash2 size={12} />
                Delete
              </button>
            </div>
          </div>
        ))}

        {resumingId && (
          <div className="rounded-xl border border-blue-500/30 bg-gray-900/70 p-3">
            <AgentProgress events={progress} streaming />
            {answer && (
              <p className="mt-2 whitespace-pre-wrap text-xs text-gray-200">
                {answer}
              </p>
            )}
          </div>
        )}

        {error && (
          <p className="text-xs text-red-300" role="alert">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
