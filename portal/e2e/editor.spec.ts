import { test, expect } from "@playwright/test";
test("explore evidence, edit configuration, and apply a reviewed revision", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await page
    .getByLabel("Dashboard key")
    .fill("piratemap-browser-test-key-12345");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page
    .getByRole("button", { name: "Model Explorer", exact: true })
    .click();
  await page
    .getByLabel("Connection", { exact: true })
    .selectOption("openrouter");
  await page.getByPlaceholder("Model name or exact ID").fill("jev");
  await page
    .getByRole("button", { name: "Model details", exact: true })
    .click();
  await expect(
    page.getByText("PirateMap task routing v1", { exact: false }),
  ).toBeVisible();
  await page.screenshot({
    path: "test-results/model-explorer.png",
    fullPage: true,
  });
  await page
    .getByRole("button", { name: "Configuration", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Connections", exact: true }),
  ).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept("browser-connection"));
  await page.getByRole("button", { name: "Add backend", exact: false }).click();
  await page.getByLabel("Enabled", { exact: true }).uncheck();
  await page
    .getByRole("button", { name: "Models & Routes", exact: true })
    .click();
  page.once("dialog", (dialog) => dialog.accept("browser-route"));
  await page.getByRole("button", { name: "Add route", exact: false }).click();
  await page
    .getByLabel("Backend", { exact: true })
    .selectOption("browser-connection");
  await page
    .getByPlaceholder("Search models or enter an exact ID")
    .fill("openai/gpt-6-luna");
  await page
    .getByRole("button", { name: "Task Categories", exact: true })
    .click();
  page.once("dialog", (dialog) => dialog.accept("browser-category"));
  await page
    .getByRole("button", { name: "Add category", exact: false })
    .click();
  await page
    .getByLabel("Routing order", { exact: true })
    .selectOption("configured");
  await page
    .getByLabel("Add fallback route", { exact: true })
    .selectOption("browser-route");
  await page
    .getByRole("button", { name: "Move browser-route up", exact: true })
    .focus();
  await page.keyboard.press("Enter");
  await page
    .getByRole("button", { name: "Limits & Settings", exact: true })
    .click();
  await page.getByLabel("Daily usd", { exact: true }).fill("2.5");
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
      exact: true,
    }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Task Categories", exact: true })
    .click();
  await page.screenshot({
    path: "test-results/configuration-editor.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: "test-results/configuration-mobile.png",
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBeTruthy();
  expect(errors).toEqual([]);
});
