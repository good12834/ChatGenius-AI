import api from "./api";

// PDF generation can take longer than a normal CRUD request.
const REPORT_TIMEOUT = 120000;

export async function createPDFReport(title, analysisIds) {
  const response = await api.post(
    "/intelligence/reports",
    {
      title,
      analysis_ids: analysisIds,
    },
    { timeout: REPORT_TIMEOUT }
  );

  return response.data;
}

export async function getPDFReports() {
  const response = await api.get("/intelligence/reports");
  return response.data;
}

export async function getAllDocumentAnalyses() {
  const response = await api.get("/intelligence/analyses");
  return response.data.analyses || [];
}

export async function downloadPDFReport(
  reportId,
  fileName = `chatgenius-report-${reportId}.pdf`
) {
  const response = await api.get(
    `/intelligence/reports/${reportId}/download`,
    { responseType: "blob" }
  );

  const blobUrl = window.URL.createObjectURL(response.data);
  const link = document.createElement("a");

  link.href = blobUrl;
  link.download = fileName;

  document.body.appendChild(link);
  link.click();
  link.remove();

  window.URL.revokeObjectURL(blobUrl);
}
