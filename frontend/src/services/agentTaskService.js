import api from "./api";

const rawBaseUrl =
  import.meta.env.VITE_API_URL || "http://127.0.0.1:5000/api";
const baseURL = rawBaseUrl.trim().replace(/\/+$/, "");

function authHeaders() {
  const token = localStorage.getItem("access_token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export const agentTaskService = {
  /** List persisted agent tasks for the logged-in user. */
  async listTasks({
    conversationId = null,
    status = null,
    recoverable = false,
    markStale = false,
    limit = 50,
    offset = 0,
  } = {}) {
    const params = { limit, offset };
    if (conversationId) params.conversation_id = conversationId;
    if (status) params.status = status;
    if (recoverable) params.recoverable = 1;
    if (markStale) params.stale = 1;
    const response = await api.get("/agent/tasks", { params });
    return response.data;
  },

  /** Fetch a single task, optionally including checkpoint summaries. */
  async getTask(taskId, { includeCheckpoints = false } = {}) {
    const response = await api.get(`/agent/tasks/${taskId}`, {
      params: includeCheckpoints ? { include_checkpoints: 1 } : {},
    });
    return response.data;
  },

  /** List checkpoints for a task. */
  async getCheckpoints(taskId, { includeState = false } = {}) {
    const response = await api.get(`/agent/tasks/${taskId}/checkpoints`, {
      params: includeState ? { include_state: 1 } : {},
    });
    return response.data;
  },

  /** Resume an interrupted task and wait for the completed payload. */
  async resumeTask(taskId) {
    const response = await api.post(`/agent/tasks/${taskId}/resume`, {
      stream: false,
    });
    return response.data;
  },

  /** Resume an interrupted task over SSE, forwarding Agent Core events. */
  async streamResumeTask(taskId, callbacks = {}, { signal } = {}) {
    const response = await fetch(`${baseURL}/agent/tasks/${taskId}/resume`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(),
      },
      body: JSON.stringify({ stream: true }),
      signal,
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.message || "Unable to resume the agent task.");
    }
    if (!response.body) {
      throw new Error("Streaming is not supported by this browser.");
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    const handleFrame = (frame) => {
      let eventName = "message";
      const dataLines = [];
      for (const line of frame.split("\n")) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }
      if (!dataLines.length) return;
      let payload;
      try {
        payload = JSON.parse(dataLines.join("\n"));
      } catch {
        return;
      }
      // Generic hook so callers can build a live progress timeline from any
      // event without handling each one individually.
      callbacks.onEvent?.(eventName, payload);
      const handler =
        callbacks[eventName] ||
        callbacks[
          `on${eventName
            .split("_")
            .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
            .join("")}`
        ];
      handler?.(payload);
    };

    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        buffer = buffer.replace(/\r\n/g, "\n");
        const frames = buffer.split("\n\n");
        buffer = frames.pop() || "";
        for (const frame of frames) handleFrame(frame);
      }
      buffer += decoder.decode();
      if (buffer.trim()) handleFrame(buffer);
    } finally {
      reader.releaseLock();
    }
  },

  /** Cancel an active/interrupted task. */
  async cancelTask(taskId) {
    const response = await api.post(`/agent/tasks/${taskId}/cancel`);
    return response.data;
  },

  /** Delete a stored task (and its checkpoints). */
  async deleteTask(taskId) {
    const response = await api.delete(`/agent/tasks/${taskId}`);
    return response.data;
  },
};

export default agentTaskService;
