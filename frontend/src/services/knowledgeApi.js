import api from "./api";

export async function getKnowledgeBases() {
  const response = await api.get("/knowledge-bases");
  return response.data;
}

export async function createKnowledgeBase(data) {
  const response = await api.post("/knowledge-bases", data);
  return response.data;
}

export async function getKnowledgeBase(id) {
  const response = await api.get(`/knowledge-bases/${id}`);
  return response.data;
}

export async function updateKnowledgeBase(id, data) {
  const response = await api.patch(`/knowledge-bases/${id}`, data);
  return response.data;
}

export async function deleteKnowledgeBase(id) {
  const response = await api.delete(`/knowledge-bases/${id}`);
  return response.data;
}

export async function addDocumentToKnowledgeBase(collectionId, fileId) {
  const response = await api.post(
    `/knowledge-bases/${collectionId}/documents/${fileId}`
  );
  return response.data;
}

export async function removeDocumentFromKnowledgeBase(collectionId, fileId) {
  const response = await api.delete(
    `/knowledge-bases/${collectionId}/documents/${fileId}`
  );
  return response.data;
}

export async function askKnowledgeBase(collectionId, question, model) {
  const response = await api.post(`/knowledge-bases/${collectionId}/ask`, {
    question,
    model,
  });
  return response.data;
}

export async function getKnowledgeAnalytics(id) {
  const response = await api.get(`/knowledge-bases/${id}/analytics`);
  return response.data.analytics;
}
