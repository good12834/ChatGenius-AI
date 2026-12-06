import api from "./api";

const API_URL = api.defaults.baseURL;

async function readSseStream({ url, body, onStart, onToken, onStopped, signal }) {
  const token = localStorage.getItem("access_token");

  const response = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.message || "Unable to send message");
  }

  if (!response.body) {
    throw new Error("Streaming is not supported by this response");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();

  let buffer = "";
  let assistantMessage = null;
  let stoppedResult = null;

  async function processFrame(frame) {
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

    const data = JSON.parse(dataLines.join("\n"));

    if (eventName === "start") {
      onStart?.(data);
    }

    if (eventName === "token") {
      onToken?.(data.content || "");
    }

    if (eventName === "stopped") {
      stoppedResult = data;
      onStopped?.(data);
    }

    if (eventName === "error") {
      throw new Error(data.message || "AI streaming failed");
    }

    if (eventName === "done") {
      assistantMessage = data.assistant_message;
    }
  }

  try {
    while (true) {
      const { value, done } = await reader.read();

      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      buffer = buffer.replace(/\r\n/g, "\n");

      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";

      for (const frame of frames) {
        await processFrame(frame);
      }
    }

    buffer += decoder.decode();

    if (buffer.trim()) {
      await processFrame(buffer);
    }
  } finally {
    reader.releaseLock();
  }

  if (stoppedResult) {
    return { stopped: true, ...stoppedResult };
  }

  if (!assistantMessage) {
    throw new Error("AI response ended without a completion event");
  }

  return assistantMessage;
}

export async function streamChat({
  conversationId,
  content,
  model,
  fileIds,
  onStart,
  onToken,
  onStopped,
  signal,
}) {
  return readSseStream({
    url: `${API_URL}/chat/stream`,
    body: {
      conversation_id: conversationId,
      content,
      model,
      file_ids: fileIds,
    },
    onStart,
    onToken,
    onStopped,
    signal,
  });
}

export async function regenerateChat({
  conversationId,
  model,
  onStart,
  onToken,
  onStopped,
  signal,
}) {
  return readSseStream({
    url: `${API_URL}/chat/regenerate`,
    body: {
      conversation_id: conversationId,
      model,
    },
    onStart,
    onToken,
    onStopped,
    signal,
  });
}

export async function editChatMessage(messageId, content) {
  const response = await api.patch(`/chat/messages/${messageId}`, {
    content,
  });
  return response.data;
}

export async function stopGenerationJob(jobId) {
  const response = await api.post(`/chat/stop/${jobId}`);
  return response.data;
}
