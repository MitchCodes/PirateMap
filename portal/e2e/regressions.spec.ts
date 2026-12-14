import { test, expect, Page } from "@playwright/test";

async function login(page: Page) {
  await page.goto("/");
  await page
    .getByLabel("Dashboard key")
    .fill("piratemap-browser-test-key-12345");
  await page
    .getByRole("button", { name: "Connect dashboard", exact: true })
    .click();
  await expect(page.getByLabel("Time range")).toBeVisible();
}

test("traffic filters, pagination and request drawer preserve history", async ({
  page,
}) => {
  const request = {
    id: "request-with-a-long-identifier-0001",
    ts: 1700000000,
    status: "failed",
    category: "coding",
    route: "luna-paid",
    kind: "completion",
    duration_ms: 15,
    total_tokens: 240,
    accounting_usd: 0.004,
    calls: [],
    events: [
      { kind: "received", ts: 1700000000 },
      {
        kind: "skipped",
        ts: 1700000000,
        route: "luna-sub",
        detail: "conservative_context_bound_exceeded",
      },
      { kind: "finished", ts: 1700000000, detail: "RoutingError" },
    ],
  };
  await page.route("**/api/requests**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname !== "/api/requests")
      return route.fulfill({ json: request });
    const older = url.searchParams.has("before");
    return route.fulfill({
      json: {
        requests: older ? [] : [request],
        next_cursor: older ? null : "fixture-cursor",
      },
    });
  });
  await login(page);
  await page
    .getByRole("button", { name: "Inspect request " + request.id })
    .click();
  await expect(page.getByRole("dialog")).toContainText(
    "conservative_context_bound_exceeded",
  );
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Inspect request " + request.id }),
  ).toBeFocused();
  await page
    .getByRole("button", { name: "Older requests", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "No requests in this range" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Newest requests", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Inspect request " + request.id }),
  ).toBeVisible();
  for (const value of [
    "300",
    "1800",
    "3600",
    "21600",
    "43200",
    "86400",
    "604800",
    "2592000",
  ]) {
    await page.getByLabel("Time range").selectOption(value);
    await expect(page).toHaveURL(new RegExp("range=" + value));
  }
  await page.getByRole("button", { name: "Filters", exact: true }).click();
  await page.getByLabel("Status", { exact: true }).selectOption("failed");
  await expect(page).toHaveURL(/status=failed/);
  await page.goBack();
  await expect(page.getByLabel("Status", { exact: true })).toHaveValue("");
  await page.getByRole("button", { name: "Reset filters" }).click();
  await expect(page.getByLabel("Time range")).toHaveValue("today");
});

test("live reconnects, pauses presentation, and resumes without a new session", async ({
  page,
}) => {
  let streams = 0,
    summaries = 0;
  await page.route("**/api/events", (route) => {
    streams++;
    return route.fulfill({
      contentType: "text/event-stream",
      body: "event: refresh\ndata: {}\n\n",
    });
  });
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/summary") summaries++;
  });
  await login(page);
  await expect.poll(() => streams).toBeGreaterThanOrEqual(2);
  await page.getByRole("button", { name: "Pause live updates" }).click();
  // Finish the already in-flight refresh, then observe two reconnect cycles.
  await page.waitForTimeout(300);
  const count = summaries,
    connections = streams;
  await expect.poll(() => streams).toBeGreaterThanOrEqual(connections + 2);
  expect(summaries).toBe(count);
  await page.getByRole("button", { name: "Resume live updates" }).click();
  await expect.poll(() => summaries).toBeGreaterThan(count);
});

