import api from "./api";

// Graph extraction runs an AI model and can take minutes.
const EXTRACTION_TIMEOUT = 300000;

export async function extractDocumentGraph(knowledgeBaseId, fileId) {
  const response = await api.post(
    `/knowledge-bases/${knowledgeBaseId}/documents/${fileId}/extract-graph`,
    undefined,
    { timeout: EXTRACTION_TIMEOUT }
  );

  return response.data;
}

export async function getKnowledgeGraph(
  knowledgeBaseId,
  { entityType = "", q = "" } = {}
) {
  const params = {};

  if (entityType) params.entity_type = entityType;
  if (q) params.q = q;

  const response = await api.get(
    `/knowledge-bases/${knowledgeBaseId}/graph`,
    { params }
  );

  return response.data.data;
}

export async function searchGraphEntities(
  knowledgeBaseId,
  query,
  entityType = ""
) {
  const response = await api.get(
    `/knowledge-bases/${knowledgeBaseId}/graph/search`,
    {
      params: {
        q: query,
        type: entityType || undefined,
      },
    }
  );

  return response.data;
}

export async function getEntityConnections(
  knowledgeBaseId,
  entityId
) {
  const response = await api.get(
    `/knowledge-bases/${knowledgeBaseId}/graph/entities/${entityId}/connections`
  );

  return response.data;
}

export async function getEntityPaths(
  knowledgeBaseId,
  entityId,
  maxHops = 3
) {
  const response = await api.get(
    `/knowledge-bases/${knowledgeBaseId}/graph/entities/${entityId}/paths`,
    {
      params: { max_hops: maxHops },
    }
  );

  return response.data;
}

export async function askGraphQuestion(
  knowledgeBaseId,
  question
) {
  const response = await api.post(
    `/knowledge-bases/${knowledgeBaseId}/graph/ask`,
    { question },
    { timeout: 300000 }
  );

  return response.data;
}
