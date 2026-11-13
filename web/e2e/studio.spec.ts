import { expect, test } from "@playwright/test";

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: import("@playwright/test").Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

test.beforeAll(async ({ request }) => {
  await request.post("/api/v1/datasets/sample", { data: {} });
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
  await editor.click();
  await page.keyboard.press("Control+End");
  await page.keyboard.type("\n    probe = ta.ts_e");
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
