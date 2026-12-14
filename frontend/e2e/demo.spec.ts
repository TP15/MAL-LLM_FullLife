import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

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
  await expect(page.getByText(`Gate ${gate} approved`)).toBeVisible();
  await expect(page.getByText(/Stage digest #1/)).toBeVisible();
}

test("supervisor completes the demo case from intent to report (UI spec §13)", async ({ page }) => {
  await page.goto("/health"); // same origin, but without the app (which would overwrite the settings)
  await page.evaluate(() => localStorage.setItem("mal-copilot-settings", JSON.stringify({ supervisor: "E2E Supervisor", rememberKeys: true })));

  // runs list -> new run
  await page.goto("/");
  await page.getByRole("button", { name: "New run" }).click();
  await page.getByLabel("Name").fill("e2e-demo");
  await page.getByLabel("Intent").fill(read("cti.md"));
  await expect(page.getByText(/cannot be edited later/)).toBeVisible();
  await page.getByRole("button", { name: "Create run" }).click();
  await expect(page).toHaveURL(/\/runs\/[^/]+\/dsl/);
  const runId = page.url().split("/runs/")[1].split("/")[0];

  // stage 1
  await page.getByRole("button", { name: "Generate language" }).click();
  await expect(page.getByText("Generate language: validated")).toBeVisible();
  await page.getByRole("tab", { name: "Artifact", exact: true }).click();
  // the language opens as a graph (D-064); its attack steps show in the detail panel
  await expect(page.getByRole("img", { name: "Language graph" })).toBeVisible();
  await page.getByRole("tab", { name: ".mal", exact: true }).click();
  await expect(page.locator(".cm-content").first()).toContainText("#id:");
  await page.getByRole("tab", { name: "Validation", exact: true }).click();
  await expect(page.getByText(/Validation of v1/)).toBeVisible();
  await shot(page, "1-stage1-validation");

  // gate 1: the supervisor field stays while typing; an open question is answered (D-034)
  await page.getByRole("tab", { name: "Gate", exact: true }).click();
  const supervisor = page.getByLabel(/Supervisor name/);
  await supervisor.fill("");
  await supervisor.pressSequentially("Ann");
  await expect(supervisor).toHaveValue("Ann");
  await page.getByRole("button", { name: "Answer" }).first().click();
  await page.getByLabel(/^Answer to Q-/).fill("Placeholder TTC values are fine for the demo.");
  await page.getByRole("button", { name: "Save answer" }).click();
  await expect(page.getByText("Answer: Placeholder TTC values are fine for the demo.").first()).toBeVisible();
  await approveGate(page, 1);

  // stage 2
  await page.getByRole("link", { name: /2 Instance model/ }).first().click();
  await page.getByLabel("System description").fill(read("system.md"));
  // an image is described as text and appended to the editable description (D-037)
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
  await page.locator('input[type="file"]').setInputFiles({ name: "network.png", mimeType: "image/png", buffer: png });
  await expect(page.getByText("network.png described")).toBeVisible();
  await expect(page.getByLabel("System description")).toHaveValue(/--- Image network\.png \(IMG-001[\s\S]*Office LAN/);
  await page.getByRole("button", { name: "Generate instance model" }).click();
  await expect(page.getByText("Generate instance model: validated")).toBeVisible();
  // the system description is remembered in this browser: "Generate again" works after a reload
  await page.reload();
  await expect(page.getByRole("button", { name: "Generate again" })).toBeEnabled();
  await page.getByRole("tab", { name: "Artifact", exact: true }).click();
  await expect(page.getByRole("tab", { name: /Assets \(\d+\)/ })).toBeVisible();
  await page.getByRole("tab", { name: "Graph", exact: true }).click();
  await expect(page.getByRole("img", { name: "Instance model graph" })).toBeVisible();
  await shot(page, "2-stage2-graph");
  await approveGate(page, 2);

  // stage 3
  await page.getByRole("link", { name: /3 Simulation/ }).first().click();
  await page.getByLabel("Analysis intent").fill(read("analysis.md"));
  await page.getByRole("button", { name: "Generate simulation config" }).click();
  await expect(page.getByText("Generate simulation config: validated")).toBeVisible();
  await page.getByRole("tab", { name: "Validation", exact: true }).click();
  await expect(page.getByText(/Every target is reachable|Reachability warnings/)).toBeVisible();
  await page.getByRole("tab", { name: "Artifact", exact: true }).click();
  await expect(page.getByText("Monte Carlo")).toBeVisible();
  await shot(page, "3-stage3-config");
  await approveGate(page, 3);

  // results and report
  await page.getByRole("link", { name: "Report" }).first().click();
  await page.getByRole("button", { name: "Run simulation" }).click();
  await expect(page.getByText("Simulation finished")).toBeVisible();
  await expect(page.getByText("P(success)")).toBeVisible();
  await page.getByRole("button", { name: "Write report" }).click();
  await expect(page.getByText("Report validation passed")).toBeVisible();
  await expect(page.locator(".prose")).toContainText(/\w+/);
  // one iteration replayed on the instance graph: where the attackers are (D-064)
  await expect(page.getByRole("img", { name: /Attacker positions at time/ })).toBeVisible();
  await expect(page.getByRole("radio", { name: "All attackers" })).toBeVisible();
  await page.getByRole("button", { name: "Previous event" }).click();
  await expect(page.getByRole("region", { name: "Attack steps in time order" })).toContainText(/\d/);
  await shot(page, "4-report");

  // override one decision at gate 2 -> it disappears from "Next context"
  await page.goto(`/runs/${runId}/instance?tab=gate`);
  await page.getByRole("button", { name: "Override…" }).click();
  const dialog = page.getByRole("dialog");
  const first = dialog.getByRole("checkbox").first();
  const decisionId = (await dialog.locator("li").first().locator(".font-mono").innerText()).trim();
  await first.click();
  await dialog.getByLabel("Reason (required)").fill("E2E: reject this mapping");
  await expect(dialog.getByText(/will be invalidated/)).toBeVisible();
  await dialog.getByRole("button", { name: "Invalidate and reopen" }).click();
  await expect(page.getByText(`${decisionId} invalidated`)).toBeVisible();
  // the full LCO lives on its own page (and in the drawer of the workspace, D-064)
  await page.goto(`/runs/${runId}/lco`);
  await page.getByRole("tab", { name: "Next context", exact: true }).click();
  await expect(page.getByText(new RegExp(`Invalidated and superseded decisions \\(.*${decisionId}.*\\) are absent`))).toBeVisible();
  await shot(page, "5-override-next-context");

  // export LCO and token ledger
  await page.getByRole("tab", { name: "Overview", exact: true }).click();
  const exportHref = await page.getByRole("link", { name: /Export LCO \(with blobs\)/ }).getAttribute("href");
  const exported = await page.request.get(exportHref!);
  expect(exported.ok()).toBeTruthy();
  expect((await exported.json()).lco.run_id).toBe(runId);
  await page.getByRole("tab", { name: "Tokens", exact: true }).click();
  const csvHref = await page.getByRole("link", { name: "CSV" }).getAttribute("href");
  const csv = await page.request.get(csvHref!);
  expect((await csv.text()).split("\n")[0]).toContain("purpose");
});

test("LLM actions are disabled until a key is configured (UI spec §5, §11)", async ({ page }) => {
  await page.goto("/health");
  await page.evaluate(() => localStorage.setItem("mal-copilot-settings", JSON.stringify({ activeProvider: "openai", rememberKeys: false })));
  await page.goto("/");
  await page.getByRole("button", { name: "New run" }).click();
  await page.getByLabel("Intent").fill("phishing");
  await page.getByRole("button", { name: "Create run" }).click();
  await expect(page.getByText("Configure API settings first…").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Generate language" })).toBeDisabled();
  await page.getByRole("button", { name: "Open settings" }).click();
  await expect(page.getByRole("heading", { name: "Models & API keys" })).toBeVisible();
  await page.getByLabel("OpenAI settings").getByLabel("API key").fill("sk-test-not-stored");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Generate language" })).toBeEnabled();
  const stored = await page.evaluate(() => JSON.stringify(localStorage) + JSON.stringify(sessionStorage));
  expect(stored).toContain("sk-test-not-stored"); // session storage only (remember off) ...
  const local = await page.evaluate(() => JSON.stringify(localStorage));
  expect(local).not.toContain("sk-test-not-stored"); // ... never in localStorage
});
