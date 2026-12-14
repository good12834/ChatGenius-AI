const API_URL = "http://127.0.0.1:5000/api";

export async function streamChatMessage({
  message,
  mode = "auto",
  conversationId = null,
  signal,
  onStart,
  onToken,
  onDone,
  onError,
}) {
  const token = localStorage.getItem("access_token");

  const response = await fetch(`${API_URL}/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({
      message,
      mode,
      conversation_id: conversationId,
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
 
  try {
    while (true) {
      const { value, done } = await reader.read();

      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      const events = buffer.split("\n\n");
      buffer = events.pop() || "";

      for (const rawEvent of events) {
        let eventName = "message";
        let dataText = "";

        for (const line of rawEvent.split("\n")) {
          if (line.startsWith("event:")) {
            eventName = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            dataText += line.slice(5).trim();
          }
        }

        if (!dataText) continue;

        const payload = JSON.parse(dataText);

        if (eventName === "start") {
          onStart?.(payload);
        }

        if (eventName === "token") {
          onToken?.(payload.content);
        }

        if (eventName === "done") {
          onDone?.(payload);
        }

        if (eventName === "error") {
          const error = new Error(payload.message);
          onError?.(error);
          throw error;
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}