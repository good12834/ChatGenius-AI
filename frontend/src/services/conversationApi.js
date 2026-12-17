import api from "./api";

export async function getConversations(search = "") {
  const params = search.trim() ? { search: search.trim() } : undefined;
  const response = await api.get("/conversations", { params });
  return response.data.conversations;
}

export async function getArchivedConversations() {
  const response = await api.get("/conversations/archived");
  return response.data.conversations;
}

export async function getConversation(id) {
  const response = await api.get(`/conversations/${id}`);
  return response.data.conversation;
}

export async function createConversation(title = "New Chat") {
  const response = await api.post("/conversations", { title });
  return response.data.conversation;
}

export async function renameConversation(id, title) {
  const response = await api.patch(`/conversations/${id}`, {
    title,
  });
  return response.data.conversation;
}

export async function archiveConversation(id, archived = true) {
  const response = await api.patch(`/conversations/${id}`, {
    is_archived: archived,
  });
  return response.data.conversation;
}

export async function restoreConversation(id) {
  const response = await api.patch(`/conversations/${id}`, {
    is_archived: false,
  });
  return response.data.conversation;
}

export async function deleteConversation(id) {
  const response = await api.delete(`/conversations/${id}`);
  return response.data;
}

export async function updateConversation(id, updates) {
  const response = await api.patch(`/conversations/${id}`, updates);
  return response.data.conversation;
}
