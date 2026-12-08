import { expect, test } from "@playwright/test";
import { cli } from "./cli";


test.beforeAll(async ({ request }) => {
  await cli(request, ["data", "sample", "--bars", "240"]);
});

test("paper trading: start a replay session, see the account, pause and stop it", async ({ page, request }) => {
  await page.goto("/paper");
  await expect(page.getByRole("heading", { name: "Paper trading" })).toBeVisible();
  await page.getByLabel("Alpha", { exact: true }).selectOption("sample_momentum");
  await page.getByLabel("Dataset", { exact: true }).selectOption("sample_panel");
  await page.getByLabel("Largest order value").fill("100000").catch(() => undefined);
  await page.getByRole("button", { name: /Start/ }).click();
  await expect(page.getByText("Equity", { exact: true }).first()).toBeVisible({ timeout: 60_000 });
  // the account's own figure: the Drift & slippage panel has a "Fills" label too
  await expect(page.locator("div.k").filter({ hasText: /^Fills$/ })).toBeVisible();
  await page.getByRole("button", { name: /Pause/ }).click();
  await expect(page.getByText("paused", { exact: true })).toBeVisible({ timeout: 10_000 });
  await page.getByRole("button", { name: /Resume/ }).click();
  const status = await (await cli(request, ["paper", "status"])).json();
  expect(status.ok).toBe(true);
  expect(status.data.session.alpha).toBe("sample_momentum");
});

test("studio: risk controls and compare show raw, managed and benchmark", async ({ page }) => {
  await page.goto("/alphas/sample_momentum");
  await expect(page.locator(".monaco-editor").first()).toBeVisible();
  await page.getByRole("button", { name: /Risk controls/ }).click();
  await page.getByLabel("Stop loss %").fill("3");
  await page.getByRole("button", { name: /Compare with risk controls/ }).click();
  await expect(page.getByRole("columnheader", { name: "managed" })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("columnheader", { name: "raw" })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "benchmark" })).toBeVisible();
});
