import api from "./api";

export const createPatchProposal = async ({
  patches,
  conversationId = null,
}) => {
  const response = await api.post("/agents/patches", {
    patches,
    ...(conversationId ? { conversation_id: conversationId } : {}),
  });
  return response.data;
};

export const getPatchProposal = async (proposalId) => {
  const response = await api.get(`/agents/patches/${proposalId}`);
  return response.data;
};

export const applyPatchProposal = async (proposalId) => {
  const response = await api.post(`/agents/patches/${proposalId}/apply`, {
    approved: true,
  });
  return response.data;
};

export const rollbackPatchProposal = async (proposalId) => {
  const response = await api.post(`/agents/patches/${proposalId}/rollback`);
  return response.data;
};
