const API_URL = "http://127.0.0.1:5000/api";

/**
 * Stream a chat turn from the unified `/api/chat` endpoint.
 *
 * Handles plain token events as well as Agent Core events
 * (`decision`, `tool_selection`, `plan`, `loop_start`, `loop_iteration`,
 * `loop_replan`, `loop_end`, `observation`, `chain_resolved`, `chain_error`,
 * `tool_start`, `tool_result`, `tool_error`, `task_resumed`, `reflection`,
 * `done`, `error`).
 */
export async function streamChatMessage({
  message,
  mode = "auto",
  conversationId = null,
  fileIds,
  signal,
  onEvent,
  onStart,
  onPlan,
  onToolSelection,
  onLoopStart,
  onLoopIteration,
  onLoopReplan,
  onLoopEnd,
  onObservation,
  onChainResolved,
  onChainError,
  onTaskResumed,
  onToken,
  onToolStart,
  onToolResult,
  onToolError,
  onDone,
  onError,
}) {
  const token = localStorage.getItem("access_token");

  const response = await fetch(`${API_URL}/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({
      message,
      mode,
      conversation_id: conversationId,
      ...(fileIds && fileIds.length ? { file_ids: fileIds } : {}),
    }),
    signal,
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.message || "Unable to start streaming.");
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

    // Generic hook: lets callers build a live progress timeline from any
    // event without handling each one individually.
    onEvent?.(eventName, payload);

    if (eventName === "start") {
      onStart?.(payload);
    } else if (eventName === "plan") {
      onPlan?.(payload);
    } else if (eventName === "tool_selection") {
      onToolSelection?.(payload);
    } else if (eventName === "loop_start") {
      onLoopStart?.(payload);
    } else if (eventName === "loop_iteration") {
      onLoopIteration?.(payload);
    } else if (eventName === "loop_replan") {
      onLoopReplan?.(payload);
    } else if (eventName === "loop_end") {
      onLoopEnd?.(payload);
    } else if (eventName === "observation") {
      onObservation?.(payload);
    } else if (eventName === "chain_resolved") {
      onChainResolved?.(payload);
    } else if (eventName === "chain_error") {
      onChainError?.(payload);
    } else if (eventName === "task_resumed") {
      onTaskResumed?.(payload);
    } else if (eventName === "token") {
      onToken?.(payload.content || "");
    } else if (eventName === "tool_start") {
      onToolStart?.(payload);
    } else if (eventName === "tool_result") {
      onToolResult?.(payload);
    } else if (eventName === "tool_error") {
      onToolError?.(payload);
    } else if (eventName === "reflection") {
      // Informational only; plan/tool state is already sufficient for the UI.
    } else if (eventName === "done") {
      onDone?.(payload);
    } else if (eventName === "error") {
      const error = new Error(payload.message || "AI streaming failed.");
      onError?.(error);
      throw error;
    }
  };

  try {
    while (true) {
      const { value, done } = await reader.read();

      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      buffer = buffer.replace(/\r\n/g, "\n");

      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";

      for (const frame of frames) {
        handleFrame(frame);
      }
    }

    buffer += decoder.decode();
    if (buffer.trim()) {
      handleFrame(buffer);
    }
  } finally {
    reader.releaseLock();
  }
}
