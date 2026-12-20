import api from "./api";

export const listPendingApprovals = async () => {
  const response = await api.get("/agent/approvals");
  return response.data;
};

export const resolveApproval = async (approvalId, decision, reason) => {
  const response = await api.post(`/agent/approvals/${approvalId}`, {
    decision,
    ...(reason ? { reason } : {}),
  });
  return response.data;
};
