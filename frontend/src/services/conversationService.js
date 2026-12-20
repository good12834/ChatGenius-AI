import {
  getConversations as apiGetConversations,
  getConversation as apiGetConversation,
  createConversation as apiCreateConversation,
  deleteConversation as apiDeleteConversation,
  updateConversation as apiUpdateConversation,
} from "./conversationApi";

export async function getConversations(search = "") {
  const data = await apiGetConversations(search);
  return { conversations: Array.isArray(data) ? data : data.conversations || [] };
}

export async function getConversation(id) {
  const conversation = await apiGetConversation(id);
  return {
    id: conversation.id,
    title: conversation.title,
    memory_enabled: conversation.memory_enabled ?? true,
    messages: conversation.messages || [],
  };
}

export async function updateConversation(id, updates) {
  return await apiUpdateConversation(id, updates);
}

export async function createConversation({ title = "New Chat" } = {}) {
  const conversation = await apiCreateConversation(title);
  return { conversation };
}

export async function deleteConversation(id) {
  return await apiDeleteConversation(id);
}