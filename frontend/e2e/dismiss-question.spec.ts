import { expect, test } from "@playwright/test";

// D-078: an open question is marked as not relevant (discarded) and restored in the LCO panel.

test("mark a question as not relevant and restore it", async ({ page, request }) => {
  const created = await request.post("/v1/runs", { multipart: { prompt: "Model a small shop.", name: `dismiss-${Date.now()}` } });
  const runId = (await created.json()).run_id as string;
  const fake = { "X-LLM-Provider": "fake", "X-LLM-Model": "fake-main", "X-LLM-Light-Model": "fake-cheap" };
  expect((await request.post(`/v1/runs/${runId}/dsl/generate`, { headers: fake })).ok()).toBeTruthy();
  const q = (await (await request.get(`/v1/runs/${runId}`)).json()).open_questions[0];

  await page.goto("/health");
  await page.evaluate(() => localStorage.setItem("mal-copilot-settings", JSON.stringify({ supervisor: "E2E Supervisor", rememberKeys: true })));
  await page.goto(`/runs/${runId}/lco`);
  await page.getByRole("tab", { name: /questions/i }).click();
  const item = page.getByRole("listitem").filter({ hasText: q.question_id });
  await item.getByRole("button", { name: "Not relevant…" }).click();
  await item.getByLabel(`Reason for ${q.question_id}`).fill("Out of scope for the demo.");
  await item.getByRole("button", { name: "Mark as not relevant" }).click();
  await expect(item.getByText(/Marked as not relevant by E2E Supervisor/)).toBeVisible();
  expect((await (await request.get(`/v1/runs/${runId}`)).json()).open_questions[0].status).toBe("dismissed");

  await item.getByRole("button", { name: "Restore" }).click();
  await expect(item.getByRole("button", { name: "Not relevant…" })).toBeVisible();
});
