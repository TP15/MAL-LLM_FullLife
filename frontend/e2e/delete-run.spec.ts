import { expect, test } from "@playwright/test";

// D-063: a run can be deleted from the runs list after a confirmation; cancel keeps it.

test("delete a run from the runs list", async ({ page, request }) => {
  const name = `delete-me-${Date.now()}`;
  const created = await request.post("/v1/runs", { multipart: { prompt: "Model a small shop.", name } });
  expect(created.ok()).toBeTruthy();

  await page.goto("/health");
  await page.evaluate(() => localStorage.setItem("mal-copilot-settings", JSON.stringify({ supervisor: "E2E Supervisor", rememberKeys: true })));
  await page.goto("/");
  const row = page.getByRole("row").filter({ hasText: name });
  await expect(row).toBeVisible();

  await row.getByRole("button", { name: "Delete run" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
  await expect(row).toBeVisible();

  await row.getByRole("button", { name: "Delete run" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete run" }).click();
  await expect(page.getByText(`Run ${name} deleted`, { exact: true })).toBeVisible();
  await expect(row).toHaveCount(0);
});
