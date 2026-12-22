import api from "./api";

export const previewWorkflow = async (message, maxSteps = 6) => {
  const response = await api.post("/tasks/plan", {
    message,
    max_steps: maxSteps,
  });
  return response.data;
};

export const getWorkflowStatus = async (taskId) => {
  const response = await api.get(`/tasks/workflows/${taskId}`);
  return response.data;
};

export const listWorkflows = async (limit = 20) => {
  const response = await api.get("/tasks/workflows", {
    params: { limit },
  });
  return response.data;
};

export const listSupportedDomains = async () => {
  const response = await api.get("/tasks/supported");
  return response.data;
};
