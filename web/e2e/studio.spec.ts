import { expect, test } from "@playwright/test";
import { cli } from "./cli";

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: import("@playwright/test").Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

test.beforeAll(async ({ request }) => {
  await cli(request, ["data", "sample"]);
});

test("flow 1: open an alpha, run it, see metrics and an equity chart", async ({ page }) => {
  await page.goto("/alphas/sample_momentum");
  await expect(page.locator(".monaco-editor").first()).toBeVisible();
  await expect(page.getByText("sample_momentum.py")).toBeVisible();
  await page.getByRole("button", { name: /Run backtest/ }).click();
  await expect(page.getByText("Sharpe", { exact: true })).toBeVisible({ timeout: 40_000 });
  await expect(page.locator("canvas").first()).toBeVisible();
  await shot(page, "studio-result");
});

test("flow 2: autocomplete offers ts_ema and an unknown operator is flagged", async ({ page }) => {
  await page.goto("/alphas/sample_momentum");
  const editor = page.locator(".monaco-editor").first();
  await expect(editor).toBeVisible();
  // the file arrives after the editor; text typed before it would be replaced
  await expect(editor.getByText("long_condition").first()).toBeVisible();
  await editor.click();
  await page.keyboard.press("Control+End");
  await page.keyboard.type("\n    probe = ta.ts_e");
  // every key typed at full speed stays: nothing writes older text back over it
  await expect(editor.locator(".view-line").filter({ hasText: "probe = ta.ts_e" })).toBeVisible();
  await expect(page.locator(".suggest-widget .monaco-list-row", { hasText: "ts_ema" }).first()).toBeVisible({
    timeout: 15_000,
  });
  await shot(page, "studio-autocomplete");
  await page.keyboard.press("Escape");
  await page.keyboard.type("x");
  await expect(page.getByRole("button", { name: /unknown ta operator/ }).first()).toBeVisible({ timeout: 10_000 });
  await shot(page, "studio-problems");
});

test("data and runs pages render", async ({ page }) => {
  await page.goto("/datasets");
  await expect(page.getByText("sample_panel").first()).toBeVisible();
  await page.goto("/runs");
  await expect(page.getByRole("heading", { name: "Runs" })).toBeVisible();
  await page.goto("/profiles");
  await expect(page.getByText("binance_spot").first()).toBeVisible();
});

test("flow 3: optimize two parameters and read the ranked, held-out results", async ({ page }) => {
  await page.goto("/optimize");
  const grids = page.getByPlaceholder(/8\.\.16:2/);
  await expect(grids.first()).toBeVisible();
  await grids.nth(0).fill("5..15:5"); // lookback
  await grids.nth(1).fill("[20,40]"); // ema_span
  await expect(page.getByText("6 combinations")).toBeVisible({ timeout: 10_000 });
  await page.getByRole("button", { name: /Run optimization/ }).click();
  await expect(page.getByText("Rank correlation")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("img", { name: "heatmap" })).toBeVisible();
  await expect(page.locator("table.grid tbody tr")).toHaveCount(6);
  await shot(page, "optimize-result");
});
