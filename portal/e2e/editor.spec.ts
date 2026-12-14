import { test, expect } from "@playwright/test";
test("explore evidence, edit configuration, and apply a reviewed revision", async ({
  page,
}) => {
  const suffix = Date.now();
  const connectionName = "browser-connection-" + suffix,
    routeName = "browser-route-" + suffix,
    categoryName = "browser-category-" + suffix;
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await page
    .getByLabel("Dashboard key")
    .fill("piratemap-browser-test-key-12345");
  await page
    .getByRole("button", { name: "Connect dashboard", exact: true })
    .click();
  await page.getByRole("link", { name: "Models", exact: true }).click();
  await page
    .getByLabel("Connection", { exact: true })
    .selectOption("openrouter");
  await page.getByPlaceholder("Model name or exact ID").fill("jev");
  await page.getByRole("button", { name: /Model details:/ }).click();
  await page.getByRole("button", { name: "Benchmarks", exact: true }).click();
  await expect(
    page.getByText("PirateMap task routing v1", { exact: false }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "Configuration", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Connections", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Add connection", exact: false })
    .click();
  await page
    .getByRole("dialog")
    .getByLabel("Name", { exact: true })
    .fill(connectionName);
  await page.getByRole("button", { name: "Create item", exact: true }).click();
  await page.getByLabel("Enabled", { exact: true }).uncheck();
  await page.getByRole("button", { name: "Routes", exact: true }).click();
  await page.getByRole("button", { name: "Add route", exact: false }).click();
  await page
    .getByRole("dialog")
    .getByLabel("Name", { exact: true })
    .fill(routeName);
  await page.getByRole("button", { name: "Create item", exact: true }).click();
  await page
    .locator(".configuration-page")
    .getByLabel("Backend", { exact: true })
    .selectOption(connectionName);
  await page
    .getByPlaceholder("Search models or enter an exact ID")
    .fill("openai/gpt-6-luna");
  await page.getByRole("button", { name: "Categories", exact: true }).click();
  await page
    .getByRole("button", { name: "Add category", exact: false })
    .click();
  await page
    .getByRole("dialog")
    .getByLabel("Name", { exact: true })
    .fill(categoryName);
  await page.getByRole("button", { name: "Create item", exact: true }).click();
  await page
    .getByLabel("Routing order", { exact: true })
    .selectOption("configured");
  await page
    .getByLabel("Add fallback route", { exact: true })
    .selectOption(routeName);
  await page
    .getByRole("button", { name: "Move " + routeName + " up", exact: true })
    .focus();
  await page.keyboard.press("Enter");
  await page
    .getByRole("button", { name: "Limits & Settings", exact: true })
    .click();
  const daily = page.getByLabel("Daily usd", { exact: true });
  await daily.fill(String(Number(await daily.inputValue()) + 0.1));
  await page
    .getByRole("button", { name: "Review changes", exact: true })
    .click();
  await expect(
    page.getByText("limits.daily_usd", { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Apply reviewed configuration", exact: true })
    .click();
  await expect(
    page.getByText("Configuration applied. New requests use this revision.", {
      exact: false,
    }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Categories", exact: true }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBeTruthy();
  expect(errors).toEqual([]);
});
