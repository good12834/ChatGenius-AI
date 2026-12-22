import { expect, test } from "@playwright/test";

import { getToken } from "./helpers";

const ANALYTICS = {
  total_sessions: 4,
  completed: 2,
  failed: 1,
  cancelled: 1,
  interrupted: 0,
  active: 0,
  success_rate: 0.5,
  average_iterations: 2.25,
  regression_sessions: 1,
  regression_frequency: 0.25,
  average_duration_seconds: 12.5,
};

const SESSIONS = [
  {
    session_id: 5,
    status: "failed",
    current_iteration: 2,
    max_iterations: 3,
    created_at: "2026-12-21T10:00:00",
  },
  {
    session_id: 4,
    status: "completed",
    current_iteration: 1,
    max_iterations: 3,
    created_at: "2026-12-20T09:00:00",
  },
];

const DETAIL = {
  id: 5,
  session_id: 5,
  status: "failed",
  current_iteration: 2,
  max_iterations: 3,
  proposal_id: "pp_demo",
  result: {
    status: "regression_introduced",
    reason:
      "The repair fixed the target but introduced regressions: " +
      "tests/test_extra.py::test_positive.",
  },
  error_message: null,
};

const EVENTS = [
  {
    id: 1,
    iteration: 1,
    status: "failed",
    feedback: "Initial targeted test failed.",
    new_failures: [],
    patch_count: 1,
    duration_ms: 100,
  },
  {
    id: 2,
    iteration: 2,
    status: "regression",
    feedback:
      "The targeted tests pass but the repair introduced regressions: " +
      "tests/test_extra.py::test_positive",
    new_failures: ["tests/test_extra.py::test_positive"],
    patch_count: 1,
    duration_ms: 120,
  },
];

async function login(page, request) {
  const token = await getToken(request);
  await page.addInitScript((value) => {
    window.localStorage.setItem("access_token", value);
  }, token);
}

function json(route, body, status = 200) {
  return route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
}

test("dashboard shows analytics, sessions, filters and details", async ({
  page,
  request,
}) => {
  await login(page, request);

  const requestedUrls = [];

  await page.route("**/api/repair/**", (route) => {
    const url = route.request().url();
    requestedUrls.push(url);

    if (url.endsWith("/api/repair/analytics")) {
      return json(route, { success: true, analytics: ANALYTICS });
    }
    if (url.includes("/iterations/5/events")) {
      return json(route, { success: true, events: EVENTS });
    }
    if (url.includes("/iterations/5")) {
      return json(route, { success: true, session: DETAIL });
    }
    if (url.includes("/iterations")) {
      const filtered = url.includes("status=failed");
      return json(route, {
        success: true,
        sessions: filtered ? SESSIONS.slice(0, 1) : SESSIONS,
        total: filtered ? 1 : 2,
      });
    }
    return route.continue();
  });

  await page.goto("/repair/history");

  await expect(
    page.getByRole("heading", { name: /Repair History/i })
  ).toBeVisible();

  // Analytics
  await expect(page.getByText("50%")).toBeVisible();
  await expect(page.getByText("25%")).toBeVisible();
  await expect(page.getByText("2.25")).toBeVisible();
  await expect(page.getByText(/Average duration: 12.5s/)).toBeVisible();

  // Sessions
  await expect(page.getByText("Repair #5")).toBeVisible();
  await expect(page.getByText("Repair #4")).toBeVisible();
  await expect(page.getByText("Repair #99")).toHaveCount(0);

  // Status filter drives the API and the list
  await page.getByLabel("Filter by status").selectOption("failed");
  await expect
    .poll(() => requestedUrls.some((url) => url.includes("status=failed")))
    .toBe(true);
  await expect(page.getByText("Repair #4")).toHaveCount(0);
  await expect(page.getByText("Repair #5")).toBeVisible();

  // Details and iteration timeline
  await page.getByText("Repair #5").click();
  await expect(page.getByText("Iteration 1", { exact: true })).toBeVisible();
  await expect(page.getByText("Iteration 2", { exact: true })).toBeVisible();
  await expect(page.getByText("Initial targeted test failed.")).toBeVisible();

  // Regression-introducing repair is identifiable
  await expect(page.getByText("regression", { exact: true }).first()).toBeVisible();
  await expect(
    page.getByText(/tests\/test_extra\.py::test_positive/).first()
  ).toBeVisible();
  await expect(page.getByText(/regression_introduced/)).toBeVisible();

  // Proposal link requires approval
  await expect(
    page.getByRole("link", { name: "pp_demo" })
  ).toHaveAttribute("href", "/agents/patches/pp_demo");
  await expect(
    page.getByText(/Approval is required before applying/)
  ).toBeVisible();
});

test("empty history renders an empty state", async ({ page, request }) => {
  await login(page, request);

  await page.route("**/api/repair/**", (route) => {
    const url = route.request().url();
    if (url.endsWith("/api/repair/analytics")) {
      return json(route, {
        success: true,
        analytics: { ...ANALYTICS, total_sessions: 0, success_rate: 0 },
      });
    }
    return json(route, { success: true, sessions: [], total: 0 });
  });

  await page.goto("/repair/history");
  await expect(page.getByText("No repair sessions yet.")).toBeVisible();
});

test("API failure renders an error", async ({ page, request }) => {
  await login(page, request);

  await page.route("**/api/repair/**", (route) =>
    json(route, { success: false, message: "boom" }, 500)
  );

  await page.goto("/repair/history");
  await expect(
    page.getByText("Could not load the repair history.")
  ).toBeVisible();
});

test("missing detail is not displayed", async ({ page, request }) => {
  await login(page, request);

  await page.route("**/api/repair/**", (route) => {
    const url = route.request().url();
    if (url.endsWith("/api/repair/analytics")) {
      return json(route, { success: true, analytics: ANALYTICS });
    }
    if (url.includes("/iterations/5")) {
      return json(route, { success: false, message: "not found" }, 404);
    }
    return json(route, { success: true, sessions: SESSIONS, total: 2 });
  });

  await page.goto("/repair/history");
  await page.getByText("Repair #5").click();

  await expect(
    page.getByText("Could not load the repair detail.")
  ).toBeVisible();
  await expect(page.getByText("Iteration 1", { exact: true })).toHaveCount(0);
});
