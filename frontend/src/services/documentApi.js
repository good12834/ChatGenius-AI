import api from "./api";

// Document processing and AI answers can take far longer than a normal
// CRUD request, so they use their own timeout.
const AI_TIMEOUT = 180000;

export async function processDocument(fileId) {
  const response = await api.post(
    `/documents/${fileId}/process`,
    undefined,
    { timeout: AI_TIMEOUT }
  );
  return response.data;
}

export async function askDocument({
  fileId,
  conversationId,
  question,
  model,
}) {
  const response = await api.post(
    "/documents/ask",
    {
      file_id: fileId,
      conversation_id: conversationId,
      question,
      model,
    },
    { timeout: AI_TIMEOUT }
  );
  return response.data;
}
