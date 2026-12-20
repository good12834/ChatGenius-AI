import { expect, test } from "@playwright/test";

import {
  API,
  authHeaders,
  createConversation,
  createKnowledgeBase,
  getToken,
  openAgents,
} from "./helpers";

test.describe.configure({ mode: "serial" });

test("resume an interrupted run without repeating completed tasks", async ({
  page,
  request,
}) => {
  const token = await getToken(request);
  const knowledgeBaseId = await createKnowledgeBase(
    request, token, `Resume KB ${Date.now()}`
  );
  const conversationId = await createConversation(request, token);

  // Seed a partial run: research succeeds, the empty knowledge step fails.
  const workflow = await request.post(`${API}/agents/workflow`, {
    headers: authHeaders(token),
    data: {
      conversation_id: conversationId,
      message: "Compare market trends with my knowledge base.",
      knowledge_base_id: knowledgeBaseId,
      model: "gemini",
    },
    timeout: 240000,
  });
  expect(workflow.status()).toBe(201);
  const runId = (await workflow.json()).run_id;

  const before = await (
    await request.get(`${API}/agents/runs/${runId}/tasks`, {
      headers: authHeaders(token),
    })
  ).json();
  const completedBefore = before.tasks.filter(
    (task) => task.status === "completed"
  );
  const failedBefore = before.tasks.filter(
    (task) => task.status === "failed"
  );
  expect(completedBefore.length).toBeGreaterThan(0);
  expect(failedBefore.length).toBeGreaterThan(0);

  await openAgents(page, token);
  await page.goto("/agents/history");
  await page.getByText(`Run #${runId}`).first().click();

  const resumeButton = page.getByRole("button", {
    name: /Resume unfinished tasks/,
  });
  await expect(resumeButton).toBeVisible({ timeout: 30000 });
  await resumeButton.click();

  // Wait until the failed task has been re-attempted on the backend.
  await expect
    .poll(
      async () => {
        const response = await request.get(
          `${API}/agents/runs/${runId}/tasks`,
          { headers: authHeaders(token) }
        );
        const tasks = (await response.json()).tasks || [];
        return tasks
          .filter((task) => task.status === "failed")
          .reduce((total, task) => total + task.attempts, 0);
      },
      { timeout: 240000 }
    )
    .toBeGreaterThan(
      failedBefore.reduce((total, task) => total + task.attempts, 0)
    );

  const after = await (
    await request.get(`${API}/agents/runs/${runId}/tasks`, {
      headers: authHeaders(token),
    })
  ).json();

  // Completed tasks were not executed again.
  for (const task of completedBefore) {
    const matching = after.tasks.find((item) => item.id === task.id);
    expect(matching.attempts).toBe(task.attempts);
  }
});
