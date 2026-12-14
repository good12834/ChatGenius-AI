import api from "./api";

const API_URL = api.defaults.baseURL;

function getToken() {
  return localStorage.getItem("access_token");
}

export async function streamKnowledgeChat({
  collectionId,
  sessionId,
  question,
  model,
  onStart,
  onToken,
  onDone,
  onError,
  signal,
}) {
  const response = await fetch(
    `${API_URL}/knowledge-bases/${collectionId}/stream`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${getToken()}`,
      },
      body: JSON.stringify({
        session_id: sessionId,
        question,
        model,
      }),
      signal,
    }
  );

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.message || "Could not start AI generation.");
  }

  if (!response.body) {
    throw new Error("Streaming is not supported by this response.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const handleEvent = (frame) => {
    let eventName = "message";
    const dataLines = [];

    for (const line of frame.split("\n")) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    if (!dataLines.length) return;

    let payload;
    try {
      payload = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }

    if (eventName === "start") {
      onStart?.(payload);
    }

    if (eventName === "token") {
      onToken?.(payload.content || "");
    }

    if (eventName === "done") {
      onDone?.(payload);
    }

    if (eventName === "error") {
      onError?.(payload.message || "AI streaming failed.");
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
        handleEvent(frame);
      }
    }

    buffer += decoder.decode();

    if (buffer.trim()) {
      handleEvent(buffer);
    }
  } finally {
    reader.releaseLock();
  }
}
