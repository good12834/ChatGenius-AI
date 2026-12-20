import { expect, test } from "@playwright/test";

import { getToken, openAgents } from "./helpers";

test("cancel an active run and keep the cancelled status", async ({
  page,
  request,
}) => {
  const token = await getToken(request);
  await openAgents(page, token);

  // A request that takes long enough to cancel in flight.
  await page
    .getByPlaceholder(/Analyze this CSV/)
    .fill(
      "What are the latest developments in politics and current events? " +
        "Summarize the most important stories with sources."
    );
  await page.getByRole("button", { name: /Run agents/ }).click();

  const cancelButton = page.getByRole("button", {
    name: /^Cancel run$/,
  });
  await expect(cancelButton).toBeVisible({ timeout: 30000 });
  // Cancel while the first (slow) step is still running.
  await page.waitForTimeout(300);
  await cancelButton.click();

  // Confirmation dialog.
  await expect(
    page.getByRole("heading", { name: "Cancel this run?" })
  ).toBeVisible();
  await page.getByRole("button", { name: "Yes, cancel" }).click();

  await expect(page.getByText("Cancel requested…")).toBeVisible({
    timeout: 30000,
  });

  // The in-flight request finishes with a cancelled status.
  await expect(
    page.getByText("cancelled", { exact: false }).first()
  ).toBeVisible({ timeout: 180000 });

  // The status persists after a refresh of the history page.
  await page.goto("/agents/history");
  await expect(
    page.getByText("cancelled", { exact: false }).first()
  ).toBeVisible({ timeout: 30000 });
});
