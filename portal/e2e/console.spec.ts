import { test, expect } from "@playwright/test";

test("console preserves navigation, live controls, model details and drafts", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  await page
    .getByLabel("Dashboard key")
    .fill("piratemap-browser-test-key-12345");
  await page
    .getByRole("button", { name: "Connect dashboard", exact: true })
    .click();
  await expect(page.getByLabel("Time range")).toHaveValue("today");
  await expect(
    page.getByRole("heading", { name: "Request activity", exact: true }),
  ).toBeVisible();
  await page.getByLabel("Time range").selectOption("300");
  await expect(page).toHaveURL(/range=300/);
  await page.getByRole("button", { name: "Pause live updates" }).click();
  await expect(
    page.getByText("Live presentation paused.", { exact: false }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Models", exact: true }).click();
  await page
    .getByLabel("Connection", { exact: true })
    .selectOption("openrouter");
  await page.getByPlaceholder("Model name or exact ID").fill("jev");
  await page
    .getByRole("button", { name: /Model details:/ })
    .first()
    .click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "Benchmarks", exact: true }).click();
  await expect(
    page.getByText("PirateMap task routing v1", { exact: false }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("link", { name: "Configuration", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Connections", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: /Add connection/ }).click();
  await page
    .getByRole("dialog")
    .getByLabel("Name", { exact: true })
    .fill("smoke-connection");
  await page.getByRole("button", { name: "Create item", exact: true }).click();
  await page.getByRole("link", { name: "Traffic", exact: true }).click();
  await expect(page.getByLabel("Time range")).toHaveValue("300");
  await page.getByRole("link", { name: "Configuration", exact: true }).click();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(
    page.getByRole("dialog", { name: "Discard unsaved changes?" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(errors).toEqual([]);
});
