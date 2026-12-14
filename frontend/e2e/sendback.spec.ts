import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

// Gaps of stage 2 go back to gate 1 (D-040), as a branch run that leaves the original run as it is
// (D-041); going back in place supersedes the work of the stale stage (D-039).
const CASE = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "cases", "demo");
const read = (name: string) => readFileSync(join(CASE, name), "utf-8");
const shots = process.env.E2E_SCREENSHOTS;
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: join(shots, `${name}.png`), fullPage: true });
};

async function approveGate(page: Page, gate: number) {
  await page.getByRole("tab", { name: "Gate", exact: true }).click();
  const approve = page.getByRole("button", { name: "Approve", exact: true });
  await expect(approve).toBeEnabled();
  await approve.click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText(`Gate ${gate} approved`).first()).toBeVisible();
}

async function runUntilStage2(page: Page, name: string): Promise<string> {
  await page.goto("/");
  await page.getByRole("button", { name: "New run" }).click();
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Intent").fill(read("cti.md"));
  await page.getByRole("button", { name: "Create run" }).click();
  await expect(page).toHaveURL(/\/runs\/[^/]+\/dsl/);
  const runId = page.url().split("/runs/")[1].split("/")[0];
  await page.getByRole("button", { name: "Generate language" }).click();
  await expect(page.getByText("Generate language: validated")).toBeVisible();
  await approveGate(page, 1);
  await page.getByRole("link", { name: /2 Instance model/ }).first().click();
  await page.getByLabel("System description").fill(read("system.md"));
  await page.getByRole("button", { name: "Generate instance model" }).click();
  await expect(page.getByText("Generate instance model: validated")).toBeVisible();
  return runId;
}

test.beforeEach(async ({ page }) => {
  await page.goto("/health");
  await page.evaluate(() => localStorage.setItem("mal-copilot-settings", JSON.stringify({ supervisor: "E2E Supervisor", rememberKeys: true })));
});

test("gaps of the instance model go back to gate 1 as a branch run", async ({ page }) => {
  const runId = await runUntilStage2(page, "e2e-sendback");

  await page.getByRole("tab", { name: "Artifact", exact: true }).click();
  // coverage and gap report are one view (D-064)
  await page.getByRole("tab", { name: /Coverage and gaps/ }).click();
  await page.getByRole("region", { name: "Gap report" }).getByRole("button", { name: "Send gaps to gate 1…" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("External payment provider", { exact: false }).first()).toBeVisible();
  await dialog.getByText("As a new branch run").click();
  await dialog.getByLabel("Name of the branch run").fill("e2e-sendback (payment provider)");
  await shot(page, "sendback-1-dialog");
  await dialog.getByRole("button", { name: "Create branch and send" }).click();

  // the branch opens in stage 1, the copilot extends the language
  await expect(page.getByText("Language extended and validated")).toBeVisible();
  await expect(page).not.toHaveURL(new RegExp(runId));
  await expect(page.getByText(/Branch of/).first()).toBeVisible();
  await page.getByRole("tab", { name: "Artifact", exact: true }).click();
  await page.getByRole("tab", { name: ".mal", exact: true }).click();
  await expect(page.locator(".cm-content").first()).toContainText("ExternalService");
  await page.getByRole("tab", { name: "Gate", exact: true }).click();
  await expect(page.getByText(/send_back/)).toBeVisible();
  await shot(page, "sendback-2-branch-gate");
  await approveGate(page, 1);

  // stage 2 of the branch starts fresh, with the remembered system description
  await page.getByRole("link", { name: /2 Instance model/ }).first().click();
  await expect(page.getByLabel("System description")).toHaveValue(/payment/i);

  // the original run is unchanged: stage 2 still waits at its gate
  await page.goto(`/runs/${runId}/instance?tab=gate`);
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeEnabled();
  await page.goto("/");
  await expect(page.getByText(/branch of/).first()).toBeVisible();
});

test("sending back in place makes stage 2 stale and supersedes its gap question", async ({ page }) => {
  const runId = await runUntilStage2(page, "e2e-sendback-in-place");
  await page.getByRole("tab", { name: "Gate", exact: true }).click();
  await page.getByRole("button", { name: "Send findings to gate 1…" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(/stage 2 becomes stale/)).toBeVisible();
  await dialog.getByRole("button", { name: "Send to gate 1" }).click();
  await expect(page.getByText("Language extended and validated")).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/runs/${runId}/dsl`));

  // stage 2 is stale (locked until gate 1 is approved again)
  await page.goto(`/runs/${runId}/instance`);
  await expect(page.getByText(/an upstream stage was reopened/i)).toBeVisible();
  // gate 1 no longer offers the gap question of the old instance model; the log names it
  await page.goto(`/runs/${runId}/dsl?tab=gate`);
  await expect(page.getByText(/is not represented in the instance model/)).toHaveCount(0);
  await expect(page.getByText(/superseded: .*Q-/)).toBeVisible();
});
