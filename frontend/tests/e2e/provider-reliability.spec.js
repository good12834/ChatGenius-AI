import { test, expect } from "@playwright/test";
import { getToken } from "./helpers";

const sanitizedSnapshot = {
  success: true,
  providers: {
    ollama: {
      provider: "ollama",
      status: "healthy",
      circuit: {
        state: "closed",
        consecutive_failures: 0,
        failure_threshold: 3,
        cooldown_seconds: 30,
        retry_after_seconds: 0,
        open_count: 0,
      },
      requests: {
        total: 5,
        success: 5,
        failure: 0,
        retries: 0,
        fallbacks: 0,
        blocked_by_circuit: 0,
      },
      success_rate: 1,
      last_failure_category: null,
      last_latency_ms: 120,
      last_success_at: 1735000000,
      last_failure_at: null,
      last_operation: "chat",
    },
    gemini: {
      provider: "gemini",
      status: "circuit_open",
      circuit: {
        state: "open",
        consecutive_failures: 3,
        failure_threshold: 3,
        cooldown_seconds: 30,
        retry_after_seconds: 12,
        open_count: 1,
      },
      requests: {
        total: 4,
        success: 1,
        failure: 3,
        retries: 2,
        fallbacks: 1,
        blocked_by_circuit: 2,
      },
      success_rate: 0.25,
      last_failure_category: "timeout",
      last_latency_ms: 15000,
      last_success_at: 1735000000,
      last_failure_at: 1735000100,
      last_operation: "chat",
    },
  },
  policy: {
    retry: {
      enabled: true,
      max_retries: 1,
      base_delay_ms: 150,
      max_delay_ms: 1000,
      jitter: 0.2,
      max_retry_after_seconds: 5,
    },
    circuit_breaker: { failure_threshold: 3, cooldown_seconds: 30 },
    timeouts: {
      gemini_chat_ms: 15000,
      gemini_research_ms: 60000,
      ollama_seconds: 300,
      ollama_connect_seconds: 10,
    },
    routing: {
      gemini_enabled: true,
      ollama_enabled: true,
      auto_fallback_enabled: true,
      explicit_provider_isolation: true,
    },
  },
};

test.describe("Provider reliability dashboard", () => {
  test("renders sanitized provider health, circuits and policies", async ({
    page,
    request,
  }) => {
    const token = await getToken(request);

    await page.addInitScript((value) => {
      window.localStorage.setItem("access_token", value);
    }, token);

    await page.route("**/api/settings", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          settings: { language: "en", response_style: "balanced" },
        }),
      })
    );
    await page.route("**/api/health/providers", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(sanitizedSnapshot),
      })
    );

    await page.goto("/settings");
    await page
      .getByRole("button", { name: /Provider Reliability/i })
      .click();

    await expect(
      page.getByRole("heading", { name: /Provider Reliability/i })
    ).toBeVisible();
    await expect(page.getByText("Ollama (local)")).toBeVisible();
    await expect(page.getByText("Gemini (cloud)")).toBeVisible();
    await expect(page.getByText("Circuit open")).toBeVisible();
    await expect(page.getByText("Healthy", { exact: true })).toBeVisible();
    await expect(page.getByText("3 / 3")).toBeVisible();
    await expect(
      page.getByText("Explicit provider selections stay on the selected provider.")
    ).toBeVisible();
    await expect(page.getByText("Gemini chat: 15000 ms")).toBeVisible();

    const content = await page.locator("body").innerText();
    expect(content).not.toContain("AIza");
    expect(content).not.toContain("Bearer");
    expect(content).not.toContain("RESOURCE_EXHAUSTED");
    expect(content).not.toContain("raw provider detail");
  });
});
