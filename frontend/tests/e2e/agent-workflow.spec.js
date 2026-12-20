import { execSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import {
  getToken,
  openAgents,
  createKnowledgeBase,
} from "./helpers";

const FIXTURE = path.join(
  process.cwd(), "tests", "e2e", "fixtures", "sales.xlsx"
);

test.describe.configure({ mode: "serial" });

test("complete Excel-to-PDF workflow and download verification", async ({
  page,
  request,
}) => {
  const token = await getToken(request);
  await openAgents(page, token);

  await expect(
    page.getByRole("heading", { name: /Multi-Agent Workspace/i })
  ).toBeVisible();

  await page.locator('input[type="file"]').setInputFiles(FIXTURE);
  await page
    .getByPlaceholder(/Analyze this CSV/)
    .fill(
      "Analyze the uploaded sales Excel file and summarize the key numbers."
    );
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: /Run agents/ }).click();

  const downloadButton = page.getByRole("button", {
    name: /Download PDF report/,
  });
  await expect(downloadButton).toBeVisible({ timeout: 240000 });

  const downloadPromise = page.waitForEvent("download");
  await downloadButton.click();
  const download = await downloadPromise;
  const savedPath = path.join(test.info().outputDir, "report.pdf");
  await download.saveAs(savedPath);
  const buffer = fs.readFileSync(savedPath);

  expect(buffer.subarray(0, 4).toString()).toBe("%PDF");
  expect(buffer.length).toBeGreaterThan(1000);

  // Content verification, not just the file signature.
  const python = path.resolve(
    process.cwd(), "..", "backend", "venv", "Scripts", "python.exe"
  );
  const validator = path.resolve(
    process.cwd(), "tests", "e2e", "validate_pdf.py"
  );
  execSync(
    `"${python}" "${validator}" "${savedPath}" "Executive Summary" ` +
      `"Sales & Data Analysis" "Verification & Conflicts" "Conclusion"`,
    { stdio: "inherit" }
  );
});

test("empty knowledge base produces a partial run", async ({
  page,
  request,
}) => {
  const token = await getToken(request);
  const knowledgeBaseId = await createKnowledgeBase(
    request, token, `Empty KB ${Date.now()}`
  );

  await openAgents(page, token);

  await page.getByRole("checkbox").check();
  await page.locator("select").selectOption(String(knowledgeBaseId));
  await page
    .getByPlaceholder(/Analyze this CSV/)
    .fill("Compare current market trends with my knowledge base.");
  await page.getByRole("button", { name: /Run agents/ }).click();

  await expect(
    page.getByText(/Knowledge comparison: included/)
  ).toBeVisible({ timeout: 240000 });

  // An empty knowledge base must fail the step, not invent findings.
  await expect(
    page.getByText(/No knowledge base content matched/i).first()
  ).toBeVisible({ timeout: 30000 });

  await expect(
    page.getByText("partial", { exact: false }).first()
  ).toBeVisible();
});
