import { expect, test } from "@playwright/test";

// Runs against a server started with MALC_ACCESS_TOKEN (public deployment, ADR D-033):
//   E2E_ACCESS_TOKEN=<same code> npx playwright test e2e/access.spec.ts
const code = process.env.E2E_ACCESS_TOKEN;

test("a public deployment asks for the access code (D-033)", async ({ page, request }) => {
  test.skip(!code, "server without access code");
  expect((await request.get("/v1/runs")).status()).toBe(401);
  await page.goto("/");
  await expect(page.getByRole("form", { name: "Sign in" })).toBeVisible();
  await page.getByLabel("Access code").fill("wrong-code");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toHaveText("Wrong access code.");
  await page.getByLabel("Access code").fill(code!);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Runs" })).toBeVisible();
  // download links use the session cookie
  const status = await page.evaluate(async () => (await fetch("/v1/runs")).status);
  expect(status).toBe(200);
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.keyboard.press("Escape");
  await page.reload();
  await expect(page.getByRole("form", { name: "Sign in" })).toBeVisible();
});
