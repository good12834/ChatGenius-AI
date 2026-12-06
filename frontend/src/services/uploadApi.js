import api from "./api";

export async function uploadFile(file, conversationId = null) {
  const formData = new FormData();
  formData.append("file", file);
  if (conversationId) {
    formData.append("conversation_id", String(conversationId));
  }

  const response = await api.post("/uploads", formData, {
    headers: {
      "Content-Type": "multipart/form-data",
    },
  });
  return response.data.file;
}

export async function getUploads(conversationId = null) {
  const params = conversationId ? { conversation_id: conversationId } : undefined;
  const response = await api.get("/uploads", { params });
  return response.data.files || [];
}

export async function deleteUpload(fileId) {
  const response = await api.delete(`/uploads/${fileId}`);
  return response.data;
}

export async function askDocument(fileId, question, model = "llama3.2") {
  const response = await api.post(`/documents/${fileId}/ask`, {
    question,
    model,
  });
  return response.data;
}

export async function attachDocument(fileId, conversationId) {
  const response = await api.post(`/documents/${fileId}/attach`, {
    conversation_id: conversationId,
  });
  return response.data.session;
}
