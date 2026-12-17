import api from "./api";

const FILE_AI_TIMEOUT = 180000;

export async function askAboutFiles(payload) {
  const response = await api.post("/files/ask", payload, {
    timeout: FILE_AI_TIMEOUT,
  });
  return response.data;
}

export async function compareFiles(fileIds, model = null) {
  const response = await api.post(
    "/files/compare",
    { file_ids: fileIds, model },
    { timeout: FILE_AI_TIMEOUT }
  );
  return response.data;
}

export async function fetchFilePreviewBlob(fileId) {
  const response = await api.get(`/files/${fileId}/preview`, {
    responseType: "blob",
  });
  return response.data;
}
