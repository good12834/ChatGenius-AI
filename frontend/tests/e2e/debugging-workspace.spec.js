import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { API, authHeaders, getToken } from "./helpers";

const PROJECT_ROOT = path.resolve(process.cwd(), "..");
const TMP_DIR = path.join(PROJECT_ROOT, "e2e_tmp_debug");
const BUGGY = path.join(TMP_DIR, "buggy.py");
const TEST_FILE = path.join(TMP_DIR, "test_buggy.py");

const ORIGINAL =
  "def divide(a, b):\n    return a / b\n";
const FIXED =
  "def divide(a, b):\n    if b == 0:\n        return 0\n    return a / b\n";

const ERROR_TEXT = `Traceback (most recent call last):
  File "${BUGGY}", line 2, in divide
    return a / b
ZeroDivisionError: division by zero
`;

// Execute is the only step that writes to the repository, and the plan scope
// confines it to the disposable folder created here.
test.describe.configure({ mode: "serial" });

test.beforeAll(() => {
  fs.rmSync(TMP_DIR, { recursive: true, force: true });
  fs.mkdirSync(TMP_DIR, { recursive: true });
  fs.writeFileSync(BUGGY, ORIGINAL, "utf-8");
  fs.writeFileSync(
    TEST_FILE,
    "from buggy import divide\n\ndef test_divide():\n    assert divide(1, 0) == 0\n",
    "utf-8"
  );
});

test.afterAll(() => {
  fs.rmSync(TMP_DIR, { recursive: true, force: true });
});

test("11.5.7: debugging workspace end-to-end review", async ({
  page,
  request,
}) => {
  const token = await getToken(request);
  await page.addInitScript((value) => {
    window.localStorage.setItem("access_token", value);
  }, token);
  await page.goto("/debugging");

  await expect(
    page.getByRole("heading", { name: /Debugging Workspace/i })
  ).toBeVisible();

  // 1-2. Submit the error for analysis.
  await page
    .getByPlaceholder(/Paste a traceback/)
    .fill(ERROR_TEXT);
  await page.getByRole("button", { name: "Analyze" }).click();

  // 3. Root-cause findings and evidence.
  const diagnosis = page
    .locator("section")
    .filter({ hasText: "Error diagnosis" });
  await expect(
    diagnosis.getByText("ZeroDivisionError").first()
  ).toBeVisible();

  const rootCause = page
    .locator("section")
    .filter({ hasText: "Root-cause analysis" });
  await expect(rootCause).toBeVisible();
  await expect(
    rootCause.getByText("e2e_tmp_debug/buggy.py", { exact: false }).first()
  ).toBeVisible();
  await expect(
    rootCause.getByText(/Stack frame .* is in .*buggy\.py/).first()
  ).toBeVisible();

  // 4. Reproduction status.
  await page.getByRole("button", { name: "Reproduce" }).click();
  const reproduction = page
    .locator("section")
    .filter({ hasText: "Reproduction" });
  await expect(reproduction.getByText("reproduced").first()).toBeVisible({
    timeout: 120000,
  });

  // 5. Debugging plan.
  await page
    .getByRole("button", { name: "Generate debugging plan" })
    .click();
  const planSection = page
    .locator("section")
    .filter({ hasText: "Debugging plan" });
  await expect(planSection).toBeVisible();
  await expect(
    planSection.getByText("Fix the failing code path", { exact: false })
      .first()
  ).toBeVisible();
  await expect(planSection.getByText("approval").first()).toBeVisible();

  // 6. Prepare a patch and verify the approval controls.
  await page.getByLabel("Structured patch set (JSON)").fill(
    JSON.stringify([
      { path: "e2e_tmp_debug/buggy.py", operation: "update", content: FIXED },
    ])
  );
  await page.getByRole("button", { name: "Prepare patch" }).click();
  await expect(page.getByText(/proposal pp_/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Approve repair" })
  ).toBeEnabled();
  await expect(
    page.getByRole("button", { name: "Execute repair" })
  ).toBeDisabled();

  // 9. Scope rejection: an out-of-scope patch is refused.
  await page.getByLabel("Structured patch set (JSON)").fill(
    JSON.stringify([
      {
        path: "backend/config.py",
        operation: "update",
        content: "# out of scope\n",
      },
    ])
  );
  await page.getByRole("button", { name: "Prepare patch" }).click();
  await expect(page.getByRole("alert")).toContainText(/outside the approved scope/i);

  // Restore the in-scope patch text, then approve and execute.
  await page.getByLabel("Structured patch set (JSON)").fill(
    JSON.stringify([
      { path: "e2e_tmp_debug/buggy.py", operation: "update", content: FIXED },
    ])
  );
  await page.getByRole("button", { name: "Approve repair" }).click();
  await page.getByRole("button", { name: "Execute repair" }).click();

  // 7. Execute an approved repair.
  await expect(page.getByText(/execution:/)).toBeVisible({
    timeout: 120000,
  });
  await expect(page.getByText("success").first()).toBeVisible();
  expect(fs.readFileSync(BUGGY, "utf-8")).toContain("if b == 0");

  // 8. Verification.
  await page
    .getByPlaceholder("tests/test_example.py")
    .fill("e2e_tmp_debug/test_buggy.py");
  await page.getByRole("button", { name: "Verify repair" }).click();

  const verification = page
    .locator("section")
    .filter({ hasText: "Repair verification" });
  await expect(verification.getByText("passed").first()).toBeVisible({
    timeout: 180000,
  });
  await expect(
    verification.getByText("resolved", { exact: false }).first()
  ).toBeVisible();

  // 9b. Unauthorized plan denial (API-level inside the browser context).
  const otherToken = await getToken(request, "e2e-other@example.com");
  const runs = await (
    await request.get(`${API}/agents/runs`, {
      headers: authHeaders(otherToken),
    })
  ).json();
  expect(runs.runs).toEqual([]);
});
