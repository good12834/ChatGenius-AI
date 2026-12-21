import api from "./api";

export const analyzeError = async (errorText) => {
  const response = await api.post("/debugging/analyze", {
    error_text: errorText,
  });
  return response.data;
};

export const reproduceError = async (errorText, timeout = 60) => {
  const response = await api.post(
    "/debugging/reproduce",
    { error_text: errorText, timeout },
    { timeout: 320000 }
  );
  return response.data;
};

export const createDebuggingPlan = async (errorText, persist = true) => {
  const response = await api.post("/debugging/plans", {
    error_text: errorText,
    persist,
  });
  return response.data;
};

export const getDebuggingPlan = async (planId) => {
  const response = await api.get(`/debugging/plans/${planId}`);
  return response.data;
};

export const prepareRepair = async (
  planId,
  { patches, approvedPaths, runChecks = false }
) => {
  const response = await api.post(
    `/debugging/plans/${planId}/prepare`,
    {
      patches,
      ...(approvedPaths?.length ? { approved_paths: approvedPaths } : {}),
      run_checks: Boolean(runChecks),
    },
    { timeout: 300000 }
  );
  return response.data;
};

export const approveRepair = async (planId, proposalId) => {
  const response = await api.post(
    `/debugging/plans/${planId}/approve`,
    { proposal_id: proposalId, confirm: true }
  );
  return response.data;
};

export const executeRepair = async (planId) => {
  const response = await api.post(
    `/debugging/plans/${planId}/execute`,
    {},
    { timeout: 300000 }
  );
  return response.data;
};

export const verifyRepair = async (
  planId,
  { errorText, proposalId, testFiles, includeFullSuite = false }
) => {
  const response = await api.post(
    `/debugging/plans/${planId}/verify`,
    {
      error_text: errorText,
      proposal_id: proposalId,
      test_files: testFiles,
      include_full_suite: Boolean(includeFullSuite),
    },
    { timeout: 600000 }
  );
  return response.data;
};
