import api from "./api";

export async function uploadFile(file, conversationId = null, onProgress) {
  const formData = new FormData();
  formData.append("file", file);
  if (conversationId) {
    formData.append("conversation_id", String(conversationId));
  }

  // Let the browser set the multipart boundary; do not hard-code
  // "multipart/form-data" here.
  const response = await api.post("/uploads", formData, {
    onUploadProgress: (event) => {
      if (!event.total) return;
      onProgress?.(Math.round((event.loaded * 100) / event.total));
    },
  });

  return response.data.file;
}

export async function getUploads(conversationId = null) {
  const params = conversationId ? { conversation_id: conversationId } : undefined;
  const response = await api.get("/uploads", { params });
  return response.data.files || [];
}

// Alias matching the Phase 7.4 API naming.
export const getUploadedFiles = getUploads;

export async function deleteUpload(fileId) {
  const response = await api.delete(`/uploads/${fileId}`);
  return response.data;
}

export async function downloadUploadedFile(fileId) {
  const response = await api.get(`/uploads/${fileId}/download`, {
    responseType: "blob",
  });
  return response.data;
}

export async function askDocument(fileId, question, model = "llama3.2") {
  const response = await api.post(
    `/documents/${fileId}/ask`,
    {
      question,
      model,
    },
    { timeout: 180000 }
  );
  return response.data;
}

export async function attachDocument(fileId, conversationId) {
  const response = await api.post(`/documents/${fileId}/attach`, {
    conversation_id: conversationId,
  });
  return response.data.session;
}
