import api from "./api";

const baseURL = (
  import.meta.env.VITE_API_URL || "http://127.0.0.1:5000/api"
)
  .trim()
  .replace(/\/+$/, "");

export const listAgents = async () => {
  const response = await api.get("/agents");
  return response.data;
};

export const chatWithAgents = async ({
  conversationId,
  message,
  agents,
  fileIds,
  taskId,
  model = "auto",
}) => {
  const response = await api.post(
    "/agents/chat",
    {
      conversation_id: conversationId,
      message,
      ...(agents?.length ? { agents } : {}),
      ...(fileIds?.length ? { file_ids: fileIds } : {}),
      ...(taskId ? { task_id: taskId } : {}),
      model,
    },
    { timeout: 300000 }
  );
  return response.data;
};

export const cancelRunByTask = async (taskId) => {
  const response = await api.post("/agents/runs/cancel", {
    task_id: taskId,
  });
  return response.data;
};

export const resumeRun = async (runId, idempotencyKey) => {
  const response = await api.post(
    `/agents/runs/${runId}/resume`,
    idempotencyKey ? { idempotency_key: idempotencyKey } : {},
    { timeout: 600000 }
  );
  return response.data;
};

export const generateAgentReport = async ({
  conversationId,
  message,
  agents,
  knowledgeBaseId,
  fileId,
  taskId,
  model = "auto",
}) => {
  const response = await api.post(
    "/agents/workflow",
    {
      conversation_id: conversationId,
      message,
      ...(agents?.length ? { agents } : {}),
      ...(knowledgeBaseId ? { knowledge_base_id: knowledgeBaseId } : {}),
      ...(fileId ? { file_id: fileId } : {}),
      ...(taskId ? { task_id: taskId } : {}),
      model,
    },
    { timeout: 600000 }
  );
  return response.data;
};

export const downloadReport = async (reportId) => {
  const response = await api.get(`/agents/reports/${reportId}`, {
    responseType: "blob",
  });
  return response.data;
};

export const listRuns = async (params = {}) => {  const response = await api.get("/agents/runs", { params });
  return response.data;
};

export const getRun = async (runId, { includeDetails = false } = {}) => {
  const response = await api.get(`/agents/runs/${runId}`, {
    params: includeDetails ? { include_details: 1 } : {},
  });
  return response.data;
};

export const getRunTasks = async (runId) => {
  const response = await api.get(`/agents/runs/${runId}/tasks`);
  return response.data;
};

export const cancelRun = async (runId) => {  const response = await api.post(`/agents/runs/${runId}/cancel`);
  return response.data;
};

export const retryTask = async (taskId) => {
  const response = await api.post(
    `/agents/tasks/${taskId}/retry`,
    {},
    { timeout: 300000 }
  );
  return response.data;
};

/** Replay the stored events of a run over SSE. */
export async function streamRunEvents(runId, onEvent, { signal } = {}) {
  const token = localStorage.getItem("access_token");

  const response = await fetch(`${baseURL}/agents/runs/${runId}/events`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    signal,
  });

  if (!response.ok) {
    throw new Error("Could not load the run events.");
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
    onEvent?.(eventName, payload);
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      buffer = buffer.replace(/\r\n/g, "\n");
      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";
      frames.forEach(handleFrame);
    }
    buffer += decoder.decode();
    if (buffer.trim()) handleFrame(buffer);
  } finally {
    reader.releaseLock();
  }
}
