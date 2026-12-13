import { expect, test } from "@playwright/test";

// Fields return to their defaults when their action is done or cancelled (WP8 M8).

test.beforeEach(async ({ page }) => {
  await page.goto("/health");
  await page.evaluate(() => localStorage.setItem("mal-copilot-settings", JSON.stringify({ supervisor: "E2E Supervisor", rememberKeys: true })));
});

test("a cancelled new run leaves nothing behind", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "New run" }).click();
  await page.getByLabel("Name").fill("left behind");
  await page.getByLabel("Intent").fill("an intent that was cancelled");
  await page.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "New run" }).click();
  await expect(page.getByLabel("Name")).toHaveValue("");
  await expect(page.getByLabel("Intent")).toHaveValue("");
});

test("cancel resets the controls of an experiment, a new experiment starts with an empty form", async ({ page }) => {
  await page.goto("/eval?tab=experiments");
  const id = `reset-${Date.now()}`;
  await page.getByLabel("Experiment ID").fill(id);
  await page.getByRole("button", { name: /Offline test/ }).click();
  await page.getByRole("button", { name: "Create experiment" }).click();
  await expect(page.getByText(`Experiment ${id} created`)).toBeVisible();
  await expect(page.getByLabel("Experiment ID")).toHaveValue("");

  const controls = page.getByRole("region", { name: "Selected experiment" }).last();
  const pilot = controls.getByRole("checkbox");
  const budget = controls.getByLabel("Token budget");
  const start = controls.getByRole("button", { name: /^Start/ });
  await pilot.uncheck();
  await budget.fill("5000");
  await controls.getByRole("button", { name: "Dry run" }).click();
  await expect(start).toBeEnabled();
  await budget.fill("6000"); // a changed budget needs a new dry run
  await expect(start).toBeDisabled();
  await controls.getByRole("button", { name: "Dry run" }).click();
  await expect(start).toBeEnabled();

  await controls.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByText("Cancelled", { exact: true })).toBeVisible();
  await expect(budget).toHaveValue("");
  await expect(pilot).toBeChecked();
  await expect(start).toBeDisabled(); // a restart needs a new dry run
});
