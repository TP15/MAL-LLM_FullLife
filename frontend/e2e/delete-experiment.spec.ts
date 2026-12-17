import { expect, test } from "@playwright/test";

// D-077: an evaluation experiment is deleted with all its runs; the runs list offers it for an evaluation run.

const FAKE = { factors: { provider: ["fake"], pipeline: ["copilot"] }, repetitions: 1, judges: [] };

async function experiment(request: import("@playwright/test").APIRequestContext, id: string) {
  const created = await request.post("/v1/eval/experiments", { data: { template: "A-SYN", experiment_id: id, overrides: FAKE } });
  expect(created.ok()).toBeTruthy();
}

test("delete an experiment from the list and from the experiment page", async ({ page, request }) => {
  const a = `del-a-${Date.now()}`;
  const b = `del-b-${Date.now()}`;
  await experiment(request, a);
  await experiment(request, b);

  await page.goto("/eval");
  const row = page.getByRole("row").filter({ hasText: a });
  await row.getByRole("button", { name: `Delete experiment ${a}` }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
  await expect(page).toHaveURL(/\/eval$/);
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: `Delete experiment ${a}` }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete experiment" }).click();
  await expect(page.getByText(`Experiment ${a} deleted`, { exact: true })).toBeVisible();
  await expect(row).toHaveCount(0);

  await page.goto(`/eval/${b}`);
  await page.getByRole("button", { name: `Delete experiment ${b}` }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete experiment" }).click();
  await expect(page).toHaveURL(/\/eval$/);
  expect((await request.get(`/v1/eval/experiments/${b}/status`)).status()).toBe(404);
});

test("an evaluation run in the runs list offers to delete its experiment", async ({ page, request }) => {
  const id = `del-c-${Date.now()}`;
  await experiment(request, id);
  const started = await request.post(`/v1/eval/experiments/${id}/start`, { data: { pilot: false } });
  expect(started.ok()).toBeTruthy();
  const status = await (await request.get(`/v1/eval/experiments/${id}/status`)).json();
  const runId = status.unit_list[0].run_id as string;

  await page.goto("/health");
  await page.evaluate(() => localStorage.setItem("mal-copilot-settings", JSON.stringify({ supervisor: "E2E Supervisor", rememberKeys: true })));
  await page.goto(`/?project=${encodeURIComponent(status.project_id)}`);
  const row = page.getByRole("row").filter({ hasText: `evaluation: ${id}` });
  await row.getByRole("button", { name: "Delete run" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("can only be deleted together with the experiment");
  await dialog.getByRole("button", { name: "Delete experiment" }).click();
  await expect(page.getByText(`Experiment ${id} deleted`, { exact: true })).toBeVisible();
  expect((await request.get(`/v1/runs/${runId}`)).status()).toBe(404);
});
