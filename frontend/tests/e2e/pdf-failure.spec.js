import { expect, test } from "@playwright/test";

import { getToken, openAgents } from "./helpers";

test("PDF failure is shown without losing findings, and retry succeeds", async ({
  page,
  request,
}) => {
  const token = await getToken(request);
  await openAgents(page, token);

  let intercepted = 0;
  await page.route("**/agents/workflow", async (route) => {
    intercepted += 1;
    await route.fulfill({
      status: 502,
      contentType: "application/json",
      body: JSON.stringify({
        success: false,
        message: "Simulated PDF generation failure.",
        answer: "The data agent found 12 * 12 = 144.",
        run_id: 9999,
      }),
    });
  });

  await page
    .getByPlaceholder(/Analyze this CSV/)
    .fill("calculate 12 * 12 and produce a report");
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: /Run agents/ }).click();

  // The error is visible and the agent findings are preserved.
  await expect(page.getByRole("alert")).toBeVisible({ timeout: 30000 });
  await expect(
    page.getByText("The data agent found 12 * 12 = 144.")
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Retry" })
  ).toBeVisible();
  expect(intercepted).toBe(1);

  // Retry without the interception: the real workflow now succeeds.
  await page.unroute("**/agents/workflow");
  await page.getByRole("button", { name: "Retry" }).click();

  await expect(
    page.getByRole("button", { name: /Download PDF report/ })
  ).toBeVisible({ timeout: 240000 });
  expect(intercepted).toBe(1);
});
