import api from "./api";

// AI generation can take far longer than a normal CRUD request.
const AI_TIMEOUT = 420000;

export async function classifyDocument(documentId) {
  const response = await api.post(
    `/intelligence/documents/${documentId}/classify`,
    undefined,
    { timeout: AI_TIMEOUT }
  );

  return response.data;
}

export async function summarizeDocument(documentId, summaryType = "detailed") {
  const response = await api.post(
    `/intelligence/documents/${documentId}/summarize`,
    {
      summary_type: summaryType,
    },
    { timeout: AI_TIMEOUT }
  );

  return response.data;
}

export async function extractDocumentInformation(documentId) {
  const response = await api.post(
    `/intelligence/documents/${documentId}/extract`,
    undefined,
    { timeout: AI_TIMEOUT }
  );

  return response.data;
}

export async function compareDocuments(documentIds) {
  const response = await api.post(
    "/intelligence/compare",
    {
      document_ids: documentIds,
    },
    { timeout: AI_TIMEOUT }
  );

  return response.data;
}

export async function getDocumentAnalyses(documentId) {
  const response = await api.get(
    `/intelligence/documents/${documentId}/analyses`
  );

  return response.data;
}
