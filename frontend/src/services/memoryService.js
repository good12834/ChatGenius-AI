import api from "./api";

export async function getMemories() {
  const response = await api.get("/memory");
  return response.data.memories || [];
}

export async function saveMemory({
  content,
  category = "general",
  sourceConversationId = null,
}) {
  const response = await api.post("/memory", {
    content,
    category,
    source_conversation_id: sourceConversationId,
  });
  return response.data.memory;
}

export async function updateMemory(id, updates) {
  const response = await api.patch(`/memory/${id}`, updates);
  return response.data.memory;
}

export async function deleteMemory(id) {
  const response = await api.delete(`/memory/${id}`);
  return response.data;
}

export async function extractMemories(conversationId) {
  const response = await api.post("/memory/extract", {
    conversation_id: conversationId,
  });
  return response.data;
}
