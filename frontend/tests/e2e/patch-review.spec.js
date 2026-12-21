import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { API, authHeaders, getToken, openAgents } from "./helpers";

const PROJECT_ROOT = path.resolve(process.cwd(), "..");
const TMP_DIR = path.join(PROJECT_ROOT, "e2e_tmp_patches");

function repoPath(relative) {
  return path.join(TMP_DIR, relative);
}

function sha256(content) {
  return crypto.createHash("sha256").update(content).digest("hex");
}

async function createProposal(request, token, patches) {
  const response = await request.post(`${API}/agents/patches`, {
    headers: authHeaders(token),
    data: { patches },
  });
  expect(response.status()).toBe(201);
  const body = await response.json();
  return body.proposal;
}

async function openProposal(page, token, proposalId) {
  await openAgents(page, token);
  await page.goto(`/agents/patches/${proposalId}`);
  await expect(
    page.getByRole("heading", { name: /Patch Review/i })
  ).toBeVisible();
}

test.describe.configure({ mode: "serial" });

test.beforeAll(() => {
  fs.rmSync(TMP_DIR, { recursive: true, force: true });
  fs.mkdirSync(TMP_DIR, { recursive: true });
});

test.afterAll(() => {
  fs.rmSync(TMP_DIR, { recursive: true, force: true });
});

test("1-4: opens a proposal, shows files, diffs and validation", async ({
  page,
  request,
}) => {
  const token = await getToken(request);
  const stamp = Date.now();
  const relative = `display_${stamp}.py`;

  const proposal = await createProposal(request, token, [
    {
      path: `e2e_tmp_patches/${relative}`,
      operation: "create",
      content: "def hello():\n    return 'world'\n",
    },
    {
      path: `e2e_tmp_patches/second_${stamp}.py`,
      operation: "create",
      content: "VALUE = 42\n",
    },
  ]);

  await openProposal(page, token, proposal.proposal_id);

  await expect(page.getByText(proposal.proposal_id)).toBeVisible();
  await expect(
    page.getByText(`e2e_tmp_patches/${relative}`).first()
  ).toBeVisible();
  await expect(
    page.getByText(`e2e_tmp_patches/second_${stamp}.py`).first()
  ).toBeVisible();

  await expect(page.getByText("+def hello():")).toBeVisible();
  await expect(page.getByText("+    return 'world'")).toBeVisible();
  await expect(page.getByText("+VALUE = 42")).toBeVisible();

  await expect(
    page.getByText(/Validation passed when the proposal was created/i)
  ).toBeVisible();
  await expect(
    page.getByText(/Only the proposal owner can apply/i)
  ).toBeVisible();
});

test("5: rejecting a proposal never applies it", async ({ page, request }) => {
  const token = await getToken(request);
  const relative = `reject_${Date.now()}.py`;

  const proposal = await createProposal(request, token, [
    {
      path: `e2e_tmp_patches/${relative}`,
      operation: "create",
      content: "REJECTED = True\n",
    },
  ]);

  await openProposal(page, token, proposal.proposal_id);
  await page.getByRole("button", { name: "Reject" }).click();

  await expect(
    page.getByText(`e2e_tmp_patches/${relative}`)
  ).toHaveCount(0);
  expect(fs.existsSync(repoPath(relative))).toBe(false);
});

test("6-7: approving applies the patch and rollback restores it", async ({
  page,
  request,
}) => {
  const token = await getToken(request);
  const relative = `apply_${Date.now()}.py`;

  const proposal = await createProposal(request, token, [
    {
      path: `e2e_tmp_patches/${relative}`,
      operation: "create",
      content: "APPLIED = True\n",
    },
  ]);

  await openProposal(page, token, proposal.proposal_id);
  await page.getByRole("button", { name: /Approve and apply/ }).click();
  await page.getByRole("button", { name: "Yes, apply" }).click();

  await expect(page.getByText(/Applied 1 file/)).toBeVisible({
    timeout: 30000,
  });
  expect(fs.existsSync(repoPath(relative))).toBe(true);
  expect(fs.readFileSync(repoPath(relative), "utf-8")).toContain(
    "APPLIED = True"
  );

  await page.getByRole("button", { name: "Rollback" }).click();

  await expect(page.getByText(/Rolled back/)).toBeVisible({
    timeout: 30000,
  });
  expect(fs.existsSync(repoPath(relative))).toBe(false);
});

test("8: missing proposals, unauthorized access and stale patches", async ({
  page,
  request,
}) => {
  const token = await getToken(request);
  const otherToken = await getToken(request, "e2e-other@example.com");

  // Missing proposal.
  await openProposal(page, token, "pp_doesnotexist");
  await expect(
    page.getByText(/not found, expired, or belongs to another user/i)
  ).toBeVisible();

  // Unauthorized: another user cannot open (or approve) the proposal.
  const relative = `stale_${Date.now()}.py`;
  const absolute = repoPath(relative);
  fs.writeFileSync(absolute, "original\n", "utf-8");
  try {
    const proposal = await createProposal(request, token, [
      {
        path: `e2e_tmp_patches/${relative}`,
        operation: "update",
        content: "changed by the agent\n",
        expected_sha256: sha256("original\n"),
      },
    ]);

    await openProposal(page, otherToken, proposal.proposal_id);
    await expect(
      page.getByText(/not found, expired, or belongs to another user/i)
    ).toBeVisible();
    expect(
      await page.getByRole("button", { name: /Approve and apply/ }).count()
    ).toBe(0);

    // Stale: the file changed after the proposal was generated.
    fs.writeFileSync(absolute, "modified outside the agent\n", "utf-8");

    await openProposal(page, token, proposal.proposal_id);
    await page.getByRole("button", { name: /Approve and apply/ }).click();
    await page.getByRole("button", { name: "Yes, apply" }).click();

    await expect(
      page.getByText(/hash mismatch|changed since/i)
    ).toBeVisible({ timeout: 30000 });
    expect(fs.readFileSync(absolute, "utf-8")).toBe(
      "modified outside the agent\n"
    );
  } finally {
    fs.rmSync(absolute, { force: true });
  }
});

test("11.4.6: checks display is honest (not run, passed, failed, timed out)", async ({
  page,
  request,
}) => {
  const token = await getToken(request);
  const proposal = await createProposal(request, token, [
    {
      path: `e2e_tmp_patches/checks_${Date.now()}.py`,
      operation: "create",
      content: "VALUE = 1\n",
    },
  ]);

  // Real backend: checks were not requested, so they must show not_run.
  await openProposal(page, token, proposal.proposal_id);
  await expect(
    page.getByText(/Checks were not executed/i)
  ).toBeVisible();
  await expect(page.getByText("not run", { exact: true })).toHaveCount(2);

  // UI rendering of the other statuses (the backend contract is covered by
  // the pytest suite: passed/failed/lint failure/timed_out).
  const routePattern = `**/api/agents/patches/${proposal.proposal_id}`;
  for (const status of ["passed", "failed", "timed_out"]) {
    await page.route(routePattern, (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          proposal: {
            ...proposal,
            checks: {
              status,
              tests: {
                status,
                output: status === "failed" ? "1 failed in 0.1s" : "",
              },
              lint: { status: status === "timed_out" ? "passed" : status },
            },
          },
        }),
      })
    );

    await page.reload();
    const label = status.replaceAll("_", " ");
    await expect(
      page.getByText(label, { exact: true }).first()
    ).toBeVisible();
    if (status === "failed") {
      await expect(page.getByText("1 failed in 0.1s")).toBeVisible();
    }

    await page.unroute(routePattern);
  }
});
