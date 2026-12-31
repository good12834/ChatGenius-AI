import { getConversations, getArchivedConversations } from "./conversationApi";
import { listRuns, getRun } from "./agentService";
import { getUploads } from "./uploadApi";
import { getKnowledgeBases } from "./knowledgeApi";
import { getPDFReports } from "./reportApi";

function invalidResponse(source) {
  return new Error(`Invalid ${source} response.`);
}

function assertNonNegativeNumber(value, source) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) {
    throw invalidResponse(source);
  }

  return value;
}

function extractRunTotal(data) {
  if (!data || typeof data !== "object" || !Array.isArray(data.runs)) {
    throw invalidResponse("agent runs");
  }

  return assertNonNegativeNumber(data.total, "agent runs");
}

export async function getConversationCount() {
  const [active, archived] = await Promise.all([
    getConversations(),
    getArchivedConversations(),
  ]);

  if (!Array.isArray(active) || !Array.isArray(archived)) {
    throw invalidResponse("conversations");
  }

  return active.length + archived.length;
}

export async function getAgentExecutionCount() {
  const data = await listRuns({ limit: 1 });
  return extractRunTotal(data);
}

export async function getDocumentCount() {
  const files = await getUploads();
  if (!Array.isArray(files)) throw invalidResponse("uploads");
  return files.length;
}

export async function getKnowledgeBaseCount() {
  const data = await getKnowledgeBases();
  if (!data || typeof data !== "object" || !Array.isArray(data.knowledge_bases)) {
    throw invalidResponse("knowledge bases");
  }

  return data.knowledge_bases.length;
}

async function getRunCountByStatus(status) {
  const data = await listRuns({ status, limit: 1 });
  return extractRunTotal(data);
}

export function getCompletedWorkflowCount() {
  return getRunCountByStatus("completed");
}

export function getFailedWorkflowCount() {
  return getRunCountByStatus("failed");
}

function timestampValue(value) {
  const parsed = Date.parse(value || "");
  return Number.isFinite(parsed) ? parsed : 0;
}

function newestFirst(field = "created_at") {
  return (left, right) =>
    timestampValue(right?.[field]) - timestampValue(left?.[field]);
}

function stringValue(value) {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function oneLineText(value, maxLength = 140) {
  const normalized = stringValue(value)?.replace(/\s+/g, " ");
  if (!normalized) return null;
  if (normalized.length <= maxLength) return normalized;
  return `${normalized.slice(0, maxLength - 1).trimEnd()}…`;
}

async function loadRunList(runLimit) {
  const data = await listRuns({ limit: runLimit });
  if (!data || typeof data !== "object" || !Array.isArray(data.runs)) {
    throw invalidResponse("agent runs");
  }
  return data.runs.filter((run) => run && typeof run === "object");
}

async function loadUploadList(perSourceLimit) {
  const files = await getUploads();
  if (!Array.isArray(files)) throw invalidResponse("uploads");
  return files
    .filter((file) => file && typeof file === "object")
    .sort(newestFirst("created_at"))
    .slice(0, perSourceLimit);
}

async function loadReportList(perSourceLimit) {
  const data = await getPDFReports();
  if (!data || typeof data !== "object" || !Array.isArray(data.reports)) {
    throw invalidResponse("generated reports");
  }
  return data.reports
    .filter((report) => report && typeof report === "object")
    .sort(newestFirst("created_at"))
    .slice(0, perSourceLimit);
}

function getFirstArtifact(run) {
  const artifacts = run?.result?.artifacts;
  if (!Array.isArray(artifacts)) return null;
  return artifacts.find((artifact) => artifact && typeof artifact === "object") || null;
}

function normalizeRun(run, index, detailRun) {
  const id = run.id;
  const detailSucceeded = detailRun !== null;
  const artifact = detailSucceeded ? getFirstArtifact(detailRun) : null;

  let artifactLabel = "Unavailable";
  let artifactKind = null;

  if (detailSucceeded) {
    artifactLabel = artifact
      ? stringValue(artifact.file_name) ||
        stringValue(artifact.summary) ||
        stringValue(artifact.kind) ||
        "Unnamed artifact"
      : "No artifact recorded";
    artifactKind = artifact ? stringValue(artifact.kind) || "Run output" : "Run output";
  }

  return {
    id: `run:${id ?? index}`,
    source: "run",
    sourceId: id,
    name:
      oneLineText(run.message, 140) || `Agent run #${id ?? "unknown"}`,
    typeLabel: "Agent run",
    timestamp: run.completed_at || run.started_at || run.created_at || null,
    status: run.status || null,
    artifactLabel,
    artifactKind,
  };
}

function normalizeUpload(upload, index) {
  const id = upload.id;
  const filename = stringValue(upload.original_filename);

  return {
    id: `upload:${id ?? index}`,
    source: "upload",
    sourceId: id,
    name: oneLineText(filename, 140) || `Document upload #${id ?? "unknown"}`,
    typeLabel: "Document upload",
    timestamp: upload.created_at || null,
    status: upload.status || null,
    artifactLabel: filename || "Unnamed file",
    artifactKind: "Source file",
  };
}

function normalizeReport(report, index) {
  const id = report.id;
  const fileName = stringValue(report.file_name);
  const title = stringValue(report.title);

  return {
    id: `report:${id ?? index}`,
    source: "report",
    sourceId: id,
    name:
      oneLineText(title, 140) ||
      oneLineText(fileName, 140) ||
      `Generated report #${id ?? "unknown"}`,
    typeLabel: "Generated report",
    timestamp: report.created_at || null,
    status: report.status || null,
    artifactLabel: fileName || "Unnamed report",
    artifactKind: "PDF report",
  };
}

export async function getRecentActivity({
  runLimit = 5,
  perSourceLimit = 5,
  totalLimit = 8,
} = {}) {
  const [runsResult, uploadsResult, reportsResult] = await Promise.allSettled([
    loadRunList(runLimit),
    loadUploadList(perSourceLimit),
    loadReportList(perSourceLimit),
  ]);

  const failedSources = [];
  const runs = [];
  const uploads = [];
  const reports = [];

  if (runsResult.status === "fulfilled") {
    runs.push(...runsResult.value.slice(0, runLimit));
  } else {
    failedSources.push("Agent runs");
  }

  if (uploadsResult.status === "fulfilled") {
    uploads.push(...uploadsResult.value);
  } else {
    failedSources.push("Uploads");
  }

  if (reportsResult.status === "fulfilled") {
    reports.push(...reportsResult.value);
  } else {
    failedSources.push("Generated reports");
  }

  if (failedSources.length === 3) {
    throw new Error("Recent activity could not be loaded.");
  }

  const detailResults = await Promise.allSettled(
    runs.map(async (run) => {
      if (run?.id === undefined || run?.id === null) {
        throw invalidResponse("agent run details");
      }

      const data = await getRun(run.id);
      if (!data || typeof data !== "object" || !data.run || typeof data.run !== "object") {
        throw invalidResponse("agent run details");
      }

      return data.run;
    })
  );

  const items = [
    ...runs.map((run, index) =>
      normalizeRun(
        run,
        index,
        detailResults[index]?.status === "fulfilled"
          ? detailResults[index].value
          : null
      )
    ),
    ...uploads.map(normalizeUpload),
    ...reports.map(normalizeReport),
  ];

  items.sort((left, right) => timestampValue(right.timestamp) - timestampValue(left.timestamp));

  return {
    items: items.slice(0, totalLimit),
    failedSources,
  };
}
