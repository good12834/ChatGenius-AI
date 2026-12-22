import { expect, test } from "@playwright/test";

import { getToken } from "./helpers";

async function login(page, request) {
  const token = await getToken(request);
  await page.addInitScript((value) => {
    window.localStorage.setItem("access_token", value);
  }, token);
}

function sessionBody(overrides = {}) {
  return JSON.stringify({
    success: true,
    session: {
      session_id: 7,
      status: "running",
      max_iterations: 3,
      current_iteration: 1,
      proposal_id: null,
      result: {},
      ...overrides,
    },
  });
}

const EVENTS = JSON.stringify({
  success: true,
  events: [
    {
      id: 1,
      iteration: 1,
      status: "failed",
      feedback: "Initial targeted test failed.",
      new_failures: [],
      patch_count: 1,
      duration_ms: 120,
    },
  ],
});

test("repair workspace shows iterations and cancels a running repair", async ({
  page,
  request,
}) => {
  await login(page, request);

  let status = "running";
  await page.route("**/api/repair/iterations", (route) =>
    route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        success: true,
        session: {
          session_id: 7,
          status: "queued",
          max_iterations: 3,
          current_iteration: 0,
        },
      }),
    })
  );
  await page.route("**/api/repair/iterations/7", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: sessionBody({ status }),
    })
  );
  await page.route("**/api/repair/iterations/7/events", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: EVENTS,
    })
  );
  await page.route("**/api/repair/iterations/7/cancel", (route) => {
    status = "cancel_requested";
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ success: true, signalled: true }),
    });
  });

  await page.goto("/repair");
  await page
    .getByPlaceholder(/Paste the traceback/)
    .fill("ZeroDivisionError: division by zero");
  await page.getByRole("button", { name: "Start repair" }).click();

  await expect(page.getByText("Repair session #7")).toBeVisible();
  await expect(page.getByText("Iteration 1").first()).toBeVisible();
  await expect(
    page.getByText("Initial targeted test failed.")
  ).toBeVisible();
  await expect(page.getByText("iteration 1 of 3")).toBeVisible();

  await page.getByRole("button", { name: /^Cancel$/ }).click();
  await expect(
    page.getByRole("heading", { name: "Cancel this repair?" })
  ).toBeVisible();
  await page.getByRole("button", { name: "Yes, cancel" }).click();

  await expect(
    page.getByText("cancel requested", { exact: false }).first()
  ).toBeVisible({ timeout: 15000 });
});

test("recovery controls appear for an interrupted repair", async ({
  page,
  request,
}) => {
  await login(page, request);

  let resumeCalled = false;
  await page.route("**/api/repair/iterations", (route) =>
    route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        success: true,
        session: {
          session_id: 8,
          status: "interrupted",
          max_iterations: 3,
          current_iteration: 2,
        },
      }),
    })
  );
  await page.route("**/api/repair/iterations/8", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: sessionBody({
        session_id: 8,
        status: "interrupted",
        current_iteration: 2,
      }),
    })
  );
  await page.route("**/api/repair/iterations/8/events", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: EVENTS,
    })
  );
  await page.route("**/api/repair/iterations/8/resume", (route) => {
    resumeCalled = true;
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ success: true, resumed: true }),
    });
  });

  await page.goto("/repair");
  await page
    .getByPlaceholder(/Paste the traceback/)
    .fill("ZeroDivisionError: division by zero");
  await page.getByRole("button", { name: "Start repair" }).click();

  await expect(
    page.getByRole("button", { name: /Resume unfinished repair/ })
  ).toBeVisible();
  await expect(
    page.getByText(/Only unfinished iterations re-run/)
  ).toBeVisible();

  await page
    .getByRole("button", { name: /Resume unfinished repair/ })
    .click();
  await expect.poll(() => resumeCalled).toBe(true);
});

test("a failed repair links to the patch proposal for approval", async ({
  page,
  request,
}) => {
  await login(page, request);

  await page.route("**/api/repair/iterations", (route) =>
    route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        success: true,
        session: {
          session_id: 9,
          status: "failed",
          max_iterations: 2,
          current_iteration: 2,
          proposal_id: "pp_example",
          result: {
            status: "not_repaired",
            reason: "The repair introduced new failures.",
          },
        },
      }),
    })
  );

  await page.goto("/repair");
  await page
    .getByPlaceholder(/Paste the traceback/)
    .fill("ZeroDivisionError: division by zero");
  await page.getByRole("button", { name: "Start repair" }).click();

  await expect(page.getByText(/not_repaired/)).toBeVisible();
  await expect(
    page.getByRole("link", { name: "pp_example" })
  ).toHaveAttribute("href", "/agents/patches/pp_example");
  await expect(
    page.getByText(/Approval is still required/)
  ).toBeVisible();
});
