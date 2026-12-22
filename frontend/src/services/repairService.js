import api from "./api";

export const startRepair = async ({
  errorText,
  planId,
  approvedScope,
  testFiles,
  maxIterations = 3,
}) => {
  const response = await api.post("/repair/iterations", {
    error_text: errorText,
    ...(planId ? { plan_id: Number(planId) } : {}),
    approved_scope: approvedScope,
    test_files: testFiles,
    max_iterations: maxIterations,
  });
  return response.data;
};

export const listRepairs = async ({ status, limit = 20 } = {}) => {
  const params = { limit };
  if (status) params.status = status;
  const response = await api.get("/repair/iterations", { params });
  return response.data;
};

export const getRepairAnalytics = async () => {
  const response = await api.get("/repair/analytics");
  return response.data;
};

export const getRepair = async (sessionId) => {
  const response = await api.get(`/repair/iterations/${sessionId}`);
  return response.data;
};

export const getRepairEvents = async (sessionId) => {
  const response = await api.get(`/repair/iterations/${sessionId}/events`);
  return response.data;
};

export const getRepairResults = async (sessionId) => {
  const response = await api.get(`/repair/iterations/${sessionId}/results`);
  return response.data;
};

export const cancelRepair = async (sessionId) => {
  const response = await api.post(`/repair/iterations/${sessionId}/cancel`);
  return response.data;
};

export const resumeRepair = async (sessionId, idempotencyKey) => {
  const response = await api.post(
    `/repair/iterations/${sessionId}/resume`,
    idempotencyKey ? { idempotency_key: idempotencyKey } : {}
  );
  return response.data;
};
