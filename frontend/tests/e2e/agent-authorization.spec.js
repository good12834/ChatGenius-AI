import { expect, test } from "@playwright/test";

import {
  API,
  authHeaders,
  createConversation,
  getToken,
  openAgents,
} from "./helpers";

test("authorization isolates runs and reports between users", async ({
  page,
  request,
}) => {
  const ownerToken = await getToken(request, "e2e-owner@example.com");
  const otherToken = await getToken(request, "e2e-other@example.com");

  const conversationId = await createConversation(request, ownerToken);

  const workflow = await request.post(`${API}/agents/workflow`, {
    headers: authHeaders(ownerToken),
    data: {
      conversation_id: conversationId,
      message: "calculate 6 * 7",
    },
    timeout: 240000,
  });
  expect(workflow.status()).toBe(201);

  const workflowBody = await workflow.json();
  const runId = workflowBody.run_id;
  const reportId = workflowBody.report.id;

  await openAgents(page, otherToken);
  await page.goto("/agents/history");
  await expect(page.getByText("Agent Run History")).toBeVisible();
  await expect(page.getByText(`Run #${runId}`)).toHaveCount(0);

  const directRun = await request.get(`${API}/agents/runs/${runId}`, {
    headers: authHeaders(otherToken),
  });
  expect(directRun.status()).toBe(404);

  const directReport = await request.get(
    `${API}/agents/reports/${reportId}`,
    { headers: authHeaders(otherToken) }
  );
  expect(directReport.status()).toBe(404);

  const ownerReport = await request.get(
    `${API}/agents/reports/${reportId}`,
    { headers: authHeaders(ownerToken) }
  );
  expect(ownerReport.status()).toBe(200);
  expect((await ownerReport.body()).subarray(0, 4).toString()).toBe("%PDF");
});
