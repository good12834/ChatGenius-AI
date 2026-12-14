const API_URL = "http://127.0.0.1:5000/api";

export async function sendChatMessage(message, provider = "auto") {
  const token = localStorage.getItem("access_token");

  const response = await fetch(`${API_URL}/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({
      message,
      provider,
    }),
  });

  const data = await response.json();

  if (!response.ok || !data.success) {
    throw new Error(data.message || "Unable to get an AI response.");
  }

  return data;
}