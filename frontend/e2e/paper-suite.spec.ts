import { expect, test } from "@playwright/test";

// D-080: one button runs the paper's use cases in protocol order (here offline, pilots only, two use cases).

test("run the paper evaluation from the experiment list", async ({ page }) => {
  await page.goto("/eval");
  await page.getByRole("button", { name: "Run paper evaluation" }).click();
  const dialog = page.getByRole("dialog");
  for (const id of ["A-ROLE", "A-SEM", "B-ADH", "B-OVR", "B-DOC", "B-DOC-OVR"]) await dialog.getByRole("checkbox", { name: id, exact: true }).uncheck();
  await dialog.getByLabel(/Pilots only/).check();
  await dialog.getByLabel(/Offline: fake generators/).check();
  await dialog.getByRole("button", { name: "Start pilots (2)" }).click();

  const banner = page.getByRole("region", { name: "Paper evaluation" });
  await expect(banner).toContainText("finished · 2 / 2 use cases", { timeout: 120_000 });
  const steps = banner.getByRole("list", { name: "Use cases of the paper evaluation" }).getByRole("link");
  await expect(steps).toHaveText([/A-CAL/, /A-SYN/]);
  await expect(page.getByRole("row").filter({ hasText: "A-CAL" })).toBeVisible();
  await steps.first().click();
  await expect(page).toHaveURL(/\/eval\/A-CAL/);
});
