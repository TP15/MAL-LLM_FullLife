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

test("a new experiment opens its page; after a start the start panel returns to its defaults", async ({ page }) => {
  await page.goto("/eval");
  await page.getByRole("link", { name: "New experiment" }).click();
  const id = `reset-${Date.now()}`;
  await page.getByLabel("Experiment ID").fill(id);
  await page.getByRole("button", { name: /Offline test/ }).click();
  await page.getByRole("button", { name: "Create experiment" }).click();
  await expect(page.getByText(`Experiment ${id} created`)).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/eval/${id}\\?tab=run`));

  const panel = page.getByRole("region", { name: "Start experiment" });
  const pilot = panel.getByRole("checkbox");
  const budget = panel.getByLabel("Token budget");
  const start = panel.getByRole("button", { name: /^Start/ });
  await expect(start).toBeDisabled(); // the dry run comes first
  await budget.fill("5000");
  await panel.getByRole("button", { name: "Dry run" }).click();
  await expect(start).toBeEnabled();
  await budget.fill("6000"); // a changed budget needs a new dry run
  await expect(start).toBeDisabled();
  await panel.getByRole("button", { name: "Dry run" }).click();
  await expect(start).toBeEnabled();
  await pilot.check();
  await start.click();
  await expect(page.getByText("Pilot started", { exact: true })).toBeVisible();

  // the offline pilot finishes within seconds; the start panel comes back with its defaults
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Pilot done");
  const again = page.getByRole("region", { name: "Start experiment" });
  await expect(again.getByLabel("Token budget")).toHaveValue("");
  await expect(again.getByRole("checkbox")).toBeChecked();
  await expect(again.getByRole("button", { name: /^Start/ })).toBeDisabled(); // a restart needs a new dry run

  // the list shows the experiment; a row opens it
  await page.getByRole("link", { name: "Evaluation" }).first().click();
  await page.getByRole("link", { name: id, exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/eval/${id}`));
});

test("old links of the evaluation page lead to the experiment page", async ({ page }) => {
  await page.goto("/eval?exp=nope&tab=progress");
  await expect(page).toHaveURL(/\/eval\/nope\?tab=run/);
  await expect(page.getByText("Experiment nope was not found.")).toBeVisible();
});
