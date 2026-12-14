import api from "./api";

// AI answers can take longer than a normal CRUD request.
const AI_TIMEOUT = 180000;

export async function askKnowledgeBase(
  knowledgeBaseId,
  question,
  sessionId = null
) {
  const response = await api.post(
    `/knowledge-bases/${knowledgeBaseId}/ask`,
    {
      question,
      session_id: sessionId,
    },
    { timeout: AI_TIMEOUT }
  );

  return response.data;
}
