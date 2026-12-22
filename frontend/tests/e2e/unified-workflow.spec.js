import { expect, test } from "@playwright/test";

import { getToken, openAgents } from "./helpers";

test("unified workflow preview, approval review and live monitoring", async ({
  page,
  request,
}) => {
  const token = await getToken(request);

  await page.route("**/api/tasks/plan", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        success: true,
        classification: {
          domains: ["data", "research"],
          task_kind: "analysis",
          primary_domain: "data",
          requires_approval: true,
        },
        plan: {
          task_kind: "analysis",
          domains: ["data", "research"],
          primary_domain: "data",
          requires_approval: true,
          approval_required: true,
          execution_endpoint: "/api/agents/chat",
          approval_steps: [
            {
              step_id: "step_1",
              agent: "data",
              task: "Perform the calculation or data analysis.",
            },
          ],
          steps: [
            {
              order: 1,
              step_id: "step_1",
              agent: "data",
              task: "Perform the calculation or data analysis.",
              required: true,
              requires_approval: true,
              depends_on: [],
              handoff_from: [],
            },
            {
              order: 2,
              step_id: "step_2",
              agent: "research",
              task: "Research the topic using current, verifiable sources.",
              required: true,
              requires_approval: false,
              depends_on: ["step_1"],
              handoff_from: ["data"],
            },
          ],
        },
      }),
    });
  });

  await page.route("**/api/conversations", async (route) => {
    if (route.request().method() === "POST") {
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ conversation: { id: 999, title: "Workflow" } }),
      });
    } else {
      await route.continue();
    }
  });

  await page.route("**/api/agent/approvals", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ approvals: [] }),
    });
  });

  let chatTaskId = null;
  await page.route("**/api/agents/chat", async (route) => {
    const payload = route.request().postDataJSON();
    chatTaskId = payload.task_id;
    await new Promise((resolve) => setTimeout(resolve, 900));
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        success: true,
        run_id: 42,
        task_id: chatTaskId,
        answer: "Unified workflow answer.",
        agents: ["data", "research"],
        completeness: "complete",
        sources: [],
        conflicts: [],
        citation_issues: [],
        steps: [
          {
            step_id: "step_1",
            agent: "data",
            task: "Perform the calculation or data analysis.",
            status: "completed",
            attempts: 1,
            duration_ms: 12,
            requires_approval: true,
            depends_on: [],
          },
          {
            step_id: "step_2",
            agent: "research",
            task: "Research the topic using current, verifiable sources.",
            status: "completed",
            attempts: 1,
            duration_ms: 20,
            requires_approval: false,
            depends_on: ["step_1"],
          },
        ],
        artifacts: [
          {
            artifact_id: "artifact:task:step_1:data",
            kind: "tabular_analysis",
            source_agent: "data",
            source_step_id: "step_1",
            summary: "Sales grew.",
          },
        ],
        artifact_handoffs: [
          {
            artifact_id: "artifact:task:step_1:data",
            kind: "tabular_analysis",
            source_agent: "data",
            source_step_id: "step_1",
            target_agent: "research",
            target_step_id: "step_2",
          },
        ],
        workflow_state: { status: "completed", progress: 100 },
        approval_requirements: [
          { step_id: "step_1", agent: "data" },
        ],
      }),
    });
  });

  await page.route("**/api/tasks/workflows/*", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        success: true,
        live: true,
        workflow: {
          task_id: chatTaskId || "task_live",
          status: "running",
          active_agents: [
            { agent: "data", step_id: "step_1", requires_approval: true },
          ],
          events: [
            {
              event: "multi_agent_plan",
              elapsed_ms: 5,
              round: 1,
              steps: [
                {
                  step_id: "step_1",
                  agent: "data",
                  task: "Perform the calculation or data analysis.",
                  status: "pending",
                  depends_on: [],
                  requires_approval: true,
                },
                {
                  step_id: "step_2",
                  agent: "research",
                  task: "Research the topic using current, verifiable sources.",
                  status: "pending",
                  depends_on: ["step_1"],
                  requires_approval: false,
                },
              ],
            },
            {
              event: "agent_started",
              elapsed_ms: 10,
              agent: "data",
              step_id: "step_1",
              requires_approval: true,
            },
            {
              event: "agent_retry",
              elapsed_ms: 15,
              agent: "data",
              step_id: "step_1",
              attempt: 2,
              error: "temporary failure",
            },
          ],
          steps: [
            {
              step_id: "step_1",
              agent: "data",
              task: "Perform the calculation or data analysis.",
              status: "running",
              depends_on: [],
              requires_approval: true,
            },
            {
              step_id: "step_2",
              agent: "research",
              task: "Research the topic using current, verifiable sources.",
              status: "pending",
              depends_on: ["step_1"],
              requires_approval: false,
            },
          ],
          conflicts: [
            {
              agents: ["data", "research"],
              left: "Sales grew.",
              right: "Sales declined.",
            },
          ],
          verification_requests: [
            {
              event: "agent_evidence_requested",
              agent: "research",
              agents: ["data", "research"],
              reason: "Conflicting findings detected",
            },
          ],
          decisions: [
            {
              action: "retry",
              agent: "data",
              reason: "temporary failure",
            },
          ],
          artifacts: [
            {
              artifact_id: "artifact:task:step_1:data",
              kind: "tabular_analysis",
              source_agent: "data",
              source_step_id: "step_1",
            },
          ],
        },
      }),
    });
  });

  await openAgents(page, token);
  await page.getByRole("link", { name: /Unified workflow/i }).click();
  await expect(
    page.getByRole("heading", { name: /Unified Workflow/i })
  ).toBeVisible();

  await page
    .getByLabel("Request")
    .fill(
      "Analyze this uploaded Excel sales file, research the market and download a PDF report."
    );
  await page.getByRole("button", { name: /Preview plan/i }).click();

  await expect(
    page.getByRole("heading", { name: /Workflow plan preview/i })
  ).toBeVisible();
  await expect(page.getByText("Depends on: data")).toBeVisible();
  await expect(page.getByText("Approval required", { exact: false }).first())
    .toBeVisible();
  await expect(
    page.getByText("Approval requirements", { exact: true })
  ).toBeVisible();
  await expect(
    page.getByText(/I reviewed the plan and approval requirements/i)
  ).toBeVisible();

  const runButton = page.getByRole("button", {
    name: /Confirm & run workflow/i,
  });
  await expect(runButton).toBeDisabled();
  await page
    .getByRole("checkbox", {
      name: /I reviewed the plan and approval requirements/i,
    })
    .check();
  await expect(runButton).toBeEnabled();
  await runButton.click();

  await expect(
    page.getByRole("heading", { name: /Live workflow monitoring/i })
  ).toBeVisible();
  await expect(page.getByText(/Active agents/i)).toBeVisible();
  await expect(page.getByText(/Conflicts & verification requests/i))
    .toBeVisible();
  await expect(page.getByText(/Failures & recovery decisions/i)).toBeVisible();
  await expect(page.getByText(/Artifacts/i).first()).toBeVisible();
  await expect(page.getByText("Unified workflow answer.")).toBeVisible({
    timeout: 30000,
  });
  await expect(page.getByText(/Artifact handoffs/i)).toBeVisible();
  await expect(page.getByText(/data → research/i)).toBeVisible();
});
