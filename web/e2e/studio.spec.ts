import { expect, test } from "@playwright/test";
import { cli } from "./cli";

const UNI = "e2e_studio_uni";
const UNIVERSE = { universe: { bar: "1d", markets: ["binance_spot"], filter: { search: "", categories: [], top: null, min_value: null }, include: [], exclude: [] } };

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: import("@playwright/test").Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

test.beforeAll(async ({ request }) => {
  await cli(request, ["data", "sample"]);
  // an alpha over the three symbols of the list that `scripts/web_e2e.py` writes for binance_spot
  await cli(request, ["alphas", "new", UNI, "--template", "blank", "--data", JSON.stringify(UNIVERSE)]);
});

test.afterAll(async ({ request }) => {
  await cli(request, ["alphas", "delete", UNI]);
});

test("flow 1: open an alpha, run it, see metrics and an equity chart", async ({ page }) => {
  await page.goto("/research/alphas/sample_momentum?tab=code");
  await expect(page.locator(".monaco-editor").first()).toBeVisible();
  await expect(page.getByText(/alphas\/sample_momentum\.py, version/)).toBeVisible();
  // an alpha with no universe reads a dataset, the one it was last run on
  await expect(page.getByRole("combobox", { name: "Dataset" })).toContainText("sample_panel");
  await page.getByRole("button", { name: /Run backtest/ }).click();
  await expect(page.getByText("Sharpe", { exact: true })).toBeVisible({ timeout: 40_000 });
  // the run stays in the address
  await expect(page).toHaveURL(/\/alphas\/sample_momentum\?tab=code&run=[0-9a-f]+/);
  await expect(page.getByRole("button", { name: /^Open run [0-9a-f]+/ })).toBeVisible();
  await shot(page, "studio-result");
});

test("Change data: an alpha over a universe shows its data line, drops a symbol, and saves it at once", async ({ page, request }) => {
  await page.goto(`/research/alphas/${UNI}?tab=code`);
  await expect(page.locator(".monaco-editor").first()).toBeVisible();
  await expect(page.getByText("binance_spot_1d", { exact: true })).toBeVisible();
  await expect(page.getByText(/^3 symbols\./)).toBeVisible();
  // no dataset is downloaded in this home: the symbols are missing, and the way to fetch them is offered
  await expect(page.getByText("3 symbols are not downloaded")).toBeVisible();
  await expect(page.getByRole("button", { name: "Download binance_spot_1d" })).toBeVisible();
  await shot(page, "studio-data-line");
  await page.getByRole("button", { name: "Change data" }).click();
  const dialog = page.getByRole("dialog", { name: `Data of ${UNI}` });
  await shot(page, "studio-change-data");
  await dialog.getByRole("table", { name: "Symbols found" }).getByRole("row").filter({ hasText: "SOLUSDT" }).getByRole("checkbox").uncheck();
  await dialog.getByRole("button", { name: "Use this data" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText(/^2 symbols\./)).toBeVisible();
  const shown = await (await cli(request, ["alphas", "show", UNI])).json();
  expect(shown.data.universe.exclude).toEqual(["binance_spot:SOLUSDT"]);
  // the file on disk keeps its code: only the data= changed, and the profile select offers the profiles that fit
  await page.reload();
  await expect(page.getByText(/^2 symbols\./)).toBeVisible();
  await page.getByRole("combobox", { name: "Profile" }).click();
  await expect(page.getByRole("option", { name: "binance_spot" })).toBeVisible();
});

test("flow 2: autocomplete offers ts_ema and an unknown operator is flagged", async ({ page }) => {
  await page.goto("/research/alphas/sample_momentum?tab=code");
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
  await expect(page.getByText(/unknown ta operator/).first()).toBeVisible({ timeout: 10_000 });
  await shot(page, "studio-problems");
});

test("data and runs pages render", async ({ page }) => {
  await page.goto("/research/datasets");
  await expect(page.getByText("sample_panel").first()).toBeVisible();
  await page.goto("/research/runs");
  await expect(page.getByRole("heading", { name: "Runs" })).toBeVisible();
  await page.goto("/research/profiles");
  await expect(page.getByText("binance_spot").first()).toBeVisible();
});

test("flow 3: optimize two parameters and read the ranked, held-out results", async ({ page }) => {
  await page.goto("/research/alphas/sample_momentum?tab=optimize");
  // Once the alpha has optimizations, the tab folds its form under "Run optimize".
  const toggle = page.getByRole("button", { name: "Run optimize" });
  await expect(toggle).toBeVisible({ timeout: 30_000 });
  if ((await toggle.getAttribute("aria-pressed")) !== "true") {
    await toggle.click();
  }
  const start = page.getByRole("button", { name: "Start", exact: true });
  await expect(start).toBeVisible({ timeout: 30_000 });
  // lookback: 5..15 step 5, ema_span: 20 and 40
  await page.getByRole("radiogroup", { name: "How to search lookback" }).getByRole("radio", { name: "Range" }).click();
  await page.getByLabel("lookback from", { exact: true }).fill("5");
  await page.getByLabel("lookback to", { exact: true }).fill("15");
  await page.getByLabel("lookback step", { exact: true }).fill("5");
  await page.getByRole("radiogroup", { name: "How to search ema_span" }).getByRole("radio", { name: "List" }).click();
  await page.getByLabel("Values of ema_span").fill("20, 40");
  await expect(page.getByText("6 combinations", { exact: true })).toBeVisible({ timeout: 10_000 });
  await expect(start).toBeEnabled({ timeout: 30_000 });
  await start.click();
  // the optimization opens under the list, in the Optimize tab of the alpha
  await expect(page.getByRole("button", { name: /^Open its page optimization / })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Rank correlation")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("table", { name: "Trials" }).locator("tbody tr")).toHaveCount(6);
  await shot(page, "optimize-result");
});