test("validation and revision conflicts retain configuration edits", async ({
  page,
}) => {
  await login(page);
  await page.getByRole("link", { name: "Configuration", exact: true }).click();
  await page
    .getByRole("button", { name: "Limits & Settings", exact: true })
    .click();
  const daily = page.getByLabel("Daily usd", { exact: true });
  await daily.fill("9.25");
  await page.route("**/api/admin/validate", (route) =>
    route.fulfill({
      status: 422,
      json: {
        error: "Configuration validation failed",
        fields: [
          { path: "limits.daily_usd", message: "A fixture validation error" },
        ],
      },
    }),
  );
  await page
    .getByRole("button", { name: "Review changes", exact: true })
    .click();
  await expect(daily).toHaveAttribute("aria-invalid", "true");
  await expect(page.locator('[id="error-limits.daily_usd"]')).toHaveText(
    "A fixture validation error",
  );
  await page.unroute("**/api/admin/validate");
  await page
    .getByRole("button", { name: "Review changes", exact: true })
    .click();
  await page.route("**/api/admin/apply", (route) =>
    route.fulfill({
      status: 409,
      json: { error: "Configuration changed. Reload and review your edits." },
    }),
  );
  await page
    .getByRole("button", { name: "Apply reviewed configuration", exact: true })
    .click();
  await expect(
    page.getByText("Your draft is preserved.", { exact: false }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Limits & Settings", exact: true })
    .click();
  await expect(daily).toHaveValue("9.25");
  await page
    .getByRole("button", { name: "Advanced YAML", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Generate YAML from forms", exact: true })
    .click();
  await expect(page.getByLabel("Configuration YAML")).toContainText(
    "daily_usd: 9.25",
  );
});

test("mobile navigation and reduced motion remain usable at narrow widths", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 320, height: 760 });
  await login(page);
  for (const width of [320, 390, 768, 820, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBeTruthy();
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Menu", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("link", { name: "Configuration", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Configuration", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
});

test("comparison is limited to four and unknown evidence stays explicit", async ({
  page,
}) => {
  await page.route("**/api/models?connection=*", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    const base = data.models[0];
    data.sources = [
      { source: "fixture-catalog", stale: true, fetched_at: 1700000000 },
    ];
    data.models = Array.from({ length: 6 }, (_, i) => ({
      ...base,
      id: "fixture/model-" + i,
      name: "Fixture model " + i,
      provider_context: null,
      advertised_context: null,
      benchmarks: [],
      unknown_benchmark_groups: ["coding"],
      pricing: {
        ...base.pricing,
        billing: "metered",
        input_per_million: null,
        output_per_million: null,
      },
    }));
    await route.fulfill({ json: data });
  });
  await login(page);
  await page.getByRole("link", { name: "Models", exact: true }).click();
  await expect(
    page.getByText("fixture-catalog: stale / unavailable", { exact: false }),
  ).toBeVisible();
  for (let i = 0; i < 4; i++)
    await page
      .getByRole("button", { name: "Compare fixture/model-" + i, exact: true })
      .click();
  await expect(
    page.getByRole("button", { name: "Compare fixture/model-4", exact: true }),
  ).toBeDisabled();
  await page
    .getByRole("button", { name: "Compare selected models", exact: true })
    .click();
  await expect(
    page.getByRole("dialog", { name: "Model comparison", exact: true }),
  ).toContainText("Unknown");
  await page.keyboard.press("Escape");
  await page
    .getByRole("button", {
      name: "Model details: fixture/model-0",
      exact: true,
    })
    .click();
  await page.getByRole("button", { name: "Benchmarks", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText(
    "Unknown evidence: Coding",
  );
  await page.keyboard.press("Escape");
  await page
    .getByRole("button", { name: "Compare fixture/model-0", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Compare fixture/model-4", exact: true }),
  ).toBeEnabled();
});

test("expired authorization clears the session without persisting a key", async ({
  page,
}) => {
  await login(page);
  await page.route("**/api/summary?*", (route) =>
    route.fulfill({ status: 401, json: { error: "Unauthorized" } }),
  );
  await page.getByLabel("Time range").selectOption("1800");
  await expect(
    page.getByRole("button", { name: "Connect dashboard", exact: true }),
  ).toBeVisible();
  await expect(page.getByLabel("Dashboard key")).toHaveValue("");
  const storage = await page.evaluate(() => [
    JSON.stringify(localStorage),
    JSON.stringify(sessionStorage),
    location.href,
  ]);
  expect(storage.join("")).not.toContain("piratemap-browser-test-key");
});

test("read-only features hide administration and credential setup uses write-only fields", async ({
  page,
}) => {
  await page.route("**/api/features", (route) =>
    route.fulfill({ json: { editor: false, model_explorer: true } }),
  );
  await login(page);
  await expect(
    page.getByRole("link", { name: "Configuration", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("link", { name: "Models", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Refresh sources" }),
  ).toHaveCount(0);
  await page.unroute("**/api/features");
  await page.reload();
  await login(page);
  await page.getByRole("link", { name: "Configuration", exact: true }).click();
  await page.getByRole("button", { name: "openrouter", exact: true }).click();
  await page.getByText("Save a new API key", { exact: true }).click();
  await page
    .getByLabel("Credential label", { exact: true })
    .fill("Fixture key");
  await page
    .getByLabel("API key", { exact: true })
    .fill("fixture-secret-not-a-real-key");
  await page.route("**/api/admin/credentials", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    expect(route.request().postDataJSON()).toEqual({
      label: "Fixture key",
      value: "fixture-secret-not-a-real-key",
    });
    await route.fulfill({ json: { id: "a".repeat(32), label: "Fixture key" } });
  });
  await page.getByRole("button", { name: "Save key", exact: true }).click();
  await expect(page.getByLabel("API key", { exact: true })).toHaveValue("");
  await expect(
    page.getByLabel("Saved credential", { exact: true }),
  ).toHaveValue("a".repeat(32));
  await page.getByRole("button", { name: "chatgpt", exact: true }).click();
  await page.route("**/api/admin/connections/chatgpt/login", (route) =>
    route.fulfill({
      json: {
        id: "fixture-job",
        status: "waiting",
        verification_uri: "https://example.com/login",
        user_code: "ABCD-EFGH",
        expires_at: 2000000000,
      },
    }),
  );
  await page.route("**/api/admin/auth-jobs/fixture-job", (route) =>
    route.fulfill({
      json: {
        id: "fixture-job",
        status: route.request().method() === "DELETE" ? "cancelled" : "waiting",
        verification_uri: "https://example.com/login",
        user_code: "ABCD-EFGH",
        expires_at: 2000000000,
      },
    }),
  );
  await page
    .getByRole("button", { name: "Sign in with device code", exact: true })
    .click();
  await expect(
    page.getByRole("link", { name: "Open provider sign-in" }),
  ).toHaveAttribute("href", "https://example.com/login");
  await expect(page.getByText("ABCD-EFGH", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Cancel login", exact: true }).click();
  await expect(
    page.getByText("Login: cancelled", { exact: false }),
  ).toBeVisible();
});

test("configuration and catalog loading errors can be retried", async ({
  page,
}) => {
  let failConfig = true,
    failModels = true;
  await page.route("**/api/admin/config", (route) =>
    failConfig
      ? route.fulfill({
          status: 503,
          json: { error: "Fixture configuration unavailable" },
        })
      : route.continue(),
  );
  await page.route("**/api/models/connections", (route) =>
    failModels
      ? route.fulfill({
          status: 503,
          json: { error: "Fixture catalog unavailable" },
        })
      : route.continue(),
  );
  await login(page);
  await page.getByRole("link", { name: "Configuration", exact: true }).click();
  await expect(
    page.getByText("Fixture configuration unavailable", { exact: false }),
  ).toBeVisible();
  failConfig = false;
  await page
    .getByRole("button", { name: "Retry configuration", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Connections", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Models", exact: true }).click();
  await expect(
    page.getByText("Fixture catalog unavailable", { exact: false }),
  ).toBeVisible();
  failModels = false;
  await page
    .getByRole("button", { name: "Retry model catalog", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: /Model details:/ }).first(),
  ).toBeVisible();
});
